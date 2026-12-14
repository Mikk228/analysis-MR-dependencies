from __future__ import annotations

import logging
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

from core.gitlab import GitLabClient

log = logging.getLogger(__name__)

kProjectRoot = Path(__file__).resolve().parents[1]
kDefaultScriptPath = kProjectRoot / "core" / "Analitic" / "not_explicit_dependencies.py"


@dataclass
class SyncResult:
    project_id: int
    project_path: str
    processed_ids: list[int] = field(default_factory=list)
    failed_ids: list[int] = field(default_factory=list)
    seconds: float = 0.0


def RunNotExplicitDep(
    mr_id: int,
    script_path: Path = kDefaultScriptPath,
    extra_args: list[str] | None = None,
) -> int:
    cmd = [sys.executable, str(script_path), str(mr_id), *(extra_args or [])]
    completed = subprocess.run(cmd, cwd=str(kProjectRoot), check=False)
    return completed.returncode


def oldest_first(items):
    return sorted(items, key=lambda item: (item.get("created_at", ""), item["id"]))


def SyncProject(
    client: GitLabClient,
    project: str | int,
    limit: int = 0,
    script_path: Path = kDefaultScriptPath,
    extra_args: list[str] | None = None,
) -> SyncResult:
    started = time.monotonic()
    project_data = client.get_project(project)
    project_id = project_data["id"]
    project_path = project_data["path_with_namespace"]

    open_mrs = oldest_first(client.list_open_mrs(project_id, limit=limit))
    log.info("%s: открытых MR: %d", project_path, len(open_mrs))

    result = SyncResult(project_id=project_id, project_path=project_path)
    for mr in open_mrs:
        mr_id = int(mr["id"])
        mr_iid = int(mr["iid"])
        return_code = RunNotExplicitDep(
            mr_id=mr_id,
            script_path=script_path,
            extra_args=extra_args,
        )
        if return_code == 0:
            result.processed_ids.append(mr_id)
        else:
            result.failed_ids.append(mr_id)
            log.error("MR id=%s (!%s): скрипт завершился с кодом %s", mr_id, mr_iid, return_code)

    result.seconds = time.monotonic() - started
    return result
