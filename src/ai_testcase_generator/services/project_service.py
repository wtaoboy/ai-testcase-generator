"""Project management service."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from ai_testcase_generator.domain.schemas import ProjectCreate, ProjectUpdate
from ai_testcase_generator.infrastructure.database import OperationLogORM, ProjectORM, utc_now


class NotFoundError(LookupError):
    """Raised when a requested entity does not exist."""


def record_operation(
    db: Session,
    project_id: str,
    action: str,
    target_type: str,
    target_id: str,
    detail: str = "",
) -> None:
    db.add(
        OperationLogORM(
            project_id=project_id,
            action=action,
            target_type=target_type,
            target_id=target_id,
            detail=detail,
        )
    )


class ProjectService:
    """CRUD and audit operations for test projects."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def list_projects(self) -> list[ProjectORM]:
        stmt = select(ProjectORM).order_by(ProjectORM.updated_at.desc())
        return list(self.db.scalars(stmt).all())

    def get_project(self, project_id: str) -> ProjectORM:
        project = self.db.get(ProjectORM, project_id)
        if project is None:
            raise NotFoundError(f"项目不存在: {project_id}")
        return project

    def create_project(self, payload: ProjectCreate) -> ProjectORM:
        project = ProjectORM(
            name=payload.name.strip(),
            description=payload.description.strip(),
            ai_model=payload.ai_model.strip(),
            tech_stack=payload.tech_stack.strip(),
        )
        self.db.add(project)
        self.db.flush()
        record_operation(
            self.db,
            project_id=project.id,
            action="create_project",
            target_type="project",
            target_id=project.id,
            detail=f"创建项目 {project.name}",
        )
        self.db.commit()
        self.db.refresh(project)
        return project

    def update_project(self, project_id: str, payload: ProjectUpdate) -> ProjectORM:
        project = self.get_project(project_id)
        data = payload.model_dump(exclude_unset=True)
        for key, value in data.items():
            if value is not None:
                setattr(project, key, value.value if hasattr(value, "value") else value)
        project.updated_at = utc_now()
        record_operation(
            self.db,
            project_id=project.id,
            action="update_project",
            target_type="project",
            target_id=project.id,
            detail=f"更新项目配置: {', '.join(data.keys())}",
        )
        self.db.commit()
        self.db.refresh(project)
        return project

    def delete_project(self, project_id: str) -> None:
        project = self.get_project(project_id)
        self.db.delete(project)
        self.db.commit()

    def list_history(self, project_id: str, limit: int = 50) -> list[OperationLogORM]:
        self.get_project(project_id)
        stmt = (
            select(OperationLogORM)
            .where(OperationLogORM.project_id == project_id)
            .order_by(OperationLogORM.created_at.desc())
            .limit(limit)
        )
        return list(self.db.scalars(stmt).all())
