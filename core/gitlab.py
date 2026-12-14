"""Клиент GitLab REST API v4 для синхронизации: пагинация, повторы при 429/5xx, пул соединений."""

from __future__ import annotations

import logging
import time
from typing import Any, Iterator
from urllib.parse import quote

import requests
from requests.adapters import HTTPAdapter

log = logging.getLogger(__name__)

RETRY_STATUSES = {429, 500, 502, 503, 504}


class GitLabError(RuntimeError):
    def __init__(self, status: int, url: str, message: str = ""):
        super().__init__(f"GitLab API {status} for {url}: {message[:200]}")
        self.status = status
        self.url = url


def project_ref(project: str | int) -> str:
    """Числовой id оставляем как есть, путь group/project кодируем для URL."""
    s = str(project)
    return s if s.isdigit() else quote(s, safe="")


class GitLabClient:
    def __init__(
        self,
        api_url: str = "https://gitlab.com/api/v4",
        token: str = "",
        timeout: int = 30,
        max_retries: int = 5,
        pool_size: int = 16,
    ):
        self.api_url = api_url.rstrip("/")
        self.timeout = timeout
        self.max_retries = max_retries
        self.session = requests.Session()
        adapter = HTTPAdapter(pool_connections=pool_size, pool_maxsize=pool_size)
        self.session.mount("https://", adapter)
        self.session.mount("http://", adapter)
        if token:
            self.session.headers["PRIVATE-TOKEN"] = token

    def _request(self, path: str, params: dict | None = None) -> requests.Response:
        url = f"{self.api_url}/{path.lstrip('/')}"
        for attempt in range(self.max_retries + 1):
            try:
                resp = self.session.get(url, params=params, timeout=self.timeout, allow_redirects=False)
            except requests.RequestException as exc:
                if attempt == self.max_retries:
                    raise GitLabError(0, url, str(exc)) from exc
                time.sleep(2 ** attempt)
                continue

            if resp.status_code in RETRY_STATUSES and attempt < self.max_retries:
                retry_after = resp.headers.get("Retry-After", "")
                wait = int(retry_after) if retry_after.isdigit() else 2 ** attempt
                log.warning("GitLab ответил %s на %s, повтор через %ss", resp.status_code, url, wait)
                time.sleep(wait)
                continue

            if resp.status_code >= 300:
                raise GitLabError(resp.status_code, url, resp.text)
            return resp
        raise GitLabError(0, url, "retries exhausted")  # pragma: no cover

    def get(self, path: str, params: dict | None = None) -> Any:
        return self._request(path, params).json()

    def paginate(self, path: str, params: dict | None = None, limit: int = 0) -> Iterator[dict]:
        """Обходит страницы по заголовку X-Next-Page. limit=0 означает без ограничения."""
        params = {"per_page": 100, **(params or {})}
        page, count = 1, 0
        while page:
            resp = self._request(path, {**params, "page": page})
            for item in resp.json():
                yield item
                count += 1
                if limit and count >= limit:
                    return
            next_page = resp.headers.get("X-Next-Page", "").strip()
            page = int(next_page) if next_page.isdigit() else 0

    def get_project(self, project: str | int) -> dict:
        return self.get(f"projects/{project_ref(project)}")

    def list_open_mrs(self, project: str | int, limit: int = 0) -> list[dict]:
        return list(
            self.paginate(
                f"projects/{project_ref(project)}/merge_requests",
                {"state": "opened", "order_by": "created_at", "sort": "desc"},
                limit=limit,
            )
        )

    def get_mr(self, project: str | int, iid: int) -> dict:
        return self.get(f"projects/{project_ref(project)}/merge_requests/{iid}")

    def mr_diffs(self, project: str | int, iid: int) -> list[dict]:
        """Изменённые файлы MR. /diffs постраничный (GitLab 15.7+), иначе устаревший /changes."""
        base = f"projects/{project_ref(project)}/merge_requests/{iid}"
        try:
            return list(self.paginate(f"{base}/diffs"))
        except GitLabError as exc:
            if exc.status != 404:
                raise
            result = self.get(f"{base}/changes")
            if result.get("overflow"):
                raise GitLabError(422, base, "diff overflow")
            return result["changes"]

    def raw_file(self, project: int, path: str, sha: str) -> str:
        url = f"projects/{project}/repository/files/{quote(path, safe='')}/raw"
        return self._request(url, {"ref": sha}).content.decode("utf-8-sig")

    def retry_failed_checks(self, project: int) -> None:
        for item in self.list_open_mrs(project):
            mr = self.get_mr(project, item["iid"])
            pipeline = mr.get("head_pipeline") or {}
            if pipeline.get("project_id") != project or pipeline.get("status") != "failed":
                continue
            path = f"projects/{project}/pipelines/{pipeline['id']}/jobs"
            for job in self.paginate(path, {"scope[]": "failed"}):
                if job["name"] == "mr-dependency-check" and job["status"] == "failed":
                    url = f"{self.api_url}/projects/{project}/jobs/{job['id']}/retry"
                    response = self.session.post(url, timeout=self.timeout, allow_redirects=False)
                    if not 200 <= response.status_code < 300:
                        raise GitLabError(response.status_code, url)
                    print(f"Повтор проверки !{item['iid']}")
                    break
