from fastapi import APIRouter, Depends, HTTPException

from api.auth import check_project_access
from api.schemas import CheckRequest


router = APIRouter(prefix="/api/v1")


@router.post("/projects/{project_id}/check", dependencies=[Depends(check_project_access)])
def check_project(project_id: int, data: CheckRequest):
    # Пока что просто заглушка
    raise HTTPException(status_code=503)
