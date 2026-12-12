import os
import sqlite3
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


class MergeRequestFileReader:
    API = "https://gitlab.com/api/v4"
    TIMEOUT = (10, 120)  # (connect, read) в секундах

    def __init__(
        self,
        mr_id: int,
        db_path: Path | str | None = None,
        output_path: Path | str = "output.txt",
        max_workers: int = 4,
        path_filter: Callable[[str], bool] | None = None,
    ):
        # URL API берется из окружения (в GitLab CI это CI_API_V4_URL),
        # иначе gitlab.com. Так работает и со self-hosted GitLab.
        self.API = (
            os.getenv("GITLAB_API_URL")
            or os.getenv("CI_API_V4_URL")
            or type(self).API
        )
        # Если задан - скачиваются только файлы, для которых фильтр вернул True
        # (например, только те, язык которых умеет разбирать tree-sitter).
        self.path_filter = path_filter
        self.mr_id = mr_id
        self.db_path = (
            Path(db_path)
            if db_path
            else Path(__file__).resolve().parent.parent
            / "data"
            / "hyperkitty.sqlite3"
        )
        self.output_path = Path(output_path)
        self.max_workers = max_workers

        self.token = os.getenv("GITLAB_TOKEN")
        self.session = self._build_session()

        self.conn = sqlite3.connect(self.db_path)

        self.project_id = None
        self.project_ref = None
        self.iid = None
        self.ref = None

        self.file_paths: list[str] = []
        self.contents: list[tuple[str, str]] = []
        self.failed: list[str] = []
        self.current_index = 0
        self.current_file: str | None = None

        self._initialize()
        self._fetch_all_files()

    def _build_session(self) -> requests.Session:
        session = requests.Session()
        if self.token:
            session.headers.update({"PRIVATE-TOKEN": self.token})

        retry = Retry(
            total=5,
            connect=5,
            read=5,
            backoff_factor=1.5,  # паузы: 0, 3, 6, 12, ...
            status_forcelist=(429, 500, 502, 503, 504),
            allowed_methods=("GET",),
            respect_retry_after_header=True,
            raise_on_status=False,
        )
        adapter = HTTPAdapter(
            max_retries=retry,
            pool_connections=self.max_workers,
            pool_maxsize=self.max_workers,
        )
        session.mount("https://", adapter)
        session.mount("http://", adapter)
        return session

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
            timeout=self.TIMEOUT,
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

        self.file_paths = [
            path
            for path, is_deleted in cur.fetchall()
            if not is_deleted and (self.path_filter is None or self.path_filter(path))
        ]

    def _fetch_one(self, file_path: str) -> tuple[str, str | None]:
        encoded_path = quote(file_path, safe="")
        url = (
            f"{self.API}/projects/{self.project_id}"
            f"/repository/files/{encoded_path}/raw"
        )

        try:
            response = self.session.get(
                url,
                params={"ref": self.ref},
                timeout=self.TIMEOUT,
            )
            if response.status_code == 404:
                return file_path, None
            response.raise_for_status()
            return file_path, response.text
        except requests.RequestException as e:
            print(f"WARNING: не удалось скачать {file_path}: {e}")
            self.failed.append(file_path)
            return file_path, None

    def _fetch_all_files(self):
        """Один раз скачивает все файлы MR параллельно, порядок сохраняется."""
        with ThreadPoolExecutor(max_workers=self.max_workers) as pool:
            for file_path, text in pool.map(self._fetch_one, self.file_paths):
                if text is not None:
                    self.contents.append((file_path, text))

    def get_next_file(self) -> Path | None:
        if self.current_index >= len(self.contents):
            return None

        file_path, text = self.contents[self.current_index]
        self.current_index += 1
        self.current_file = file_path

        self.output_path.parent.mkdir(parents=True, exist_ok=True)
        self.output_path.write_text(text, encoding="utf-8")

        return self.output_path

    def close(self):
        self.conn.close()
        self.session.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()