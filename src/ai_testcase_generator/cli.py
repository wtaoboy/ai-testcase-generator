"""Command-line interface for local deployment and end-to-end v0.8.0 verification."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import uvicorn

from ai_testcase_generator import __version__
from ai_testcase_generator.config import get_settings
from ai_testcase_generator.domain.enums import (
    AndroidDeviceStatus,
    AndroidExecutionMode,
    AndroidFramework,
    CodegenMode,
    ExecutionScope,
    ReviewStatus,
    SuiteReviewStatus,
)
from ai_testcase_generator.domain.schemas import (
    AndroidCodegenRequest,
    AndroidDeviceCreate,
    AndroidExecuteRequest,
    AndroidFailureAnalysisRequest,
    AndroidLogAnalyzeRequest,
    AndroidPageAnalyzeRequest,
    AndroidScriptUpdate,
    AndroidUIFlowDesignRequest,
    ExecuteSuiteRequest,
    MutationTaskCreate,
    ProjectCreate,
    RepairRequest,
    TestCaseUpdate,
    TestSuiteUpdate,
)
from ai_testcase_generator.infrastructure.database import init_db
from ai_testcase_generator.infrastructure.logging_utils import configure_logging
from ai_testcase_generator.services.android_device_service import AndroidDeviceService
from ai_testcase_generator.services.android_execution_service import AndroidExecutionService
from ai_testcase_generator.services.android_log_service import (
    SAMPLE_LOGCAT_CONTENT,
    AndroidLogService,
)
from ai_testcase_generator.services.android_page_service import (
    SAMPLE_LOGIN_HIERARCHY_XML,
    AndroidPageService,
)
from ai_testcase_generator.services.android_ui_service import AndroidUIService
from ai_testcase_generator.services.codegen_service import CodegenService
from ai_testcase_generator.services.execution_service import TestExecutionService
from ai_testcase_generator.services.export_service import ExportService
from ai_testcase_generator.services.mutation_service import (
    SAMPLE_TARGET_CODE,
    MutationService,
)
from ai_testcase_generator.services.project_service import ProjectService
from ai_testcase_generator.services.quality_service import QualityService
from ai_testcase_generator.services.repair_service import RepairService
from ai_testcase_generator.services.report_service import ReportService
from ai_testcase_generator.services.requirement_service import RequirementService
from ai_testcase_generator.services.test_design_service import TestDesignService
from ai_testcase_generator.services.testcase_service import TestCaseService


def run_demo() -> int:
    """Run an end-to-end v1.0.0 local demo with fully aligned coupon module & mutation testing."""
    settings = get_settings()
    db_mgr = init_db(settings)
    sample_text = (
        "# 营销活动模块\n"
        "## 优惠券模板创建与校验\n"
        "- 前置条件：运营管理员已登录管理后台并具备营销活动管理权限\n"
        "- 业务规则：校验面额、门槛、发放总量与每人限领，通过后生成 DRAFT 模板并计算折扣率\n"
        "- 业务约束：面额 (0, 1000]；门槛不小于面额；总量 1-100000；每人限领 1-10\n"
        "- 权限与异常：普通用户越权调用返回 403；参数越界或类型非法返回 400\n"
    )
    with db_mgr.session() as db:
        proj = ProjectService(db).create_project(
            ProjectCreate(
                name="本地演示项目 - 优惠券与 Android 自动化 (v1.1.0)",
                description="由 CLI demo 自动创建的 v1.1.0 全平台 + Android 自动化扩展闭环演示项目",
            )
        )
        reqs, sections, provider = RequirementService(db).parse_and_create_from_text(
            proj.id, "demo_coupon_requirement.md", sample_text
        )
        tps = TestDesignService(db).generate_test_points(proj.id)
        tcs = TestDesignService(db).generate_test_cases(proj.id)
        # Approve all generated cases covering normal, exception, boundary, and permission
        for tc in tcs:
            TestCaseService(db).update_test_case(
                proj.id,
                tc.case_id,
                TestCaseUpdate(
                    review_status=ReviewStatus.APPROVED,
                    change_note="Demo 审核通过",
                ),
            )

        quality = QualityService(db).evaluate_quality(proj.id)
        coverage = QualityService(db).analyze_coverage(proj.id)

        # v0.7.0: Generate persisted pytest suite targeting REAL business source code (zero mock)
        codegen_svc = CodegenService(db)
        codegen = codegen_svc.generate_pytest_code(
            proj.id,
            only_approved=True,
            suite_name="优惠券校验真实源码回归套件",
            codegen_mode=CodegenMode.UNIT_SOURCE,
            target_module_name="target_module",
            target_source_code=SAMPLE_TARGET_CODE,
            save_suite=True,
        )
        assert codegen.suite_id is not None
        suite = codegen_svc.update_suite(
            proj.id,
            codegen.suite_id,
            TestSuiteUpdate(
                review_status=SuiteReviewStatus.APPROVED,
                change_note="Demo 审核通过自动化代码",
            ),
        )

        # v0.8.0: Execute suite in isolated environment
        exec_svc = TestExecutionService(db, settings)
        first_exec = exec_svc.execute_suite(
            proj.id, suite.suite_id, ExecuteSuiteRequest(scope=ExecutionScope.ALL)
        )

        # Simulate a controlled script typo (KeyError: 'inputs') to demonstrate AI controlled repair
        broken_code = suite.code.replace("record['input']", "record['inputs']", 1)
        codegen_svc.update_suite(
            proj.id,
            suite.suite_id,
            TestSuiteUpdate(
                code=broken_code,
                review_status=SuiteReviewStatus.APPROVED,
                change_note="模拟脚本键名拼写缺陷用于演练 AI 自动修复",
            ),
        )
        failed_exec = exec_svc.execute_suite(
            proj.id, suite.suite_id, ExecuteSuiteRequest(scope=ExecutionScope.ALL)
        )
        repair_svc = RepairService(db, settings=settings)
        analysis = repair_svc.analyze_execution_failures(proj.id, failed_exec.execution_id)
        repair_record = repair_svc.propose_or_apply_repair(
            proj.id,
            failed_exec.execution_id,
            RepairRequest(auto_apply=True),
        )

        # v0.9.0: Run Mutation Testing directly using the generated & repaired suite!
        mut_task = MutationService(db, settings=settings).run_mutation_task(
            proj.id,
            MutationTaskCreate(
                name="优惠券校验模块真实套件变异测试",
                target_module_name="target_module",
                target_code=SAMPLE_TARGET_CODE,
                suite_id=suite.suite_id,
                max_mutants=60,
                timeout_per_mutant=5,
            ),
        )
        # v1.1.0: Android Automation end-to-end showcase
        android_dev = AndroidDeviceService(db, settings=settings).register_device(
            proj.id,
            AndroidDeviceCreate(
                serial="emulator-5554",
                alias="Demo Pixel 8 (API 34)",
                model="Pixel 8",
                brand="Google",
                android_version="14",
                api_level="34",
                resolution="1080x2400",
                status=AndroidDeviceStatus.ONLINE,
                is_emulator=True,
            ),
        )
        android_page = AndroidPageService(db, settings=settings).analyze_and_save_page(
            proj.id,
            AndroidPageAnalyzeRequest(
                page_name="优购商城登录页",
                package_name="com.demo.shop",
                activity_name=".ui.login.LoginActivity",
                device_serial=android_dev.serial,
                xml_content=SAMPLE_LOGIN_HIERARCHY_XML,
            ),
        )
        android_ui_svc = AndroidUIService(db, settings=settings)
        android_flow = android_ui_svc.design_ui_flow(
            proj.id,
            AndroidUIFlowDesignRequest(
                page_id=android_page.page_id,
                scenario_goal="验证手机号+密码登录主流程及未填项拦截",
            ),
        )
        android_script = android_ui_svc.generate_ui_script(
            proj.id,
            AndroidCodegenRequest(
                flow_id=android_flow.flow_id,
                framework=AndroidFramework.APPIUM_UIAUTOMATOR2,
                device_serial=android_dev.serial,
            ),
        )
        android_ui_svc.update_script(
            proj.id,
            android_script.script_id,
            AndroidScriptUpdate(review_status=SuiteReviewStatus.APPROVED),
        )
        android_exec_svc = AndroidExecutionService(db, settings=settings)
        android_exec = android_exec_svc.execute_script(
            proj.id,
            android_script.script_id,
            AndroidExecuteRequest(
                mode=AndroidExecutionMode.DRY_RUN,
                device_serial=android_dev.serial,
                logcat_override=SAMPLE_LOGCAT_CONTENT,
            ),
        )
        android_log = AndroidLogService(db, settings=settings).analyze_and_save_logcat(
            proj.id,
            AndroidLogAnalyzeRequest(
                title="登录回归 Logcat 与崩溃/ANR 分析",
                device_serial=android_dev.serial,
                package_filter="com.demo.shop",
                logcat_content=SAMPLE_LOGCAT_CONTENT,
            ),
        )
        android_ai_diag = android_exec_svc.analyze_failure(
            proj.id,
            AndroidFailureAnalysisRequest(execution_id=android_exec.execution_id),
        )

        # v1.0.0 / v1.1.0: Export unified comprehensive Markdown quality report & standalone bundle
        md_report = ReportService(db).export_markdown_report(proj.id)

        export_dir = settings.data_dir / "demo_exports"
        export_dir.mkdir(parents=True, exist_ok=True)
        (export_dir / "testcases.json").write_bytes(ExportService.to_json_bytes(tcs))
        (export_dir / "testcases.csv").write_bytes(ExportService.to_csv_bytes(tcs))
        (export_dir / "testcases.xlsx").write_bytes(ExportService.to_excel_bytes(tcs))
        (export_dir / "target_module.py").write_text(SAMPLE_TARGET_CODE, encoding="utf-8")
        (export_dir / "test_data.json").write_text(
            json.dumps(codegen.test_data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        (export_dir / "test_generated.py").write_text(codegen.code, encoding="utf-8")
        (export_dir / "test_android_appium.py").write_text(android_script.code, encoding="utf-8")
        (export_dir / "quality_report.md").write_bytes(md_report)

        print(f"[Demo OK] 项目: {proj.id} ({proj.name})")
        print(f"  解析引擎: {provider} | 章节: {sections} | 需求: {len(reqs)}")
        print(f"  测试点: {len(tps)} | 测试用例: {len(tcs)}")
        print(
            f"  需求覆盖率: {coverage.requirement_coverage_rate}% | "
            f"测试点覆盖率: {coverage.test_point_coverage_rate}%"
        )
        print(
            f"  质量平均分: {quality.average_score} ({quality.overall_risk_level.value}) | "
            f"问题数: {quality.issue_count}"
        )
        print(
            f"  自动化套件: {suite.suite_id} | syntax={codegen.syntax_valid}, "
            f"static={codegen.static_passed}, security={codegen.security_passed}"
        )
        print(
            f"  首次执行: {first_exec.execution_id} -> {first_exec.status} "
            f"({first_exec.passed_count}/{first_exec.total_count})"
        )
        print(
            f"  缺陷演练执行: {failed_exec.execution_id} -> {failed_exec.status} "
            f"| AI 分析条目: {len(analysis.analyses)}"
        )
        print(
            f"  受控 AI 修复: {repair_record.repair_id} -> {repair_record.status} "
            f"| guard_passed={repair_record.guard_passed} "
            f"| 重跑记录={repair_record.rerun_execution_id}"
        )
        print(
            f"  Mutation Testing: {mut_task.task_id} -> Score={mut_task.mutation_score}% "
            f"(Killed={mut_task.killed_count}, Survived={mut_task.survived_count}, "
            f"NotCovered={mut_task.not_covered_count})"
        )
        print(
            f"  Android 自动化 (v1.1.0): 页面控件={len(android_page.elements)} | "
            f"UI步骤={len(android_flow.steps)} | 脚本={android_script.script_id} | "
            f"Dry-Run={android_exec.status} | Crash={android_log.crash_count} | "
            f"ANR={android_log.anr_count} | AI归因={android_ai_diag.category.value}"
        )
        print(f"  导出文件目录: {Path(export_dir).resolve()}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ai-testcase-generator",
        description="AI 智能自动化测试设计与质量评估平台 CLI",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    serve_cmd = sub.add_parser("serve", help="启动本地 Web 服务与 API")
    serve_cmd.add_argument("--host", default=None, help="监听地址（默认读取 APP_HOST）")
    serve_cmd.add_argument("--port", type=int, default=None, help="监听端口（默认读取 APP_PORT）")
    serve_cmd.add_argument("--reload", action="store_true", help="开发模式自动重载")

    sub.add_parser("init-db", help="初始化本地 SQLite 数据库")
    sub.add_parser("demo", help="运行端到端本地演练（含执行与受控 AI 修复）")
    return parser


def main(argv: list[str] | None = None) -> int:
    configure_logging()
    parser = build_parser()
    args = parser.parse_args(argv)
    settings = get_settings()

    if args.command == "init-db":
        init_db(settings)
        print(f"数据库已初始化: {settings.database_url}")
        return 0

    if args.command == "demo":
        return run_demo()

    if args.command == "serve":
        host = args.host or settings.app_host
        port = args.port or settings.app_port
        print(f"启动 AI Testcase Generator v{__version__} -> http://{host}:{port}")
        uvicorn.run(
            "ai_testcase_generator.web.app:app",
            host=host,
            port=port,
            reload=bool(args.reload),
        )
        return 0

    return 1


if __name__ == "__main__":
    sys.exit(main())
