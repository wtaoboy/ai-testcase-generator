"""v1.1.0 Android Appium / UIAutomator2 execution engine & AI failure analysis service."""

from __future__ import annotations

import contextlib
import difflib
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from ai_testcase_generator.config import Settings, get_settings
from ai_testcase_generator.domain.enums import (
    AndroidExecutionMode,
    AndroidFailureCategory,
    AndroidFramework,
    AndroidStabilityType,
    ExecutionStatus,
    RiskLevel,
    SuiteReviewStatus,
)
from ai_testcase_generator.domain.schemas import (
    AndroidExecuteRequest,
    AndroidExecutionStepResult,
    AndroidFailureAnalysisRequest,
    AndroidFailureAnalysisResult,
    AndroidStabilityIssue,
)
from ai_testcase_generator.infrastructure.adb_client import AdbClient, AdbError
from ai_testcase_generator.infrastructure.ai_provider import (
    AIModelProvider,
    create_ai_provider,
)
from ai_testcase_generator.infrastructure.database import (
    AndroidExecutionORM,
    AndroidPageSnapshotORM,
    AndroidScriptORM,
    ProjectORM,
)
from ai_testcase_generator.services.android_log_service import AndroidLogService
from ai_testcase_generator.services.android_page_service import AndroidPageService
from ai_testcase_generator.services.android_ui_service import AndroidUIService
from ai_testcase_generator.services.codegen_service import ValidationError
from ai_testcase_generator.services.project_service import NotFoundError, record_operation

_SENSITIVE_ENV_KEYWORDS = ("API_KEY", "SECRET", "TOKEN", "PASSWORD", "CREDENTIAL")

_APPIUM_LOCATOR_RE = re.compile(
    r"AppiumBy\.(ID|ACCESSIBILITY_ID|XPATH|ANDROID_UIAUTOMATOR)\s*,\s*['\"]([^'\"]+)['\"]"
)
_U2_ID_RE = re.compile(r"resourceId\s*=\s*['\"]([^'\"]+)['\"]")
_U2_DESC_RE = re.compile(r"description\s*=\s*['\"]([^'\"]+)['\"]")
_U2_TEXT_RE = re.compile(r"text\s*=\s*['\"]([^'\"]+)['\"]")


class AndroidExecutionService:
    """Executes Android UI automation scripts (Dry-Run / Appium / U2) with AI diagnosis."""

    def __init__(
        self,
        db: Session,
        settings: Settings | None = None,
        provider: AIModelProvider | None = None,
        adb_client: AdbClient | None = None,
    ) -> None:
        self.db = db
        self.settings = settings or get_settings()
        self.provider = provider or create_ai_provider(self.settings)
        self.adb = adb_client or AdbClient(adb_path=self.settings.adb_path)

    def _ensure_project(self, project_id: str) -> ProjectORM:
        project = self.db.get(ProjectORM, project_id)
        if project is None:
            raise NotFoundError(f"项目不存在: {project_id}")
        return project

    def _get_script(self, project_id: str, script_id: str) -> AndroidScriptORM:
        script = self.db.scalar(
            select(AndroidScriptORM).where(
                AndroidScriptORM.project_id == project_id,
                AndroidScriptORM.script_id == script_id,
            )
        )
        if script is None:
            raise NotFoundError(f"Android 自动化脚本不存在: {script_id}")
        return script

    @staticmethod
    def _extract_script_locators(code: str) -> list[tuple[str, str]]:
        locators: list[tuple[str, str]] = []
        for kind, val in _APPIUM_LOCATOR_RE.findall(code):
            locators.append((kind.lower(), val))
        for val in _U2_ID_RE.findall(code):
            locators.append(("id", val))
        for val in _U2_DESC_RE.findall(code):
            locators.append(("accessibility_id", val))
        for val in _U2_TEXT_RE.findall(code):
            locators.append(("text", val))
        # Deduplicate preserving order
        return list(dict.fromkeys(locators))

    @staticmethod
    def _check_locators_against_page(
        script_locators: list[tuple[str, str]],
        page: AndroidPageSnapshotORM | None,
    ) -> list[str]:
        if page is None or not script_locators:
            return []
        elements = page.elements or []
        known_ids = {str(e.get("resource_id") or "") for e in elements if e.get("resource_id")}
        known_descs = {
            str(e.get("content_desc") or "") for e in elements if e.get("content_desc")
        }
        known_texts = {str(e.get("text") or "") for e in elements if e.get("text")}
        known_xpaths = {str(e.get("xpath") or "") for e in elements if e.get("xpath")}

        missing: list[str] = []
        for kind, val in script_locators:
            if kind == "id" and val not in known_ids:
                missing.append(f"id={val}")
            elif kind == "accessibility_id" and val not in known_descs:
                missing.append(f"accessibility_id={val}")
            elif kind == "text" and val not in known_texts:
                missing.append(f"text={val}")
            elif kind == "xpath":
                if val.startswith('//*[@text="') and val.endswith('"]'):
                    inner_text = val[len('//*[@text="') : -2]
                    if inner_text not in known_texts:
                        missing.append(f"xpath({val})")
                elif val not in known_xpaths and not any(
                    v and v in val for v in (known_ids | known_descs | known_texts)
                ):
                    missing.append(f"xpath={val}")
        return missing

    @staticmethod
    def _build_sanitized_env(
        work_dir: Path,
        device_serial: str,
        appium_server_url: str,
        package_name: str,
        activity_name: str,
    ) -> dict[str, str]:
        env: dict[str, str] = {}
        for key, value in os.environ.items():
            upper_key = key.upper()
            if any(secret in upper_key for secret in _SENSITIVE_ENV_KEYWORDS):
                continue
            env[key] = value
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["TMP"] = str(work_dir)
        env["TEMP"] = str(work_dir)
        if device_serial:
            env["ANDROID_UDID"] = device_serial
        if appium_server_url:
            env["APPIUM_SERVER_URL"] = appium_server_url
        if package_name:
            env["APP_PACKAGE"] = package_name
        if activity_name:
            env["APP_ACTIVITY"] = activity_name
        return env

    @staticmethod
    def _parse_junit_results(xml_path: Path) -> list[AndroidExecutionStepResult]:
        if not xml_path.exists():
            return []
        tree = ET.parse(xml_path)
        root = tree.getroot()
        results: list[AndroidExecutionStepResult] = []
        for tc in root.iter("testcase"):
            name = tc.attrib.get("name", "unknown")
            classname = tc.attrib.get("classname", "test_android")
            dur = int(float(tc.attrib.get("time", "0")) * 1000)
            failure = tc.find("failure")
            error = tc.find("error")
            skipped = tc.find("skipped")
            if failure is not None:
                results.append(
                    AndroidExecutionStepResult(
                        node_id=f"{classname}::{name}",
                        status=ExecutionStatus.FAILED,
                        duration_ms=dur,
                        error_message=(failure.attrib.get("message") or "").strip(),
                        traceback=(failure.text or "").strip(),
                    )
                )
            elif error is not None:
                results.append(
                    AndroidExecutionStepResult(
                        node_id=f"{classname}::{name}",
                        status=ExecutionStatus.ERROR,
                        duration_ms=dur,
                        error_message=(error.attrib.get("message") or "").strip(),
                        traceback=(error.text or "").strip(),
                    )
                )
            elif skipped is not None:
                results.append(
                    AndroidExecutionStepResult(
                        node_id=f"{classname}::{name}",
                        status=ExecutionStatus.SKIPPED,
                        duration_ms=dur,
                    )
                )
            else:
                results.append(
                    AndroidExecutionStepResult(
                        node_id=f"{classname}::{name}",
                        status=ExecutionStatus.PASSED,
                        duration_ms=dur,
                    )
                )
        return results

    def execute_script(
        self,
        project_id: str,
        script_id: str,
        payload: AndroidExecuteRequest,
    ) -> AndroidExecutionORM:
        self._ensure_project(project_id)
        script = self._get_script(project_id, script_id)
        fw = AndroidFramework(script.framework)

        syn_ok, stat_ok, stat_findings, sec_ok, sec_findings = (
            AndroidUIService.validate_android_script(script.code, fw)
        )
        if not syn_ok or not sec_ok:
            raise ValidationError(
                "Android 脚本未通过语法或安全门禁校验："
                + "；".join(sec_findings or stat_findings)
            )
        if (
            payload.mode != AndroidExecutionMode.DRY_RUN
            and script.review_status != SuiteReviewStatus.APPROVED.value
        ):
            raise ValidationError("真机/模拟器执行前必须先人工审核通过（Approved）该自动化脚本")

        page = self.db.get(AndroidPageSnapshotORM, script.page_id)
        started = time.perf_counter()
        step_results: list[AndroidExecutionStepResult] = []
        stdout = ""
        stderr = ""
        logcat_snippet = payload.logcat_override.strip()

        if payload.mode == AndroidExecutionMode.DRY_RUN:
            # 1) Syntax & Security Gate
            step_results.append(
                AndroidExecutionStepResult(
                    node_id=f"{script.script_id}::gate_syntax_and_security",
                    status=ExecutionStatus.PASSED,
                    duration_ms=5,
                )
            )
            # 2) Static Quality Gate
            step_results.append(
                AndroidExecutionStepResult(
                    node_id=f"{script.script_id}::gate_static_quality",
                    status=ExecutionStatus.PASSED if stat_ok else ExecutionStatus.FAILED,
                    duration_ms=5,
                    error_message="；".join(stat_findings) if not stat_ok else "",
                )
            )
            # 3) Locator Consistency vs Page Hierarchy XML
            script_locators = self._extract_script_locators(script.code)
            missing_locators = self._check_locators_against_page(script_locators, page)
            if missing_locators:
                step_results.append(
                    AndroidExecutionStepResult(
                        node_id=f"{script.script_id}::locator_consistency_check",
                        status=ExecutionStatus.FAILED,
                        duration_ms=10,
                        error_message=(
                            "NoSuchElementException (Dry-Run 预检): "
                            "以下脚本定位符在当前页面 XML 中不存在 -> "
                            + ", ".join(missing_locators)
                        ),
                        missing_locators=missing_locators,
                    )
                )
            else:
                step_results.append(
                    AndroidExecutionStepResult(
                        node_id=f"{script.script_id}::locator_consistency_check",
                        status=ExecutionStatus.PASSED,
                        duration_ms=10,
                    )
                )

            stdout = (
                f"[Android Dry-Run] 框架={script.framework} | "
                f"检测到 {len(script_locators)} 个定位符 | "
                f"缺失定位符 {len(missing_locators)} 个"
            )
        else:
            # Real Appium or UIAutomator2 isolated pytest execution
            required_pkg = (
                "appium" if payload.mode == AndroidExecutionMode.APPIUM else "uiautomator2"
            )
            sdk_ok = importlib.util.find_spec(required_pkg) is not None
            appium_url = (
                payload.appium_server_url.strip() or self.settings.appium_server_url
            ).rstrip("/")

            env_errors: list[str] = []
            if not sdk_ok:
                install_hint = (
                    "Appium-Python-Client" if required_pkg == "appium" else "uiautomator2"
                )
                env_errors.append(
                    f"环境缺少 Python 依赖 `{required_pkg}`，"
                    f"请先执行 `pip install {install_hint}`。"
                )
            if payload.mode == AndroidExecutionMode.APPIUM:
                try:
                    resp = httpx.get(f"{appium_url}/status", timeout=2.0)
                    if resp.status_code != 200:
                        env_errors.append(
                            f"Appium Server ({appium_url}) 状态异常: HTTP {resp.status_code}"
                        )
                except Exception as exc:
                    env_errors.append(
                        f"无法连接 Appium Server ({appium_url}): {exc}。请先启动 `appium` 服务。"
                    )

            if env_errors:
                stderr = "\n".join(env_errors)
                step_results.append(
                    AndroidExecutionStepResult(
                        node_id=f"{script.script_id}::environment_preflight",
                        status=ExecutionStatus.ERROR,
                        duration_ms=15,
                        error_message=stderr,
                    )
                )
            else:
                with tempfile.TemporaryDirectory(
                    prefix="atg_android_", dir=self.settings.execution_dir
                ) as tmp_dir:
                    work = Path(tmp_dir)
                    test_file = work / "test_android_suite.py"
                    junit_file = work / "junit.xml"
                    test_file.write_text(script.code, encoding="utf-8")

                    env = self._build_sanitized_env(
                        work_dir=work,
                        device_serial=payload.device_serial.strip(),
                        appium_server_url=appium_url,
                        package_name=script.package_name,
                        activity_name=script.activity_name,
                    )
                    cmd = [
                        sys.executable,
                        "-m",
                        "pytest",
                        str(test_file),
                        "-q",
                        f"--junitxml={junit_file}",
                        "-o",
                        "addopts=",
                    ]
                    try:
                        proc = subprocess.run(
                            cmd,
                            cwd=work,
                            env=env,
                            capture_output=True,
                            text=True,
                            encoding="utf-8",
                            errors="replace",
                            timeout=payload.timeout_seconds,
                        )
                        stdout = proc.stdout or ""
                        stderr = proc.stderr or ""
                        step_results = self._parse_junit_results(junit_file)
                        if not step_results and proc.returncode != 0:
                            step_results.append(
                                AndroidExecutionStepResult(
                                    node_id=f"{script.script_id}::pytest_runner",
                                    status=ExecutionStatus.ERROR,
                                    duration_ms=0,
                                    error_message=(stderr or stdout)[:1000],
                                )
                            )
                    except subprocess.TimeoutExpired:
                        stderr = f"Android 自动化脚本执行超过超时阈值 {payload.timeout_seconds}s"
                        step_results.append(
                            AndroidExecutionStepResult(
                                node_id=f"{script.script_id}::timeout",
                                status=ExecutionStatus.TIMEOUT,
                                duration_ms=payload.timeout_seconds * 1000,
                                error_message=stderr,
                            )
                        )

            # Optional post-execution logcat pull from real device
            if (
                payload.collect_logcat
                and not logcat_snippet
                and payload.device_serial.strip()
                and self.adb.is_available()
            ):
                with contextlib.suppress(AdbError):
                    logcat_snippet = self.adb.capture_logcat(
                        payload.device_serial.strip(),
                        max_lines=300,
                        package_filter=script.package_name,
                    )

        duration_ms = max(1, int((time.perf_counter() - started) * 1000))
        passed = sum(1 for r in step_results if r.status == ExecutionStatus.PASSED)
        failed = sum(1 for r in step_results if r.status == ExecutionStatus.FAILED)
        errors = sum(
            1 for r in step_results if r.status in {ExecutionStatus.ERROR, ExecutionStatus.TIMEOUT}
        )
        total = len(step_results)

        if any(r.status == ExecutionStatus.TIMEOUT for r in step_results):
            overall = ExecutionStatus.TIMEOUT
        elif errors > 0:
            overall = ExecutionStatus.ERROR
        elif failed > 0:
            overall = ExecutionStatus.FAILED
        else:
            overall = ExecutionStatus.PASSED

        # Correlate Logcat Crash / ANR if logcat was collected or supplied
        crash_count = 0
        anr_count = 0
        if logcat_snippet:
            log_res = AndroidLogService.analyze_logcat_text(logcat_snippet)
            crash_count = int(log_res["crash_count"])
            anr_count = int(log_res["anr_count"])

        execution = AndroidExecutionORM(
            project_id=project_id,
            script_id=script.script_id,
            device_serial=payload.device_serial.strip(),
            framework=script.framework,
            mode=payload.mode.value,
            status=overall.value,
            total_count=total,
            passed_count=passed,
            failed_count=failed,
            error_count=errors,
            duration_ms=duration_ms,
            stdout=stdout[:20000],
            stderr=stderr[:20000],
            logcat_snippet=logcat_snippet[:30000],
            crash_count=crash_count,
            anr_count=anr_count,
            step_results=[r.model_dump(mode="json") for r in step_results],
            ai_analysis=None,
        )
        self.db.add(execution)
        self.db.flush()
        record_operation(
            self.db,
            project_id,
            action="execute_android_script",
            target_type="android_execution",
            target_id=execution.execution_id,
            detail=(
                f"执行 Android 脚本 {script.script_id} ({payload.mode.value}) -> "
                f"{overall.value} ({passed}/{total})"
            ),
        )
        self.db.commit()
        self.db.refresh(execution)
        return execution

    def list_executions(self, project_id: str) -> list[AndroidExecutionORM]:
        self._ensure_project(project_id)
        return list(
            self.db.scalars(
                select(AndroidExecutionORM)
                .where(AndroidExecutionORM.project_id == project_id)
                .order_by(AndroidExecutionORM.created_at.desc())
            ).all()
        )

    def get_execution(self, project_id: str, execution_id: str) -> AndroidExecutionORM:
        self._ensure_project(project_id)
        execution = self.db.scalar(
            select(AndroidExecutionORM).where(
                AndroidExecutionORM.project_id == project_id,
                AndroidExecutionORM.execution_id == execution_id,
            )
        )
        if execution is None:
            raise NotFoundError(f"Android 执行记录不存在: {execution_id}")
        return execution

    # ==================== AI Android Automation Failure Analysis ====================

    @staticmethod
    def _suggest_locator_fixes(
        error_text: str,
        page_elements: list[dict[str, Any]],
    ) -> list[str]:
        if not page_elements:
            return []
        known_ids = [str(e.get("resource_id") or "") for e in page_elements if e.get("resource_id")]
        known_texts = [str(e.get("text") or "") for e in page_elements if e.get("text")]
        diagnostics: list[str] = []

        missing_ids = re.findall(r"(?:id=|resourceId=['\"])([A-Za-z0-9_.:/\-]+)", error_text)
        for bad_id in dict.fromkeys(missing_ids):
            if bad_id in known_ids:
                continue
            matches = difflib.get_close_matches(bad_id, known_ids, n=2, cutoff=0.45)
            if matches:
                diagnostics.append(
                    f"定位符 `{bad_id}` 在当前页面 XML 中缺失；"
                    f"最相近的现存 resource-id 为：{', '.join(matches)}"
                )
            else:
                diagnostics.append(
                    f"定位符 `{bad_id}` 在当前页面 XML 中不存在，"
                    "可能页面未跳转成功或控件 ID 已重构。"
                )

        if not diagnostics and (
            "nosuchelement" in error_text.lower() or "locator" in error_text.lower()
        ):
            preview_ids = ", ".join(known_ids[:4]) or ", ".join(known_texts[:4])
            diagnostics.append(f"当前页面可见的关键定位参考：{preview_ids or '无可用 resource-id'}")
        return diagnostics

    def analyze_failure(
        self,
        project_id: str,
        payload: AndroidFailureAnalysisRequest,
    ) -> AndroidFailureAnalysisResult:
        self._ensure_project(project_id)
        execution: AndroidExecutionORM | None = None
        script: AndroidScriptORM | None = None
        page: AndroidPageSnapshotORM | None = None

        error_parts: list[str] = []
        if payload.error_log.strip():
            error_parts.append(payload.error_log.strip())

        logcat_text = payload.logcat_content.strip()
        page_xml = payload.page_xml.strip()

        if payload.execution_id:
            execution = self.get_execution(project_id, payload.execution_id)
            script = self.db.get(AndroidScriptORM, execution.script_id)
            if script:
                page = self.db.get(AndroidPageSnapshotORM, script.page_id)
            for sr in execution.step_results or []:
                if sr.get("status") != ExecutionStatus.PASSED.value:
                    msg = str(sr.get("error_message") or "")
                    tb = str(sr.get("traceback") or "")
                    if msg or tb:
                        error_parts.append(f"[{sr.get('node_id')}] {msg}\n{tb}".strip())
            if execution.stderr:
                error_parts.append(execution.stderr)
            if not logcat_text and execution.logcat_snippet:
                logcat_text = execution.logcat_snippet

        if payload.script_id and script is None:
            script = self.db.get(AndroidScriptORM, payload.script_id)
        if payload.page_id:
            page = self.db.get(AndroidPageSnapshotORM, payload.page_id)

        page_elements: list[dict[str, Any]] = []
        if page_xml:
            try:
                _, _, parsed_elems, _, _ = AndroidPageService.parse_hierarchy_xml(page_xml)
                page_elements = [e.model_dump(mode="json") for e in parsed_elems]
            except ValidationError:
                page_elements = []
        elif page is not None:
            page_elements = list(page.elements or [])
            page_xml = page.xml_content

        combined_error = "\n".join(error_parts).strip()
        stability_issues: list[AndroidStabilityIssue] = []
        network_errors: list[str] = []
        permission_errors: list[str] = []
        if logcat_text:
            log_info = AndroidLogService.analyze_logcat_text(logcat_text)
            stability_issues = list(log_info["stability_issues"])
            network_errors = list(log_info["network_errors"])
            permission_errors = list(log_info["permission_errors"])

        locator_diags = self._suggest_locator_fixes(combined_error, page_elements)
        lower_err = combined_error.lower()
        lower_xml = page_xml.lower()

        # Deterministic multi-signal root cause classification
        crashes = [
            s
            for s in stability_issues
            if s.issue_type in {AndroidStabilityType.JAVA_CRASH, AndroidStabilityType.NATIVE_CRASH}
        ]
        anrs = [s for s in stability_issues if s.issue_type == AndroidStabilityType.ANR]

        evidence: list[str] = []
        if crashes:
            top = crashes[0]
            category = AndroidFailureCategory.APP_CRASH
            severity = RiskLevel.HIGH
            confidence = 0.96
            root_cause = (
                f"应用在自动化执行期间发生 {top.issue_type.value}（{top.exception_or_signal}），"
                f"导致 UI 会话中断或目标页面消失。"
            )
            evidence.extend(
                [
                    f"Logcat 捕获崩溃指纹 {top.fingerprint}: {top.exception_or_signal}",
                    f"崩溃顶层业务堆栈: {top.top_frame or '详见堆栈日志'}",
                ]
            )
            business_impact = (
                f"进程 {top.process_name or '被测应用'} 闪退，严重阻断用户核心路径，"
                "属于高优先级产品缺陷。"
            )
            script_fixes = [
                "禁止修改或放宽测试断言来绕过崩溃！请先保留失败现场与 Logcat 作为缺陷证据。",
                "可在 pytest teardown 中增加崩溃后自动重启应用以保证后续独立用例继续执行。",
            ]
            dev_fixes = [top.suggestion]
        elif anrs:
            top = anrs[0]
            category = AndroidFailureCategory.APP_ANR
            severity = RiskLevel.HIGH
            confidence = 0.94
            root_cause = f"应用发生 ANR 无响应（{top.reason}），导致自动化等待控件超时失败。"
            evidence.append(f"Logcat 捕获 ANR 指纹 {top.fingerprint}: {top.reason}")
            if top.top_frame:
                evidence.append(f"主线程阻塞帧: {top.top_frame}")
            business_impact = (
                "主线程卡死超过系统阈值（5s/10s），导致用户交互无响应并弹出系统 ANR 对话框。"
            )
            script_fixes = [
                "保持失败状态并归档 ANR traces 与执行录像，勿通过盲目调大超时掩盖卡顿。"
            ]
            dev_fixes = [top.suggestion]
        elif (
            "permissioncontroller" in lower_xml
            or "permission denial" in lower_err
            or permission_errors
        ):
            category = AndroidFailureCategory.PERMISSION_OR_POPUP
            severity = RiskLevel.MEDIUM
            confidence = 0.88
            root_cause = (
                "系统权限弹窗或权限拒绝拦截了当前页面操作，导致预期业务控件被遮挡或无法访问。"
            )
            evidence.extend(permission_errors[:3] or ["页面 XML 或错误日志包含系统权限弹窗特征"])
            business_impact = "自动化测试在冷启动或首次授权场景下不稳定，需确认权限引导流程。"
            script_fixes = [
                "在用例前置步骤通过 `adb shell pm grant <pkg> <permission>` 预授予权限，"
                "或在 Appium Options 中开启 `autoGrantPermissions=True`。",
                "补充通用弹窗处理器（Popup Watcher）识别并关闭系统权限/升级弹窗。",
            ]
            dev_fixes = ["核对运行时权限申请时机与拒绝后的降级提示是否符合设计规范。"]
        elif any(
            k in lower_err
            for k in (
                "无法连接 appium",
                "缺少 python 依赖",
                "未检测到 adb",
                "device offline",
                "unauthorized",
                "connection refused",
                "sessionnotcreatedexception",
            )
        ):
            category = AndroidFailureCategory.ENVIRONMENT_ERROR
            severity = RiskLevel.MEDIUM
            confidence = 0.92
            root_cause = (
                "Android 自动化执行环境或设备连接异常"
                "（ADB 离线、Appium Server 未启动或驱动依赖未安装）。"
            )
            evidence.append(combined_error[:240] or "环境预检失败")
            business_impact = "属于测试基础设施环境问题，尚未触及被测应用本身逻辑。"
            script_fixes = [
                "确认 `adb devices` 显示设备状态为 `device`（非 offline / unauthorized）。",
                "确认已启动 Appium Server (`appium --port 4723`) "
                "并安装 `Appium-Python-Client` / `uiautomator2`。",
            ]
            dev_fixes = ["无需开发介入，测试环境恢复后重新执行即可。"]
        elif any(
            k in lower_err
            for k in ("nosuchelement", "unable to locate", "missing_locators", "定位符", "xpath")
        ):
            category = AndroidFailureCategory.LOCATOR_NOT_FOUND
            severity = RiskLevel.MEDIUM
            confidence = 0.90
            root_cause = (
                "页面控件定位失败：脚本使用的 resource-id / content-desc / xpath "
                "与当前页面 UI 层级结构不匹配。"
            )
            evidence.extend(locator_diags[:3] or [combined_error[:220]])
            business_impact = "自动化脚本与最新版本 UI 布局脱节，或前置跳转步骤未能进入目标页面。"
            script_fixes = [
                "根据下方定位器诊断建议更新为页面中真实存在且稳定的 "
                "`resource-id` 或 `accessibility_id`。",
                "操作前增加显式等待 `WebDriverWait` / `.wait(timeout=10.0)` 确保页面渲染完成。",
            ]
            dev_fixes = [
                "若页面改版导致 ID 变更，建议开发保持核心控件 `resource-id` "
                "向后兼容或同步通知测试更新。"
            ]
        elif "timeout" in lower_err or "超时" in lower_err or network_errors:
            category = AndroidFailureCategory.TIMEOUT_WAIT
            severity = RiskLevel.MEDIUM
            confidence = 0.85
            root_cause = (
                "显式等待超时或接口响应缓慢导致页面未在限定时间内渲染预期状态。"
                if not network_errors
                else "后端接口超时/5xx 异常导致页面一直处于加载态，最终触发 UI 自动化等待超时。"
            )
            evidence.extend(network_errors[:3] or [combined_error[:220]])
            business_impact = "核心页面加载性能下降或测试环境后端服务抖动，直接影响回归稳定性。"
            script_fixes = [
                "为慢接口页面配置合理的显式等待超时，并在失败时自动抓取页面 XML 与网络日志。"
            ]
            dev_fixes = [
                "排查对应接口 5xx / SocketTimeout 原因，补充弱网/超时态的明确前端提示。"
            ]
        elif "assertionerror" in lower_err or "assert " in lower_err:
            category = AndroidFailureCategory.ASSERTION_MISMATCH
            severity = RiskLevel.HIGH
            confidence = 0.86
            root_cause = (
                "UI 业务断言失败：页面实际展示文本/状态与预期结果不符，"
                "疑似应用功能缺陷或文案需求变更。"
            )
            evidence.append(combined_error[:240])
            business_impact = "直接影响核心功能验收标准，需立即核对最新需求文档确认是否为产品 Bug。"
            script_fixes = [
                "严禁为了通过而删除断言！仅在确认业务文案或规则已正式变更后更新预期值。"
            ]
            dev_fixes = ["对比失败截图与接口返回数据，定位前端状态绑定或后端返回值偏差。"]
        else:
            category = AndroidFailureCategory.UNKNOWN
            severity = RiskLevel.LOW if not combined_error else RiskLevel.MEDIUM
            confidence = 0.65
            root_cause = (
                f"执行出现未归类异常：{combined_error[:200]}"
                if combined_error
                else "未提供明显报错信息，建议结合完整 Logcat 与页面 XML 进一步排查。"
            )
            evidence.append(combined_error[:200] or "暂无明确错误堆栈")
            business_impact = "需结合执行录像、截图和完整设备日志确认具体影响面。"
            script_fixes = ["开启失败自动截图与 Logcat 采集，补充更清晰的步骤断言提示。"]
            dev_fixes = ["待补充完整日志和复现步骤后评估是否涉及代码缺陷。"]

        provider_used = "local-rule-engine"

        # Optional LLM deep synthesis when external provider is enabled
        sys_prompt = (
            "你是资深 Android 自动化测试与稳定性诊断专家。"
            "请结合错误日志、页面控件、Logcat 崩溃/ANR 分析失败根因，返回 JSON: "
            '{"root_cause":"","business_impact":"",'
            '"script_fix_suggestions":[""],"dev_handoff_suggestions":[""]}。'
            "严禁建议删除业务断言来掩盖产品缺陷。"
        )
        llm_in = json.dumps(
            {
                "category_hint": category.value,
                "error_log": combined_error[:2500],
                "locator_diagnostics": locator_diags[:5],
                "stability_issues": [s.model_dump(mode="json") for s in stability_issues[:3]],
                "network_errors": network_errors[:5],
            },
            ensure_ascii=False,
        )
        llm_res = self.provider.complete_json(sys_prompt, llm_in)
        if llm_res and llm_res.get("root_cause"):
            root_cause = str(llm_res["root_cause"])
            if llm_res.get("business_impact"):
                business_impact = str(llm_res["business_impact"])
            if isinstance(llm_res.get("script_fix_suggestions"), list) and llm_res[
                "script_fix_suggestions"
            ]:
                script_fixes = [str(x) for x in llm_res["script_fix_suggestions"] if x]
            if isinstance(llm_res.get("dev_handoff_suggestions"), list) and llm_res[
                "dev_handoff_suggestions"
            ]:
                dev_fixes = [str(x) for x in llm_res["dev_handoff_suggestions"] if x]
            provider_used = self.provider.provider_name

        analysis = AndroidFailureAnalysisResult(
            execution_id=payload.execution_id,
            category=category,
            severity=severity,
            confidence=confidence,
            root_cause=root_cause,
            evidence=evidence,
            business_impact=business_impact,
            locator_diagnostics=locator_diags,
            crash_anr_findings=stability_issues,
            script_fix_suggestions=script_fixes,
            dev_handoff_suggestions=dev_fixes,
            provider_used=provider_used,
        )

        if execution is not None:
            execution.ai_analysis = analysis.model_dump(mode="json")
            record_operation(
                self.db,
                project_id,
                action="analyze_android_failure",
                target_type="android_execution",
                target_id=execution.execution_id,
                detail=f"AI 诊断 Android 失败根因: {category.value} ({provider_used})",
            )
            self.db.commit()

        return analysis
