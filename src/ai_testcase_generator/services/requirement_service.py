"""Requirement parsing and structured management service."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from ai_testcase_generator.config import Settings, get_settings
from ai_testcase_generator.domain.schemas import RequirementCreate, RequirementUpdate
from ai_testcase_generator.infrastructure.ai_provider import AIModelProvider, create_ai_provider
from ai_testcase_generator.infrastructure.database import ProjectORM, RequirementORM, utc_now
from ai_testcase_generator.infrastructure.document_parser import DocumentParser
from ai_testcase_generator.services.project_service import NotFoundError, record_operation


class RequirementService:
    """Handles document ingestion, AI extraction, and structured requirement lifecycle."""

    def __init__(
        self,
        db: Session,
        provider: AIModelProvider | None = None,
        settings: Settings | None = None,
    ) -> None:
        self.db = db
        self.settings = settings or get_settings()
        self.provider = provider or create_ai_provider(self.settings)
        self.parser = DocumentParser(max_size_bytes=self.settings.max_upload_size_bytes)

    def _ensure_project(self, project_id: str) -> ProjectORM:
        project = self.db.get(ProjectORM, project_id)
        if project is None:
            raise NotFoundError(f"项目不存在: {project_id}")
        return project

    def list_requirements(self, project_id: str) -> list[RequirementORM]:
        self._ensure_project(project_id)
        stmt = (
            select(RequirementORM)
            .where(RequirementORM.project_id == project_id)
            .order_by(RequirementORM.created_at.desc())
        )
        return list(self.db.scalars(stmt).all())

    def get_requirement(self, project_id: str, requirement_id: str) -> RequirementORM:
        stmt = select(RequirementORM).where(
            RequirementORM.project_id == project_id,
            RequirementORM.requirement_id == requirement_id,
        )
        req = self.db.scalar(stmt)
        if req is None:
            raise NotFoundError(f"需求不存在: {requirement_id}")
        return req

    def create_requirement(self, project_id: str, payload: RequirementCreate) -> RequirementORM:
        self._ensure_project(project_id)
        req = RequirementORM(
            project_id=project_id,
            title=payload.title.strip(),
            description=payload.description.strip(),
            module=payload.module.strip(),
            preconditions=payload.preconditions,
            business_rules=payload.business_rules,
            constraints=payload.constraints,
            ambiguities=payload.ambiguities,
            priority=payload.priority.value,
            source_file=payload.source_file,
            source_location=payload.source_location,
        )
        self.db.add(req)
        self.db.flush()
        record_operation(
            self.db,
            project_id=project_id,
            action="create_requirement",
            target_type="requirement",
            target_id=req.requirement_id,
            detail=f"新增需求: {req.title}",
        )
        self.db.commit()
        self.db.refresh(req)
        return req

    def parse_and_create_from_file(
        self, project_id: str, filename: str, content_bytes: bytes
    ) -> tuple[list[RequirementORM], int, str]:
        self._ensure_project(project_id)
        sections = self.parser.parse_bytes(filename, content_bytes)
        drafts = self.provider.extract_requirements(sections)
        created: list[RequirementORM] = []
        for draft in drafts:
            req = RequirementORM(
                project_id=project_id,
                title=draft.title,
                description=draft.description,
                module=draft.module,
                preconditions=draft.preconditions,
                business_rules=draft.business_rules,
                constraints=draft.constraints,
                ambiguities=draft.ambiguities,
                priority=draft.priority.value,
                source_file=draft.source_file,
                source_location=draft.source_location,
            )
            self.db.add(req)
            created.append(req)
        self.db.flush()
        record_operation(
            self.db,
            project_id=project_id,
            action="parse_document",
            target_type="document",
            target_id=filename,
            detail=(
                f"从 {filename} 提取 {len(created)} 条结构化需求 ({self.provider.provider_name})"
            ),
        )
        self.db.commit()
        for req in created:
            self.db.refresh(req)
        return created, len(sections), self.provider.provider_name

    def parse_and_create_from_text(
        self, project_id: str, source_name: str, text: str
    ) -> tuple[list[RequirementORM], int, str]:
        self._ensure_project(project_id)
        sections = self.parser.parse_text(source_name, text)
        drafts = self.provider.extract_requirements(sections)
        created: list[RequirementORM] = []
        for draft in drafts:
            req = RequirementORM(
                project_id=project_id,
                title=draft.title,
                description=draft.description,
                module=draft.module,
                preconditions=draft.preconditions,
                business_rules=draft.business_rules,
                constraints=draft.constraints,
                ambiguities=draft.ambiguities,
                priority=draft.priority.value,
                source_file=draft.source_file,
                source_location=draft.source_location,
            )
            self.db.add(req)
            created.append(req)
        self.db.flush()
        record_operation(
            self.db,
            project_id=project_id,
            action="parse_text",
            target_type="document",
            target_id=source_name,
            detail=f"从文本 {source_name} 提取 {len(created)} 条结构化需求",
        )
        self.db.commit()
        for req in created:
            self.db.refresh(req)
        return created, len(sections), self.provider.provider_name

    def update_requirement(
        self, project_id: str, requirement_id: str, payload: RequirementUpdate
    ) -> RequirementORM:
        req = self.get_requirement(project_id, requirement_id)
        data = payload.model_dump(exclude_unset=True)
        change_note = str(data.pop("change_note", "手动编辑需求"))
        for key, value in data.items():
            if value is not None:
                setattr(req, key, value.value if hasattr(value, "value") else value)
        req.version += 1
        req.updated_at = utc_now()
        record_operation(
            self.db,
            project_id=project_id,
            action="update_requirement",
            target_type="requirement",
            target_id=req.requirement_id,
            detail=f"v{req.version}: {change_note}",
        )
        self.db.commit()
        self.db.refresh(req)
        return req

    def delete_requirement(self, project_id: str, requirement_id: str) -> None:
        req = self.get_requirement(project_id, requirement_id)
        title = req.title
        self.db.delete(req)
        record_operation(
            self.db,
            project_id=project_id,
            action="delete_requirement",
            target_type="requirement",
            target_id=requirement_id,
            detail=f"删除需求: {title}",
        )
        self.db.commit()
