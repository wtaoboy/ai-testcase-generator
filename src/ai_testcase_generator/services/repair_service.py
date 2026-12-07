"""v0.8.0 Failure analysis and controlled AI auto-repair service (PRD 4.6.3 & 4.6.4)."""

from __future__ import annotations

import ast
import difflib
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ai_testcase_generator.config import Settings, get_settings
from ai_testcase_generator.domain.enums import (
    ExecutionScope,
    ExecutionStatus,
    RepairStatus,
    SuiteReviewStatus,
)
from ai_testcase_generator.domain.schemas import (
    ExecuteSuiteRequest,
    FailureAnalysisItem,
    FailureAnalysisReport,
    RepairRequest,
)
from ai_testcase_generator.infrastructure.ai_provider import AIModelProvider, create_ai_provider
from ai_testcase_generator.infrastructure.database import (
    ProjectORM,
    RepairRecordORM,
    RequirementORM,
    TestSuiteORM,
    utc_now,
)
from ai_testcase_generator.services.codegen_service import CodegenService, ValidationError
from ai_testcase_generator.services.execution_service import TestExecutionService
from ai_testcase_generator.services.project_service import NotFoundError, record_operation


def _extract_test_func_stats(tree: ast.Module) -> dict[str, dict[str, int]]:
    stats: dict[str, dict[str, int]] = {}
    for node in tree.body:
        if (
            isinstance(node, ast.FunctionDef)
            and node.name.startswith("test_")
            and not any("fixture" in ast.unparse(d).lower() for d in node.decorator_list)
        ):
            assert_count = 0
            trivial_asserts = 0
            skip_calls = 0
            assertion_catches = 0

            for dec in node.decorator_list:
                dec_src = ast.unparse(dec)
                if "skip" in dec_src.lower() or "xfail" in dec_src.lower():
                    skip_calls += 1

            for sub in ast.walk(node):
                if isinstance(sub, ast.Assert):
                    assert_count += 1
                    if isinstance(sub.test, ast.Constant) and sub.test.value in (True, 1):
                        trivial_asserts += 1
                elif isinstance(sub, ast.Call):
                    call_src = ast.unparse(sub.func)
                    if call_src.endswith((".skip", ".xfail")) or call_src in {"skip", "xfail"}:
                        skip_calls += 1
                elif isinstance(sub, ast.ExceptHandler):
                    if sub.type is None:
                        assertion_catches += 1
                    else:
                        exc_name = ast.unparse(sub.type)
                        if "AssertionError" in exc_name or "Exception" in exc_name:
                            assertion_catches += 1

            stats[node.name] = {
                "assert_count": assert_count,
                "trivial_asserts": trivial_asserts,
                "skip_calls": skip_calls,
                "assertion_catches": assertion_catches,
            }
    return stats


class RepairService:
    """Provides AI failure analysis and strictly guarded test code repair."""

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
    def compute_diff(before_code: str, after_code: str) -> str:
        diff_lines = difflib.unified_diff(
            before_code.splitlines(keepends=True),
            after_code.splitlines(keepends=True),
            fromfile="before/test_suite.py",
            tofile="after/test_suite.py",
        )
        return "".join(diff_lines)

    @staticmethod
    def validate_repair_guard(before_code: str, after_code: str) -> tuple[bool, list[str]]:
        """Enforces PRD 4.6.4 non-negotiable repair safety rules via AST comparison."""
        findings: list[str] = []

        syntax_ok, security_ok, sec_findings = CodegenService.check_syntax_and_security(after_code)
        if not syntax_ok or not security_ok:
            findings.extend(sec_findings)
            return False, findings

        static_ok, static_findings = CodegenService.check_static_quality(after_code)
        if not static_ok:
            findings.extend(static_findings)

        before_tree = ast.parse(before_code)
        after_tree = ast.parse(after_code)
        before_stats = _extract_test_func_stats(before_tree)
        after_stats = _extract_test_func_stats(after_tree)

        for fn_name, b_stat in before_stats.items():
            if fn_name not in after_stats:
                findings.append(f"禁止删除已有测试函数以消除失败: {fn_name}")
                continue
            a_stat = after_stats[fn_name]
            if a_stat["assert_count"] < b_stat["assert_count"]:
                findings.append(
                    f"违反修复原则：{fn_name} 断言数量减少 "
                    f"({b_stat['assert_count']} -> {a_stat['assert_count']})，禁止删除关键断言"
                )
            if a_stat["trivial_asserts"] > b_stat["trivial_asserts"]:
                findings.append(
                    f"违反修复原则：{fn_name} 引入了恒真断言 (assert True)，禁止伪造通过"
                )
            if a_stat["skip_calls"] > b_stat["skip_calls"]:
                findings.append(f"违反修复原则：{fn_name} 新增 skip/xfail，禁止隐藏测试失败")
            if a_stat["assertion_catches"] > b_stat["assertion_catches"]:
                findings.append(f"违反修复原则：{fn_name} 新增异常捕获吞掉失败断言")

        return len(findings) == 0, findings

    def analyze_execution_failures(
        self, project_id: str, execution_id: str
    ) -> FailureAnalysisReport:
        self._ensure_project(project_id)
        execution = TestExecutionService(self.db, self.settings).get_execution(
            project_id, execution_id
        )
        failed_items = [
            item
            for item in execution.items
            if item.status
            in {
                ExecutionStatus.FAILED.value,
                ExecutionStatus.ERROR.value,
                ExecutionStatus.TIMEOUT.value,
            }
        ]
        if not failed_items:
            return FailureAnalysisReport(
                execution_id=execution.execution_id,
                suite_id=execution.suite_id,
                failed_count=0,
                provider_used=self.provider.provider_name,
                summary="本次测试执行无失败或错误用例，无需修复。",
                analyses=[],
            )

        req_ids = {item.requirement_id for item in failed_items if item.requirement_id}
        req_map = (
            {
                r.requirement_id: r
                for r in self.db.scalars(
                    select(RequirementORM).where(RequirementORM.requirement_id.in_(req_ids))
                ).all()
            }
            if req_ids
            else {}
        )

        analyses: list[FailureAnalysisItem] = []
        for item in failed_items:
            req = req_map.get(item.requirement_id) if item.requirement_id else None
            ctx: dict[str, Any] = {
                "case_id": item.case_id,
                "node_id": item.node_id,
                "module": item.module,
                "requirement_id": item.requirement_id,
                "requirement_title": req.title if req else "",
                "failure_assertion": item.failure_assertion,
                "error_message": item.error_message,
                "traceback": item.traceback,
            }
            draft = self.provider.analyze_failure(ctx)
            analyses.append(
                FailureAnalysisItem(
                    case_id=item.case_id,
                    node_id=item.node_id,
                    failure_assertion=item.failure_assertion,
                    root_cause=draft.root_cause,
                    business_impact=draft.business_impact,
                    suggestion=draft.suggestion,
                    requirement_id=item.requirement_id,
                    test_point_id=item.test_point_id,
                )
            )

        return FailureAnalysisReport(
            execution_id=execution.execution_id,
            suite_id=execution.suite_id,
            failed_count=len(failed_items),
            provider_used=self.provider.provider_name,
            summary=(
                f"共检测到 {len(failed_items)} 条失败/异常测试项，已定位原因并给出受控修复建议。"
            ),
            analyses=analyses,
        )

    def _apply_and_rerun(
        self,
        project_id: str,
        suite: TestSuiteORM,
        record: RepairRecordORM,
    ) -> RepairRecordORM:
        """Apply validated repair to suite, re-run pytest, and update repair status."""
        if not record.guard_passed:
            raise ValidationError(f"修复守卫未通过，禁止应用: {'; '.join(record.guard_findings)}")

        suite.code = record.after_code
        syntax_ok, security_ok, sec_findings = CodegenService.check_syntax_and_security(suite.code)
        static_ok, static_findings = CodegenService.check_static_quality(suite.code)
        suite.syntax_valid = syntax_ok
        suite.security_passed = security_ok
        suite.security_findings = sec_findings
        suite.static_passed = static_ok
        suite.static_findings = static_findings
        suite.review_status = SuiteReviewStatus.APPROVED.value
        suite.version += 1
        suite.updated_at = utc_now()
        self.db.flush()

        exec_service = TestExecutionService(self.db, self.settings)
        scope_req = (
            ExecuteSuiteRequest(scope=ExecutionScope.SINGLE, case_ids=[record.target_case_id])
            if record.target_case_id
            and any(
                m.get("case_id") == record.target_case_id
                for m in (suite.case_mappings or {}).values()
            )
            else ExecuteSuiteRequest(scope=ExecutionScope.ALL)
        )
        rerun = exec_service.execute_suite(
            project_id,
            suite.suite_id,
            req=scope_req,
            allow_unapproved_internal=True,
        )

        record.applied = True
        record.rerun_execution_id = rerun.execution_id
        record.status = (
            RepairStatus.SUCCESS.value
            if rerun.status == ExecutionStatus.PASSED.value
            else RepairStatus.FAILED.value
        )
        record_operation(
            self.db,
            project_id=project_id,
            action="apply_repair",
            target_type="repair_record",
            target_id=record.repair_id,
            detail=(
                f"应用受控修复至套件 {suite.suite_id} v{suite.version} 并重跑 "
                f"{rerun.execution_id} -> {record.status}"
            ),
        )
        self.db.commit()
        self.db.refresh(record)
        return record

    def propose_or_apply_repair(
        self,
        project_id: str,
        execution_id: str,
        req: RepairRequest | None = None,
    ) -> RepairRecordORM:
        self._ensure_project(project_id)
        request = req or RepairRequest()
        execution = TestExecutionService(self.db, self.settings).get_execution(
            project_id, execution_id
        )
        suite = self.db.get(TestSuiteORM, execution.suite_id)
        if suite is None:
            raise NotFoundError(f"关联测试套件不存在: {execution.suite_id}")

        failed_items = [
            item
            for item in execution.items
            if item.status
            in {
                ExecutionStatus.FAILED.value,
                ExecutionStatus.ERROR.value,
                ExecutionStatus.TIMEOUT.value,
            }
        ]
        if request.case_id:
            failed_items = [i for i in failed_items if i.case_id == request.case_id]
        if not failed_items:
            raise ValidationError("当前执行记录中没有需要修复的失败用例")

        target = failed_items[0]
        before_code = suite.code
        req_obj = (
            self.db.get(RequirementORM, target.requirement_id) if target.requirement_id else None
        )
        ctx: dict[str, Any] = {
            "case_id": target.case_id,
            "node_id": target.node_id,
            "module": target.module,
            "requirement_id": target.requirement_id,
            "requirement_title": req_obj.title if req_obj else "",
            "failure_assertion": target.failure_assertion,
            "error_message": target.error_message,
            "traceback": target.traceback,
        }

        if request.custom_proposed_code is not None:
            after_code = request.custom_proposed_code
            reason = "用户/外部提供的候选修复代码（已通过受控守卫校验）"
            business_impact = f"涉及【{target.module}】用例 {target.case_id or target.node_id}"
            suggestion = "确认 Diff 无误且保留核心断言后再应用并重跑。"
            confident = True
            provider_used = "custom-proposal"
        else:
            proposal = self.provider.propose_repair(before_code, ctx)
            after_code = proposal.proposed_code
            reason = proposal.reason
            business_impact = proposal.business_impact
            suggestion = proposal.suggestion
            confident = proposal.confident
            provider_used = proposal.provider_used

        guard_passed, guard_findings = self.validate_repair_guard(before_code, after_code)
        diff_text = self.compute_diff(before_code, after_code)

        if not guard_passed:
            initial_status = RepairStatus.NOT_RECOMMENDED
        elif not diff_text.strip():
            guard_findings = [
                *guard_findings,
                "未生成有效的脚本级代码变更，疑似真实业务断言失败，需人工核对需求与被测实现",
            ]
            initial_status = RepairStatus.NOT_RECOMMENDED
            guard_passed = False
        else:
            initial_status = RepairStatus.NEEDS_REVIEW

        record = RepairRecordORM(
            project_id=project_id,
            suite_id=suite.suite_id,
            execution_id=execution.execution_id,
            target_case_id=target.case_id,
            status=initial_status.value,
            reason=reason,
            business_impact=business_impact,
            suggestion=suggestion,
            before_code=before_code,
            after_code=after_code,
            diff_text=diff_text,
            guard_passed=guard_passed,
            guard_findings=guard_findings,
            applied=False,
            rerun_execution_id=None,
            provider_used=provider_used,
        )
        self.db.add(record)
        self.db.flush()
        record_operation(
            self.db,
            project_id=project_id,
            action="propose_repair",
            target_type="repair_record",
            target_id=record.repair_id,
            detail=f"生成修复评估 {record.repair_id} -> {record.status}",
        )
        self.db.commit()
        self.db.refresh(record)

        if request.auto_apply and guard_passed and confident:
            return self._apply_and_rerun(project_id, suite, record)

        return record

    def apply_repair_record(self, project_id: str, repair_id: str) -> RepairRecordORM:
        self._ensure_project(project_id)
        record = self.db.scalar(
            select(RepairRecordORM).where(
                RepairRecordORM.project_id == project_id,
                RepairRecordORM.repair_id == repair_id,
            )
        )
        if record is None:
            raise NotFoundError(f"修复记录不存在: {repair_id}")
        if record.applied:
            return record
        suite = self.db.get(TestSuiteORM, record.suite_id)
        if suite is None:
            raise NotFoundError(f"关联测试套件不存在: {record.suite_id}")
        return self._apply_and_rerun(project_id, suite, record)

    def list_repair_records(
        self, project_id: str, suite_id: str | None = None
    ) -> list[RepairRecordORM]:
        self._ensure_project(project_id)
        stmt = select(RepairRecordORM).where(RepairRecordORM.project_id == project_id)
        if suite_id:
            stmt = stmt.where(RepairRecordORM.suite_id == suite_id)
        stmt = stmt.order_by(RepairRecordORM.created_at.desc())
        return list(self.db.scalars(stmt).all())
