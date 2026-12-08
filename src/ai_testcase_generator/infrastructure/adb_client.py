"""v1.1.0 Safe ADB CLI client for Android device discovery, UI dump, and logcat capture."""

from __future__ import annotations

import re
import shutil
import subprocess
from dataclasses import dataclass

from ai_testcase_generator.domain.enums import AndroidDeviceStatus

_SAFE_SERIAL_RE = re.compile(r"^[A-Za-z0-9._:\-]{1,120}$")
_SAFE_PACKAGE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z0-9_]+)+$")
_SAFE_ACTIVITY_RE = re.compile(r"^[A-Za-z0-9_.$]+$")


class AdbError(RuntimeError):
    """Raised when an ADB operation fails or inputs are invalid."""


@dataclass(slots=True)
class AdbDeviceInfo:
    serial: str
    status: AndroidDeviceStatus
    model: str = ""
    brand: str = ""
    android_version: str = ""
    api_level: str = ""
    resolution: str = ""
    battery_level: int | None = None
    current_package: str = ""
    current_activity: str = ""
    is_emulator: bool = False


class AdbClient:
    """Secure subprocess wrapper around the Android Debug Bridge (adb) CLI."""

    def __init__(self, adb_path: str = "adb", timeout_seconds: int = 15) -> None:
        self.adb_path = adb_path.strip() or "adb"
        self.timeout_seconds = timeout_seconds

    def resolve_binary(self) -> str | None:
        return shutil.which(self.adb_path)

    def is_available(self) -> bool:
        return self.resolve_binary() is not None

    @staticmethod
    def validate_serial(serial: str) -> str:
        cleaned = serial.strip()
        if not cleaned or not _SAFE_SERIAL_RE.match(cleaned):
            raise AdbError(f"非法设备序列号: {serial!r}")
        return cleaned

    @staticmethod
    def validate_package(package_name: str) -> str:
        cleaned = package_name.strip()
        if not cleaned or not _SAFE_PACKAGE_RE.match(cleaned):
            raise AdbError(f"非法 Android 包名: {package_name!r}")
        return cleaned

    @staticmethod
    def validate_activity(activity_name: str) -> str:
        cleaned = activity_name.strip()
        if not cleaned or not _SAFE_ACTIVITY_RE.match(cleaned):
            raise AdbError(f"非法 Activity 名称: {activity_name!r}")
        return cleaned

    def _run(
        self,
        args: list[str],
        serial: str | None = None,
        timeout: int | None = None,
    ) -> subprocess.CompletedProcess[str]:
        binary = self.resolve_binary()
        if not binary:
            raise AdbError(
                f"未检测到 adb 可执行文件（当前配置: {self.adb_path}）。"
                "请安装 Android Platform-Tools 并将其加入 PATH，或在配置中指定 ADB_PATH。"
            )
        cmd = [binary]
        if serial:
            cmd.extend(["-s", self.validate_serial(serial)])
        cmd.extend(args)
        try:
            return subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout or self.timeout_seconds,
            )
        except subprocess.TimeoutExpired as exc:
            raise AdbError(f"ADB 命令执行超时: {' '.join(args)}") from exc
        except OSError as exc:
            raise AdbError(f"ADB 执行失败: {exc}") from exc

    def get_version(self) -> str:
        if not self.is_available():
            return ""
        try:
            proc = self._run(["version"], timeout=5)
            first_line = (proc.stdout or "").strip().splitlines()
            return first_line[0] if first_line else ""
        except AdbError:
            return ""

    @staticmethod
    def parse_devices_output(raw_output: str) -> list[AdbDeviceInfo]:
        devices: list[AdbDeviceInfo] = []
        for raw_line in raw_output.splitlines():
            line = raw_line.strip()
            if (
                not line
                or line.startswith("List of devices")
                or line.startswith("*")
                or line.startswith("adb server")
            ):
                continue
            parts = line.split()
            if len(parts) < 2:
                continue
            serial = parts[0]
            raw_state = parts[1].lower()
            state_map = {
                "device": AndroidDeviceStatus.ONLINE,
                "offline": AndroidDeviceStatus.OFFLINE,
                "unauthorized": AndroidDeviceStatus.UNAUTHORIZED,
            }
            status = state_map.get(raw_state, AndroidDeviceStatus.UNKNOWN)
            kv: dict[str, str] = {}
            for token in parts[2:]:
                if ":" in token:
                    k, v = token.split(":", 1)
                    kv[k] = v
            is_emu = serial.startswith("emulator-") or "emulator" in kv.get("device", "").lower()
            devices.append(
                AdbDeviceInfo(
                    serial=serial,
                    status=status,
                    model=kv.get("model", "").replace("_", " "),
                    is_emulator=is_emu,
                )
            )
        return devices

    def list_devices(self, enrich_details: bool = True) -> list[AdbDeviceInfo]:
        proc = self._run(["devices", "-l"], timeout=10)
        if proc.returncode != 0:
            raise AdbError(proc.stderr.strip() or proc.stdout.strip() or "adb devices 执行失败")
        devices = self.parse_devices_output(proc.stdout)
        if enrich_details:
            for dev in devices:
                if dev.status == AndroidDeviceStatus.ONLINE:
                    self._enrich_device_info(dev)
        return devices

    def _enrich_device_info(self, dev: AdbDeviceInfo) -> None:
        dev.brand = self._shell_prop(dev.serial, "ro.product.brand") or dev.brand
        dev.model = self._shell_prop(dev.serial, "ro.product.model") or dev.model
        dev.android_version = self._shell_prop(dev.serial, "ro.build.version.release")
        dev.api_level = self._shell_prop(dev.serial, "ro.build.version.sdk")

        try:
            wm = self._run(["shell", "wm", "size"], serial=dev.serial, timeout=5)
            m = re.search(r"(\d+x\d+)", wm.stdout)
            if m:
                dev.resolution = m.group(1)
        except AdbError:
            pass

        try:
            bat = self._run(["shell", "dumpsys", "battery"], serial=dev.serial, timeout=5)
            m = re.search(r"level:\s*(\d+)", bat.stdout)
            if m:
                dev.battery_level = int(m.group(1))
        except AdbError:
            pass

        pkg, act = self.get_foreground_activity(dev.serial)
        dev.current_package = pkg
        dev.current_activity = act

    def _shell_prop(self, serial: str, prop: str) -> str:
        try:
            proc = self._run(["shell", "getprop", prop], serial=serial, timeout=5)
            return proc.stdout.strip()
        except AdbError:
            return ""

    def get_foreground_activity(self, serial: str) -> tuple[str, str]:
        try:
            proc = self._run(
                ["shell", "dumpsys", "window", "windows"],
                serial=serial,
                timeout=8,
            )
            match = re.search(
                r"(?:mCurrentFocus|mFocusedApp)=.*?\s([A-Za-z0-9_.]+)/([A-Za-z0-9_.$]+)",
                proc.stdout,
            )
            if match:
                return match.group(1), match.group(2)
        except AdbError:
            pass
        return "", ""

    def dump_ui_hierarchy(self, serial: str) -> str:
        dump_proc = self._run(
            ["shell", "uiautomator", "dump", "/sdcard/atg_window_dump.xml"],
            serial=serial,
            timeout=20,
        )
        if dump_proc.returncode != 0:
            raise AdbError(
                dump_proc.stderr.strip() or dump_proc.stdout.strip() or "uiautomator dump 失败"
            )
        cat_proc = self._run(
            ["exec-out", "cat", "/sdcard/atg_window_dump.xml"],
            serial=serial,
            timeout=15,
        )
        xml_text = (cat_proc.stdout or "").strip()
        if not xml_text.startswith("<?xml") and "<hierarchy" not in xml_text:
            raise AdbError("设备返回的 UI 层级 XML 内容无效或为空")
        return xml_text

    def capture_logcat(
        self,
        serial: str,
        max_lines: int = 500,
        package_filter: str = "",
    ) -> str:
        proc = self._run(
            ["logcat", "-d", "-v", "threadtime", "-t", str(max_lines)],
            serial=serial,
            timeout=20,
        )
        if proc.returncode != 0:
            raise AdbError(proc.stderr.strip() or "读取 logcat 失败")
        text = proc.stdout or ""
        if package_filter.strip():
            pkg = package_filter.strip()
            filtered = [line for line in text.splitlines() if pkg in line]
            if filtered:
                return "\n".join(filtered)
        return text

    def start_activity(self, serial: str, package_name: str, activity_name: str) -> str:
        pkg = self.validate_package(package_name)
        act = self.validate_activity(activity_name)
        component = f"{pkg}/{act}"
        proc = self._run(["shell", "am", "start", "-n", component], serial=serial, timeout=15)
        if proc.returncode != 0:
            raise AdbError(proc.stderr.strip() or proc.stdout.strip() or f"启动 {component} 失败")
        return proc.stdout.strip() or f"已启动 {component}"

    def clear_app_data(self, serial: str, package_name: str) -> str:
        pkg = self.validate_package(package_name)
        proc = self._run(["shell", "pm", "clear", pkg], serial=serial, timeout=15)
        if proc.returncode != 0:
            raise AdbError(proc.stderr.strip() or proc.stdout.strip() or f"清除 {pkg} 数据失败")
        return proc.stdout.strip() or f"已清除 {pkg} 应用数据"
