import sqlite3
import sys
from pathlib import Path
project_root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(project_root))
from config.settings import skip_symbol
from core.file_parser import MergeRequestFileReader
from core.file_parser import MergeRequestFileReader
##db_path = "data/hyperkitty.sqlite3"
##output_changed_file_path = "core/Analitic/merge_request_changed_file/chenged_file"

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
            print("В таблице нет merge requests")
            return
        mr_id = row[0]
        print(mr_id)
        with MergeRequestFileReader(mr_id, db_path, output_path) as reader:
            while (saved_path := reader.get_next_file()) is not None:
                content = open (saved_path)
                formated_code = []
                for line in content.readlines():
                    if (line =="\n"):
                        continue
                    if line.lstrip().startswith(tuple(skip_symbol)):
                        continue
                    formated_code.append(line)
                    

                break
    finally:
        connection.close()

if __name__ == "__main__":
    main()
