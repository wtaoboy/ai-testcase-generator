"""Project management API endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.orm import Session

from ai_testcase_generator.domain.schemas import (
    OperationLogRead,
    ProjectCreate,
    ProjectRead,
    ProjectUpdate,
)
from ai_testcase_generator.infrastructure.database import get_db_session
from ai_testcase_generator.services.project_service import ProjectService

router = APIRouter(prefix="/api/projects", tags=["projects"])


@router.get("", response_model=list[ProjectRead])
def list_projects(db: Session = Depends(get_db_session)) -> list[ProjectRead]:
    items = ProjectService(db).list_projects()
    return [ProjectRead.model_validate(item) for item in items]


@router.post("", response_model=ProjectRead, status_code=status.HTTP_201_CREATED)
def create_project(payload: ProjectCreate, db: Session = Depends(get_db_session)) -> ProjectRead:
    item = ProjectService(db).create_project(payload)
    return ProjectRead.model_validate(item)


@router.get("/{project_id}", response_model=ProjectRead)
def get_project(project_id: str, db: Session = Depends(get_db_session)) -> ProjectRead:
    item = ProjectService(db).get_project(project_id)
    return ProjectRead.model_validate(item)


@router.patch("/{project_id}", response_model=ProjectRead)
def update_project(
    project_id: str, payload: ProjectUpdate, db: Session = Depends(get_db_session)
) -> ProjectRead:
    item = ProjectService(db).update_project(project_id, payload)
    return ProjectRead.model_validate(item)


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(project_id: str, db: Session = Depends(get_db_session)) -> Response:
    ProjectService(db).delete_project(project_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{project_id}/history", response_model=list[OperationLogRead])
def list_history(
    project_id: str, limit: int = 50, db: Session = Depends(get_db_session)
) -> list[OperationLogRead]:
    items = ProjectService(db).list_history(project_id, limit=min(max(limit, 1), 200))
    return [OperationLogRead.model_validate(item) for item in items]
