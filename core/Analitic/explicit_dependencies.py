import argparse
import re
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from config.settings import explicit_dep_symbols

SOURCE_DB_PATH = PROJECT_ROOT / "data" / "hyperkitty.sqlite3"


def build_pattern(symbols: list[str]) -> re.Pattern:
    escaped_symbols = "".join(re.escape(sym) for sym in symbols)
    return re.compile(rf"(?<![\w/.-])[{escaped_symbols}](\d+)\b")


def find_mentioned_iids(description: str | None, symbols: list[str]) -> list[int]:
    if not description or not symbols:
        return []

    pattern = build_pattern(symbols)
    found = pattern.findall(description)
    return sorted(set(int(num) for num in found))


def explicit_links(mr):
    description = mr.get("description") or ""
    links = set(find_mentioned_iids(description, ["!"]))
    url = mr.get("web_url", "")
    if "/-/merge_requests/" in url:
        project = url.split("/-/merge_requests/")[0]
        pattern = re.escape(project) + r"/-/merge_requests/(\d+)\b"
        links.update(int(iid) for iid in re.findall(pattern, description))
    return sorted(links)


def check_explicit_dependencies(mr_id: int, source_path: Path = SOURCE_DB_PATH) -> None:
    with closing(sqlite3.connect(source_path.resolve().as_uri() + "?mode=ro", uri=True)) as source:
        cur = source.cursor()
        cur.execute(
            "SELECT iid, project_id, title, description FROM merge_requests WHERE id = ?",
            (mr_id,),
        )
        row = cur.fetchone()

        if row is None:
            print(f"Ошибка: MR с id={mr_id} не найден в базе данных.")
            return

        current_iid, project_id, title, description = row
        mentioned_iids = find_mentioned_iids(description, explicit_dep_symbols)
        mentioned_iids = [iid for iid in mentioned_iids if iid != current_iid]

        print(f"--- Анализ MR id={mr_id} (iid=!{current_iid}): {title} ---")
        if not mentioned_iids:
            print("Явных зависимостей в описании не найдено.")
            return

        print(f"Найдены упоминания MR (iid): {mentioned_iids}")
        for target_iid in mentioned_iids:
            cur.execute(
                "SELECT id, state, title FROM merge_requests WHERE project_id = ? AND iid = ?",
                (project_id, target_iid),
            )
            target_row = cur.fetchone()

            if target_row is not None:
                target_id, target_state, target_title = target_row
                print(f"  -> !{target_iid} (id={target_id}): статус = '{target_state}' | {target_title}")
            else:
                print(f"  -> !{target_iid}: не найден в локальной БД")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Поиск явных зависимостей в описании MR")
    parser.add_argument("mr_id", type=int, help="ID нужного MR из таблицы merge_requests")
    parser.add_argument("--source-db", type=Path, default=SOURCE_DB_PATH)
    args = parser.parse_args()

    check_explicit_dependencies(args.mr_id, args.source_db)
