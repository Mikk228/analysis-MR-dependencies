import argparse
import contextlib
import json
import logging
import os
import sqlite3
import sys
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.Analitic import mr_blocking
from core.Analitic import not_explicit_dependencies as extractor
from core.collector import SyncProject
from core.gitlab import GitLabClient
from core.guard import evaluate
from core.sync import snapshot, sync

EXIT_OK, EXIT_BLOCKED, EXIT_ERROR = 0, 1, 2
log = logging.getLogger("mr-sync")

def env_int(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    return int(raw) if raw.isdigit() else default

def check_mr(mr_id: int) -> dict:
    with contextlib.redirect_stdout(sys.stderr):
        _, dependencies, blocks = extractor.main(mr_id)
        verdicts = dict(
            mr_blocking.analyze(mr_blocking.ANALYSIS_DB_PATH, mr_blocking.SOURCE_DB_PATH)
        )

    return {
        "mr_id": mr_id,
        "blocked": bool(verdicts.get(mr_id, 0)),
        "imports_found": len(dependencies),
        "blocks_found": len(blocks),
    }


def gitlab_api_url() -> str:
    return os.getenv("CI_API_V4_URL") or os.getenv("GITLAB_API_URL") or "https://gitlab.com/api/v4"


def check_project(client: GitLabClient, project: int, cache: Path | None = None, *,
                  iid: int | None = None, sha: str | None = None, mode: str = "block") -> list[dict]:
    """Проверить открытые MR проекта или один MR по его локальному номеру."""
    mrs = snapshot(client, project)
    if iid is not None:
        if iid not in mrs:
            raise ValueError(f"!{iid} отсутствует среди открытых MR")
        if sha and sha != mrs[iid]["sha"]:
            raise ValueError(f"!{iid} — pipeline устарел, запустите на актуальном SHA")
    # На сервере у каждого проекта своя база. CI передаёт путь к кешу сам.
    server = cache is None
    if server:
        from storage.cache import configure_cache, prepare_cache
        cache = prepare_cache(project)

    with contextlib.closing(sqlite3.connect(cache)) as db:
        if server:
            configure_cache(db)
        index = sync(db, client, project, mrs)
    return [r for r in evaluate(mrs, index, mode) if iid is None or iid == r["iid"]]


def run_sync(args: argparse.Namespace) -> int:
    token = os.getenv("GITLAB_TOKEN", "")
    if not token:
        log.warning("GITLAB_TOKEN не задан: приватные проекты не откроются, лимиты запросов ниже")

    client = GitLabClient(gitlab_api_url(), token)
    with contextlib.closing(client.session):
        result = SyncProject(client, args.project, limit=args.limit)
    log.info(
        "Готово: обработано MR: %d, ошибок: %d, время: %.1f с",
        len(result.processed_ids),
        len(result.failed_ids),
        result.seconds,
    )
    return EXIT_OK

def _error(args: argparse.Namespace, message: str) -> int:
    if args.json:
        print(json.dumps({"mr_id": args.mr_id, "error": message}, ensure_ascii=False))
    else:
        print(f"Ошибка: {message}", file=sys.stderr)
    return EXIT_ERROR

def main(argv: list[str] | None = None) -> int:
    load_dotenv(PROJECT_ROOT / ".env")
    parser = argparse.ArgumentParser()
    parser.add_argument("mr_id", type=int, nargs="?")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--no-fail", action="store_true")
    parser.add_argument(
        "--project",
        default=os.getenv("GITLAB_PROJECT_ID") or os.getenv("CI_PROJECT_ID") or "44426042",
    )
    parser.add_argument("--limit", type=int, default=env_int("MR_LIMIT", 0))
    parser.add_argument("--no-sync", action="store_true")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args(argv)

    if args.mr_id is None:
        logging.basicConfig(
            level=logging.DEBUG if args.verbose else logging.INFO,
            format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
            datefmt="%H:%M:%S",
        )
        if not args.no_sync:
            try:
                run_sync(args)
            except Exception as exc:
                log.error("Синхронизация не удалась: %s", exc)
                return EXIT_ERROR
        return EXIT_OK

    if not os.getenv("GITLAB_TOKEN"):
        print(
            "WARNING: GITLAB_TOKEN не задан, приватные проекты не откроются",
            file=sys.stderr,
        )

    try:
        result = check_mr(args.mr_id)
    except ValueError as exc:
        return _error(args, str(exc))
    except sqlite3.Error as exc:
        return _error(args, f"ошибка БД: {exc}")
    except Exception as exc:
        return _error(args, f"{type(exc).__name__}: {exc}")

    if args.json:
        print(json.dumps(result, ensure_ascii=False))
    else:
        status = "ЗАБЛОКИРОВАН" if result["blocked"] else "не заблокирован"
        print(
            f"MR {args.mr_id}: {status} "
            f"(импортов: {result['imports_found']}, блоков: {result['blocks_found']})"
        )

    if result["blocked"] and not args.no_fail:
        return EXIT_BLOCKED
    return EXIT_OK

if __name__ == "__main__":
    sys.exit(main())
