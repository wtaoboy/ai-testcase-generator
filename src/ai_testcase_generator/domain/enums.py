"""Domain enums aligned with PRD V1.0."""

from __future__ import annotations

from enum import StrEnum


class ProjectStatus(StrEnum):
    ACTIVE = "active"
    ARCHIVED = "archived"


class Priority(StrEnum):
    P0 = "P0"
    P1 = "P1"
    P2 = "P2"
    P3 = "P3"


class RequirementStatus(StrEnum):
    DRAFT = "draft"
    CONFIRMED = "confirmed"


class TestDimension(StrEnum):
    FUNCTIONAL_NORMAL = "正常业务场景"
    FUNCTIONAL_EXCEPTION = "异常业务场景"
    BOUNDARY = "边界值场景"
    PARAMETER_VALIDATION = "参数校验场景"
    STATE_TRANSITION = "状态流转场景"
    PERMISSION = "权限控制场景"
    CONCURRENCY = "并发场景"
    DATA_CONSISTENCY = "数据一致性场景"
    COMPATIBILITY = "兼容性场景"
    SECURITY = "安全性场景"


class DesignMethod(StrEnum):
    EQUIVALENCE_PARTITIONING = "等价类划分"
    BOUNDARY_VALUE = "边界值分析"
    DECISION_TABLE = "判定表"
    CAUSE_EFFECT = "因果图"
    STATE_TRANSITION = "状态迁移"
    SCENARIO = "场景法"
    ERROR_GUESSING = "错误推测"


class CaseType(StrEnum):
    NORMAL = "正常"
    EXCEPTION = "异常"
    BOUNDARY = "边界"
    SECURITY = "安全"
    PERFORMANCE = "并发"
    PERMISSION = "权限"
    STATE = "状态"


class AutomationStatus(StrEnum):
    AUTOMATABLE = "适合自动化"
    MANUAL_ONLY = "仅手工测试"
    AUTOMATED = "已自动化"


class ReviewStatus(StrEnum):
    DRAFT = "Draft"
    PENDING_REVIEW = "Pending Review"
    APPROVED = "Approved"
    REJECTED = "Rejected"
    ARCHIVED = "Archived"


class RiskLevel(StrEnum):
    LOW = "Low"
    MEDIUM = "Medium"
    HIGH = "High"


class SuiteReviewStatus(StrEnum):
    DRAFT = "Draft"
    APPROVED = "Approved"
    REJECTED = "Rejected"


class CodegenMode(StrEnum):
    UNIT_SOURCE = "unit_source"
    API_REAL = "api_real"


class ExecutionScope(StrEnum):
    ALL = "all"
    SINGLE = "single"
    BATCH = "batch"
    MODULE = "module"
    TAG = "tag"


class ExecutionStatus(StrEnum):
    PASSED = "Passed"
    FAILED = "Failed"
    ERROR = "Error"
    SKIPPED = "Skipped"
    TIMEOUT = "Timeout"


class RepairStatus(StrEnum):
    SUCCESS = "修复成功"
    FAILED = "修复失败"
    NEEDS_REVIEW = "需要人工确认"
    NOT_RECOMMENDED = "不建议自动修复"


class MutationOperator(StrEnum):
    ARITHMETIC = "算术运算符替换"
    COMPARISON = "比较运算符替换"
    BOOLEAN = "布尔逻辑替换"
    CONDITION = "条件判断修改"
    CONSTANT = "常量替换"
    RETURN_VALUE = "返回值替换"


class MutantStatus(StrEnum):
    KILLED = "Killed"
    SURVIVED = "Survived"
    ERROR = "Error"
    TIMEOUT = "Timeout"
    NOT_COVERED = "Not Covered"
    INVALID = "Invalid"


class AndroidDeviceStatus(StrEnum):
    ONLINE = "device"
    OFFLINE = "offline"
    UNAUTHORIZED = "unauthorized"
    EMULATOR = "emulator"
    UNKNOWN = "unknown"


class AndroidLocatorStrategy(StrEnum):
    ID = "id"
    ACCESSIBILITY_ID = "accessibility_id"
    TEXT = "text"
    ANDROID_UIAUTOMATOR = "android_uiautomator"
    XPATH = "xpath"


class AndroidUIAction(StrEnum):
    LAUNCH_APP = "launch_app"
    WAIT_VISIBLE = "wait_visible"
    TAP = "tap"
    INPUT_TEXT = "input_text"
    CLEAR_TEXT = "clear_text"
    SWIPE = "swipe"
    SCROLL_TO = "scroll_to"
    PRESS_BACK = "press_back"
    ASSERT_TEXT = "assert_text"
    ASSERT_EXISTS = "assert_exists"
    ASSERT_NOT_EXISTS = "assert_not_exists"
    SCREENSHOT = "screenshot"


class AndroidFramework(StrEnum):
    APPIUM_UIAUTOMATOR2 = "appium_uiautomator2"
    UIAUTOMATOR2_PYTHON = "uiautomator2_python"


class AndroidExecutionMode(StrEnum):
    DRY_RUN = "dry_run"
    APPIUM = "appium"
    UIAUTOMATOR2 = "uiautomator2"


class AndroidLogLevel(StrEnum):
    VERBOSE = "V"
    DEBUG = "D"
    INFO = "I"
    WARN = "W"
    ERROR = "E"
    FATAL = "F"


class AndroidStabilityType(StrEnum):
    JAVA_CRASH = "Java Crash"
    NATIVE_CRASH = "Native Crash"
    ANR = "ANR"


class AndroidFailureCategory(StrEnum):
    APP_CRASH = "APP_CRASH"
    APP_ANR = "APP_ANR"
    LOCATOR_NOT_FOUND = "LOCATOR_NOT_FOUND"
    TIMEOUT_WAIT = "TIMEOUT_WAIT"
    ENVIRONMENT_ERROR = "ENVIRONMENT_ERROR"
    ASSERTION_MISMATCH = "ASSERTION_MISMATCH"
    PERMISSION_OR_POPUP = "PERMISSION_OR_POPUP"
    UNKNOWN = "UNKNOWN"
