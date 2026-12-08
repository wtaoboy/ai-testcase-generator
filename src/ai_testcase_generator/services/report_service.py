"""v1.0.0 Unified Report Center with historical trends & Markdown report export (PRD 4.8)."""

from __future__ import annotations

from collections import Counter

from sqlalchemy import select
from sqlalchemy.orm import Session

from ai_testcase_generator.domain.enums import ExecutionStatus, RepairStatus
from ai_testcase_generator.domain.schemas import (
    AndroidReportSummary,
    ExecutionReportSummary,
    MutationReportSummary,
    ProjectRead,
    RepairReportSummary,
    ReportCenterResponse,
    RequirementAnalysisSummary,
    TestDesignSummary,
    TrendPoint,
)
from ai_testcase_generator.infrastructure.database import (
    AndroidDeviceORM,
    AndroidExecutionORM,
    AndroidLogAnalysisORM,
    AndroidPageSnapshotORM,
    AndroidScriptORM,
    AndroidUIFlowORM,
    MutationTaskORM,
    ProjectORM,
    RepairRecordORM,
    RequirementORM,
    TestCaseORM,
    TestExecutionORM,
    TestPointORM,
    utc_now,
)
from ai_testcase_generator.services.project_service import NotFoundError
from ai_testcase_generator.services.quality_service import QualityService


class ReportService:
    """Aggregates all 6 PRD reports, historical trends, and comprehensive Markdown exports."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def build_report_center(self, project_id: str) -> ReportCenterResponse:
        project = self.db.get(ProjectORM, project_id)
        if project is None:
            raise NotFoundError(f"项目不存在: {project_id}")

        reqs = list(
            self.db.scalars(
                select(RequirementORM).where(RequirementORM.project_id == project_id)
            ).all()
        )
        tps = list(
            self.db.scalars(select(TestPointORM).where(TestPointORM.project_id == project_id)).all()
        )
        tcs = list(
            self.db.scalars(select(TestCaseORM).where(TestCaseORM.project_id == project_id)).all()
        )
        execs = list(
            self.db.scalars(
                select(TestExecutionORM)
                .where(TestExecutionORM.project_id == project_id)
                .order_by(TestExecutionORM.created_at.asc())
            ).all()
        )
        mut_tasks = list(
            self.db.scalars(
                select(MutationTaskORM)
                .where(MutationTaskORM.project_id == project_id)
                .order_by(MutationTaskORM.created_at.asc())
            ).all()
        )
        repairs = list(
            self.db.scalars(
                select(RepairRecordORM).where(RepairRecordORM.project_id == project_id)
            ).all()
        )
        android_devices = list(
            self.db.scalars(
                select(AndroidDeviceORM).where(AndroidDeviceORM.project_id == project_id)
            ).all()
        )
        android_pages = list(
            self.db.scalars(
                select(AndroidPageSnapshotORM).where(
                    AndroidPageSnapshotORM.project_id == project_id
                )
            ).all()
        )
        android_flows = list(
            self.db.scalars(
                select(AndroidUIFlowORM).where(AndroidUIFlowORM.project_id == project_id)
            ).all()
        )
        android_scripts = list(
            self.db.scalars(
                select(AndroidScriptORM).where(AndroidScriptORM.project_id == project_id)
            ).all()
        )
        android_execs = list(
            self.db.scalars(
                select(AndroidExecutionORM).where(AndroidExecutionORM.project_id == project_id)
            ).all()
        )
        android_logs = list(
            self.db.scalars(
                select(AndroidLogAnalysisORM).where(
                    AndroidLogAnalysisORM.project_id == project_id
                )
            ).all()
        )

        req_summary = RequirementAnalysisSummary(
            total=len(reqs),
            confirmed=sum(1 for r in reqs if r.status == "confirmed"),
            draft=sum(1 for r in reqs if r.status != "confirmed"),
            with_ambiguities=sum(1 for r in reqs if r.ambiguities),
            module_distribution=dict(Counter(r.module for r in reqs)),
            priority_distribution=dict(Counter(r.priority for r in reqs)),
        )

        design_summary = TestDesignSummary(
            test_point_count=len(tps),
            test_case_count=len(tcs),
            dimension_distribution=dict(Counter(tp.dimension for tp in tps)),
            design_method_distribution=dict(Counter(tp.design_method for tp in tps)),
            case_type_distribution=dict(Counter(tc.case_type for tc in tcs)),
            review_status_distribution=dict(Counter(tc.review_status for tc in tcs)),
        )

        pass_trend: list[TrendPoint] = []
        fail_trend: list[TrendPoint] = []
        rates: list[float] = []
        for idx, ex in enumerate(execs[-15:], start=1):
            total = ex.total_count
            p_rate = round((ex.passed_count / total) * 100, 2) if total > 0 else 0.0
            f_rate = (
                round(((ex.failed_count + ex.error_count) / total) * 100, 2) if total > 0 else 0.0
            )
            rates.append(p_rate)
            pass_trend.append(
                TrendPoint(
                    label=f"#{idx} {ex.execution_id}",
                    timestamp=ex.created_at,
                    value=p_rate,
                    extra=f"{ex.passed_count}/{total}",
                )
            )
            fail_trend.append(
                TrendPoint(
                    label=f"#{idx} {ex.execution_id}",
                    timestamp=ex.created_at,
                    value=f_rate,
                    extra=ex.status,
                )
            )

        exec_summary = ExecutionReportSummary(
            total_executions=len(execs),
            passed_executions=sum(1 for e in execs if e.status == ExecutionStatus.PASSED.value),
            failed_executions=sum(1 for e in execs if e.status != ExecutionStatus.PASSED.value),
            average_pass_rate=round(sum(rates) / len(rates), 2) if rates else 0.0,
            pass_rate_trend=pass_trend,
            failure_rate_trend=fail_trend,
        )

        mut_trend = [
            TrendPoint(
                label=f"#{idx} {t.task_id}",
                timestamp=t.created_at,
                value=t.mutation_score,
                extra=f"K:{t.killed_count}/S:{t.survived_count}",
            )
            for idx, t in enumerate(mut_tasks[-15:], start=1)
        ]
        mut_summary = MutationReportSummary(
            total_tasks=len(mut_tasks),
            latest_score=mut_tasks[-1].mutation_score if mut_tasks else None,
            average_score=(
                round(sum(t.mutation_score for t in mut_tasks) / len(mut_tasks), 2)
                if mut_tasks
                else 0.0
            ),
            total_survived=sum(t.survived_count for t in mut_tasks),
            score_trend=mut_trend,
        )

        success_rep = sum(1 for r in repairs if r.status == RepairStatus.SUCCESS.value)
        failed_rep = sum(1 for r in repairs if r.status == RepairStatus.FAILED.value)
        review_rep = sum(1 for r in repairs if r.status == RepairStatus.NEEDS_REVIEW.value)
        blocked_rep = sum(1 for r in repairs if r.status == RepairStatus.NOT_RECOMMENDED.value)
        applied_total = success_rep + failed_rep
        repair_summary = RepairReportSummary(
            total_repairs=len(repairs),
            success_count=success_rep,
            failed_count=failed_rep,
            needs_review_count=review_rep,
            not_recommended_count=blocked_rep,
            success_rate=(
                round((success_rep / applied_total) * 100, 2) if applied_total > 0 else 0.0
            ),
        )

        android_passed = sum(
            1 for ex in android_execs if ex.status == ExecutionStatus.PASSED.value
        )
        android_summary = AndroidReportSummary(
            device_count=len(android_devices),
            page_snapshot_count=len(android_pages),
            ui_flow_count=len(android_flows),
            script_count=len(android_scripts),
            execution_count=len(android_execs),
            execution_pass_rate=(
                round((android_passed / len(android_execs)) * 100, 2) if android_execs else 0.0
            ),
            log_analysis_count=len(android_logs),
            total_crashes=sum(item.crash_count for item in android_logs),
            total_anrs=sum(item.anr_count for item in android_logs),
        )

        q_svc = QualityService(self.db)
        return ReportCenterResponse(
            project=ProjectRead.model_validate(project),
            generated_at=utc_now(),
            requirement_summary=req_summary,
            test_design_summary=design_summary,
            quality=q_svc.evaluate_quality(project_id),
            coverage=q_svc.analyze_coverage(project_id),
            execution_summary=exec_summary,
            mutation_summary=mut_summary,
            repair_summary=repair_summary,
            android_summary=android_summary,
        )

    def export_markdown_report(self, project_id: str) -> bytes:
        report = self.build_report_center(project_id)
        mut_latest = (
            f"{report.mutation_summary.latest_score}%"
            if report.mutation_summary.latest_score is not None
            else "未运行"
        )
        lines = [
            f"# 测试质量综合报告 - {report.project.name} ({report.project.id})",
            "",
            f"- 生成时间：{report.generated_at.isoformat()}",
            f"- 技术栈：{report.project.tech_stack}",
            "",
            "## 1. 需求分析摘要",
            (
                f"- 需求总数：{report.requirement_summary.total}"
                f"（已确认 {report.requirement_summary.confirmed} / "
                f"草稿 {report.requirement_summary.draft}）"
            ),
            f"- 含歧义需求数：{report.requirement_summary.with_ambiguities}",
            "",
            "## 2. 测试设计与覆盖率",
            f"- 测试点总数：{report.test_design_summary.test_point_count}",
            f"- 测试用例总数：{report.test_design_summary.test_case_count}",
            f"- 需求覆盖率：{report.coverage.requirement_coverage_rate}%",
            f"- 测试点覆盖率：{report.coverage.test_point_coverage_rate}%",
            "",
            "## 3. 用例静态质量评估",
            (
                f"- 质量平均分：{report.quality.average_score}"
                f"（风险等级：{report.quality.overall_risk_level.value}）"
            ),
            f"- 检出问题数：{report.quality.issue_count}",
            "",
            "## 4. 自动化执行与受控 AI 修复",
            f"- 执行任务数：{report.execution_summary.total_executions}"
            f"（平均通过率：{report.execution_summary.average_pass_rate}%）",
            f"- AI 修复记录：{report.repair_summary.total_repairs}"
            f"（已应用修复成功率：{report.repair_summary.success_rate}%）",
            "",
            "## 5. Mutation Testing 有效性评估",
            f"- 变异任务数：{report.mutation_summary.total_tasks}",
            f"- 最近 Mutation Score：{mut_latest}",
            f"- 平均 Mutation Score：{report.mutation_summary.average_score}%",
            f"- 累计存活变异数：{report.mutation_summary.total_survived}",
            "",
            "## 6. 需求追溯明细",
            "| 需求 ID | 需求标题 | 模块 | 测试点数 | 用例数 | 覆盖状态 |",
            "|---|---|---|---|---|---|",
        ]
        for item in report.coverage.traceability:
            status_txt = "已覆盖" if item.covered else "未覆盖"
            lines.append(
                f"| {item.requirement_id} | {item.requirement_title} | {item.module} "
                f"| {item.test_point_count} | {item.test_case_count} | {status_txt} |"
            )
        if report.android_summary is not None:
            a = report.android_summary
            lines.extend(
                [
                    "",
                    "## 7. Android 自动化与稳定性评估 (v1.1.0)",
                    (
                        f"- 纳管设备：{a.device_count} 台 | 页面快照：{a.page_snapshot_count} 个 "
                        f"| UI 测试流：{a.ui_flow_count} 条"
                    ),
                    (
                        f"- 自动化脚本：{a.script_count} 份 | 执行次数：{a.execution_count} 次"
                        f"（通过率 {a.execution_pass_rate}%）"
                    ),
                    (
                        f"- Logcat 分析：{a.log_analysis_count} 次 "
                        f"| 检出 Crash：{a.total_crashes} 个 "
                        f"| 检出 ANR：{a.total_anrs} 个"
                    ),
                ]
            )
        return ("\n".join(lines) + "\n").encode("utf-8")
