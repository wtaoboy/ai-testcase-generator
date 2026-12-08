"""v1.1.0 Android UI hierarchy XML analyzer with smart locator recommendation."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections import Counter

from sqlalchemy import select
from sqlalchemy.orm import Session

from ai_testcase_generator.config import Settings, get_settings
from ai_testcase_generator.domain.enums import AndroidLocatorStrategy
from ai_testcase_generator.domain.schemas import (
    AndroidLocatorCandidate,
    AndroidPageAnalyzeRequest,
    AndroidUIElement,
)
from ai_testcase_generator.infrastructure.adb_client import AdbClient, AdbError
from ai_testcase_generator.infrastructure.database import (
    AndroidPageSnapshotORM,
    ProjectORM,
)
from ai_testcase_generator.services.codegen_service import ValidationError
from ai_testcase_generator.services.project_service import NotFoundError, record_operation

_BOUNDS_RE = re.compile(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]")

SAMPLE_LOGIN_HIERARCHY_XML = "\n".join(
    [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<hierarchy rotation="0">',
        '  <node index="0" text="" resource-id="" class="android.widget.FrameLayout" '
        'package="com.demo.shop" content-desc="" checkable="false" checked="false" '
        'clickable="false" enabled="true" focusable="false" scrollable="false" '
        'password="false" bounds="[0,0][1080,2400]">',
        '    <node index="0" text="" resource-id="com.demo.shop:id/login_container" '
        'class="android.widget.LinearLayout" package="com.demo.shop" content-desc="" '
        'checkable="false" checked="false" clickable="false" enabled="true" '
        'focusable="false" scrollable="true" password="false" bounds="[0,120][1080,2340]">',
        '      <node index="0" text="欢迎登录优购商城" '
        'resource-id="com.demo.shop:id/tv_login_title" class="android.widget.TextView" '
        'package="com.demo.shop" content-desc="登录标题" checkable="false" checked="false" '
        'clickable="false" enabled="true" focusable="false" scrollable="false" '
        'password="false" bounds="[64,220][700,310]" />',
        '      <node index="1" text="" resource-id="com.demo.shop:id/et_phone" '
        'class="android.widget.EditText" package="com.demo.shop" content-desc="手机号输入框" '
        'checkable="false" checked="false" clickable="true" enabled="true" '
        'focusable="true" scrollable="false" password="false" bounds="[64,380][1016,510]" />',
        '      <node index="2" text="" resource-id="com.demo.shop:id/et_password" '
        'class="android.widget.EditText" package="com.demo.shop" content-desc="密码输入框" '
        'checkable="false" checked="false" clickable="true" enabled="true" '
        'focusable="true" scrollable="false" password="true" bounds="[64,550][1016,680]" />',
        '      <node index="3" text="我已阅读并同意用户隐私协议" '
        'resource-id="com.demo.shop:id/cb_agreement" class="android.widget.CheckBox" '
        'package="com.demo.shop" content-desc="隐私协议复选框" checkable="true" '
        'checked="false" clickable="true" enabled="true" focusable="true" '
        'scrollable="false" password="false" bounds="[64,720][860,800]" />',
        '      <node index="4" text="立即登录" resource-id="com.demo.shop:id/btn_login" '
        'class="android.widget.Button" package="com.demo.shop" content-desc="登录按钮" '
        'checkable="false" checked="false" clickable="true" enabled="true" '
        'focusable="true" scrollable="false" password="false" bounds="[64,860][1016,996]" />',
        '      <node index="5" text="忘记密码" resource-id="" '
        'class="android.widget.TextView" package="com.demo.shop" content-desc="忘记密码入口" '
        'checkable="false" checked="false" clickable="true" enabled="true" '
        'focusable="true" scrollable="false" password="false" bounds="[780,1030][1016,1100]" />',
        '      <node index="6" text="" resource-id="" class="android.widget.ImageButton" '
        'package="com.demo.shop" content-desc="" checkable="false" checked="false" '
        'clickable="true" enabled="true" focusable="true" scrollable="false" '
        'password="false" bounds="[940,140][1040,240]" />',
        "    </node>",
        "  </node>",
        "</hierarchy>",
    ]
)


class AndroidPageService:
    """Parses Android UIAutomator XML hierarchies and recommends robust locators."""

    def __init__(
        self,
        db: Session,
        settings: Settings | None = None,
        adb_client: AdbClient | None = None,
    ) -> None:
        self.db = db
        self.settings = settings or get_settings()
        self.adb = adb_client or AdbClient(adb_path=self.settings.adb_path)

    def _ensure_project(self, project_id: str) -> ProjectORM:
        project = self.db.get(ProjectORM, project_id)
        if project is None:
            raise NotFoundError(f"项目不存在: {project_id}")
        return project

    @staticmethod
    def get_sample_xml() -> dict[str, str]:
        return {
            "page_name": "优购商城登录页",
            "package_name": "com.demo.shop",
            "activity_name": ".ui.login.LoginActivity",
            "xml_content": SAMPLE_LOGIN_HIERARCHY_XML,
        }

    @staticmethod
    def _parse_bool(raw: str | None) -> bool:
        return (raw or "").strip().lower() == "true"

    @staticmethod
    def _parse_center(bounds: str) -> list[int]:
        match = _BOUNDS_RE.search(bounds or "")
        if not match:
            return []
        x1, y1, x2, y2 = (int(match.group(i)) for i in range(1, 5))
        return [(x1 + x2) // 2, (y1 + y2) // 2]

    @staticmethod
    def _infer_role(
        class_name: str,
        clickable: bool,
        checkable: bool,
        scrollable: bool,
        text: str,
    ) -> str:
        short = class_name.rsplit(".", 1)[-1].lower()
        if "edittext" in short or "autocomplete" in short:
            return "input"
        if "checkbox" in short or "radiobutton" in short or "switch" in short or checkable:
            return "checkbox"
        if "button" in short or "imagebutton" in short:
            return "button"
        if "recyclerview" in short or "listview" in short or "scrollview" in short or scrollable:
            return "scrollable"
        if "imageview" in short:
            return "image"
        if "textview" in short:
            return "button" if clickable else "text"
        return "button" if clickable else ("text" if text else "container")

    @staticmethod
    def _build_locators(
        resource_id: str,
        content_desc: str,
        text: str,
        class_name: str,
        xpath: str,
        id_counts: Counter[str],
    ) -> list[AndroidLocatorCandidate]:
        candidates: list[AndroidLocatorCandidate] = []
        if resource_id:
            unique = id_counts[resource_id] == 1
            candidates.append(
                AndroidLocatorCandidate(
                    strategy=AndroidLocatorStrategy.ID,
                    value=resource_id,
                    stability_score=96 if unique else 78,
                    note="唯一 resource-id，推荐首选定位策略"
                    if unique
                    else "存在重复 resource-id，建议结合父容器或索引定位",
                )
            )
        if content_desc:
            candidates.append(
                AndroidLocatorCandidate(
                    strategy=AndroidLocatorStrategy.ACCESSIBILITY_ID,
                    value=content_desc,
                    stability_score=90,
                    note="无障碍描述 content-desc，跨版本稳定性高",
                )
            )
        if resource_id and text:
            escaped_text = text.replace('"', '\\"')
            candidates.append(
                AndroidLocatorCandidate(
                    strategy=AndroidLocatorStrategy.ANDROID_UIAUTOMATOR,
                    value=f'new UiSelector().resourceId("{resource_id}").text("{escaped_text}")',
                    stability_score=92,
                    note="UiSelector 组合定位，适合动态列表精准匹配",
                )
            )
        if text:
            escaped_text = text.replace('"', '\\"')
            candidates.append(
                AndroidLocatorCandidate(
                    strategy=AndroidLocatorStrategy.TEXT,
                    value=text,
                    stability_score=74,
                    note="按文本定位（注意多语言国际化或动态文案变化风险）",
                )
            )
            candidates.append(
                AndroidLocatorCandidate(
                    strategy=AndroidLocatorStrategy.ANDROID_UIAUTOMATOR,
                    value=f'new UiSelector().text("{escaped_text}")',
                    stability_score=76,
                    note="UIAutomator 原生文本选择器",
                )
            )
        candidates.append(
            AndroidLocatorCandidate(
                strategy=AndroidLocatorStrategy.XPATH,
                value=xpath,
                stability_score=48,
                note=f"结构化 XPath 兜底定位（{class_name or 'node'}），页面布局变动时较脆弱",
            )
        )
        candidates.sort(key=lambda item: item.stability_score, reverse=True)
        return candidates

    @classmethod
    def parse_hierarchy_xml(
        cls,
        xml_content: str,
    ) -> tuple[str, int, list[AndroidUIElement], list[str], str]:
        cleaned = xml_content.strip()
        if not cleaned:
            raise ValidationError("UI 层级 XML 内容不能为空")
        upper = cleaned.upper()
        if "<!DOCTYPE" in upper or "<!ENTITY" in upper:
            raise ValidationError("安全拦截：禁止解析包含 DOCTYPE 或外部实体的 XML")

        try:
            root = ET.fromstring(cleaned)
        except ET.ParseError as exc:
            raise ValidationError(f"Android UI XML 解析失败: {exc}") from exc

        all_nodes = list(root.iter("node"))
        if not all_nodes:
            raise ValidationError("XML 中未检测到任何 Android <node> 控件元素")

        id_counts: Counter[str] = Counter(
            (n.attrib.get("resource-id") or "").strip()
            for n in all_nodes
            if (n.attrib.get("resource-id") or "").strip()
        )
        pkg_counts: Counter[str] = Counter(
            (n.attrib.get("package") or "").strip()
            for n in all_nodes
            if (n.attrib.get("package") or "").strip()
        )
        detected_package = pkg_counts.most_common(1)[0][0] if pkg_counts else ""

        elements: list[AndroidUIElement] = []
        warnings: list[str] = []
        elem_seq = 0

        def walk(node: ET.Element, parent_xpath: str, depth: int) -> None:
            nonlocal elem_seq
            # Compute sibling index among same class_name children
            children = [c for c in list(node) if c.tag == "node"]
            class_seen: Counter[str] = Counter()
            for child in children:
                class_name = (child.attrib.get("class") or "android.view.View").strip()
                class_seen[class_name] += 1
                xpath = f"{parent_xpath}/{class_name}[{class_seen[class_name]}]"

                resource_id = (child.attrib.get("resource-id") or "").strip()
                text = (child.attrib.get("text") or "").strip()
                content_desc = (child.attrib.get("content-desc") or "").strip()
                pkg = (child.attrib.get("package") or "").strip()
                bounds = (child.attrib.get("bounds") or "").strip()
                clickable = cls._parse_bool(child.attrib.get("clickable"))
                enabled = cls._parse_bool(child.attrib.get("enabled", "true"))
                checkable = cls._parse_bool(child.attrib.get("checkable"))
                checked = cls._parse_bool(child.attrib.get("checked"))
                scrollable = cls._parse_bool(child.attrib.get("scrollable"))
                focusable = cls._parse_bool(child.attrib.get("focusable"))
                password = cls._parse_bool(child.attrib.get("password"))

                role = cls._infer_role(class_name, clickable, checkable, scrollable, text)
                is_meaningful = (
                    clickable
                    or checkable
                    or scrollable
                    or role in {"input", "button", "checkbox"}
                    or bool(resource_id)
                    or bool(text)
                    or bool(content_desc)
                )

                if is_meaningful:
                    elem_seq += 1
                    locators = cls._build_locators(
                        resource_id=resource_id,
                        content_desc=content_desc,
                        text=text,
                        class_name=class_name,
                        xpath=xpath,
                        id_counts=id_counts,
                    )
                    elements.append(
                        AndroidUIElement(
                            element_id=f"EL-{elem_seq:03d}",
                            resource_id=resource_id,
                            text=text,
                            content_desc=content_desc,
                            class_name=class_name,
                            package_name=pkg,
                            bounds=bounds,
                            center=cls._parse_center(bounds),
                            clickable=clickable,
                            enabled=enabled,
                            checkable=checkable,
                            checked=checked,
                            scrollable=scrollable,
                            focusable=focusable,
                            password=password,
                            depth=depth,
                            role=role,
                            xpath=xpath,
                            recommended_locator=locators[0],
                            locators=locators,
                        )
                    )

                    if clickable and not resource_id and not content_desc and not text:
                        warnings.append(
                            f"可点击控件 {class_name} ({bounds or xpath}) 缺少 resource-id、"
                            "content-desc 和 text，自动化定位极易脆弱，"
                            "建议开发补充可测试性标识。"
                        )
                    elif clickable and not resource_id:
                        label = content_desc or text or class_name
                        warnings.append(
                            f"可点击控件“{label}”未设置 resource-id，"
                            "建议补充稳定 ID 提升定位鲁棒性。"
                        )

                walk(child, xpath, depth + 1)

        if root.tag == "hierarchy":
            walk(root, "", 0)
        elif root.tag == "node":
            wrapper = ET.Element("hierarchy")
            wrapper.append(root)
            walk(wrapper, "", 0)

        interactive_count = sum(
            1 for e in elements if e.clickable or e.checkable or e.role == "input"
        )
        input_count = sum(1 for e in elements if e.role == "input")
        button_count = sum(1 for e in elements if e.role == "button")
        summary = (
            f"共解析 {len(all_nodes)} 个原始节点，提取 {len(elements)} 个有效 UI 控件"
            f"（交互控件 {interactive_count} 个：输入框 {input_count}、"
            f"按钮/可点击 {button_count}），"
            f"检测到 {len(warnings)} 条可测试性/定位风险提示。"
        )
        return detected_package, len(all_nodes), elements, warnings, summary

    def analyze_and_save_page(
        self,
        project_id: str,
        payload: AndroidPageAnalyzeRequest,
    ) -> AndroidPageSnapshotORM:
        self._ensure_project(project_id)
        xml_content = payload.xml_content.strip()
        package_name = payload.package_name.strip()
        activity_name = payload.activity_name.strip()

        if payload.capture_from_device:
            if not payload.device_serial.strip():
                raise ValidationError("从设备实时抓取页面结构时必须指定 device_serial")
            try:
                xml_content = self.adb.dump_ui_hierarchy(payload.device_serial)
                fg_pkg, fg_act = self.adb.get_foreground_activity(payload.device_serial)
                package_name = package_name or fg_pkg
                activity_name = activity_name or fg_act
            except AdbError as exc:
                raise ValidationError(str(exc)) from exc

        detected_pkg, total_nodes, elements, warnings, summary = self.parse_hierarchy_xml(
            xml_content
        )
        final_pkg = package_name or detected_pkg
        interactive_count = sum(
            1 for e in elements if e.clickable or e.checkable or e.role == "input"
        )

        snapshot = AndroidPageSnapshotORM(
            project_id=project_id,
            device_serial=payload.device_serial.strip(),
            page_name=payload.page_name.strip(),
            package_name=final_pkg,
            activity_name=activity_name,
            xml_content=xml_content,
            total_nodes=total_nodes,
            interactive_count=interactive_count,
            elements=[el.model_dump(mode="json") for el in elements],
            accessibility_warnings=warnings,
            page_summary=summary,
        )
        self.db.add(snapshot)
        self.db.flush()
        record_operation(
            self.db,
            project_id,
            action="analyze_android_page",
            target_type="android_page",
            target_id=snapshot.page_id,
            detail=f"解析 Android 页面「{snapshot.page_name}」({len(elements)} 控件)",
        )
        self.db.commit()
        self.db.refresh(snapshot)
        return snapshot

    def list_pages(self, project_id: str) -> list[AndroidPageSnapshotORM]:
        self._ensure_project(project_id)
        return list(
            self.db.scalars(
                select(AndroidPageSnapshotORM)
                .where(AndroidPageSnapshotORM.project_id == project_id)
                .order_by(AndroidPageSnapshotORM.created_at.desc())
            ).all()
        )

    def get_page(self, project_id: str, page_id: str) -> AndroidPageSnapshotORM:
        self._ensure_project(project_id)
        page = self.db.scalar(
            select(AndroidPageSnapshotORM).where(
                AndroidPageSnapshotORM.project_id == project_id,
                AndroidPageSnapshotORM.page_id == page_id,
            )
        )
        if page is None:
            raise NotFoundError(f"Android 页面快照不存在: {page_id}")
        return page
