"""v1.1.0 Android Logcat, Crash (Java/Native), and ANR analysis service."""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ai_testcase_generator.config import Settings, get_settings
from ai_testcase_generator.domain.enums import AndroidStabilityType, RiskLevel
from ai_testcase_generator.domain.schemas import (
    AndroidLogAnalyzeRequest,
    AndroidLogEntry,
    AndroidStabilityIssue,
)
from ai_testcase_generator.infrastructure.adb_client import AdbClient, AdbError
from ai_testcase_generator.infrastructure.database import (
    AndroidLogAnalysisORM,
    ProjectORM,
)
from ai_testcase_generator.services.codegen_service import ValidationError
from ai_testcase_generator.services.project_service import NotFoundError, record_operation

_THREADTIME_RE = re.compile(
    r"^(?P<ts>\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2}\.\d{3})\s+"
    r"(?P<pid>\d+)\s+(?P<tid>\d+)\s+"
    r"(?P<level>[VDIWEFA])\s+(?P<tag>[^:]+?)\s*:\s?(?P<msg>.*)$"
)
_BRIEF_RE = re.compile(
    r"^(?P<level>[VDIWEFA])/(?P<tag>[^(\s]+)\s*\(\s*(?P<pid>\d+)\):\s?(?P<msg>.*)$"
)
_TIME_RE = re.compile(
    r"^(?P<ts>\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2}\.\d{3})\s+"
    r"(?P<level>[VDIWEFA])/(?P<tag>[^(\s]+)\s*\(\s*(?P<pid>\d+)\):\s?(?P<msg>.*)$"
)

_LEVEL_ORDER = {"V": 0, "D": 1, "I": 2, "W": 3, "E": 4, "F": 5, "A": 5}

SAMPLE_LOGCAT_CONTENT = "\n".join(
    [
        "03-18 14:20:01.102  4102  4102 I ActivityTaskManager: "
        "START u0 {cmp=com.demo.shop/.ui.login.LoginActivity}",
        "03-18 14:20:01.415  4102  4128 D LoginViewModel: "
        "Requesting SMS/password login for user=138****8000",
        "03-18 14:20:02.089  4102  4155 W OkHttpClient: "
        "HTTP 503 Service Unavailable on POST /api/v1/auth/login (retry=1)",
        "03-18 14:20:02.410  4102  4155 E OkHttpClient: "
        "java.net.SocketTimeoutException: failed to connect to "
        "api.demo.shop/10.0.2.2 (port 8080) after 5000ms",
        "03-18 14:20:03.004  4102  4102 W PermissionManager: "
        "Permission Denial: reading com.android.providers.contacts "
        "requires android.permission.READ_CONTACTS",
        "03-18 14:20:04.210  4102  4102 E AndroidRuntime: FATAL EXCEPTION: main",
        "03-18 14:20:04.210  4102  4102 E AndroidRuntime: Process: com.demo.shop, PID: 4102",
        "03-18 14:20:04.211  4102  4102 E AndroidRuntime: "
        "java.lang.NullPointerException: Attempt to invoke virtual method "
        "'java.lang.String com.demo.shop.model.UserProfile.getToken()' on a null object reference",
        "03-18 14:20:04.211  4102  4102 E AndroidRuntime: \t"
        "at com.demo.shop.ui.login.LoginActivity.onLoginSuccess(LoginActivity.kt:142)",
        "03-18 14:20:04.211  4102  4102 E AndroidRuntime: \t"
        "at com.demo.shop.ui.login.LoginViewModel.handleResponse(LoginViewModel.kt:88)",
        "03-18 14:20:04.211  4102  4102 E AndroidRuntime: \t"
        "at android.os.Handler.dispatchMessage(Handler.java:106)",
        "03-18 14:20:09.512  1204  1250 E ActivityManager: "
        "ANR in com.demo.shop (com.demo.shop/.ui.login.LoginActivity)",
        "03-18 14:20:09.512  1204  1250 E ActivityManager: PID: 4102",
        "03-18 14:20:09.512  1204  1250 E ActivityManager: "
        "Reason: Input dispatching timed out (Waiting to send non-key event "
        "because the touched window has not finished processing certain input events)",
        "03-18 14:20:09.513  1204  1250 E ActivityManager: Load: 3.45 / 2.88 / 2.10",
        "03-18 14:20:09.513  1204  1250 E ActivityManager: "
        "CPU usage from 0ms to 5120ms later: 92% 4102/com.demo.shop: 86% user + 6% kernel",
        '03-18 14:20:09.514  4102  4102 W art     : "main" prio=5 tid=1 BLOCKED',
        "03-18 14:20:09.514  4102  4102 W art     :   "
        "at com.demo.shop.storage.TokenDatabase.writeSync(TokenDatabase.kt:67)",
        "03-18 14:20:09.514  4102  4102 W art     :   "
        "- waiting to lock <0x0a1b2c3d> held by thread 19",
        "03-18 14:20:12.880  4210  4290 F DEBUG   : "
        "*** *** *** *** *** *** *** *** *** *** *** *** *** *** *** ***",
        "03-18 14:20:12.880  4210  4290 F DEBUG   : "
        "pid: 4210, tid: 4290, name: RenderThread  >>> com.demo.shop <<<",
        "03-18 14:20:12.881  4210  4290 F DEBUG   : "
        "signal 11 (SIGSEGV), code 1 (SEGV_MAPERR), fault addr 0x0000000000000018",
        "03-18 14:20:12.881  4210  4290 F DEBUG   : backtrace:",
        "03-18 14:20:12.881  4210  4290 F DEBUG   :       "
        "#00 pc 0000000000048a1c  /data/app/com.demo.shop/lib/arm64/"
        "libimage_decoder.so (decodeFrame+124)",
        "03-18 14:20:12.881  4210  4290 F DEBUG   :       "
        "#01 pc 0000000000012c08  /system/lib64/libhwui.so",
    ]
)


class AndroidLogService:
    """Parses Android Logcat streams and diagnoses Java Crash, Native Crash, and ANR."""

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
    def get_sample_logcat() -> dict[str, str]:
        return {
            "title": "优购商城登录回归 Logcat 示例（含 Java Crash / ANR / Native Crash）",
            "package_filter": "com.demo.shop",
            "logcat_content": SAMPLE_LOGCAT_CONTENT,
        }

    @staticmethod
    def _fingerprint(kind: str, key_a: str, key_b: str) -> str:
        raw = f"{kind}|{key_a.strip()}|{key_b.strip()}".encode("utf-8", errors="ignore")
        return hashlib.sha1(raw).hexdigest()[:12].upper()

    @staticmethod
    def parse_line(line: str, line_no: int) -> AndroidLogEntry | None:
        stripped = line.rstrip("\r\n")
        if not stripped.strip():
            return None
        for pattern in (_THREADTIME_RE, _TIME_RE, _BRIEF_RE):
            m = pattern.match(stripped)
            if m:
                gd = m.groupdict()
                return AndroidLogEntry(
                    timestamp=gd.get("ts", ""),
                    pid=gd.get("pid", ""),
                    tid=gd.get("tid", ""),
                    level=gd.get("level", "I"),
                    tag=gd.get("tag", "").strip(),
                    message=gd.get("msg", ""),
                    line_no=line_no,
                )
        return None

    @staticmethod
    def _java_crash_suggestion(exc_text: str) -> str:
        lower = exc_text.lower()
        if "nullpointerexception" in lower:
            return (
                "空指针异常：检查响应对象/View 引用判空及 Kotlin 可空类型安全调用，"
                "避免在回调未就绪时访问属性。"
            )
        if "outofmemoryerror" in lower:
            return (
                "内存溢出 OOM：排查大图片未压缩解码、Bitmap 泄漏或静态 Context 引用，"
                "使用 Profiler 检查堆内存。"
            )
        if "activitynotfoundexception" in lower:
            return (
                "Activity 未注册或 Intent 隐式匹配失败："
                "检查 AndroidManifest.xml 声明与跳转参数。"
            )
        if "networkonmainthreadexception" in lower:
            return "主线程执行网络 IO：将网络请求迁移至协程 Dispatchers.IO 或后台线程池。"
        if "illegalstateexception" in lower:
            return "非法生命周期状态：检查 Fragment/Activity 已销毁后是否仍提交事务或更新 UI。"
        if "securityexception" in lower:
            return "权限缺失导致崩溃：确认运行时权限动态申请及 Android 13+/14+ 细粒度权限适配。"
        return "定位堆栈顶层业务帧并补充异常兜底保护与对应单元测试。"

    @staticmethod
    def _anr_suggestion(reason: str, stack_text: str) -> str:
        combined = f"{reason}\n{stack_text}".lower()
        if "waiting to lock" in combined or "blocked" in combined:
            return (
                "主线程存在锁竞争阻塞（BLOCKED）：减少锁粒度，"
                "避免主线程与后台线程争用同一数据库/同步锁。"
            )
        if "input dispatching timed out" in combined:
            return "输入事件分发超时（>5s）：排查主线程耗时磁盘 IO、同步数据库写入或复杂布局渲染。"
        if "broadcast" in combined:
            return "BroadcastReceiver 超时：将 onReceive 中的耗时逻辑移至 WorkManager / 后台线程。"
        if "service" in combined:
            return (
                "Service 启动或执行超时：检查 startForeground 调用时机及 "
                "onStartCommand 耗时操作。"
            )
        return "结合主线程堆栈排查主线程阻塞调用（IO、同步锁、主线程网络或死循环）。"

    @classmethod
    def extract_stability_issues(cls, raw_text: str) -> list[AndroidStabilityIssue]:
        lines = raw_text.splitlines()
        issues: list[AndroidStabilityIssue] = []
        seen_fps: set[str] = set()
        n = len(lines)
        i = 0

        while i < n:
            line = lines[i]

            # 1. Java/Kotlin FATAL EXCEPTION
            if "FATAL EXCEPTION:" in line:
                start_line = i + 1
                thread_match = re.search(r"FATAL EXCEPTION:\s*(\S+)", line)
                thread_name = thread_match.group(1) if thread_match else "main"
                block = [line]
                j = i + 1
                process_name = ""
                pid = ""
                exc_line = ""
                caused_by = ""
                top_frame = ""
                while j < min(n, i + 45):
                    nxt = lines[j]
                    if j > i + 1 and ("FATAL EXCEPTION:" in nxt or "ANR in " in nxt):
                        break
                    if (
                        "AndroidRuntime" in nxt
                        or nxt.strip().startswith(("at ", "Caused by:", "Process:", "..."))
                        or re.search(r"[A-Za-z0-9_.]+(?:Exception|Error)\b", nxt)
                    ):
                        block.append(nxt)
                        proc_m = re.search(r"Process:\s*([^,\s]+),\s*PID:\s*(\d+)", nxt)
                        if proc_m:
                            process_name = proc_m.group(1)
                            pid = proc_m.group(2)
                        elif "Caused by:" in nxt:
                            caused_by = nxt.split("Caused by:", 1)[1].strip()
                        elif not exc_line and re.search(
                            r"[A-Za-z0-9_.]+(?:Exception|Error)\b", nxt
                        ):
                            exc_part = nxt.split("AndroidRuntime:", 1)[-1].strip()
                            exc_line = exc_part
                        elif not top_frame and ("\tat " in nxt or nxt.strip().startswith("at ")):
                            frame = nxt.strip()
                            if "AndroidRuntime:" in frame:
                                frame = frame.split("AndroidRuntime:", 1)[1].strip()
                            if frame.startswith("at ") and not frame.startswith(
                                ("at android.", "at java.", "at com.android.")
                            ):
                                top_frame = frame
                    elif len(block) > 3:
                        break
                    j += 1

                exc_display = caused_by or exc_line or "Java Fatal Exception"
                fp = cls._fingerprint("JAVA_CRASH", exc_display.split(":", 1)[0], top_frame)
                if fp not in seen_fps:
                    seen_fps.add(fp)
                    issues.append(
                        AndroidStabilityIssue(
                            issue_type=AndroidStabilityType.JAVA_CRASH,
                            severity=RiskLevel.HIGH,
                            fingerprint=fp,
                            process_name=process_name,
                            pid=pid,
                            thread_name=thread_name,
                            exception_or_signal=exc_display[:260],
                            reason=f"线程 {thread_name} 发生未捕获异常导致应用闪退",
                            top_frame=top_frame[:240],
                            stack_trace="\n".join(block[:25]),
                            line_no=start_line,
                            suggestion=cls._java_crash_suggestion(exc_display),
                        )
                    )
                i = j
                continue

            # 2. Native Crash (Tombstone / DEBUG)
            if (
                "*** *** *** *** *** ***" in line
                or re.search(r"Fatal signal \d+", line)
                or re.search(r"signal \d+\s*\(SIG[A-Z]+\)", line)
            ):
                start_line = i + 1
                block = [line]
                j = i + 1
                process_name = ""
                pid = ""
                thread_name = ""
                sig_desc = ""
                top_frame = ""
                while j < min(n, i + 35):
                    nxt = lines[j]
                    if j > i + 1 and (
                        "*** *** *** *** *** ***" in nxt
                        or "FATAL EXCEPTION:" in nxt
                        or "ANR in " in nxt
                    ):
                        break
                    if (
                        "DEBUG" in nxt
                        or "libc" in nxt
                        or "backtrace:" in nxt
                        or "#0" in nxt
                        or "signal " in nxt
                        or "pid:" in nxt
                    ):
                        block.append(nxt)
                        pid_m = re.search(
                            r"pid:\s*(\d+),\s*tid:\s*\d+,\s*name:\s*([^>]+?)>>>\s*([^\s<]+)",
                            nxt,
                        )
                        if pid_m:
                            pid = pid_m.group(1)
                            thread_name = pid_m.group(2).strip()
                            process_name = pid_m.group(3).strip()
                        sig_m = re.search(r"((?:Fatal )?signal \d+[^\n]*)", nxt)
                        if sig_m and not sig_desc:
                            sig_desc = sig_m.group(1).strip()
                        if "#00 " in nxt and not top_frame:
                            top_frame = nxt.split("#00", 1)[1].strip()
                    elif len(block) > 4:
                        break
                    j += 1

                if sig_desc or top_frame:
                    fp = cls._fingerprint("NATIVE_CRASH", sig_desc[:60], top_frame[:80])
                    if fp not in seen_fps:
                        seen_fps.add(fp)
                        issues.append(
                            AndroidStabilityIssue(
                                issue_type=AndroidStabilityType.NATIVE_CRASH,
                                severity=RiskLevel.HIGH,
                                fingerprint=fp,
                                process_name=process_name,
                                pid=pid,
                                thread_name=thread_name or "native",
                                exception_or_signal=sig_desc or "Native Signal Crash",
                                reason="Native 层发生内存越界/空指针解引用或非法信号终止",
                                top_frame=f"#00 {top_frame}".strip()[:240],
                                stack_trace="\n".join(block[:25]),
                                line_no=start_line,
                                suggestion=(
                                    "使用 ndk-stack / addr2line 对齐对应版本符号表（.so）还原行号，"
                                    "排查野指针、数组越界或 JNI 局部引用泄漏。"
                                ),
                            )
                        )
                i = j
                continue

            # 3. ANR detection
            anr_m = re.search(r"ANR in\s+([^\s(]+)(?:\s*\(([^)]+)\))?", line)
            if anr_m:
                start_line = i + 1
                process_name = anr_m.group(1).strip()
                component = (anr_m.group(2) or "").strip()
                block = [line]
                j = i + 1
                pid = ""
                reason = ""
                top_frame = ""
                while j < min(n, i + 30):
                    nxt = lines[j]
                    if j > i + 1 and (
                        "ANR in " in nxt
                        or "FATAL EXCEPTION:" in nxt
                        or "*** *** *** *** *** ***" in nxt
                    ):
                        break
                    if any(
                        tok in nxt
                        for tok in (
                            "ActivityManager",
                            "PID:",
                            "Reason:",
                            "Load:",
                            "CPU usage",
                            '"main"',
                            "at ",
                            "waiting to lock",
                            "BLOCKED",
                            "TIMED_WAITING",
                        )
                    ):
                        block.append(nxt)
                        pm = re.search(r"PID:\s*(\d+)", nxt)
                        if pm and not pid:
                            pid = pm.group(1)
                        rm = re.search(r"Reason:\s*(.+)$", nxt)
                        if rm and not reason:
                            reason = rm.group(1).strip()
                        if not top_frame and "at " in nxt and "ActivityManager" not in nxt:
                            top_frame = nxt.split("at ", 1)[1].strip()
                    elif len(block) > 4:
                        break
                    j += 1

                reason_text = reason or (f"ANR 组件: {component}" if component else "主线程无响应")
                fp = cls._fingerprint("ANR", process_name, reason_text[:80])
                if fp not in seen_fps:
                    seen_fps.add(fp)
                    issues.append(
                        AndroidStabilityIssue(
                            issue_type=AndroidStabilityType.ANR,
                            severity=RiskLevel.HIGH,
                            fingerprint=fp,
                            process_name=process_name,
                            pid=pid,
                            thread_name="main",
                            exception_or_signal=f"ANR ({component or process_name})",
                            reason=reason_text[:280],
                            top_frame=f"at {top_frame}" if top_frame else "",
                            stack_trace="\n".join(block[:25]),
                            line_no=start_line,
                            suggestion=cls._anr_suggestion(reason_text, "\n".join(block)),
                        )
                    )
                i = j
                continue

            i += 1

        return issues

    @classmethod
    def analyze_logcat_text(
        cls,
        raw_text: str,
        package_filter: str = "",
        min_level: str = "V",
        tag_filter: str = "",
        keyword: str = "",
    ) -> dict[str, Any]:
        lines = raw_text.splitlines()
        min_rank = _LEVEL_ORDER.get(min_level.upper(), 0)
        pkg_f = package_filter.strip().lower()
        tag_f = tag_filter.strip().lower()
        kw_f = keyword.strip().lower()

        level_counts: Counter[str] = Counter()
        error_tags: Counter[str] = Counter()
        error_highlights: list[AndroidLogEntry] = []
        network_errors: list[str] = []
        permission_errors: list[str] = []
        parsed_count = 0

        # Resolve PIDs associated with the target package so same-process W/I/D logs are retained
        package_pids: set[str] = set()
        if pkg_f:
            for idx, line in enumerate(lines, start=1):
                if pkg_f in line.lower():
                    parsed = cls.parse_line(line, idx)
                    if parsed and parsed.pid:
                        package_pids.add(parsed.pid)
                    pm = re.search(r"PID:\s*(\d+)", line)
                    if pm:
                        package_pids.add(pm.group(1))

        for idx, line in enumerate(lines, start=1):
            entry = cls.parse_line(line, idx)
            if entry is None:
                continue
            parsed_count += 1

            # Apply optional filters for entry aggregation
            if _LEVEL_ORDER.get(entry.level, 0) < min_rank:
                continue
            if tag_f and tag_f not in entry.tag.lower():
                continue
            if kw_f and kw_f not in line.lower():
                continue
            if (
                pkg_f
                and pkg_f not in line.lower()
                and entry.pid not in package_pids
                and entry.level not in {"E", "F", "A"}
            ):
                continue

            level_counts[entry.level] += 1
            if entry.level in {"E", "F", "A"}:
                error_tags[entry.tag] += 1
                if len(error_highlights) < 40:
                    error_highlights.append(entry)

            low_msg = entry.message.lower()
            if (
                any(
                    k in low_msg
                    for k in (
                        "sockettimeoutexception",
                        "unknownhostexception",
                        "connectexception",
                        "sslhandshakeexception",
                        "http 500",
                        "http 502",
                        "http 503",
                        "http 504",
                    )
                )
                and len(network_errors) < 15
            ):
                network_errors.append(f"L{idx} [{entry.tag}] {entry.message[:220]}")

            if (
                any(
                    k in low_msg
                    for k in (
                        "permission denial",
                        "securityexception",
                        "requires android.permission",
                    )
                )
                and len(permission_errors) < 15
            ):
                permission_errors.append(f"L{idx} [{entry.tag}] {entry.message[:220]}")

        stability_issues = cls.extract_stability_issues(raw_text)
        crash_count = sum(
            1
            for s in stability_issues
            if s.issue_type in {AndroidStabilityType.JAVA_CRASH, AndroidStabilityType.NATIVE_CRASH}
        )
        anr_count = sum(
            1 for s in stability_issues if s.issue_type == AndroidStabilityType.ANR
        )

        recommendations: list[str] = []
        if crash_count > 0:
            recommendations.append(
                f"检测到 {crash_count} 个应用崩溃（Java/Native Crash），阻断级风险，"
                "请优先修复堆栈顶层业务帧并补充回归测试。"
            )
        if anr_count > 0:
            recommendations.append(
                f"检测到 {anr_count} 个 ANR 无响应事件，"
                "请排查主线程锁阻塞、同步 IO 与输入事件分发超时。"
            )
        if network_errors:
            recommendations.append(
                f"检测到 {len(network_errors)} 条网络/服务端异常日志，"
                "建议核对测试环境接口稳定性与客户端超时重试策略。"
            )
        if permission_errors:
            recommendations.append(
                f"检测到 {len(permission_errors)} 条权限拒绝日志，"
                "建议在自动化前置步骤通过 `adb shell pm grant` 预授权或补充权限弹窗处理。"
            )
        if not recommendations:
            recommendations.append("未检测到崩溃、ANR 或高危错误日志，应用运行稳定性良好。")

        summary = (
            f"共分析 {len(lines)} 行日志（结构化解析 {parsed_count} 行），"
            f"检出 Crash {crash_count} 个、ANR {anr_count} 个、"
            f"Error/Fatal 日志 {level_counts.get('E', 0) + level_counts.get('F', 0)} 条、"
            f"网络异常 {len(network_errors)} 条、权限异常 {len(permission_errors)} 条。"
        )
        return {
            "total_lines": len(lines),
            "parsed_lines": parsed_count,
            "level_counts": dict(level_counts),
            "top_error_tags": dict(error_tags.most_common(10)),
            "crash_count": crash_count,
            "anr_count": anr_count,
            "stability_issues": stability_issues,
            "error_highlights": error_highlights,
            "network_errors": network_errors,
            "permission_errors": permission_errors,
            "summary": summary,
            "recommendations": recommendations,
        }

    def analyze_and_save_logcat(
        self,
        project_id: str,
        payload: AndroidLogAnalyzeRequest,
    ) -> AndroidLogAnalysisORM:
        self._ensure_project(project_id)
        raw_content = payload.logcat_content.strip()

        if payload.capture_from_device:
            if not payload.device_serial.strip():
                raise ValidationError("从设备采集 Logcat 时必须指定 device_serial")
            try:
                raw_content = self.adb.capture_logcat(
                    payload.device_serial.strip(),
                    max_lines=payload.max_lines,
                    package_filter=payload.package_filter.strip(),
                )
            except AdbError as exc:
                raise ValidationError(str(exc)) from exc

        if not raw_content:
            raise ValidationError("Logcat 日志内容不能为空")

        result = self.analyze_logcat_text(
            raw_content,
            package_filter=payload.package_filter,
            min_level=payload.min_level,
            tag_filter=payload.tag_filter,
            keyword=payload.keyword,
        )

        record = AndroidLogAnalysisORM(
            project_id=project_id,
            device_serial=payload.device_serial.strip(),
            title=payload.title.strip(),
            package_filter=payload.package_filter.strip(),
            total_lines=result["total_lines"],
            parsed_lines=result["parsed_lines"],
            level_counts=result["level_counts"],
            top_error_tags=result["top_error_tags"],
            crash_count=result["crash_count"],
            anr_count=result["anr_count"],
            stability_issues=[s.model_dump(mode="json") for s in result["stability_issues"]],
            error_highlights=[e.model_dump(mode="json") for e in result["error_highlights"]],
            network_errors=result["network_errors"],
            permission_errors=result["permission_errors"],
            summary=result["summary"],
            recommendations=result["recommendations"],
        )
        self.db.add(record)
        self.db.flush()
        record_operation(
            self.db,
            project_id,
            action="analyze_android_logcat",
            target_type="android_log_analysis",
            target_id=record.analysis_id,
            detail=(
                f"分析 Logcat「{record.title}」: Crash={record.crash_count}, "
                f"ANR={record.anr_count}"
            ),
        )
        self.db.commit()
        self.db.refresh(record)
        return record

    def list_log_analyses(self, project_id: str) -> list[AndroidLogAnalysisORM]:
        self._ensure_project(project_id)
        return list(
            self.db.scalars(
                select(AndroidLogAnalysisORM)
                .where(AndroidLogAnalysisORM.project_id == project_id)
                .order_by(AndroidLogAnalysisORM.created_at.desc())
            ).all()
        )
