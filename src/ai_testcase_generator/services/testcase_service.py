"""Test case management service (CRUD, filtering, duplicate, review status)."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from ai_testcase_generator.domain.enums import ReviewStatus
from ai_testcase_generator.domain.schemas import TestCaseCreate, TestCaseUpdate
from ai_testcase_generator.infrastructure.database import (
    ProjectORM,
    RequirementORM,
    TestCaseORM,
    utc_now,
)
from ai_testcase_generator.services.project_service import NotFoundError, record_operation


class TestCaseService:
    """CRUD, filtering, duplication, and review workflow for test cases."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def _ensure_project(self, project_id: str) -> ProjectORM:
        project = self.db.get(ProjectORM, project_id)
        if project is None:
            raise NotFoundError(f"项目不存在: {project_id}")
        return project

    def list_test_cases(
        self,
        project_id: str,
        module: str | None = None,
        priority: str | None = None,
        case_type: str | None = None,
        review_status: str | None = None,
        requirement_id: str | None = None,
    ) -> list[TestCaseORM]:
        self._ensure_project(project_id)
        stmt = select(TestCaseORM).where(TestCaseORM.project_id == project_id)
        if module:
            stmt = stmt.where(TestCaseORM.module == module)
        if priority:
            stmt = stmt.where(TestCaseORM.priority == priority)
        if case_type:
            stmt = stmt.where(TestCaseORM.case_type == case_type)
        if review_status:
            stmt = stmt.where(TestCaseORM.review_status == review_status)
        if requirement_id:
            stmt = stmt.where(TestCaseORM.requirement_id == requirement_id)
        stmt = stmt.order_by(TestCaseORM.created_at.desc())
        return list(self.db.scalars(stmt).all())

    def get_test_case(self, project_id: str, case_id: str) -> TestCaseORM:
        tc = self.db.scalar(
            select(TestCaseORM).where(
                TestCaseORM.project_id == project_id, TestCaseORM.case_id == case_id
            )
        )
        if tc is None:
            raise NotFoundError(f"测试用例不存在: {case_id}")
        return tc

    def create_test_case(self, project_id: str, payload: TestCaseCreate) -> TestCaseORM:
        self._ensure_project(project_id)
        req = self.db.scalar(
            select(RequirementORM).where(
                RequirementORM.project_id == project_id,
                RequirementORM.requirement_id == payload.requirement_id,
            )
        )
        if req is None:
            raise NotFoundError(f"关联需求不存在: {payload.requirement_id}")

        tc = TestCaseORM(
            project_id=project_id,
            requirement_id=payload.requirement_id,
            test_point_id=payload.test_point_id,
            title=payload.title.strip(),
            module=payload.module.strip(),
            case_type=payload.case_type.value,
            priority=payload.priority.value,
            preconditions=payload.preconditions,
            test_data=payload.test_data,
            steps=payload.steps,
            expected_result=payload.expected_result.strip(),
            tags=payload.tags,
            automation_status=payload.automation_status.value,
            review_status=ReviewStatus.DRAFT.value,
            source=payload.source,
        )
        self.db.add(tc)
        self.db.flush()
        record_operation(
            self.db,
            project_id=project_id,
            action="create_test_case",
            target_type="test_case",
            target_id=tc.case_id,
            detail=f"新增用例: {tc.title}",
        )
        self.db.commit()
        self.db.refresh(tc)
        return tc

    def update_test_case(
        self, project_id: str, case_id: str, payload: TestCaseUpdate
    ) -> TestCaseORM:
        tc = self.get_test_case(project_id, case_id)
        data = payload.model_dump(exclude_unset=True)
        change_note = str(data.pop("change_note", "手动修改用例"))
        for key, value in data.items():
            if value is not None:
                setattr(tc, key, value.value if hasattr(value, "value") else value)
        tc.version += 1
        tc.updated_at = utc_now()
        record_operation(
            self.db,
            project_id=project_id,
            action="update_test_case",
            target_type="test_case",
            target_id=tc.case_id,
            detail=f"v{tc.version}: {change_note}",
        )
        self.db.commit()
        self.db.refresh(tc)
        return tc

    def duplicate_test_case(self, project_id: str, case_id: str) -> TestCaseORM:
        source = self.get_test_case(project_id, case_id)
        copy = TestCaseORM(
            project_id=source.project_id,
            requirement_id=source.requirement_id,
            test_point_id=source.test_point_id,
            title=f"{source.title} (副本)",
            module=source.module,
            case_type=source.case_type,
            priority=source.priority,
            preconditions=list(source.preconditions),
            test_data=dict(source.test_data),
            steps=list(source.steps),
            expected_result=source.expected_result,
            tags=list(source.tags),
            automation_status=source.automation_status,
            review_status=ReviewStatus.DRAFT.value,
            source="duplicate",
        )
        self.db.add(copy)
        self.db.flush()
        record_operation(
            self.db,
            project_id=project_id,
            action="duplicate_test_case",
            target_type="test_case",
            target_id=copy.case_id,
            detail=f"复制自 {source.case_id}",
        )
        self.db.commit()
        self.db.refresh(copy)
        return copy

    def delete_test_case(self, project_id: str, case_id: str) -> None:
        tc = self.get_test_case(project_id, case_id)
        title = tc.title
        self.db.delete(tc)
        record_operation(
            self.db,
            project_id=project_id,
            action="delete_test_case",
            target_type="test_case",
            target_id=case_id,
            detail=f"删除用例: {title}",
        )
        self.db.commit()
