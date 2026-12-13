"""Синхронизация открытых MR из GitLab в БД.

1. Быстро собирает все открытые MR проекта и их изменённые файлы (параллельно).
2. Приводит данные к формату, который ждёт core.parser_with_db.save_to_database,
   и вызывает его: запись в БД делает существующий скрипт, а не своя копия.
3. MR, которые в БД числятся открытыми, но уже влиты или закрыты, получают актуальный статус.
"""

from __future__ import annotations

import logging
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field

import pandas as pd

from core.gitlab import GitLabClient, GitLabError

log = logging.getLogger(__name__)

# Колонки как в parser_with_db.fetch_mr / fetch_changed_files
MR_COLUMNS = [
    "record_type", "id", "iid", "project_id", "title", "description", "state",
    "author_id", "author", "author_name", "author_type", "author_web_url",
    "web_url", "created_at", "merged_at", "source_branch", "target_branch",
]
FILE_COLUMNS = [
    "record_type", "mr_iid", "old_path", "new_path",
    "new_file", "renamed_file", "deleted_file", "diff",
]


@dataclass
class SyncResult:
    project: dict
    df_mr: pd.DataFrame
    df_changed_files: pd.DataFrame
    failed_iids: list[int] = field(default_factory=list)
    closed_states: dict[int, str] = field(default_factory=dict)
    seconds: float = 0.0


def project_row(project: dict) -> dict:
    return {
        "id": project["id"],
        "name": project["name"],
        "path": project["path_with_namespace"],
        "web_url": project["web_url"],
    }


def mr_row(m: dict) -> dict:
    author = m.get("author") or {}
    return {
        "record_type": "merge_request",
        "id": m["id"],
        "iid": m["iid"],
        "project_id": m["project_id"],
        "title": m["title"],
        "description": m.get("description"),
        "state": m["state"],
        "author_id": author.get("id"),
        "author": author.get("username", "unknown"),
        "author_name": author.get("name"),
        # В БД тип автора хранится как user/bot, а не статус аккаунта
        "author_type": "bot" if author.get("bot") else "user",
        "author_web_url": author.get("web_url"),
        "web_url": m.get("web_url"),
        "created_at": m.get("created_at"),
        "merged_at": m.get("merged_at"),
        "source_branch": m.get("source_branch"),
        "target_branch": m.get("target_branch"),
    }


def file_row(iid: int, f: dict) -> dict:
    return {
        "record_type": "changed_file",
        "mr_iid": iid,
        "old_path": f.get("old_path"),
        "new_path": f.get("new_path"),
        "new_file": f.get("new_file", False),
        "renamed_file": f.get("renamed_file", False),
        "deleted_file": f.get("deleted_file", False),
        "diff": f.get("diff", ""),
    }


def collect_open_mrs(client: GitLabClient, project: str | int, limit: int = 0, workers: int = 8) -> SyncResult:
    """Собирает открытые MR и их файлы. Ошибка на одном MR не останавливает остальные."""
    started = time.monotonic()
    project_data = client.get_project(project)
    project_id = project_data["id"]

    mrs = client.list_open_mrs(project_id, limit=limit)
    log.info("%s: открытых MR: %d", project_data["path_with_namespace"], len(mrs))

    ok_mrs: list[dict] = []
    files: list[dict] = []
    failed: list[int] = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(client.mr_diffs, project_id, m["iid"]): m for m in mrs}
        for future in as_completed(futures):
            m = futures[future]
            try:
                diffs = future.result()
            except GitLabError as exc:
                # Без файлов MR не пишем: иначе save_to_database затёр бы его старые файлы
                failed.append(m["iid"])
                log.error("MR !%s: не удалось получить файлы: %s", m["iid"], exc)
                continue
            ok_mrs.append(m)
            files.extend(file_row(m["iid"], f) for f in diffs)

    ok_mrs.sort(key=lambda m: m["iid"])
    return SyncResult(
        project=project_row(project_data),
        df_mr=pd.DataFrame([mr_row(m) for m in ok_mrs], columns=MR_COLUMNS),
        df_changed_files=pd.DataFrame(files, columns=FILE_COLUMNS),
        failed_iids=sorted(failed),
        seconds=time.monotonic() - started,
    )


def fetch_states(client: GitLabClient, project_id: int, iids: set[int], workers: int = 8) -> dict[int, str]:
    """Актуальный статус MR по iid: merged / closed / deleted."""
    states: dict[int, str] = {}
    if not iids:
        return states
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(client.get_mr, project_id, iid): iid for iid in iids}
        for future in as_completed(futures):
            iid = futures[future]
            try:
                states[iid] = future.result().get("state") or "unknown"
            except GitLabError as exc:
                if exc.status == 404:
                    states[iid] = "deleted"
                else:
                    log.warning("MR !%s: статус не получен: %s", iid, exc)
    return states


def update_closed_mrs(saver, client: GitLabClient, result: SyncResult, workers: int = 8) -> dict[int, str]:
    """Меняет статус MR, которые в БД открыты, а в GitLab уже нет. Файлы этих MR не трогаем."""
    project_id = result.project["id"]
    fresh = set(result.df_mr["iid"].astype(int)) | set(result.failed_iids)
    with saver.Database(saver.DB_PATH, create_tables=True) as db:
        in_db = {mr.iid for mr in db.get_mrs_by_project(project_id, state="opened")}
        states = fetch_states(client, project_id, in_db - fresh, workers)
        for mr in db.get_mrs_by_project(project_id, state="opened"):
            if mr.iid in states:
                mr.state = states[mr.iid]
        db.s.commit()
    return states


def sync_project(
    client: GitLabClient,
    project: str | int,
    limit: int = 0,
    workers: int = 8,
    saver=None,
) -> SyncResult:
    """Полный цикл для проекта: сбор из GitLab → запись скриптом parser_with_db."""
    if saver is None:
        from core import parser_with_db as saver

    result = collect_open_mrs(client, project, limit=limit, workers=workers)
    log.info(
        "%s: собрано %d MR и %d файлов за %.1f с (ошибок: %d)",
        result.project["path"], len(result.df_mr), len(result.df_changed_files),
        result.seconds, len(result.failed_iids),
    )

    if not result.df_mr.empty:
        saver.save_to_database(result.project, result.df_mr, result.df_changed_files)

    # С лимитом мы видим не все открытые MR, поэтому статусы проверяем только при полной выборке
    if not limit:
        result.closed_states = update_closed_mrs(saver, client, result, workers)
        if result.closed_states:
            log.info("Обновлён статус у %d MR, которые больше не открыты", len(result.closed_states))
    return result
