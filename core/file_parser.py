import os
import sqlite3
from pathlib import Path
from urllib.parse import quote

import requests


class MergeRequestFileReader:
    API = "https://gitlab.com/api/v4"

    def __init__(
        self,
        mr_id: int,
        db_path: Path | str | None = None,
        output_path: Path | str = "output.txt",
        *,
        verbose: bool = True,
    ):
        self.mr_id = mr_id
        self.db_path = (
            Path(db_path)
            if db_path
            else Path(__file__).resolve().parent.parent
            / "data"
            / "hyperkitty.sqlite3"
        )
        self.output_path = Path(output_path)
        self.verbose = verbose

        self.token = os.getenv("GITLAB_TOKEN")
        self.headers = (
            {"PRIVATE-TOKEN": self.token}
            if self.token
            else {}
        )

        self.session = requests.Session()
        self.session.headers.update(self.headers)

        self.conn = sqlite3.connect(self.db_path)

        self.project_id = None
        self.project_ref = None
        self.iid = None
        self.ref = None

        self.files = []
        self.current_index = 0

        self._initialize()

    def _initialize(self):
        cur = self.conn.cursor()

        cur.execute("SELECT path FROM projects LIMIT 1")
        project_path = cur.fetchone()[0]
        self.project_ref = quote(project_path, safe="")

        cur.execute(
            """
            SELECT iid, project_id
            FROM merge_requests
            WHERE id = ?
            """,
            (self.mr_id,),
        )
        result = cur.fetchone()

        if result is None:
            raise ValueError(f"MR {self.mr_id} not found in database")

        self.iid, self.project_id = result

        response = self.session.get(
            f"{self.API}/projects/{self.project_id}/merge_requests/{self.iid}",
            timeout=30,
        )
        response.raise_for_status()

        mr = response.json()
        self.ref = (mr.get("diff_refs") or {}).get("head_sha") or mr["sha"]

        cur.execute(
            """
            SELECT new_path, deleted_file
            FROM changed_files
            WHERE merge_request_id = ?
            """,
            (self.mr_id,),
        )

        self.files = [
            path
            for path, is_deleted in cur.fetchall()
            if not is_deleted
        ]

    def get_next_file(self) -> Path | None:
        """
        Загружает следующий файл из MR,
        перезаписывает output_path и возвращает его путь.

        Возвращает None, когда файлы закончились.
        """
        while self.current_index < len(self.files):
            file_path = self.files[self.current_index]
            self.current_index += 1

            encoded_path = quote(file_path, safe="")
            url = (
                f"{self.API}/projects/{self.project_id}"
                f"/repository/files/{encoded_path}/raw"
            )

            response = self.session.get(
                url,
                params={"ref": self.ref},
                timeout=30,
            )

            if response.status_code == 404:
                if self.verbose:
                    print(f"SKIP (404): {file_path}")
                continue

            response.raise_for_status()

            self.output_path.parent.mkdir(
                parents=True,
                exist_ok=True,
            )

            self.output_path.write_text(
                response.text,
                encoding="utf-8",
            )

            if self.verbose:
                print(f"Saved: {file_path} -> {self.output_path}")

            return self.output_path

        return None

    def close(self):
        self.conn.close()
        self.session.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()