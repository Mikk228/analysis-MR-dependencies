import sqlite3
import sys
from pathlib import Path

project_root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(project_root))

from core.Analitic.imported_files import imported_filenames
from core.file_parser import MergeRequestFileReader

db_path = Path(__file__).resolve().parent.parent.parent / "data" / "hyperkitty.sqlite3"
output_path = Path(__file__).resolve().parent / "data" / "output_chenged_file.txt"
connection = sqlite3.connect(db_path)


def main():
    try:
        cursor = connection.execute(
            "SELECT id FROM merge_requests ORDER BY id LIMIT 1"
        )
        row = cursor.fetchone()

        if row is None:
            return

        mr_id = row[0]
        seen = set()

        with MergeRequestFileReader(mr_id, db_path, output_path, verbose=False) as reader:
            while (saved_path := reader.get_next_file()) is not None:
                source_path = reader.files[reader.current_index - 1]
                content = saved_path.read_text(encoding="utf-8")

                for filename in imported_filenames(source_path, content):
                    if filename not in seen:
                        print(filename)
                        seen.add(filename)
    finally:
        connection.close()


if __name__ == "__main__":
    main()