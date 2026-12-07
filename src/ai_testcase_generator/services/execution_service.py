"""v0.8.0 Isolated pytest test execution engine with JUnit parsing and reverse traceability."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from ai_testcase_generator.config import Settings, get_settings
from ai_testcase_generator.domain.enums import (
    ExecutionScope,
    ExecutionStatus,
    SuiteReviewStatus,
)
from ai_testcase_generator.domain.schemas import (
    ExecuteSuiteRequest,
    ExecutionItemTrace,
    TestExecutionItemRead,
    TestExecutionRead,
)
from ai_testcase_generator.infrastructure.database import (
    ProjectORM,
    RequirementORM,
    TestCaseORM,
    TestExecutionItemORM,
    TestExecutionORM,
    TestSuiteORM,
)
from ai_testcase_generator.services.codegen_service import CodegenService, ValidationError
from ai_testcase_generator.services.project_service import NotFoundError, record_operation

_SENSITIVE_ENV_KEYWORDS = ("API_KEY", "SECRET", "TOKEN", "PASSWORD", "CREDENTIAL")


class TestExecutionService:
    """Executes approved pytest suites in an isolated workspace with timeout & traceability."""

    def __init__(self, db: Session, settings: Settings | None = None) -> None:
        self.db = db
        self.settings = settings or get_settings()

    def _ensure_project(self, project_id: str) -> ProjectORM:
        project = self.db.get(ProjectORM, project_id)
        if project is None:
            raise NotFoundError(f"项目不存在: {project_id}")
        return project

    def _get_suite(self, project_id: str, suite_id: str) -> TestSuiteORM:
        suite = self.db.scalar(
            select(TestSuiteORM).where(
                TestSuiteORM.project_id == project_id,
                TestSuiteORM.suite_id == suite_id,
            )
        )
        if suite is None:
            raise NotFoundError(f"自动化测试套件不存在: {suite_id}")
        return suite

    @staticmethod
    def _build_sanitized_env(work_dir: Path) -> dict[str, str]:
        """Strip credentials and isolate temp/home dirs for child pytest process."""
        env: dict[str, str] = {}
        for key, value in os.environ.items():
            upper_key = key.upper()
            if any(secret in upper_key for secret in _SENSITIVE_ENV_KEYWORDS):
                continue
            env[key] = value
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["TMP"] = str(work_dir)
        env["TEMP"] = str(work_dir)
        return env

    @staticmethod
    def _select_functions(suite: TestSuiteORM, req: ExecuteSuiteRequest) -> tuple[list[str], str]:
        mappings = suite.case_mappings or {}
        if req.scope == ExecutionScope.ALL:
            return list(mappings.keys()), "all"

        selected: list[str] = []
        filter_desc = ""

        if req.scope in {ExecutionScope.SINGLE, ExecutionScope.BATCH}:
            targets = set(req.case_ids)
            if not targets:
                raise ValidationError("单条或批量执行必须指定 case_ids")
            for fn_name, meta in mappings.items():
                if meta.get("case_id") in targets:
                    selected.append(fn_name)
            filter_desc = ",".join(sorted(targets))
        elif req.scope == ExecutionScope.MODULE:
            if not req.module:
                raise ValidationError("按模块执行必须指定 module")
            for fn_name, meta in mappings.items():
                if meta.get("module") == req.module:
                    selected.append(fn_name)
            filter_desc = f"module={req.module}"
        elif req.scope == ExecutionScope.TAG:
            if not req.tag:
                raise ValidationError("按标签执行必须指定 tag")
            for fn_name, meta in mappings.items():
                tags = [t.strip() for t in meta.get("tags", "").split(",") if t.strip()]
                if req.tag in tags:
                    selected.append(fn_name)
            filter_desc = f"tag={req.tag}"

        if not selected:
            raise NotFoundError(
                f"未在套件 {suite.suite_id} 中匹配到符合条件 ({filter_desc}) 的测试用例"
            )
        return selected, filter_desc

    @staticmethod
    def _extract_func_name(junit_name: str) -> str:
        return junit_name.split("[", 1)[0].strip()

    @staticmethod
    def _extract_assertion_line(text: str) -> str:
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith(("E   assert", "E   AssertionError", "AssertionError")):
                return stripped.removeprefix("E   ").strip()
        for line in text.splitlines():
            if "assert" in line.lower() or "error" in line.lower():
                return line.strip()[:300]
        return ""

    def _parse_junit_items(
        self,
        xml_path: Path,
        suite: TestSuiteORM,
    ) -> list[TestExecutionItemORM]:
        if not xml_path.exists():
            return []

        tree = ET.parse(xml_path)
        root = tree.getroot()
        mappings = suite.case_mappings or {}
        items: list[TestExecutionItemORM] = []

        for tc_elem in root.iter("testcase"):
            raw_name = tc_elem.attrib.get("name", "unknown")
            classname = tc_elem.attrib.get("classname", "test_suite")
            node_id = f"{classname}::{raw_name}"
            duration_ms = int(float(tc_elem.attrib.get("time", "0")) * 1000)

            fn_name = self._extract_func_name(raw_name)
            meta = mappings.get(fn_name, {})

            # Also check parametrized case_id inside brackets e.g. test_tc_xxx[TC-12345678]
            case_id = meta.get("case_id")
            if not case_id:
                bracket_match = re.search(r"\[(TC-[A-Z0-9]+)\]", raw_name)
                if bracket_match:
                    case_id = bracket_match.group(1)

            failure_elem = tc_elem.find("failure")
            error_elem = tc_elem.find("error")
            skipped_elem = tc_elem.find("skipped")

            item_status = ExecutionStatus.PASSED
            error_message = ""
            traceback_text = ""
            failure_assertion = ""

            if failure_elem is not None:
                item_status = ExecutionStatus.FAILED
                error_message = failure_elem.attrib.get("message", "")
                traceback_text = (failure_elem.text or "").strip()
                failure_assertion = self._extract_assertion_line(traceback_text or error_message)
            elif error_elem is not None:
                item_status = ExecutionStatus.ERROR
                error_message = error_elem.attrib.get("message", "")
                traceback_text = (error_elem.text or "").strip()
                failure_assertion = self._extract_assertion_line(traceback_text or error_message)
            elif skipped_elem is not None:
                item_status = ExecutionStatus.SKIPPED
                error_message = skipped_elem.attrib.get("message", "")

            items.append(
                TestExecutionItemORM(
                    node_id=node_id,
                    case_id=case_id,
                    requirement_id=meta.get("requirement_id") or None,
                    test_point_id=meta.get("test_point_id") or None,
                    module=meta.get("module") or "核心模块",
                    status=item_status.value,
                    duration_ms=duration_ms,
                    failure_assertion=failure_assertion[:500],
                    error_message=error_message[:1000],
                    traceback=traceback_text[:4000],
                )
            )
        return items

    def execute_suite(
        self,
        project_id: str,
        suite_id: str,
        req: ExecuteSuiteRequest | None = None,
        allow_unapproved_internal: bool = False,
    ) -> TestExecutionORM:
        self._ensure_project(project_id)
        suite = self._get_suite(project_id, suite_id)
        request = req or ExecuteSuiteRequest()

        if (
            not allow_unapproved_internal
            and suite.review_status != SuiteReviewStatus.APPROVED.value
        ):
            raise ValidationError(
                f"套件 {suite.suite_id} 当前状态为 {suite.review_status}，"
                "默认禁止执行未经人工审核的代码，请先审核通过 (Approved)"
            )

        syntax_ok, security_ok, sec_findings = CodegenService.check_syntax_and_security(suite.code)
        if not syntax_ok or not security_ok:
            raise ValidationError(f"执行前安全门禁拦截: {'; '.join(sec_findings)}")

        if suite.codegen_mode == "unit_source" and suite.target_source_code.strip():
            s_syn, s_sec, s_findings = CodegenService.check_syntax_and_security(
                suite.target_source_code
            )
            if not s_syn or not s_sec:
                raise ValidationError(f"被测业务源码未通过安全门禁: {'; '.join(s_findings)}")

        selected_funcs, filter_desc = self._select_functions(suite, request)
        timeout = min(
            request.timeout_seconds or self.settings.execution_timeout_seconds,
            self.settings.execution_timeout_seconds,
        )

        started = time.perf_counter()
        timed_out = False
        stdout_text = ""
        stderr_text = ""
        items: list[TestExecutionItemORM] = []

        with tempfile.TemporaryDirectory(prefix="atg_exec_") as tmp_dir:
            work_dir = Path(tmp_dir)
            test_file = work_dir / "test_suite.py"
            data_file = work_dir / "test_data.json"
            junit_file = work_dir / "junit.xml"

            test_file.write_text(suite.code, encoding="utf-8")
            data_file.write_text(
                json.dumps(suite.test_data, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            child_env = self._build_sanitized_env(work_dir)
            child_env["PYTHONPATH"] = str(work_dir)

            if suite.codegen_mode == "unit_source" and suite.target_source_code.strip():
                mod_name = suite.target_module_name or "target_module"
                (work_dir / f"{mod_name}.py").write_text(suite.target_source_code, encoding="utf-8")
            else:
                live_url = (request.target_base_url or suite.target_base_url or "").strip()
                if live_url:
                    child_env["TARGET_BASE_URL"] = live_url
                if request.auth_token and request.auth_token.strip():
                    child_env["TARGET_AUTH_TOKEN"] = request.auth_token.strip()

            cmd = [
                sys.executable,
                "-m",
                "pytest",
                str(test_file),
                "-o",
                "addopts=",
                "--noconftest",
                f"--junitxml={junit_file}",
                "-q",
                "--tb=short",
            ]
            if request.scope != ExecutionScope.ALL and selected_funcs:
                cmd.extend(["-k", " or ".join(selected_funcs)])

            try:
                proc = subprocess.run(
                    cmd,
                    cwd=work_dir,
                    env=child_env,
                    capture_output=True,
                    text=True,
                    timeout=timeout,
                )
                stdout_text = proc.stdout[:10000]
                stderr_text = proc.stderr[:4000]
                items = self._parse_junit_items(junit_file, suite)
            except subprocess.TimeoutExpired as exc:
                timed_out = True
                stdout_text = (
                    exc.stdout.decode("utf-8", errors="ignore")
                    if isinstance(exc.stdout, bytes)
                    else (exc.stdout or "")
                )[:10000]
                stderr_text = f"测试执行超时（超过 {timeout} 秒限制，已强制终止）"
                items = [
                    TestExecutionItemORM(
                        node_id=f"test_suite::{fn}",
                        case_id=suite.case_mappings.get(fn, {}).get("case_id"),
                        requirement_id=suite.case_mappings.get(fn, {}).get("requirement_id")
                        or None,
                        test_point_id=suite.case_mappings.get(fn, {}).get("test_point_id") or None,
                        module=suite.case_mappings.get(fn, {}).get("module") or "核心模块",
                        status=ExecutionStatus.TIMEOUT.value,
                        duration_ms=timeout * 1000,
                        failure_assertion="TimeoutExpired",
                        error_message=stderr_text,
                        traceback="",
                    )
                    for fn in selected_funcs
                ]

        elapsed_ms = int((time.perf_counter() - started) * 1000)

        passed_cnt = sum(1 for i in items if i.status == ExecutionStatus.PASSED.value)
        failed_cnt = sum(1 for i in items if i.status == ExecutionStatus.FAILED.value)
        error_cnt = sum(1 for i in items if i.status == ExecutionStatus.ERROR.value)
        skipped_cnt = sum(1 for i in items if i.status == ExecutionStatus.SKIPPED.value)

        if timed_out:
            overall_status = ExecutionStatus.TIMEOUT
        elif error_cnt > 0 or (len(items) == 0 and stderr_text):
            overall_status = ExecutionStatus.ERROR
        elif failed_cnt > 0:
            overall_status = ExecutionStatus.FAILED
        elif passed_cnt == 0 and skipped_cnt > 0:
            overall_status = ExecutionStatus.SKIPPED
        else:
            overall_status = ExecutionStatus.PASSED

        execution = TestExecutionORM(
            project_id=project_id,
            suite_id=suite.suite_id,
            scope=request.scope.value,
            scope_filter=filter_desc,
            status=overall_status.value,
            total_count=len(items),
            passed_count=passed_cnt,
            failed_count=failed_cnt,
            error_count=error_cnt,
            skipped_count=skipped_cnt,
            duration_ms=elapsed_ms,
            stdout=stdout_text,
            stderr=stderr_text,
            items=items,
        )
        self.db.add(execution)
        self.db.flush()
        record_operation(
            self.db,
            project_id=project_id,
            action="execute_test_suite",
            target_type="test_execution",
            target_id=execution.execution_id,
            detail=(
                f"执行套件 {suite.suite_id} [{request.scope.value}] -> "
                f"{overall_status.value} (通过 {passed_cnt}/{len(items)})"
            ),
        )
        self.db.commit()
        self.db.refresh(execution)
        return execution

    def list_executions(
        self, project_id: str, suite_id: str | None = None
    ) -> list[TestExecutionORM]:
        self._ensure_project(project_id)
        stmt = select(TestExecutionORM).where(TestExecutionORM.project_id == project_id)
        if suite_id:
            stmt = stmt.where(TestExecutionORM.suite_id == suite_id)
        stmt = stmt.order_by(TestExecutionORM.created_at.desc())
        return list(self.db.scalars(stmt).all())

    def get_execution(self, project_id: str, execution_id: str) -> TestExecutionORM:
        execution = self.db.scalar(
            select(TestExecutionORM).where(
                TestExecutionORM.project_id == project_id,
                TestExecutionORM.execution_id == execution_id,
            )
        )
        if execution is None:
            raise NotFoundError(f"测试执行记录不存在: {execution_id}")
        return execution

    def to_read_schema(self, execution: TestExecutionORM) -> TestExecutionRead:
        """Build full reverse-traceable execution result (Exec -> Suite -> Case -> TP -> Req)."""
        suite = self.db.get(TestSuiteORM, execution.suite_id)
        suite_name = suite.name if suite else execution.suite_id

        case_ids = {item.case_id for item in execution.items if item.case_id}
        req_ids = {item.requirement_id for item in execution.items if item.requirement_id}

        case_map = (
            {
                c.case_id: c
                for c in self.db.scalars(
                    select(TestCaseORM).where(TestCaseORM.case_id.in_(case_ids))
                ).all()
            }
            if case_ids
            else {}
        )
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

        read_items: list[TestExecutionItemRead] = []
        for item in execution.items:
            tc = case_map.get(item.case_id) if item.case_id else None
            req_id = item.requirement_id or (tc.requirement_id if tc else None)
            tp_id = item.test_point_id or (tc.test_point_id if tc else None)
            req = req_map.get(req_id) if req_id else None
            read_item = TestExecutionItemRead(
                id=item.id,
                execution_id=item.execution_id,
                node_id=item.node_id,
                case_id=item.case_id,
                requirement_id=req_id,
                test_point_id=tp_id,
                module=item.module,
                status=ExecutionStatus(item.status),
                duration_ms=item.duration_ms,
                failure_assertion=item.failure_assertion,
                error_message=item.error_message,
                traceback=item.traceback,
                trace=ExecutionItemTrace(
                    suite_id=execution.suite_id,
                    suite_name=suite_name,
                    case_id=item.case_id,
                    case_title=tc.title if tc else None,
                    test_point_id=tp_id,
                    requirement_id=req_id,
                    requirement_title=req.title if req else None,
                ),
            )
            read_items.append(read_item)

        return TestExecutionRead(
            execution_id=execution.execution_id,
            project_id=execution.project_id,
            suite_id=execution.suite_id,
            scope=ExecutionScope(execution.scope),
            scope_filter=execution.scope_filter,
            status=ExecutionStatus(execution.status),
            total_count=execution.total_count,
            passed_count=execution.passed_count,
            failed_count=execution.failed_count,
            error_count=execution.error_count,
            skipped_count=execution.skipped_count,
            duration_ms=execution.duration_ms,
            stdout=execution.stdout,
            stderr=execution.stderr,
            items=read_items,
            created_at=execution.created_at,
        )
