"""Unit tests for QualityService static checks and coverage calculation."""

from __future__ import annotations

from ai_testcase_generator.config import Settings
from ai_testcase_generator.domain.enums import CaseType, Priority
from ai_testcase_generator.domain.schemas import ProjectCreate, RequirementCreate, TestCaseCreate
from ai_testcase_generator.infrastructure.database import init_db
from ai_testcase_generator.services.project_service import ProjectService
from ai_testcase_generator.services.quality_service import QualityService
from ai_testcase_generator.services.requirement_service import RequirementService
from ai_testcase_generator.services.testcase_service import TestCaseService


def test_quality_service_detects_missing_fields_and_duplicates(test_settings: Settings) -> None:
    db_mgr = init_db(test_settings)
    with db_mgr.session() as db:
        proj = ProjectService(db).create_project(ProjectCreate(name="质量测试项目"))
        req = RequirementService(db).create_requirement(
            proj.id,
            RequirementCreate(
                title="用户登录",
                description="用户通过账号密码登录",
                priority=Priority.P0,
            ),
        )
        tc_service = TestCaseService(db)
        # Poor quality test case: short title, missing preconditions/data, vague expected
        tc_service.create_test_case(
            proj.id,
            TestCaseCreate(
                requirement_id=req.requirement_id,
                title="登录",
                case_type=CaseType.NORMAL,
                preconditions=[],
                test_data={},
                steps=["点击登录"],
                expected_result="成功",
            ),
        )
        # Duplicate of the above
        tc_service.create_test_case(
            proj.id,
            TestCaseCreate(
                requirement_id=req.requirement_id,
                title="登录",
                case_type=CaseType.NORMAL,
                preconditions=[],
                test_data={},
                steps=["点击登录"],
                expected_result="成功",
            ),
        )

        report = QualityService(db).evaluate_quality(proj.id)
        assert report.total_cases == 2
        assert report.average_score < 70
        check_items = {issue.check_item for issue in report.issues}
        assert {
            "标题完整性",
            "前置条件",
            "步骤完整性",
            "预期结果",
            "测试数据",
            "重复检查",
            "场景覆盖",
        }.issubset(check_items)

        cov = QualityService(db).analyze_coverage(proj.id)
        assert cov.total_requirements == 1
        assert cov.covered_requirements == 1
        assert cov.requirement_coverage_rate == 100.0
