"""AI test design service: test point analysis and structured test case generation."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ai_testcase_generator.config import Settings, get_settings
from ai_testcase_generator.domain.enums import ReviewStatus, TestDimension
from ai_testcase_generator.infrastructure.ai_provider import AIModelProvider, create_ai_provider
from ai_testcase_generator.infrastructure.database import (
    ProjectORM,
    RequirementORM,
    TestCaseORM,
    TestPointORM,
)
from ai_testcase_generator.services.project_service import NotFoundError, record_operation


class TestDesignService:
    """Generates test points and structured test cases linked to requirements."""

    def __init__(
        self,
        db: Session,
        provider: AIModelProvider | None = None,
        settings: Settings | None = None,
    ) -> None:
        self.db = db
        self.settings = settings or get_settings()
        self.provider = provider or create_ai_provider(self.settings)

    def _ensure_project(self, project_id: str) -> ProjectORM:
        project = self.db.get(ProjectORM, project_id)
        if project is None:
            raise NotFoundError(f"项目不存在: {project_id}")
        return project

    @staticmethod
    def _req_to_dict(req: RequirementORM) -> dict[str, Any]:
        return {
            "requirement_id": req.requirement_id,
            "title": req.title,
            "description": req.description,
            "module": req.module,
            "preconditions": req.preconditions,
            "business_rules": req.business_rules,
            "constraints": req.constraints,
            "priority": req.priority,
        }

    @staticmethod
    def _tp_to_dict(tp: TestPointORM) -> dict[str, Any]:
        return {
            "test_point_id": tp.test_point_id,
            "requirement_id": tp.requirement_id,
            "title": tp.title,
            "module": tp.module,
            "dimension": tp.dimension,
            "design_method": tp.design_method,
            "description": tp.description,
            "priority": tp.priority,
        }

    def list_test_points(
        self, project_id: str, requirement_id: str | None = None
    ) -> list[TestPointORM]:
        self._ensure_project(project_id)
        stmt = select(TestPointORM).where(TestPointORM.project_id == project_id)
        if requirement_id:
            stmt = stmt.where(TestPointORM.requirement_id == requirement_id)
        stmt = stmt.order_by(TestPointORM.created_at.desc())
        return list(self.db.scalars(stmt).all())

    def generate_test_points(
        self,
        project_id: str,
        requirement_ids: list[str] | None = None,
        dimensions: list[TestDimension] | None = None,
    ) -> list[TestPointORM]:
        self._ensure_project(project_id)
        stmt = select(RequirementORM).where(RequirementORM.project_id == project_id)
        if requirement_ids:
            stmt = stmt.where(RequirementORM.requirement_id.in_(requirement_ids))
        requirements = list(self.db.scalars(stmt).all())
        if not requirements:
            raise NotFoundError("未找到可用于分析测试点的需求，请先解析或创建需求")

        created: list[TestPointORM] = []
        for req in requirements:
            existing_dims = {
                tp.dimension
                for tp in self.db.scalars(
                    select(TestPointORM).where(TestPointORM.requirement_id == req.requirement_id)
                ).all()
            }
            drafts = self.provider.analyze_test_points(
                self._req_to_dict(req), requested_dimensions=dimensions or None
            )
            for draft in drafts:
                if draft.dimension.value in existing_dims:
                    continue
                tp = TestPointORM(
                    project_id=project_id,
                    requirement_id=req.requirement_id,
                    title=draft.title,
                    module=draft.module,
                    dimension=draft.dimension.value,
                    design_method=draft.design_method.value,
                    description=draft.description,
                    priority=draft.priority.value,
                )
                self.db.add(tp)
                created.append(tp)
                existing_dims.add(draft.dimension.value)

        self.db.flush()
        record_operation(
            self.db,
            project_id=project_id,
            action="generate_test_points",
            target_type="test_point",
            target_id=f"batch:{len(created)}",
            detail=f"为 {len(requirements)} 条需求生成 {len(created)} 个测试点",
        )
        self.db.commit()
        for tp in created:
            self.db.refresh(tp)
        return created

    def generate_test_cases(
        self,
        project_id: str,
        requirement_ids: list[str] | None = None,
        test_point_ids: list[str] | None = None,
        overwrite_existing: bool = False,
    ) -> list[TestCaseORM]:
        self._ensure_project(project_id)

        tp_stmt = select(TestPointORM).where(TestPointORM.project_id == project_id)
        if test_point_ids:
            tp_stmt = tp_stmt.where(TestPointORM.test_point_id.in_(test_point_ids))
        elif requirement_ids:
            tp_stmt = tp_stmt.where(TestPointORM.requirement_id.in_(requirement_ids))
        test_points = list(self.db.scalars(tp_stmt).all())

        # If no test points exist yet for target requirements, analyze them automatically
        if not test_points and not test_point_ids:
            test_points = self.generate_test_points(project_id, requirement_ids=requirement_ids)

        if not test_points:
            raise NotFoundError("未找到可用于生成用例的测试点")

        req_map = {
            req.requirement_id: req
            for req in self.db.scalars(
                select(RequirementORM).where(RequirementORM.project_id == project_id)
            ).all()
        }

        created: list[TestCaseORM] = []
        for tp in test_points:
            req = req_map.get(tp.requirement_id)
            if req is None:
                continue

            existing_cases = list(
                self.db.scalars(
                    select(TestCaseORM).where(TestCaseORM.test_point_id == tp.test_point_id)
                ).all()
            )
            if existing_cases and not overwrite_existing:
                continue
            if existing_cases and overwrite_existing:
                for old in existing_cases:
                    self.db.delete(old)

            draft = self.provider.generate_test_case(self._req_to_dict(req), self._tp_to_dict(tp))
            tc = TestCaseORM(
                project_id=project_id,
                requirement_id=req.requirement_id,
                test_point_id=tp.test_point_id,
                title=draft.title,
                module=draft.module,
                case_type=draft.case_type.value,
                priority=draft.priority.value,
                preconditions=draft.preconditions,
                test_data=draft.test_data,
                steps=draft.steps,
                expected_result=draft.expected_result,
                tags=draft.tags,
                automation_status=draft.automation_status.value,
                review_status=ReviewStatus.DRAFT.value,
                source=draft.source,
            )
            self.db.add(tc)
            created.append(tc)

        self.db.flush()
        record_operation(
            self.db,
            project_id=project_id,
            action="generate_test_cases",
            target_type="test_case",
            target_id=f"batch:{len(created)}",
            detail=f"基于 {len(test_points)} 个测试点生成 {len(created)} 条结构化测试用例",
        )
        self.db.commit()
        for tc in created:
            self.db.refresh(tc)
        return created

    def regenerate_single_case(self, project_id: str, case_id: str) -> TestCaseORM:
        tc = self.db.scalar(
            select(TestCaseORM).where(
                TestCaseORM.project_id == project_id, TestCaseORM.case_id == case_id
            )
        )
        if tc is None:
            raise NotFoundError(f"测试用例不存在: {case_id}")
        req = self.db.get(RequirementORM, tc.requirement_id)
        if req is None:
            raise NotFoundError(f"关联需求不存在: {tc.requirement_id}")
        tp = self.db.get(TestPointORM, tc.test_point_id) if tc.test_point_id else None
        tp_dict = (
            self._tp_to_dict(tp)
            if tp is not None
            else {
                "test_point_id": "",
                "requirement_id": req.requirement_id,
                "title": tc.title,
                "module": tc.module,
                "dimension": TestDimension.FUNCTIONAL_NORMAL.value,
                "design_method": "场景法",
                "description": tc.title,
                "priority": tc.priority,
            }
        )
        draft = self.provider.generate_test_case(self._req_to_dict(req), tp_dict)
        tc.title = draft.title
        tc.module = draft.module
        tc.case_type = draft.case_type.value
        tc.priority = draft.priority.value
        tc.preconditions = draft.preconditions
        tc.test_data = draft.test_data
        tc.steps = draft.steps
        tc.expected_result = draft.expected_result
        tc.tags = draft.tags
        tc.automation_status = draft.automation_status.value
        tc.review_status = ReviewStatus.DRAFT.value
        tc.source = draft.source
        tc.version += 1

        record_operation(
            self.db,
            project_id=project_id,
            action="regenerate_test_case",
            target_type="test_case",
            target_id=tc.case_id,
            detail=f"单条重新生成用例至 v{tc.version}",
        )
        self.db.commit()
        self.db.refresh(tc)
        return tc
