import os
from secrets import compare_digest

from fastapi import HTTPException, Request


def check_token(request: Request):
    token = os.getenv("MR_GUARD_API_TOKEN", "").strip()
    if not token:
        raise HTTPException(status_code=503, detail="Отсутствует ключ API")

    key = request.headers.get("X-API-Key", "")
    if not compare_digest(key.encode(), token.encode()):
        raise HTTPException(status_code=401, detail="Неверный ключ API")


def check_project_access(request: Request, project_id: int):
    check_token(request)

    projects = os.getenv("ALLOWED_PROJECTS", "").split(",")
    for project in projects:
        if project_id > 0 and project.strip() == str(project_id):
            return

    raise HTTPException(status_code=403, detail="Нет доступа к проекту")
