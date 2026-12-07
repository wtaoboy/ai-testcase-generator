"""Test case quality assessment, requirement coverage analysis, and reporting service."""

from __future__ import annotations

from collections import Counter, defaultdict
from difflib import SequenceMatcher

from sqlalchemy import select
from sqlalchemy.orm import Session

from ai_testcase_generator.domain.enums import CaseType, Priority, ReviewStatus, RiskLevel
from ai_testcase_generator.domain.schemas import (
    CaseQualitySummary,
    CoverageReport,
    ProjectDashboardReport,
    ProjectRead,
    QualityIssue,
    QualityReport,
    TraceabilityItem,
)
from ai_testcase_generator.infrastructure.database import (
    MutationTaskORM,
    ProjectORM,
    RepairRecordORM,
    RequirementORM,
    TestCaseORM,
    TestExecutionORM,
    TestPointORM,
    TestSuiteORM,
)
from ai_testcase_generator.services.project_service import NotFoundError

_VAGUE_EXPECTED_PHRASES = ("正常", "成功", "没问题", "正确", "ok", "pass")


class QualityService:
    """Static rule quality checks, explainable scoring, and coverage traceability."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def _get_project(self, project_id: str) -> ProjectORM:
        project = self.db.get(ProjectORM, project_id)
        if project is None:
            raise NotFoundError(f"项目不存在: {project_id}")
        return project

    def evaluate_quality(self, project_id: str) -> QualityReport:
        self._get_project(project_id)
        requirements = list(
            self.db.scalars(
                select(RequirementORM).where(RequirementORM.project_id == project_id)
            ).all()
        )
        req_ids = {r.requirement_id for r in requirements}
        cases = list(
            self.db.scalars(
                select(TestCaseORM)
                .where(TestCaseORM.project_id == project_id)
                .order_by(TestCaseORM.created_at.asc())
            ).all()
        )

        if not cases:
            return QualityReport(
                project_id=project_id,
                total_cases=0,
                average_score=0.0,
                overall_risk_level=RiskLevel.HIGH,
                issue_count=0,
                issue_distribution={},
                case_summaries=[],
                issues=[],
                recommendations=["当前项目尚无测试用例，请先解析需求并生成测试用例。"],
            )

        all_issues: list[QualityIssue] = []
        case_summaries: list[CaseQualitySummary] = []

        # Group cases by requirement to detect scenario coverage gaps
        cases_by_req: dict[str, list[TestCaseORM]] = defaultdict(list)
        for tc in cases:
            cases_by_req[tc.requirement_id].append(tc)

        # Duplicate detection via title + steps similarity
        duplicate_pairs: dict[str, list[str]] = defaultdict(list)
        for i in range(len(cases)):
            for j in range(i + 1, len(cases)):
                a, b = cases[i], cases[j]
                sig_a = f"{a.title} {' '.join(a.steps)}".strip().lower()
                sig_b = f"{b.title} {' '.join(b.steps)}".strip().lower()
                if sig_a and sig_b and SequenceMatcher(None, sig_a, sig_b).ratio() >= 0.88:
                    duplicate_pairs[b.case_id].append(a.case_id)

        for tc in cases:
            case_issues: list[QualityIssue] = []
            score = 100

            # 1. 标题完整性
            if len(tc.title.strip()) < 6:
                score -= 15
                case_issues.append(
                    QualityIssue(
                        case_id=tc.case_id,
                        case_title=tc.title,
                        check_item="标题完整性",
                        severity=RiskLevel.MEDIUM,
                        message="用例标题过短，未能清晰表达测试目标与场景",
                        suggestion="建议在标题中明确被测模块、测试场景与预期方向",
                    )
                )

            # 2. 前置条件
            if not tc.preconditions or not any(p.strip() for p in tc.preconditions):
                score -= 12
                case_issues.append(
                    QualityIssue(
                        case_id=tc.case_id,
                        case_title=tc.title,
                        check_item="前置条件",
                        severity=RiskLevel.LOW,
                        message="缺少明确的前置条件描述",
                        suggestion="补充测试环境、账号角色与初始数据状态要求",
                    )
                )

            # 3. 步骤完整性
            valid_steps = [s.strip() for s in tc.steps if s.strip()]
            if len(valid_steps) < 2:
                score -= 22
                case_issues.append(
                    QualityIssue(
                        case_id=tc.case_id,
                        case_title=tc.title,
                        check_item="步骤完整性",
                        severity=RiskLevel.HIGH,
                        message="测试步骤不足（少于 2 步），缺乏可执行操作序列",
                        suggestion="拆分为明确的操作步骤（准备输入 -> 触发操作 -> 校验结果）",
                    )
                )

            # 4. 预期结果
            expected = tc.expected_result.strip()
            if len(expected) < 8 or expected.lower() in _VAGUE_EXPECTED_PHRASES:
                score -= 22
                case_issues.append(
                    QualityIssue(
                        case_id=tc.case_id,
                        case_title=tc.title,
                        check_item="预期结果",
                        severity=RiskLevel.HIGH,
                        message="预期结果缺失或过于模糊，无法客观断言",
                        suggestion="明确响应状态码、返回字段值、提示文案或持久化数据变化",
                    )
                )

            # 5. 测试数据
            if not tc.test_data:
                score -= 10
                case_issues.append(
                    QualityIssue(
                        case_id=tc.case_id,
                        case_title=tc.title,
                        check_item="测试数据",
                        severity=RiskLevel.LOW,
                        message="未提供结构化测试数据",
                        suggestion="补充输入参数键值对或边界值样本，便于参数化自动化测试",
                    )
                )

            # 6. 重复检查
            if tc.case_id in duplicate_pairs:
                score -= 18
                dup_refs = ", ".join(duplicate_pairs[tc.case_id])
                case_issues.append(
                    QualityIssue(
                        case_id=tc.case_id,
                        case_title=tc.title,
                        check_item="重复检查",
                        severity=RiskLevel.MEDIUM,
                        message=f"与已有用例 ({dup_refs}) 高度相似，存在冗余风险",
                        suggestion="合并重复用例或调整测试数据以覆盖不同等价类",
                    )
                )

            # 7. 需求关联
            if tc.requirement_id not in req_ids:
                score -= 25
                case_issues.append(
                    QualityIssue(
                        case_id=tc.case_id,
                        case_title=tc.title,
                        check_item="需求关联",
                        severity=RiskLevel.HIGH,
                        message="未关联有效的项目需求，无法建立追溯链",
                        suggestion="为该用例绑定对应的 requirement_id",
                    )
                )

            # 8. 场景覆盖（同需求是否缺少异常或边界场景）
            sibling_types = {c.case_type for c in cases_by_req.get(tc.requirement_id, [])}
            if (
                tc.case_type == CaseType.NORMAL.value
                and CaseType.EXCEPTION.value not in sibling_types
            ):
                score -= 8
                case_issues.append(
                    QualityIssue(
                        case_id=tc.case_id,
                        case_title=tc.title,
                        check_item="场景覆盖",
                        severity=RiskLevel.MEDIUM,
                        message=f"需求 {tc.requirement_id} 仅存在正常用例，缺少异常或边界场景覆盖",
                        suggestion="为该需求补充异常分支、参数校验或边界值测试用例",
                    )
                )

            bounded_score = max(0, min(100, score))
            risk = (
                RiskLevel.HIGH
                if bounded_score < 70
                else RiskLevel.MEDIUM
                if bounded_score < 85
                else RiskLevel.LOW
            )
            case_summaries.append(
                CaseQualitySummary(
                    case_id=tc.case_id,
                    title=tc.title,
                    score=bounded_score,
                    risk_level=risk,
                    issues=case_issues,
                )
            )
            all_issues.extend(case_issues)

        avg_score = round(sum(c.score for c in case_summaries) / len(case_summaries), 2)
        overall_risk = (
            RiskLevel.HIGH
            if avg_score < 70
            else RiskLevel.MEDIUM
            if avg_score < 85
            else RiskLevel.LOW
        )
        dist = dict(Counter(issue.check_item for issue in all_issues))

        recommendations: list[str] = []
        if not all_issues:
            recommendations.append(
                "所有用例均通过静态质量检查，建议推进人工审核（Approved）后生成自动化脚本。"
            )
        else:
            top_items = sorted(dist.items(), key=lambda x: x[1], reverse=True)[:3]
            for item, count in top_items:
                recommendations.append(
                    f"优先修复【{item}】类问题（共 {count} 处），以提升用例可执行性与可追溯性。"
                )

        return QualityReport(
            project_id=project_id,
            total_cases=len(cases),
            average_score=avg_score,
            overall_risk_level=overall_risk,
            issue_count=len(all_issues),
            issue_distribution=dist,
            case_summaries=case_summaries,
            issues=all_issues,
            recommendations=recommendations,
        )

    def analyze_coverage(self, project_id: str) -> CoverageReport:
        self._get_project(project_id)
        requirements = list(
            self.db.scalars(
                select(RequirementORM)
                .where(RequirementORM.project_id == project_id)
                .order_by(RequirementORM.created_at.asc())
            ).all()
        )
        test_points = list(
            self.db.scalars(select(TestPointORM).where(TestPointORM.project_id == project_id)).all()
        )
        test_cases = list(
            self.db.scalars(select(TestCaseORM).where(TestCaseORM.project_id == project_id)).all()
        )

        tp_by_req: dict[str, list[TestPointORM]] = defaultdict(list)
        for tp in test_points:
            tp_by_req[tp.requirement_id].append(tp)

        tc_by_req: dict[str, list[TestCaseORM]] = defaultdict(list)
        covered_tp_ids: set[str] = set()
        for tc in test_cases:
            tc_by_req[tc.requirement_id].append(tc)
            if tc.test_point_id:
                covered_tp_ids.add(tc.test_point_id)

        traceability: list[TraceabilityItem] = []
        covered_req_count = 0
        for req in requirements:
            req_tps = tp_by_req.get(req.requirement_id, [])
            req_tcs = tc_by_req.get(req.requirement_id, [])
            is_covered = len(req_tcs) > 0
            if is_covered:
                covered_req_count += 1
            traceability.append(
                TraceabilityItem(
                    requirement_id=req.requirement_id,
                    requirement_title=req.title,
                    module=req.module,
                    priority=Priority(req.priority),
                    test_point_count=len(req_tps),
                    test_case_count=len(req_tcs),
                    approved_case_count=sum(
                        1 for c in req_tcs if c.review_status == ReviewStatus.APPROVED.value
                    ),
                    covered=is_covered,
                    test_point_ids=[tp.test_point_id for tp in req_tps],
                    case_ids=[tc.case_id for tc in req_tcs],
                )
            )

        total_reqs = len(requirements)
        total_tps = len(test_points)
        covered_tps = sum(1 for tp in test_points if tp.test_point_id in covered_tp_ids)

        req_rate = round((covered_req_count / total_reqs) * 100, 2) if total_reqs else 0.0
        tp_rate = round((covered_tps / total_tps) * 100, 2) if total_tps else 0.0

        return CoverageReport(
            project_id=project_id,
            total_requirements=total_reqs,
            covered_requirements=covered_req_count,
            uncovered_requirements=total_reqs - covered_req_count,
            requirement_coverage_rate=req_rate,
            total_test_points=total_tps,
            covered_test_points=covered_tps,
            uncovered_test_points=total_tps - covered_tps,
            test_point_coverage_rate=tp_rate,
            note="提示：需求关联覆盖率仅反映追溯关系完整性，不等同于真实功能覆盖或缺陷发现能力。",
            traceability=traceability,
        )

    def build_dashboard_report(self, project_id: str) -> ProjectDashboardReport:
        project = self._get_project(project_id)
        requirements = list(
            self.db.scalars(
                select(RequirementORM).where(RequirementORM.project_id == project_id)
            ).all()
        )
        test_points = list(
            self.db.scalars(select(TestPointORM).where(TestPointORM.project_id == project_id)).all()
        )
        test_cases = list(
            self.db.scalars(select(TestCaseORM).where(TestCaseORM.project_id == project_id)).all()
        )
        suites = list(
            self.db.scalars(select(TestSuiteORM).where(TestSuiteORM.project_id == project_id)).all()
        )
        executions = list(
            self.db.scalars(
                select(TestExecutionORM)
                .where(TestExecutionORM.project_id == project_id)
                .order_by(TestExecutionORM.created_at.desc())
            ).all()
        )
        repairs = list(
            self.db.scalars(
                select(RepairRecordORM).where(RepairRecordORM.project_id == project_id)
            ).all()
        )
        mut_tasks = list(
            self.db.scalars(
                select(MutationTaskORM)
                .where(MutationTaskORM.project_id == project_id)
                .order_by(MutationTaskORM.created_at.desc())
            ).all()
        )
        latest_pass_rate: float | None = None
        if executions and executions[0].total_count > 0:
            latest_pass_rate = round(
                (executions[0].passed_count / executions[0].total_count) * 100, 2
            )

        return ProjectDashboardReport(
            project=ProjectRead.model_validate(project),
            requirement_count=len(requirements),
            confirmed_requirement_count=sum(1 for r in requirements if r.status == "confirmed"),
            test_point_count=len(test_points),
            test_case_count=len(test_cases),
            suite_count=len(suites),
            execution_count=len(executions),
            latest_pass_rate=latest_pass_rate,
            repair_count=len(repairs),
            mutation_task_count=len(mut_tasks),
            latest_mutation_score=mut_tasks[0].mutation_score if mut_tasks else None,
            case_status_distribution=dict(Counter(tc.review_status for tc in test_cases)),
            case_type_distribution=dict(Counter(tc.case_type for tc in test_cases)),
            module_distribution=dict(Counter(tc.module for tc in test_cases)),
            coverage=self.analyze_coverage(project_id),
            quality=self.evaluate_quality(project_id),
        )
