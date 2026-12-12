
import requests
import pandas as pd
import os
import sys
from pathlib import Path
from dotenv import load_dotenv


BASE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = BASE_DIR.parent

sys.path.insert(0, str(PROJECT_DIR / "database"))

from db import Database
from models import Actor, ChangedFile, MergeRequest, Project


load_dotenv(PROJECT_DIR / ".env")

GITLAB_TOKEN = os.getenv("GITLAB_TOKEN")
GITLAB_URL = os.getenv("GITLAB_API_URL") or os.getenv("CI_API_V4_URL") or "https://gitlab.com/api/v4"
PROJECT_ID = os.getenv("GITLAB_PROJECT_ID") or os.getenv("CI_PROJECT_ID") or "44426042"

HEADERS = {
    "PRIVATE-TOKEN": GITLAB_TOKEN,
}

BASE_URL = f"{GITLAB_URL}/projects/{PROJECT_ID}"

DB_PATH = (PROJECT_DIR / "data" / "hyperkitty.sqlite3").as_posix()


def fetch_project():
    url = BASE_URL
    respons = requests.get(url, headers=HEADERS, timeout=15)
    respons.raise_for_status()

    project = respons.json()

    return {
        "id": project["id"],
        "name": project["name"],
        "path": project["path_with_namespace"],
        "web_url": project["web_url"],
    }


def fetch_mr():
    url = f"{BASE_URL}/merge_requests"

    params = {
        "state": "all",
        "per_page": 100
    }

    mr = []

    while url:
        respons = requests.get(
            url,
            headers=HEADERS,
            params=params,
            timeout=15
        )
        respons.raise_for_status()

        mr.extend(respons.json())

        next_page = respons.headers.get("x-next-page")

        if next_page:
            params["page"] = int(next_page)
        else:
            break

    return pd.DataFrame([{
        "record_type": "merge_request",
        "id": m["id"],
        "iid": m["iid"],
        "project_id": m["project_id"],
        "title": m["title"],
        "description": m.get("description"),
        "state": m["state"],
        "author_id": (m.get("author") or {}).get("id"),
        "author": (m.get("author") or {}).get("username", "unknown"),
        "author_name": (m.get("author") or {}).get("name"),
        "author_type": (m.get("author") or {}).get("state", "user"),
        "author_web_url": (m.get("author") or {}).get("web_url"),
        "web_url": m.get("web_url"),
        "created_at": m.get("created_at"),
        "merged_at": m.get("merged_at"),
        "source_branch": m.get("source_branch"),
        "target_branch": m.get("target_branch")
    } for m in mr])


def fetch_commits(mr_iid):
    commits = []

    for iid in mr_iid:
        url = f"{BASE_URL}/merge_requests/{iid}/commits"
        params = {"per_page": 100}

        try:
            respons = requests.get(
                url,
                headers=HEADERS,
                params=params,
                timeout=15
            )

            respons.raise_for_status()

            for c in respons.json():
                commits.append({
                    "record_type": "commit",
                    "mr_iid": iid,
                    "sha": c["id"],
                    "author": c.get("author_name", ""),
                    "authored_date": c.get("authored_date"),
                    "message": c.get("title", "")
                })

        except requests.RequestException:
            continue

    return pd.DataFrame(commits)


def fetch_discussions(mr_iid):
    disc = []

    for iid in mr_iid:
        url = f"{BASE_URL}/merge_requests/{iid}/discussions"
        params = {"per_page": 100}

        try:
            respons = requests.get(
                url,
                headers=HEADERS,
                params=params,
                timeout=15
            )

            respons.raise_for_status()

            for d in respons.json():
                for note in d.get("notes", []):
                    disc.append({
                        "record_type": "discussion",
                        "mr_iid": iid,
                        "disc_id": d["id"],
                        "note_id": note["id"],
                        "author": (note.get("author") or {}).get("username", ""),
                        "body": note.get("body", "")[:200],
                        "created_at": note.get("created_at"),
                        "resolved": note.get("resolved", False),
                        "is_system": note.get("system", False)
                    })

        except requests.RequestException:
            continue

    return pd.DataFrame(disc)


def fetch_changed_files(mr_iid):
    files = []

    for iid in mr_iid:
        url = f"{BASE_URL}/merge_requests/{iid}/changes"

        try:
            respons = requests.get(
                url,
                headers=HEADERS,
                timeout=15
            )

            respons.raise_for_status()

            for file in respons.json().get("changes", []):
                files.append({
                    "record_type": "changed_file",
                    "mr_iid": iid,
                    "old_path": file.get("old_path"),
                    "new_path": file.get("new_path"),
                    "new_file": file.get("new_file", False),
                    "renamed_file": file.get("renamed_file", False),
                    "deleted_file": file.get("deleted_file", False),
                    "diff": file.get("diff", "")
                })

        except requests.RequestException as error:
            print(f"Ошибка при получении файлов MR !{iid}: {error}")
            continue

    return pd.DataFrame(files)


def save_to_database(project_data, df_mr, df_changed_files):
    with Database(DB_PATH, create_tables=True) as db:

        project = db.s.get(Project, project_data["id"])

        if project is None:
            project = Project(id=project_data["id"])

        project.name = project_data["name"]
        project.path = project_data["path"]
        project.web_url = project_data["web_url"]

        db.s.add(project)

        for _, row in df_mr.iterrows():

            author_id = row.get("author_id")
            author = None

            if pd.notna(author_id):
                author_id = int(author_id)
                author = db.s.get(Actor, author_id)

                if author is None:
                    author = Actor(id=author_id)

                author.username = row.get("author")
                author.name = row.get("author_name")
                author.actor_type = "user"
                author.web_url = row.get("author_web_url")

                db.s.add(author)

            mr = db.s.get(MergeRequest, int(row["id"]))

            if mr is None:
                mr = MergeRequest(id=int(row["id"]))

            mr.iid = int(row["iid"])
            mr.project_id = int(row["project_id"])
            mr.title = row["title"]
            mr.description = row.get("description")
            mr.state = row.get("state")
            mr.author_id = author_id if pd.notna(author_id) else None
            mr.author_name = row.get("author_name")
            mr.author_type = row.get("author_type")
            mr.web_url = row.get("web_url")

            db.s.add(mr)

        db.s.flush()

        if not df_changed_files.empty:

            mr_ids = df_mr["id"].dropna().astype(int).tolist()

            for mr_id in mr_ids:
                mr = db.s.get(MergeRequest, mr_id)

                if mr is None:
                    continue

                for old_file in list(mr.changed_files):
                    db.s.delete(old_file)

            db.s.flush()

            for _, row in df_changed_files.iterrows():

                mr_row = df_mr.loc[
                    df_mr["iid"] == row["mr_iid"]
                ]

                if mr_row.empty:
                    continue

                mr_id = int(mr_row.iloc[0]["id"])

                changed_lines = sum(
                    1 for line in str(row.get("diff") or "").splitlines()
                    if (
                        line.startswith("+") and not line.startswith("+++")
                    ) or (
                        line.startswith("-") and not line.startswith("---")
                    )
                )

                changed_file = ChangedFile(
                    merge_request_id=mr_id,
                    old_path=row.get("old_path"),
                    new_path=row.get("new_path"),
                    new_file=bool(row.get("new_file", False)),
                    renamed_file=bool(row.get("renamed_file", False)),
                    deleted_file=bool(row.get("deleted_file", False)),
                    changed_lines=changed_lines,
                    diff=row.get("diff"),
                )

                db.s.add(changed_file)

        db.s.commit()


if __name__ == "__main__":

    project_data = fetch_project()
    df_mr = fetch_mr()

    if not df_mr.empty:

        mr_iid = df_mr["iid"].tolist()

        df_commits = fetch_commits(mr_iid)
        df_disc = fetch_discussions(mr_iid)
        df_changed_files = fetch_changed_files(mr_iid)

    else:
        df_commits = pd.DataFrame()
        df_disc = pd.DataFrame()
        df_changed_files = pd.DataFrame()

    df_all = pd.concat(
        [df_mr, df_commits, df_disc, df_changed_files],
        ignore_index=True,
        sort=False
    )

    print(f"Записи: {len(df_all)}")
    print(f"Merge Requests: {len(df_mr)}")
    print(f"Коммиты: {len(df_commits)}")
    print(f"Обсуждения: {len(df_disc)}")
    print(f"Изменённые файлы: {len(df_changed_files)}")

    if not df_mr.empty:
        save_to_database(
            project_data,
            df_mr,
            df_changed_files
        )
        print("Данные MR сохранены в БД.")
    else:
        print("Нет MR для записи в БД.")
