"""
Обертка над анализатором зависимостей MR.

    python -m core.analyzer <mr_id>            # из корня проекта
    python -m core.analyzer <mr_id> --json     # машинный вывод для CI
    python -m core.analyzer <mr_id> --no-fail  # только отчет, код возврата 0

Что делает:
  1. not_explicit_dependencies.main(mr_id) - скачивает файлы MR, ищет импорты
     и блоки кода, пишет таблицу mr_<id> в БД анализа;
  2. mr_blocking.analyze() - пересчитывает блокировки по всем таблицам mr_*;
  3. берет вердикт для этого MR.

Коды возврата: 0 - не заблокирован, 1 - заблокирован, 2 - ошибка.
"""
import argparse
import contextlib
import json
import os
import sqlite3
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.Analitic import mr_blocking
from core.Analitic import not_explicit_dependencies as extractor

EXIT_OK, EXIT_BLOCKED, EXIT_ERROR = 0, 1, 2


def check_mr(mr_id: int) -> dict:
    """Полный цикл для одного MR. Возвращает словарь с результатом."""
    # extractor.main сам печатает прогресс; не мешаем машинному выводу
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Проверка MR на зависимость от других MR")
    parser.add_argument("mr_id", type=int, help="id MR в БД (merge_requests.id)")
    parser.add_argument("--json", action="store_true", help="вывести результат в JSON")
    parser.add_argument("--no-fail", action="store_true",
                        help="не возвращать код 1, даже если MR заблокирован")
    args = parser.parse_args(argv)

    if not os.getenv("GITLAB_TOKEN"):
        print("WARNING: GITLAB_TOKEN не задан, приватные проекты не откроются",
              file=sys.stderr)

    try:
        result = check_mr(args.mr_id)
    except ValueError as e:                      # MR нет в БД
        return _error(args, str(e))
    except sqlite3.Error as e:
        return _error(args, f"ошибка БД: {e}")
    except Exception as e:                       # сеть, парсер и т.п.
        return _error(args, f"{type(e).__name__}: {e}")

    if args.json:
        print(json.dumps(result, ensure_ascii=False))
    else:
        status = "ЗАБЛОКИРОВАН" if result["blocked"] else "не заблокирован"
        print(f"MR {args.mr_id}: {status} "
              f"(импортов: {result['imports_found']}, блоков: {result['blocks_found']})")

    if result["blocked"] and not args.no_fail:
        return EXIT_BLOCKED
    return EXIT_OK


def _error(args, message: str) -> int:
    if args.json:
        print(json.dumps({"mr_id": args.mr_id, "error": message}, ensure_ascii=False))
    else:
        print(f"Ошибка: {message}", file=sys.stderr)
    return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())