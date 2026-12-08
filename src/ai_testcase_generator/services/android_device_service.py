"""v1.1.0 ADB device management and Android execution environment preflight service."""

from __future__ import annotations

import importlib.util

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from ai_testcase_generator.config import Settings, get_settings
from ai_testcase_generator.domain.enums import AndroidDeviceStatus
from ai_testcase_generator.domain.schemas import (
    AndroidDeviceActionRequest,
    AndroidDeviceActionResponse,
    AndroidDeviceCreate,
    AndroidDeviceDiscoverResponse,
    AndroidDeviceRead,
    AndroidEnvironmentStatus,
)
from ai_testcase_generator.infrastructure.adb_client import AdbClient, AdbError
from ai_testcase_generator.infrastructure.database import (
    AndroidDeviceORM,
    ProjectORM,
    utc_now,
)
from ai_testcase_generator.services.codegen_service import ValidationError
from ai_testcase_generator.services.project_service import NotFoundError, record_operation


class AndroidDeviceService:
    """Manages ADB Android devices, environment detection, and safe device commands."""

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

    def check_environment(self, appium_server_url: str | None = None) -> AndroidEnvironmentStatus:
        adb_ok = self.adb.is_available()
        adb_version = self.adb.get_version() if adb_ok else ""
        connected = 0
        notes: list[str] = []

        if adb_ok:
            try:
                devices = self.adb.list_devices(enrich_details=False)
                connected = sum(1 for d in devices if d.status == AndroidDeviceStatus.ONLINE)
                if connected == 0:
                    notes.append("ADB 已就绪，但当前未检测到在线 Android 设备或模拟器。")
            except AdbError as exc:
                notes.append(f"ADB 探测异常：{exc}")
        else:
            notes.append(
                "未检测到系统 adb 命令；仍可使用离线模式（导入 UI XML、设计 UI 步骤、"
                "生成 Appium/UIAutomator2 代码、Dry-Run 校验与 Logcat/崩溃/ANR 分析）。"
            )

        appium_installed = importlib.util.find_spec("appium") is not None
        u2_installed = importlib.util.find_spec("uiautomator2") is not None
        if not appium_installed:
            notes.append(
                "如需直连真机执行 Appium 用例，请安装可选依赖：pip install Appium-Python-Client"
            )
        if not u2_installed:
            notes.append(
                "如需直连真机执行 UIAutomator2 用例，请安装可选依赖：pip install uiautomator2"
            )

        target_url = (appium_server_url or self.settings.appium_server_url).rstrip("/")
        appium_reachable = False
        try:
            resp = httpx.get(f"{target_url}/status", timeout=1.5)
            appium_reachable = resp.status_code == 200
        except Exception:
            appium_reachable = False

        if not appium_reachable:
            notes.append(f"Appium Server ({target_url}) 当前未运行或不可达。")

        return AndroidEnvironmentStatus(
            adb_available=adb_ok,
            adb_path=self.adb.resolve_binary() or self.settings.adb_path,
            adb_version=adb_version,
            connected_devices=connected,
            appium_sdk_installed=appium_installed,
            uiautomator2_sdk_installed=u2_installed,
            appium_server_url=target_url,
            appium_server_reachable=appium_reachable,
            notes=notes,
        )

    def list_devices(self, project_id: str) -> list[AndroidDeviceORM]:
        self._ensure_project(project_id)
        return list(
            self.db.scalars(
                select(AndroidDeviceORM)
                .where(AndroidDeviceORM.project_id == project_id)
                .order_by(AndroidDeviceORM.updated_at.desc())
            ).all()
        )

    def register_device(self, project_id: str, payload: AndroidDeviceCreate) -> AndroidDeviceORM:
        self._ensure_project(project_id)
        try:
            serial = AdbClient.validate_serial(payload.serial)
        except AdbError as exc:
            raise ValidationError(str(exc)) from exc

        existing = self.db.scalar(
            select(AndroidDeviceORM).where(
                AndroidDeviceORM.project_id == project_id,
                AndroidDeviceORM.serial == serial,
            )
        )
        now = utc_now()
        if existing is not None:
            existing.alias = payload.alias or existing.alias
            existing.model = payload.model or existing.model
            existing.brand = payload.brand or existing.brand
            existing.android_version = payload.android_version or existing.android_version
            existing.api_level = payload.api_level or existing.api_level
            existing.resolution = payload.resolution or existing.resolution
            existing.status = payload.status.value
            existing.is_emulator = payload.is_emulator
            existing.notes = payload.notes
            existing.updated_at = now
            self.db.commit()
            self.db.refresh(existing)
            return existing

        device = AndroidDeviceORM(
            project_id=project_id,
            serial=serial,
            alias=payload.alias or payload.model or serial,
            model=payload.model,
            brand=payload.brand,
            android_version=payload.android_version,
            api_level=payload.api_level,
            resolution=payload.resolution,
            status=payload.status.value,
            is_emulator=payload.is_emulator,
            notes=payload.notes,
            last_seen_at=now if payload.status == AndroidDeviceStatus.ONLINE else None,
        )
        self.db.add(device)
        record_operation(
            self.db,
            project_id,
            action="register_android_device",
            target_type="android_device",
            target_id=serial,
            detail=f"登记 Android 设备 {serial} ({device.model or device.alias})",
        )
        self.db.commit()
        self.db.refresh(device)
        return device

    def discover_devices(self, project_id: str) -> AndroidDeviceDiscoverResponse:
        self._ensure_project(project_id)
        if not self.adb.is_available():
            existing = self.list_devices(project_id)
            return AndroidDeviceDiscoverResponse(
                adb_available=False,
                message="本地未检测到 adb 命令，已返回项目已登记设备列表。",
                discovered_count=0,
                devices=[AndroidDeviceRead.model_validate(d) for d in existing],
            )

        try:
            discovered = self.adb.list_devices(enrich_details=True)
        except AdbError as exc:
            raise ValidationError(str(exc)) from exc

        now = utc_now()
        seen_serials: set[str] = set()
        for info in discovered:
            seen_serials.add(info.serial)
            existing_dev = self.db.scalar(
                select(AndroidDeviceORM).where(
                    AndroidDeviceORM.project_id == project_id,
                    AndroidDeviceORM.serial == info.serial,
                )
            )
            if existing_dev is not None:
                existing_dev.status = info.status.value
                existing_dev.model = info.model or existing_dev.model
                existing_dev.brand = info.brand or existing_dev.brand
                existing_dev.android_version = info.android_version or existing_dev.android_version
                existing_dev.api_level = info.api_level or existing_dev.api_level
                existing_dev.resolution = info.resolution or existing_dev.resolution
                existing_dev.battery_level = (
                    info.battery_level
                    if info.battery_level is not None
                    else existing_dev.battery_level
                )
                existing_dev.current_package = info.current_package or existing_dev.current_package
                existing_dev.current_activity = (
                    info.current_activity or existing_dev.current_activity
                )
                existing_dev.is_emulator = info.is_emulator
                existing_dev.last_seen_at = now
                existing_dev.updated_at = now
            else:
                self.db.add(
                    AndroidDeviceORM(
                        project_id=project_id,
                        serial=info.serial,
                        alias=info.model or info.serial,
                        model=info.model,
                        brand=info.brand,
                        android_version=info.android_version,
                        api_level=info.api_level,
                        resolution=info.resolution,
                        battery_level=info.battery_level,
                        current_package=info.current_package,
                        current_activity=info.current_activity,
                        status=info.status.value,
                        is_emulator=info.is_emulator,
                        last_seen_at=now,
                    )
                )

        # Mark previously online devices not present now as offline
        all_existing = self.list_devices(project_id)
        for dev in all_existing:
            if dev.serial not in seen_serials and dev.status == AndroidDeviceStatus.ONLINE.value:
                dev.status = AndroidDeviceStatus.OFFLINE.value
                dev.updated_at = now

        record_operation(
            self.db,
            project_id,
            action="discover_android_devices",
            target_type="android_device",
            target_id=project_id,
            detail=f"通过 ADB 扫描发现 {len(discovered)} 台 Android 设备",
        )
        self.db.commit()
        refreshed = self.list_devices(project_id)
        return AndroidDeviceDiscoverResponse(
            adb_available=True,
            message=f"ADB 扫描完成，共发现 {len(discovered)} 台设备。",
            discovered_count=len(discovered),
            devices=[AndroidDeviceRead.model_validate(d) for d in refreshed],
        )

    def delete_device(self, project_id: str, device_id: str) -> None:
        self._ensure_project(project_id)
        dev = self.db.scalar(
            select(AndroidDeviceORM).where(
                AndroidDeviceORM.project_id == project_id,
                AndroidDeviceORM.device_id == device_id,
            )
        )
        if dev is None:
            raise NotFoundError(f"Android 设备不存在: {device_id}")
        serial = dev.serial
        self.db.delete(dev)
        record_operation(
            self.db,
            project_id,
            action="delete_android_device",
            target_type="android_device",
            target_id=device_id,
            detail=f"移除 Android 设备 {serial}",
        )
        self.db.commit()

    def execute_device_action(
        self,
        project_id: str,
        serial: str,
        payload: AndroidDeviceActionRequest,
    ) -> AndroidDeviceActionResponse:
        self._ensure_project(project_id)
        try:
            clean_serial = AdbClient.validate_serial(serial)
            if payload.action == "start_activity":
                output = self.adb.start_activity(
                    clean_serial, payload.package_name, payload.activity_name
                )
            elif payload.action == "clear_app_data":
                output = self.adb.clear_app_data(clean_serial, payload.package_name)
            elif payload.action == "capture_logcat":
                output = self.adb.capture_logcat(
                    clean_serial,
                    max_lines=payload.max_lines,
                    package_filter=payload.package_name,
                )
            elif payload.action == "dump_ui":
                output = self.adb.dump_ui_hierarchy(clean_serial)
            else:
                raise ValidationError(f"不支持的设备操作: {payload.action}")
        except AdbError as exc:
            raise ValidationError(str(exc)) from exc

        record_operation(
            self.db,
            project_id,
            action=f"adb_{payload.action}",
            target_type="android_device",
            target_id=clean_serial,
            detail=f"在设备 {clean_serial} 上执行 ADB 操作 {payload.action}",
        )
        self.db.commit()
        return AndroidDeviceActionResponse(
            ok=True,
            serial=clean_serial,
            action=payload.action,
            message=f"设备 {clean_serial} 执行 {payload.action} 成功",
            output=output,
        )
