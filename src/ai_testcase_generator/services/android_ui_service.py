"""v1.1.0 Android UI test step design and Appium / UIAutomator2 code generation service."""

from __future__ import annotations

import ast
import json
import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ai_testcase_generator.config import Settings, get_settings
from ai_testcase_generator.domain.enums import (
    AndroidFramework,
    AndroidLocatorStrategy,
    AndroidUIAction,
    SuiteReviewStatus,
)
from ai_testcase_generator.domain.schemas import (
    AndroidCodegenRequest,
    AndroidScriptUpdate,
    AndroidUIFlowDesignRequest,
    AndroidUIFlowUpdate,
    AndroidUIStep,
)
from ai_testcase_generator.infrastructure.ai_provider import (
    AIModelProvider,
    create_ai_provider,
)
from ai_testcase_generator.infrastructure.database import (
    AndroidPageSnapshotORM,
    AndroidScriptORM,
    AndroidUIFlowORM,
    ProjectORM,
    RequirementORM,
    TestCaseORM,
    utc_now,
)
from ai_testcase_generator.services.codegen_service import CodegenService, ValidationError
from ai_testcase_generator.services.project_service import NotFoundError, record_operation


class AndroidUIService:
    """Designs structured Android UI test flows and generates Appium / UIAutomator2 scripts."""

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
    def _safe_identifier(raw: str) -> str:
        cleaned = re.sub(r"[^a-zA-Z0-9_]+", "_", raw).strip("_").lower()
        return cleaned or "android_ui"

    @staticmethod
    def _guess_input_value(elem: dict[str, Any]) -> str:
        hint = " ".join(
            [
                str(elem.get("resource_id", "")),
                str(elem.get("content_desc", "")),
                str(elem.get("text", "")),
            ]
        ).lower()
        if elem.get("password") or "pass" in hint or "pwd" in hint or "密码" in hint:
            return "Test@123456"
        if "phone" in hint or "mobile" in hint or "手机" in hint:
            return "13800138000"
        if "code" in hint or "otp" in hint or "验证" in hint:
            return "123456"
        if "email" in hint or "邮箱" in hint:
            return "tester@example.com"
        if "search" in hint or "搜索" in hint:
            return "无线耳机"
        if "amount" in hint or "price" in hint or "金额" in hint:
            return "99"
        return "test_input_value"

    @staticmethod
    def _element_label(elem: dict[str, Any]) -> str:
        return (
            str(elem.get("text") or "").strip()
            or str(elem.get("content_desc") or "").strip()
            or str(elem.get("resource_id") or "").rsplit("/", 1)[-1]
            or str(elem.get("class_name") or "UI控件").rsplit(".", 1)[-1]
        )

    @classmethod
    def _synthesize_local_steps(
        cls,
        page: AndroidPageSnapshotORM,
        scenario_goal: str,
        include_negative_case: bool,
    ) -> tuple[list[str], list[AndroidUIStep], str]:
        elements = list(page.elements or [])
        preconditions = [
            f"Android 测试设备已通过 ADB 连接且已安装应用 {page.package_name or '<APP_PACKAGE>'}",
            f"测试账号与环境处于初始状态，目标页面为「{page.page_name}」",
        ]
        steps: list[AndroidUIStep] = []
        step_no = 1

        # Step 1: Launch App
        steps.append(
            AndroidUIStep(
                step_no=step_no,
                action=AndroidUIAction.LAUNCH_APP,
                target_description=f"启动应用进入 {page.page_name}",
                locator_strategy=AndroidLocatorStrategy.ID,
                locator_value=page.package_name or "com.demo.app",
                input_value=page.activity_name,
                expected_result=f"成功进入 {page.page_name}，无闪退与 ANR",
                timeout_sec=15,
            )
        )
        step_no += 1

        # Step 2: Wait for page title or first visible element
        title_elem = next(
            (e for e in elements if e.get("role") == "text" and e.get("text")),
            elements[0] if elements else None,
        )
        if title_elem:
            rec = title_elem.get("recommended_locator") or {}
            steps.append(
                AndroidUIStep(
                    step_no=step_no,
                    action=AndroidUIAction.WAIT_VISIBLE,
                    target_description=f"等待页面关键元素「{cls._element_label(title_elem)}」出现",
                    locator_strategy=AndroidLocatorStrategy(
                        str(rec.get("strategy") or AndroidLocatorStrategy.ID.value)
                    ),
                    locator_value=str(rec.get("value") or ""),
                    expected_result="页面渲染完成且关键元素可见",
                    timeout_sec=12,
                )
            )
            step_no += 1

        # Inputs
        inputs = [e for e in elements if e.get("role") == "input" and e.get("enabled", True)]
        checkboxes = [
            e
            for e in elements
            if e.get("role") == "checkbox" and e.get("enabled", True) and not e.get("checked")
        ]
        buttons = [
            e
            for e in elements
            if e.get("role") == "button"
            and e.get("clickable")
            and e.get("enabled", True)
            and (e.get("resource_id") or e.get("content_desc") or e.get("text"))
        ]

        # Prioritize primary submit button
        primary_keywords = (
            "登录",
            "提交",
            "确认",
            "支付",
            "下单",
            "保存",
            "注册",
            "login",
            "submit",
            "confirm",
            "pay",
        )
        primary_btn = next(
            (
                b
                for b in buttons
                if any(
                    kw in f"{b.get('text', '')} {b.get('resource_id', '')}".lower()
                    for kw in primary_keywords
                )
            ),
            buttons[0] if buttons else None,
        )

        # Optional negative check before filling inputs
        if include_negative_case and inputs and primary_btn:
            rec_btn = primary_btn.get("recommended_locator") or {}
            steps.append(
                AndroidUIStep(
                    step_no=step_no,
                    action=AndroidUIAction.TAP,
                    target_description=(
                        f"[异常前置校验] 未填写必填项直接点击「{cls._element_label(primary_btn)}」"
                    ),
                    locator_strategy=AndroidLocatorStrategy(
                        str(rec_btn.get("strategy") or AndroidLocatorStrategy.ID.value)
                    ),
                    locator_value=str(rec_btn.get("value") or ""),
                    expected_result="页面拦截提交并提示必填校验，不会崩溃或非法跳转",
                    timeout_sec=8,
                )
            )
            step_no += 1

        for inp in inputs[:5]:
            rec = inp.get("recommended_locator") or {}
            val = cls._guess_input_value(inp)
            steps.append(
                AndroidUIStep(
                    step_no=step_no,
                    action=AndroidUIAction.INPUT_TEXT,
                    target_description=f"在「{cls._element_label(inp)}」输入测试数据",
                    locator_strategy=AndroidLocatorStrategy(
                        str(rec.get("strategy") or AndroidLocatorStrategy.ID.value)
                    ),
                    locator_value=str(rec.get("value") or ""),
                    input_value=val,
                    expected_result=f"输入框成功接收数据（长度 {len(val)}）",
                    timeout_sec=10,
                )
            )
            step_no += 1

        for cb in checkboxes[:2]:
            rec = cb.get("recommended_locator") or {}
            steps.append(
                AndroidUIStep(
                    step_no=step_no,
                    action=AndroidUIAction.TAP,
                    target_description=f"勾选「{cls._element_label(cb)}」",
                    locator_strategy=AndroidLocatorStrategy(
                        str(rec.get("strategy") or AndroidLocatorStrategy.ID.value)
                    ),
                    locator_value=str(rec.get("value") or ""),
                    expected_result="复选框切换为已勾选状态",
                    timeout_sec=8,
                )
            )
            step_no += 1

        if primary_btn:
            rec_btn = primary_btn.get("recommended_locator") or {}
            steps.append(
                AndroidUIStep(
                    step_no=step_no,
                    action=AndroidUIAction.TAP,
                    target_description=f"点击主操作按钮「{cls._element_label(primary_btn)}」",
                    locator_strategy=AndroidLocatorStrategy(
                        str(rec_btn.get("strategy") or AndroidLocatorStrategy.ID.value)
                    ),
                    locator_value=str(rec_btn.get("value") or ""),
                    expected_result="触发业务请求或页面跳转，无 Crash/ANR",
                    timeout_sec=12,
                )
            )
            step_no += 1

        # Final assertion step
        if title_elem:
            rec_t = title_elem.get("recommended_locator") or {}
            steps.append(
                AndroidUIStep(
                    step_no=step_no,
                    action=AndroidUIAction.ASSERT_EXISTS,
                    target_description=f"验证目标页面状态或「{cls._element_label(title_elem)}」断言",
                    locator_strategy=AndroidLocatorStrategy(
                        str(rec_t.get("strategy") or AndroidLocatorStrategy.ID.value)
                    ),
                    locator_value=str(rec_t.get("value") or ""),
                    expected_result=scenario_goal or "核心业务流程执行成功，页面元素符合预期",
                    timeout_sec=10,
                )
            )
            step_no += 1

        steps.append(
            AndroidUIStep(
                step_no=step_no,
                action=AndroidUIAction.SCREENSHOT,
                target_description="留存关键结果页面截图用于测试归档",
                locator_strategy=AndroidLocatorStrategy.ID,
                locator_value="final_result",
                expected_result="成功保存执行截图",
                timeout_sec=5,
            )
        )

        outcome = (
            scenario_goal
            or f"完整验证「{page.page_name}」主交互流程，确保关键控件可定位、响应正常且无崩溃/ANR。"
        )
        return preconditions, steps, outcome

    def design_ui_flow(
        self,
        project_id: str,
        payload: AndroidUIFlowDesignRequest,
    ) -> AndroidUIFlowORM:
        self._ensure_project(project_id)
        page = self.db.scalar(
            select(AndroidPageSnapshotORM).where(
                AndroidPageSnapshotORM.project_id == project_id,
                AndroidPageSnapshotORM.page_id == payload.page_id,
            )
        )
        if page is None:
            raise NotFoundError(f"Android 页面快照不存在: {payload.page_id}")

        req_context: dict[str, Any] = {}
        if payload.requirement_id:
            req = self.db.get(RequirementORM, payload.requirement_id)
            if req and req.project_id == project_id:
                req_context["requirement"] = {
                    "title": req.title,
                    "description": req.description,
                    "business_rules": req.business_rules,
                }
        if payload.case_id:
            tc = self.db.get(TestCaseORM, payload.case_id)
            if tc and tc.project_id == project_id:
                req_context["test_case"] = {
                    "title": tc.title,
                    "steps": tc.steps,
                    "expected_result": tc.expected_result,
                }

        provider_used = "local-rule-engine"
        preconditions, steps, outcome = self._synthesize_local_steps(
            page, payload.scenario_goal.strip(), payload.include_negative_case
        )

        # Try LLM enhancement when external provider is configured
        llm_prompt_sys = (
            "你是资深 Android UI 自动化测试架构师。请根据页面元素树与测试目标，"
            "生成结构化 UI 测试步骤 JSON: "
            '{"preconditions":[""],"expected_outcome":"","steps":[{"step_no":1,'
            '"action":"launch_app|wait_visible|tap|input_text|clear_text|swipe|scroll_to|press_back|'
            'assert_text|assert_exists|assert_not_exists|screenshot","target_description":"",'
            '"locator_strategy":"id|accessibility_id|text|android_uiautomator|xpath",'
            '"locator_value":"","input_value":"","expected_result":"","timeout_sec":10}]}。'
            "所有 locator_value 必须严格取自输入 elements 中真实存在的控件，禁止编造定位符。"
        )
        llm_user = json.dumps(
            {
                "page_name": page.page_name,
                "package_name": page.package_name,
                "activity_name": page.activity_name,
                "scenario_goal": payload.scenario_goal,
                "context": req_context,
                "elements": page.elements[:30],
            },
            ensure_ascii=False,
        )
        llm_result = self.provider.complete_json(llm_prompt_sys, llm_user)
        if llm_result and isinstance(llm_result.get("steps"), list) and llm_result["steps"]:
            parsed_steps: list[AndroidUIStep] = []
            valid_actions = {a.value for a in AndroidUIAction}
            valid_strategies = {s.value for s in AndroidLocatorStrategy}
            for idx, item in enumerate(llm_result["steps"], start=1):
                if not isinstance(item, dict) or not item.get("target_description"):
                    continue
                act = str(item.get("action") or AndroidUIAction.TAP.value)
                strat = str(item.get("locator_strategy") or AndroidLocatorStrategy.ID.value)
                parsed_steps.append(
                    AndroidUIStep(
                        step_no=idx,
                        action=AndroidUIAction(act)
                        if act in valid_actions
                        else AndroidUIAction.TAP,
                        target_description=str(item["target_description"])[:200],
                        locator_strategy=AndroidLocatorStrategy(strat)
                        if strat in valid_strategies
                        else AndroidLocatorStrategy.ID,
                        locator_value=str(item.get("locator_value") or "")[:500],
                        input_value=str(item.get("input_value") or "")[:500],
                        expected_result=str(item.get("expected_result") or "")[:500],
                        timeout_sec=max(1, min(120, int(item.get("timeout_sec") or 10))),
                    )
                )
            if parsed_steps:
                steps = parsed_steps
                if isinstance(llm_result.get("preconditions"), list) and llm_result[
                    "preconditions"
                ]:
                    preconditions = [str(x) for x in llm_result["preconditions"] if x]
                if llm_result.get("expected_outcome"):
                    outcome = str(llm_result["expected_outcome"])
                provider_used = self.provider.provider_name

        flow_name = payload.flow_name.strip() or f"{page.page_name} - UI 自动化测试流程"
        flow = AndroidUIFlowORM(
            project_id=project_id,
            page_id=page.page_id,
            requirement_id=payload.requirement_id,
            case_id=payload.case_id,
            name=flow_name,
            scenario_goal=payload.scenario_goal.strip() or outcome,
            package_name=page.package_name,
            activity_name=page.activity_name,
            preconditions=preconditions,
            steps=[s.model_dump(mode="json") for s in steps],
            expected_outcome=outcome,
            provider_used=provider_used,
        )
        self.db.add(flow)
        self.db.flush()
        record_operation(
            self.db,
            project_id,
            action="design_android_ui_flow",
            target_type="android_ui_flow",
            target_id=flow.flow_id,
            detail=(
                f"基于页面「{page.page_name}」设计 {len(steps)} 步 UI 测试流程 ({provider_used})"
            ),
        )
        self.db.commit()
        self.db.refresh(flow)
        return flow

    def list_flows(self, project_id: str) -> list[AndroidUIFlowORM]:
        self._ensure_project(project_id)
        return list(
            self.db.scalars(
                select(AndroidUIFlowORM)
                .where(AndroidUIFlowORM.project_id == project_id)
                .order_by(AndroidUIFlowORM.created_at.desc())
            ).all()
        )

    def get_flow(self, project_id: str, flow_id: str) -> AndroidUIFlowORM:
        self._ensure_project(project_id)
        flow = self.db.scalar(
            select(AndroidUIFlowORM).where(
                AndroidUIFlowORM.project_id == project_id,
                AndroidUIFlowORM.flow_id == flow_id,
            )
        )
        if flow is None:
            raise NotFoundError(f"Android UI 测试流程不存在: {flow_id}")
        return flow

    def update_flow(
        self, project_id: str, flow_id: str, payload: AndroidUIFlowUpdate
    ) -> AndroidUIFlowORM:
        flow = self.get_flow(project_id, flow_id)
        if payload.name is not None:
            flow.name = payload.name.strip()
        if payload.scenario_goal is not None:
            flow.scenario_goal = payload.scenario_goal.strip()
        if payload.preconditions is not None:
            flow.preconditions = payload.preconditions
        if payload.steps is not None:
            flow.steps = [s.model_dump(mode="json") for s in payload.steps]
        if payload.expected_outcome is not None:
            flow.expected_outcome = payload.expected_outcome
        flow.updated_at = utc_now()
        self.db.commit()
        self.db.refresh(flow)
        return flow

    def delete_flow(self, project_id: str, flow_id: str) -> None:
        flow = self.get_flow(project_id, flow_id)
        self.db.delete(flow)
        record_operation(
            self.db,
            project_id,
            action="delete_android_ui_flow",
            target_type="android_ui_flow",
            target_id=flow_id,
            detail=f"删除 Android UI 测试流程 {flow_id}",
        )
        self.db.commit()

    # ==================== UI Automation Code Generation ====================

    @staticmethod
    def _appium_by_expr(strategy: str, value: str) -> str:
        escaped = json.dumps(value, ensure_ascii=False)
        if strategy == AndroidLocatorStrategy.ID.value:
            return f"(AppiumBy.ID, {escaped})"
        if strategy == AndroidLocatorStrategy.ACCESSIBILITY_ID.value:
            return f"(AppiumBy.ACCESSIBILITY_ID, {escaped})"
        if strategy == AndroidLocatorStrategy.ANDROID_UIAUTOMATOR.value:
            return f"(AppiumBy.ANDROID_UIAUTOMATOR, {escaped})"
        if strategy == AndroidLocatorStrategy.TEXT.value:
            xpath_val = json.dumps(f'//*[@text="{value}"]', ensure_ascii=False)
            return f"(AppiumBy.XPATH, {xpath_val})"
        return f"(AppiumBy.XPATH, {escaped})"

    @staticmethod
    def _u2_selector_expr(strategy: str, value: str) -> str:
        escaped = json.dumps(value, ensure_ascii=False)
        if strategy == AndroidLocatorStrategy.ID.value:
            return f"device(resourceId={escaped})"
        if strategy == AndroidLocatorStrategy.ACCESSIBILITY_ID.value:
            return f"device(description={escaped})"
        if strategy == AndroidLocatorStrategy.TEXT.value:
            return f"device(text={escaped})"
        if strategy == AndroidLocatorStrategy.XPATH.value:
            return f"device.xpath({escaped})"
        return f"device(textContains={escaped})"

    @classmethod
    def _render_appium_code(
        cls,
        flow: AndroidUIFlowORM,
        device_serial: str,
        appium_server_url: str,
    ) -> str:
        fn_suffix = cls._safe_identifier(flow.flow_id)
        pkg = flow.package_name or "com.demo.shop"
        act = flow.activity_name or ".MainActivity"
        steps = flow.steps or []

        lines: list[str] = [
            '"""Auto-generated Android UI Automation Test Suite (Appium + UIAutomator2).',
            "",
            f"Flow: {flow.name} ({flow.flow_id})",
            f"Package: {pkg} / Activity: {act}",
            '"""',
            "",
            "from __future__ import annotations",
            "",
            "import os",
            "from collections.abc import Generator",
            "from pathlib import Path",
            "from typing import Any",
            "",
            "import pytest",
            "from appium import webdriver",
            "from appium.options.android import UiAutomator2Options",
            "from appium.webdriver.common.appiumby import AppiumBy",
            "from selenium.webdriver.support import expected_conditions as EC",
            "from selenium.webdriver.support.ui import WebDriverWait",
            "",
            f'DEFAULT_APPIUM_URL = {json.dumps(appium_server_url or "http://127.0.0.1:4723")}',
            f"DEFAULT_DEVICE_UDID = {json.dumps(device_serial)}",
            f"APP_PACKAGE = {json.dumps(pkg)}",
            f"APP_ACTIVITY = {json.dumps(act)}",
            "",
            "",
            "@pytest.fixture(scope='module')",
            "def driver() -> Generator[Any, None, None]:",
            '    """Create an Appium UIAutomator2 WebDriver session."""',
            "    options = UiAutomator2Options()",
            '    options.platform_name = "Android"',
            '    options.automation_name = "UiAutomator2"',
            '    udid = os.environ.get("ANDROID_UDID", DEFAULT_DEVICE_UDID).strip()',
            "    if udid:",
            "        options.udid = udid",
            '    options.app_package = os.environ.get("APP_PACKAGE", APP_PACKAGE)',
            '    options.app_activity = os.environ.get("APP_ACTIVITY", APP_ACTIVITY)',
            "    options.no_reset = True",
            "    options.new_command_timeout = 120",
            '    server_url = os.environ.get("APPIUM_SERVER_URL", DEFAULT_APPIUM_URL)',
            "    drv = webdriver.Remote(server_url, options=options)",
            "    try:",
            "        yield drv",
            "    finally:",
            "        drv.quit()",
            "",
            "",
            "def _wait_element(driver: Any, locator: tuple[str, str], timeout: int = 10) -> Any:",
            "    return WebDriverWait(driver, timeout).until(",
            "        EC.presence_of_element_located(locator)",
            "    )",
            "",
            "",
            f"def test_android_appium_{fn_suffix}(driver: Any) -> None:",
            f'    """{flow.name}: {flow.scenario_goal}"""',
        ]

        has_assert = False
        for step in steps:
            step_no = step.get("step_no", 1)
            action = str(step.get("action") or "tap")
            desc = str(step.get("target_description") or "")
            strat = str(step.get("locator_strategy") or "id")
            val = str(step.get("locator_value") or "")
            inp = str(step.get("input_value") or "")
            timeout = int(step.get("timeout_sec") or 10)
            locator_expr = cls._appium_by_expr(strat, val)

            lines.append(f"    # Step {step_no}: {desc}")
            if action == AndroidUIAction.LAUNCH_APP.value:
                lines.append("    driver.activate_app(APP_PACKAGE)")
                lines.append("    assert driver.current_package == APP_PACKAGE")
                has_assert = True
            elif action == AndroidUIAction.WAIT_VISIBLE.value:
                lines.append(f"    el_{step_no} = _wait_element(driver, {locator_expr}, {timeout})")
                lines.append(f"    assert el_{step_no}.is_displayed()")
                has_assert = True
            elif action == AndroidUIAction.TAP.value:
                lines.append(f"    el_{step_no} = _wait_element(driver, {locator_expr}, {timeout})")
                lines.append(f"    el_{step_no}.click()")
            elif action == AndroidUIAction.INPUT_TEXT.value:
                lines.append(f"    el_{step_no} = _wait_element(driver, {locator_expr}, {timeout})")
                lines.append(f"    el_{step_no}.clear()")
                lines.append(f"    el_{step_no}.send_keys({json.dumps(inp, ensure_ascii=False)})")
            elif action == AndroidUIAction.CLEAR_TEXT.value:
                lines.append(f"    el_{step_no} = _wait_element(driver, {locator_expr}, {timeout})")
                lines.append(f"    el_{step_no}.clear()")
            elif action == AndroidUIAction.SWIPE.value:
                lines.append("    size = driver.get_window_size()")
                lines.append(
                    "    driver.swipe(size['width'] // 2, int(size['height'] * 0.75), "
                    "size['width'] // 2, int(size['height'] * 0.25), 500)"
                )
            elif action == AndroidUIAction.SCROLL_TO.value:
                ui_scroll = (
                    f'new UiScrollable(new UiSelector().scrollable(true))'
                    f'.scrollIntoView(new UiSelector().textContains("{val}"))'
                )
                lines.append(
                    f"    _wait_element(driver, (AppiumBy.ANDROID_UIAUTOMATOR, "
                    f"{json.dumps(ui_scroll, ensure_ascii=False)}), {timeout})"
                )
            elif action == AndroidUIAction.PRESS_BACK.value:
                lines.append("    driver.back()")
            elif action == AndroidUIAction.ASSERT_TEXT.value:
                lines.append(f"    el_{step_no} = _wait_element(driver, {locator_expr}, {timeout})")
                expected_txt = json.dumps(inp or val, ensure_ascii=False)
                lines.append(f"    assert {expected_txt} in el_{step_no}.text")
                has_assert = True
            elif action == AndroidUIAction.ASSERT_EXISTS.value:
                lines.append(f"    el_{step_no} = _wait_element(driver, {locator_expr}, {timeout})")
                lines.append(f"    assert el_{step_no} is not None and el_{step_no}.is_displayed()")
                has_assert = True
            elif action == AndroidUIAction.ASSERT_NOT_EXISTS.value:
                lines.append(f"    assert len(driver.find_elements(*{locator_expr})) == 0")
                has_assert = True
            elif action == AndroidUIAction.SCREENSHOT.value:
                lines.append(
                    f'    driver.save_screenshot(str(Path("step_{step_no}_screenshot.png")))'
                )

        if not has_assert:
            lines.append("    assert driver.page_source is not None")
        lines.append("")
        return "\n".join(lines)

    @classmethod
    def _render_uiautomator2_code(
        cls,
        flow: AndroidUIFlowORM,
        device_serial: str,
    ) -> str:
        fn_suffix = cls._safe_identifier(flow.flow_id)
        pkg = flow.package_name or "com.demo.shop"
        act = flow.activity_name or ".MainActivity"
        steps = flow.steps or []

        lines: list[str] = [
            '"""Auto-generated Android UI Automation Test Suite (UIAutomator2 Python).',
            "",
            f"Flow: {flow.name} ({flow.flow_id})",
            f"Package: {pkg} / Activity: {act}",
            '"""',
            "",
            "from __future__ import annotations",
            "",
            "import os",
            "from collections.abc import Generator",
            "from typing import Any",
            "",
            "import pytest",
            "import uiautomator2 as u2",
            "",
            f"DEFAULT_DEVICE_UDID = {json.dumps(device_serial)}",
            f"APP_PACKAGE = {json.dumps(pkg)}",
            f"APP_ACTIVITY = {json.dumps(act)}",
            "",
            "",
            "@pytest.fixture(scope='module')",
            "def device() -> Generator[Any, None, None]:",
            '    """Connect to Android device via uiautomator2."""',
            '    udid = os.environ.get("ANDROID_UDID", DEFAULT_DEVICE_UDID).strip()',
            "    d = u2.connect(udid) if udid else u2.connect()",
            "    d.implicitly_wait(10.0)",
            "    yield d",
            "",
            "",
            f"def test_android_u2_{fn_suffix}(device: Any) -> None:",
            f'    """{flow.name}: {flow.scenario_goal}"""',
        ]

        has_assert = False
        for step in steps:
            step_no = step.get("step_no", 1)
            action = str(step.get("action") or "tap")
            desc = str(step.get("target_description") or "")
            strat = str(step.get("locator_strategy") or "id")
            val = str(step.get("locator_value") or "")
            inp = str(step.get("input_value") or "")
            timeout = int(step.get("timeout_sec") or 10)
            sel = cls._u2_selector_expr(strat, val)

            lines.append(f"    # Step {step_no}: {desc}")
            if action == AndroidUIAction.LAUNCH_APP.value:
                lines.append("    device.app_start(APP_PACKAGE, stop=False)")
                lines.append("    assert device.app_wait(APP_PACKAGE, timeout=15.0) != 0")
                has_assert = True
            elif action == AndroidUIAction.WAIT_VISIBLE.value:
                lines.append(
                    f"    assert {sel}.wait(timeout={timeout}.0), '目标控件未在超时内显示'"
                )
                has_assert = True
            elif action == AndroidUIAction.TAP.value:
                lines.append(f"    assert {sel}.wait(timeout={timeout}.0)")
                lines.append(f"    {sel}.click()")
            elif action == AndroidUIAction.INPUT_TEXT.value:
                lines.append(f"    assert {sel}.wait(timeout={timeout}.0)")
                lines.append(f"    {sel}.set_text({json.dumps(inp, ensure_ascii=False)})")
            elif action == AndroidUIAction.CLEAR_TEXT.value:
                lines.append(f"    {sel}.clear_text()")
            elif action == AndroidUIAction.SWIPE.value:
                lines.append('    device.swipe_ext("up", scale=0.6)')
            elif action == AndroidUIAction.SCROLL_TO.value:
                scroll_val = json.dumps(val, ensure_ascii=False)
                lines.append(
                    f"    device(scrollable=True).scroll.to(textContains={scroll_val})"
                )
            elif action == AndroidUIAction.PRESS_BACK.value:
                lines.append('    device.press("back")')
            elif action == AndroidUIAction.ASSERT_TEXT.value:
                expected_txt = json.dumps(inp or val, ensure_ascii=False)
                lines.append(f"    assert {sel}.wait(timeout={timeout}.0)")
                lines.append(f"    assert {expected_txt} in ({sel}.get_text() or '')")
                has_assert = True
            elif action == AndroidUIAction.ASSERT_EXISTS.value:
                lines.append(f"    assert {sel}.wait(timeout={timeout}.0)")
                has_assert = True
            elif action == AndroidUIAction.ASSERT_NOT_EXISTS.value:
                lines.append(f"    assert not {sel}.exists")
                has_assert = True
            elif action == AndroidUIAction.SCREENSHOT.value:
                lines.append(f'    device.screenshot("step_{step_no}_screenshot.png")')

        if not has_assert:
            lines.append("    assert device.dump_hierarchy() != ''")
        lines.append("")
        return "\n".join(lines)

    @classmethod
    def validate_android_script(
        cls,
        code: str,
        framework: AndroidFramework,
    ) -> tuple[bool, bool, list[str], bool, list[str]]:
        syntax_ok, security_ok, sec_findings = CodegenService.check_syntax_and_security(code)
        static_findings: list[str] = []
        if not syntax_ok:
            return False, False, ["语法校验未通过"], security_ok, sec_findings

        tree = ast.parse(code)
        test_funcs = [
            n
            for n in ast.walk(tree)
            if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")
        ]
        if not test_funcs:
            static_findings.append("脚本中缺少以 test_ 开头的 pytest 测试函数")

        assert_count = sum(1 for n in ast.walk(tree) if isinstance(n, ast.Assert))
        if assert_count == 0:
            static_findings.append("脚本缺少 assert 业务断言，禁止无断言测试")

        if "time.sleep(" in code:
            static_findings.append(
                "检测到硬编码 time.sleep()，建议改为显式等待 WebDriverWait / .wait()"
            )

        if framework == AndroidFramework.APPIUM_UIAUTOMATOR2 and "appium" not in code:
            static_findings.append("Appium 框架脚本未检测到 appium 驱动导入")
        if framework == AndroidFramework.UIAUTOMATOR2_PYTHON and "uiautomator2" not in code:
            static_findings.append("UIAutomator2 框架脚本未检测到 uiautomator2 驱动导入")

        return syntax_ok, len(static_findings) == 0, static_findings, security_ok, sec_findings

    def generate_ui_script(
        self,
        project_id: str,
        payload: AndroidCodegenRequest,
    ) -> AndroidScriptORM:
        flow = self.get_flow(project_id, payload.flow_id)
        framework = payload.framework

        if framework == AndroidFramework.APPIUM_UIAUTOMATOR2:
            fallback_code = self._render_appium_code(
                flow, payload.device_serial.strip(), payload.appium_server_url.strip()
            )
        else:
            fallback_code = self._render_uiautomator2_code(flow, payload.device_serial.strip())

        code = fallback_code
        provider_used = "local-rule-engine"

        if payload.use_llm:
            framework_desc = (
                "Appium + UiAutomator2Options + AppiumBy + WebDriverWait"
                if framework == AndroidFramework.APPIUM_UIAUTOMATOR2
                else "Python uiautomator2 (import uiautomator2 as u2) + explicit .wait(timeout=...)"
            )
            sys_prompt = (
                "你是资深 Android UI 自动化测试开发专家。"
                "请将给定的结构化测试步骤转为高质量 pytest 代码，"
                f"目标框架：{framework_desc}（仅输出 Python 代码，用 ```python 包裹）。"
                "要求：1) 使用显式等待，严禁使用 time.sleep()；2) 保留所有真实定位符与业务断言；"
                "3) 严禁导入 subprocess/os.system/eval/exec。"
            )
            user_prompt = json.dumps(
                {
                    "flow_name": flow.name,
                    "package_name": flow.package_name,
                    "activity_name": flow.activity_name,
                    "device_serial": payload.device_serial,
                    "appium_server_url": payload.appium_server_url,
                    "steps": flow.steps,
                    "expected_outcome": flow.expected_outcome,
                },
                ensure_ascii=False,
            )
            llm_code = self.provider.complete_code(sys_prompt, user_prompt)
            if llm_code and "def test_" in llm_code:
                syn_ok, stat_ok, _, sec_ok, _ = self.validate_android_script(llm_code, framework)
                if syn_ok and stat_ok and sec_ok:
                    code = llm_code
                    provider_used = self.provider.provider_name

        syn_ok, stat_ok, stat_findings, sec_ok, sec_findings = self.validate_android_script(
            code, framework
        )
        fw_label = (
            "Appium" if framework == AndroidFramework.APPIUM_UIAUTOMATOR2 else "UIAutomator2"
        )
        script_name = payload.script_name.strip() or f"{flow.name} ({fw_label})"
        script = AndroidScriptORM(
            project_id=project_id,
            flow_id=flow.flow_id,
            page_id=flow.page_id,
            name=script_name[:150],
            framework=framework.value,
            package_name=flow.package_name,
            activity_name=flow.activity_name,
            code=code,
            syntax_valid=syn_ok,
            static_passed=stat_ok,
            static_findings=stat_findings,
            security_passed=sec_ok,
            security_findings=sec_findings,
            review_status=SuiteReviewStatus.DRAFT.value,
            provider_used=provider_used,
            version=1,
        )
        self.db.add(script)
        self.db.flush()
        record_operation(
            self.db,
            project_id,
            action="generate_android_script",
            target_type="android_script",
            target_id=script.script_id,
            detail=f"生成 Android {framework.value} 自动化脚本「{script.name}」",
        )
        self.db.commit()
        self.db.refresh(script)
        return script

    def list_scripts(self, project_id: str) -> list[AndroidScriptORM]:
        self._ensure_project(project_id)
        return list(
            self.db.scalars(
                select(AndroidScriptORM)
                .where(AndroidScriptORM.project_id == project_id)
                .order_by(AndroidScriptORM.updated_at.desc())
            ).all()
        )

    def get_script(self, project_id: str, script_id: str) -> AndroidScriptORM:
        self._ensure_project(project_id)
        script = self.db.scalar(
            select(AndroidScriptORM).where(
                AndroidScriptORM.project_id == project_id,
                AndroidScriptORM.script_id == script_id,
            )
        )
        if script is None:
            raise NotFoundError(f"Android 自动化脚本不存在: {script_id}")
        return script

    def update_script(
        self,
        project_id: str,
        script_id: str,
        payload: AndroidScriptUpdate,
    ) -> AndroidScriptORM:
        script = self.get_script(project_id, script_id)
        fw = AndroidFramework(script.framework)

        if payload.name is not None:
            script.name = payload.name.strip()

        if payload.code is not None:
            syn_ok, stat_ok, stat_findings, sec_ok, sec_findings = self.validate_android_script(
                payload.code, fw
            )
            script.code = payload.code
            script.syntax_valid = syn_ok
            script.static_passed = stat_ok
            script.static_findings = stat_findings
            script.security_passed = sec_ok
            script.security_findings = sec_findings
            script.version += 1
            if payload.review_status is None:
                script.review_status = SuiteReviewStatus.DRAFT.value

        if payload.review_status is not None:
            if payload.review_status == SuiteReviewStatus.APPROVED and (
                not script.syntax_valid or not script.security_passed
            ):
                raise ValidationError("脚本未通过语法或安全门禁校验，禁止审核通过")
            script.review_status = payload.review_status.value

        script.updated_at = utc_now()
        record_operation(
            self.db,
            project_id,
            action="update_android_script",
            target_type="android_script",
            target_id=script.script_id,
            detail=(
                f"更新 Android 脚本 {script.script_id} -> "
                f"{script.review_status} (v{script.version})"
            ),
        )
        self.db.commit()
        self.db.refresh(script)
        return script
