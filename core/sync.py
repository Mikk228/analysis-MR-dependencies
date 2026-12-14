"""Синхронизация индекса открытых MR одного проекта с GitLab."""
import json

from core.collector import oldest_first
from core.index import analyze_file


def snapshot(client, project):
    items = client.list_open_mrs(project)
    result = {}
    for item in oldest_first(items):
        iid = item["iid"]
        mr = client.get_mr(project, iid)
        refs = mr.get("diff_refs") or {}
        if (mr["state"] != "opened" or not mr.get("sha") or refs.get("head_sha") != mr["sha"]
                or not refs.get("base_sha") or not str(mr.get("changes_count")).isdigit()):
            raise ValueError(f"!{iid} — diff ещё не готов или превышает лимит GitLab")
        result[iid] = mr
    return result


def sync(db, client, project, mrs):
    db.execute("""CREATE TABLE IF NOT EXISTS guard_index (
        iid INTEGER PRIMARY KEY, revision TEXT NOT NULL, entries TEXT NOT NULL)""")
    cached = {iid: (revision, data) for iid, revision, data in
              db.execute("SELECT iid, revision, entries FROM guard_index")}
    rows = []
    index = {}
    for iid, mr in mrs.items():
        revision = json.dumps([1, client.api_url, project, mr["id"], mr["source_project_id"],
                               mr["target_branch"], mr["diff_refs"], mr["changes_count"]], sort_keys=True)
        if iid in cached and cached[iid][0] == revision:
            data = cached[iid][1]
        else:
            changes = client.mr_diffs(project, iid)
            if len(changes) != int(mr["changes_count"]):
                raise ValueError(f"!{iid} — получен неполный список файлов")
            entries = []
            for change in changes:
                try:
                    entries.extend(analyze_file(client, mr, change))
                except Exception as exc:
                    raise ValueError(f"!{iid} {change['new_path']} — {exc}") from exc
            current = client.get_mr(project, iid)
            if (current["state"] != "opened" or current["diff_refs"] != mr["diff_refs"]
                    or current["sha"] != mr["sha"] or current["target_branch"] != mr["target_branch"]):
                raise ValueError(f"!{iid} изменился во время анализа")
            data = json.dumps(entries)
        rows.append((iid, revision, data))
        index[iid] = json.loads(data)
    with db:
        db.execute("DELETE FROM guard_index")
        db.executemany("INSERT INTO guard_index VALUES (?, ?, ?)", rows)
    return index
