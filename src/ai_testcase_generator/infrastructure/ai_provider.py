"""Unified AI model provider with local deterministic engine and OpenAI-compatible adapter."""

from __future__ import annotations

import ast
import json
import logging
import pprint
import re
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

import httpx

from ai_testcase_generator.config import Settings, get_settings
from ai_testcase_generator.domain.enums import (
    AutomationStatus,
    CaseType,
    DesignMethod,
    Priority,
    TestDimension,
)
from ai_testcase_generator.infrastructure.document_parser import DocumentSection
from ai_testcase_generator.infrastructure.logging_utils import redact_secrets

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class ExtractedRequirementDraft:
    title: str
    description: str
    module: str
    preconditions: list[str] = field(default_factory=list)
    business_rules: list[str] = field(default_factory=list)
    constraints: list[str] = field(default_factory=list)
    ambiguities: list[str] = field(default_factory=list)
    priority: Priority = Priority.P1
    source_file: str = "manual"
    source_location: str = "L1"


@dataclass(slots=True)
class GeneratedTestPointDraft:
    title: str
    module: str
    dimension: TestDimension
    design_method: DesignMethod
    description: str
    priority: Priority


@dataclass(slots=True)
class GeneratedTestCaseDraft:
    title: str
    module: str
    case_type: CaseType
    priority: Priority
    preconditions: list[str]
    test_data: dict[str, Any]
    steps: list[str]
    expected_result: str
    tags: list[str]
    automation_status: AutomationStatus
    source: str


@dataclass(slots=True)
class FailureAnalysisDraft:
    root_cause: str
    business_impact: str
    suggestion: str


@dataclass(slots=True)
class RepairProposalDraft:
    reason: str
    business_impact: str
    suggestion: str
    proposed_code: str
    confident: bool
    provider_used: str


@dataclass(slots=True)
class GeneratedPytestCodeDraft:
    code: str
    provider_used: str
    fallback_reason: str = ""
    test_data_map: dict[str, dict[str, Any]] | None = None


_REAL_API_FIXTURES = '''
@pytest.fixture(scope="module")
def api_client() -> httpx.Client:
    """Real HTTPX client targeting the actual service under test (no fake mock)."""
    base_url = os.environ.get("TARGET_BASE_URL", DEFAULT_BASE_URL).strip()
    if not base_url:
        pytest.fail(
            "未配置真实被测服务地址 TARGET_BASE_URL，"
            "无法执行真实接口测试（已禁用假 Mock 自测）"
        )
    with httpx.Client(base_url=base_url, timeout=15.0) as client:
        yield client


@pytest.fixture(scope="module")
def admin_headers() -> dict[str, str]:
    token = os.environ.get("TARGET_AUTH_TOKEN", "").strip()
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


@pytest.fixture(scope="module")
def case_dataset() -> dict[str, dict[str, Any]]:
    """Loads separated structured test data."""
    if DATA_FILE.exists():
        raw = DATA_FILE.read_text(encoding="utf-8")
        loaded: dict[str, dict[str, Any]] = json.loads(raw)
        return loaded
    return EMBEDDED_TEST_DATA
'''.strip()


class AIModelProvider(ABC):
    """Abstract AI provider decoupled from business services."""

    provider_name: str = "unknown"

    @abstractmethod
    def extract_requirements(
        self, sections: list[DocumentSection]
    ) -> list[ExtractedRequirementDraft]:
        """Convert parsed document sections into structured requirement drafts."""

    @abstractmethod
    def analyze_test_points(
        self,
        requirement: dict[str, Any],
        requested_dimensions: list[TestDimension] | None = None,
    ) -> list[GeneratedTestPointDraft]:
        """Generate structured test points for a requirement."""

    @abstractmethod
    def generate_test_case(
        self,
        requirement: dict[str, Any],
        test_point: dict[str, Any],
    ) -> GeneratedTestCaseDraft:
        """Generate a structured test case for a specific test point."""

    @abstractmethod
    def analyze_failure(
        self,
        failure_context: dict[str, Any],
    ) -> FailureAnalysisDraft:
        """Analyze a test execution failure and propose root cause & suggestions."""

    @abstractmethod
    def propose_repair(
        self,
        code: str,
        failure_context: dict[str, Any],
    ) -> RepairProposalDraft:
        """Propose a controlled repair preserving test intent and assertions."""

    @abstractmethod
    def generate_pytest_code(
        self,
        project_name: str,
        project_id: str,
        cases: list[dict[str, Any]],
        requirements_by_id: dict[str, dict[str, Any]],
        test_data_map: dict[str, dict[str, Any]],
        codegen_mode: str = "api_real",
        target_base_url: str = "",
        api_spec: str = "",
        target_module_name: str = "target_module",
        target_source_code: str = "",
    ) -> GeneratedPytestCodeDraft:
        """Generate real pytest tests targeting actual source code or live HTTP APIs."""

    def complete_json(self, system_prompt: str, user_prompt: str) -> dict[str, Any] | None:
        """Optional structured JSON completion hook for domain extensions."""
        return None

    def complete_code(self, system_prompt: str, user_prompt: str) -> str | None:
        """Optional code completion hook for domain extensions."""
        return None


class LocalRuleProvider(AIModelProvider):
    """Deterministic local provider ensuring full offline availability (PRD 6.1)."""

    provider_name: str = "local-rule-engine"

    _AMBIGUOUS_WORDS = ("等", "适当", "合理", "尽快", "可能", "大概", "待定", "TBD", "视情况")
    _BOUNDARY_HINTS = (
        "长度",
        "范围",
        "最大",
        "最小",
        "不超过",
        "至少",
        "上限",
        "下限",
        "个",
        "元",
        "秒",
        "次",
    )
    _PERMISSION_HINTS = ("权限", "角色", "登录", "管理员", "鉴权", "token", "认证", "授权")
    _STATE_HINTS = ("状态", "流转", "取消", "支付", "退款", "审核", "提交", "关闭", "启用", "禁用")
    _CONCURRENCY_HINTS = ("并发", "幂等", "重复提交", "库存", "锁", "抢购", "同时")
    _SECURITY_HINTS = (
        "密码",
        "加密",
        "注入",
        "XSS",
        "越权",
        "脱敏",
        "密钥",
        "API",
        "接口",
        "验证码",
    )

    def extract_requirements(
        self, sections: list[DocumentSection]
    ) -> list[ExtractedRequirementDraft]:
        drafts: list[ExtractedRequirementDraft] = []
        for sec in sections:
            lines = [line.strip(" -*\t") for line in sec.content.splitlines() if line.strip()]
            preconditions: list[str] = []
            business_rules: list[str] = []
            constraints: list[str] = []
            ambiguities: list[str] = []

            for line in lines:
                if any(k in line for k in ("前置", "前提", "已登录", "依赖")):
                    preconditions.append(line)
                elif any(
                    k in line for k in ("限制", "约束", "不超过", "必须", "范围", "必填", "格式")
                ):
                    constraints.append(line)
                elif len(line) >= 6:
                    business_rules.append(line)

            for word in self._AMBIGUOUS_WORDS:
                if word in sec.content:
                    ambiguities.append(f"文档包含模糊表述“{word}”，建议与产品确认具体验收标准")

            if not business_rules:
                business_rules.append(f"实现“{sec.title}”的核心业务流程")
            if not preconditions:
                preconditions.append("系统服务运行正常且测试数据已准备就绪")

            priority = Priority.P1
            lower_text = (sec.title + " " + sec.content).lower()
            if "p0" in lower_text or any(
                k in sec.content for k in ("核心", "登录", "支付", "下单")
            ):
                priority = Priority.P0
            elif "p2" in lower_text:
                priority = Priority.P2

            drafts.append(
                ExtractedRequirementDraft(
                    title=sec.title,
                    description=sec.content,
                    module=sec.module_hint or "核心模块",
                    preconditions=preconditions[:5],
                    business_rules=business_rules[:8],
                    constraints=constraints[:8],
                    ambiguities=ambiguities[:5],
                    priority=priority,
                    source_file=sec.source_file,
                    source_location=sec.source_location,
                )
            )
        return drafts

    def analyze_test_points(
        self,
        requirement: dict[str, Any],
        requested_dimensions: list[TestDimension] | None = None,
    ) -> list[GeneratedTestPointDraft]:
        title = str(requirement["title"])
        module = str(requirement.get("module", "核心模块"))
        priority = Priority(str(requirement.get("priority", "P1")))
        full_text = " ".join(
            [
                title,
                str(requirement.get("description", "")),
                " ".join(requirement.get("business_rules", [])),
                " ".join(requirement.get("constraints", [])),
            ]
        )

        selected: list[tuple[TestDimension, DesignMethod, str]] = [
            (
                TestDimension.FUNCTIONAL_NORMAL,
                DesignMethod.SCENARIO,
                f"验证“{title}”在合法输入和标准业务规则下主流程执行成功",
            ),
            (
                TestDimension.FUNCTIONAL_EXCEPTION,
                DesignMethod.ERROR_GUESSING,
                f"验证“{title}”在缺失关键数据或业务条件不满足时返回明确异常提示",
            ),
            (
                TestDimension.PARAMETER_VALIDATION,
                DesignMethod.EQUIVALENCE_PARTITIONING,
                f"验证“{title}”必填项为空、类型错误或格式非法时的参数校验逻辑",
            ),
        ]

        if any(k in full_text for k in self._BOUNDARY_HINTS) or re.search(r"\d+", full_text):
            selected.append(
                (
                    TestDimension.BOUNDARY,
                    DesignMethod.BOUNDARY_VALUE,
                    f"验证“{title}”在数值/长度/数量最小值、最大值及越界值处的行为",
                )
            )
        if any(k in full_text for k in self._STATE_HINTS):
            selected.append(
                (
                    TestDimension.STATE_TRANSITION,
                    DesignMethod.STATE_TRANSITION,
                    f"验证“{title}”合法状态流转以及非法状态跃迁拦截",
                )
            )
        if any(k in full_text for k in self._PERMISSION_HINTS):
            selected.append(
                (
                    TestDimension.PERMISSION,
                    DesignMethod.DECISION_TABLE,
                    f"验证未登录、无权限或跨用户越权访问“{title}”时被正确拒绝",
                )
            )
        if any(k in full_text for k in self._CONCURRENCY_HINTS):
            selected.append(
                (
                    TestDimension.CONCURRENCY,
                    DesignMethod.ERROR_GUESSING,
                    f"验证高并发或短时间重复提交“{title}”时的幂等性与数据一致性",
                )
            )
        if any(k in full_text for k in self._SECURITY_HINTS):
            selected.append(
                (
                    TestDimension.SECURITY,
                    DesignMethod.ERROR_GUESSING,
                    f"验证“{title}”对特殊字符注入、敏感信息泄露等安全风险的防护",
                )
            )

        if requested_dimensions:
            existing_dims = {d for d, _, _ in selected}
            for dim in requested_dimensions:
                if dim not in existing_dims:
                    selected.append(
                        (
                            dim,
                            DesignMethod.SCENARIO,
                            f"验证“{title}”在{dim.value}维度下的系统表现",
                        )
                    )
            selected = [item for item in selected if item[0] in set(requested_dimensions)]

        return [
            GeneratedTestPointDraft(
                title=f"{title} - {dim.value}",
                module=module,
                dimension=dim,
                design_method=method,
                description=desc,
                priority=priority if dim == TestDimension.FUNCTIONAL_NORMAL else Priority.P1,
            )
            for dim, method, desc in selected
        ]

    def generate_test_case(
        self,
        requirement: dict[str, Any],
        test_point: dict[str, Any],
    ) -> GeneratedTestCaseDraft:
        req_title = str(requirement["title"])
        module = str(test_point.get("module") or requirement.get("module", "核心模块"))
        dim = TestDimension(str(test_point["dimension"]))
        method = str(test_point.get("design_method", DesignMethod.SCENARIO.value))
        priority = Priority(str(test_point.get("priority", "P1")))
        preconditions = list(requirement.get("preconditions") or []) or [
            "测试环境可用，基础测试账号与依赖数据已初始化"
        ]
        constraints = list(requirement.get("constraints") or [])
        rules = list(requirement.get("business_rules") or [])

        case_type_map = {
            TestDimension.FUNCTIONAL_NORMAL: CaseType.NORMAL,
            TestDimension.FUNCTIONAL_EXCEPTION: CaseType.EXCEPTION,
            TestDimension.PARAMETER_VALIDATION: CaseType.EXCEPTION,
            TestDimension.BOUNDARY: CaseType.BOUNDARY,
            TestDimension.STATE_TRANSITION: CaseType.STATE,
            TestDimension.PERMISSION: CaseType.PERMISSION,
            TestDimension.CONCURRENCY: CaseType.PERFORMANCE,
            TestDimension.DATA_CONSISTENCY: CaseType.NORMAL,
            TestDimension.COMPATIBILITY: CaseType.NORMAL,
            TestDimension.SECURITY: CaseType.SECURITY,
        }
        case_type = case_type_map.get(dim, CaseType.NORMAL)

        test_data: dict[str, Any]
        steps: list[str]
        expected: str

        if dim == TestDimension.FUNCTIONAL_NORMAL:
            test_data = {
                "scenario": "valid_input",
                "target": req_title,
                "rule_ref": rules[0] if rules else "默认业务规则",
            }
            steps = [
                f"进入【{module}】模块并准备符合业务规则的有效输入数据",
                f"执行“{req_title}”核心操作并提交请求",
                "检查接口响应/页面提示以及持久化数据状态",
            ]
            rule_text = rules[0] if rules else req_title
            expected = f"操作成功返回预期结果，数据正确持久化，满足规则：{rule_text}"
        elif dim == TestDimension.BOUNDARY:
            constraint_hint = constraints[0] if constraints else "输入长度/数值上下限"
            test_data = {
                "boundary_min": 0,
                "boundary_min_valid": 1,
                "boundary_max_valid": 100,
                "boundary_overflow": 101,
                "constraint": constraint_hint,
            }
            steps = [
                f"针对“{req_title}”构造最小值、最小值-1、最大值、最大值+1 四组边界测试数据",
                "依次提交四组数据并记录系统响应码与校验提示",
                "核对边界内数据被正常处理，越界数据被拦截且未产生脏数据",
            ]
            expected = (
                f"边界内输入处理成功；超出约束（{constraint_hint}）"
                "的输入返回明确校验错误且无系统异常"
            )
        elif dim == TestDimension.PARAMETER_VALIDATION:
            test_data = {"missing_required": None, "invalid_format": "###invalid###", "empty": ""}
            steps = [
                f"构造缺失必填字段、空字符串及非法格式的请求参数调用“{req_title}”",
                "提交请求并捕获返回状态码与错误详情",
                "验证数据库未写入非法记录",
            ]
            expected = "系统返回 4xx 参数校验错误，错误信息准确指出非法字段，不发生 500 内部异常"
        elif dim == TestDimension.PERMISSION:
            test_data = {"auth_token": "expired_or_unauthorized_token", "role": "guest"}
            steps = [
                f"使用未登录凭证或无权限角色尝试访问“{req_title}”",
                "检查系统鉴权拦截响应",
                "尝试传入他人资源 ID 验证是否存在水平越权",
            ]
            expected = "系统拒绝未授权和越权请求（返回 401/403），不泄露敏感业务数据"
        elif dim == TestDimension.STATE_TRANSITION:
            test_data = {"initial_state": "invalid_or_completed", "action": req_title}
            steps = [
                f"将数据置为合法前置状态，执行“{req_title}”验证状态正确流转",
                f"在已终态或非法前置状态下再次触发“{req_title}”",
                "核对状态字段与流转日志",
            ]
            expected = "合法状态转换成功并记录变更；非法状态跃迁被拦截且原状态保持不变"
        elif dim == TestDimension.SECURITY:
            test_data = {
                "sql_payload": "' OR '1'='1",
                "xss_payload": "<script>alert(1)</script>",
            }
            steps = [
                f"在“{req_title}”输入字段中传入常见 SQL 注入与 XSS 测试载荷",
                "提交请求并检查返回内容、日志输出及数据库存储结果",
            ]
            expected = "输入被正确转义或拦截，不执行恶意脚本，不暴露堆栈或敏感凭据"
        elif dim == TestDimension.CONCURRENCY:
            test_data = {"concurrent_requests": 10, "idempotency_key": "same-request-key"}
            steps = [
                f"使用相同业务参数同时发起 10 个并发请求执行“{req_title}”",
                "统计成功与失败响应数量并核对最终数据余额/记录条数",
            ]
            expected = "系统保持幂等或正确加锁，不产生重复扣减、超卖或重复记录"
        else:
            test_data = {"scenario": "exception_case", "invalid_condition": True}
            steps = [
                f"构造触发“{req_title}”异常分支的业务条件",
                "执行操作并观察错误处理流程与事务回滚结果",
            ]
            expected = "系统优雅降级并返回清晰错误提示，关键业务数据完整回滚无残留"

        return GeneratedTestCaseDraft(
            title=f"[{dim.value}] {req_title}",
            module=module,
            case_type=case_type,
            priority=priority,
            preconditions=preconditions,
            test_data=test_data,
            steps=steps,
            expected_result=expected,
            tags=[module, dim.value, method],
            automation_status=AutomationStatus.AUTOMATABLE,
            source=self.provider_name,
        )

    def analyze_failure(self, failure_context: dict[str, Any]) -> FailureAnalysisDraft:
        assertion = str(failure_context.get("failure_assertion", ""))
        error_msg = str(failure_context.get("error_message", ""))
        traceback = str(failure_context.get("traceback", ""))
        combined = f"{assertion}\n{error_msg}\n{traceback}"
        module = str(failure_context.get("module") or "核心模块")
        req_title = str(failure_context.get("requirement_title") or "对应业务需求")

        if "TimeoutExpired" in combined or "timeout" in combined.lower():
            return FailureAnalysisDraft(
                root_cause="测试执行超过设定的安全超时阈值，疑似死循环、外部等待或阻塞调用。",
                business_impact=f"影响【{module}】中“{req_title}”的自动化回归稳定性。",
                suggestion="排查阻塞逻辑或超时等待配置，为网络/异步操作增加明确超时与 Mock。",
            )
        if "KeyError" in combined:
            return FailureAnalysisDraft(
                root_cause=(
                    f"测试代码访问了不存在的字典键（{error_msg or assertion}），"
                    "属于脚本字段名与测试数据结构不匹配。"
                ),
                business_impact=f"【{module}】“{req_title}”的测试数据解析中断，尚未验证核心业务断言。",
                suggestion=(
                    "核对 test_data.json / case_dataset 字段名"
                    "（如 input / expected_result / case_id），修正键名拼写。"
                ),
            )
        if "NameError" in combined:
            return FailureAnalysisDraft(
                root_cause=(
                    f"测试脚本存在未定义变量引用（{error_msg or assertion}），"
                    "属于代码编写或生成拼写错误。"
                ),
                business_impact=f"【{module}】“{req_title}”的自动化脚本无法正常运行到业务校验点。",
                suggestion="修正未定义的变量名，确保正确使用 fixture 参数与局部变量。",
            )
        if "AssertionError" in combined or "assert " in combined:
            return FailureAnalysisDraft(
                root_cause=(
                    f"核心断言未满足预期：{assertion or error_msg}。"
                    "可能是被测系统存在真实缺陷，或测试预期与最新需求存在偏差。"
                ),
                business_impact=(
                    f"直接关联【{module}】“{req_title}”的核心业务验收标准，"
                    "需优先确认是否为产品 Bug。"
                ),
                suggestion=(
                    "禁止为追求通过而删除断言！请先核对业务需求与接口返回，"
                    "确认为测试脚手架错误后再做受控修改。"
                ),
            )
        return FailureAnalysisDraft(
            root_cause=f"测试执行发生运行时异常：{error_msg or assertion or '未知异常'}。",
            business_impact=f"影响【{module}】“{req_title}”的自动化测试稳定性。",
            suggestion="查看异常堆栈定位出错行，补充前置 Fixture 初始化或参数类型保护。",
        )

    def propose_repair(
        self,
        code: str,
        failure_context: dict[str, Any],
    ) -> RepairProposalDraft:
        analysis = self.analyze_failure(failure_context)
        combined = "\n".join(
            [
                str(failure_context.get("failure_assertion", "")),
                str(failure_context.get("error_message", "")),
                str(failure_context.get("traceback", "")),
            ]
        )

        # Deterministic safe script-level repairs that strictly preserve assertions & test intent
        key_match = re.search(r"KeyError:\s*['\"]([^'\"]+)['\"]", combined)
        if key_match:
            bad_key = key_match.group(1)
            known_fixes = {
                "inputs": "input",
                "test_data": "input",
                "data": "input",
                "expected": "expected_result",
                "expect": "expected_result",
                "base_urls": "base_url",
                "url": "base_url",
                "caseId": "case_id",
            }
            replacement_key = known_fixes.get(bad_key)
            if replacement_key:
                repaired = code.replace(f"['{bad_key}']", f"['{replacement_key}']").replace(
                    f'["{bad_key}"]', f'["{replacement_key}"]'
                )
                if repaired != code:
                    return RepairProposalDraft(
                        reason=(
                            f"修复字典键名拼写错误：将 '{bad_key}' 修正为结构化字段 "
                            f"'{replacement_key}'，保留全部原始断言。"
                        ),
                        business_impact=analysis.business_impact,
                        suggestion=analysis.suggestion,
                        proposed_code=repaired,
                        confident=True,
                        provider_used=self.provider_name,
                    )

        name_match = re.search(
            r"NameError:\s*name\s*['\"]([^'\"]+)['\"]\s*is not defined", combined
        )
        if name_match:
            bad_name = name_match.group(1)
            known_var_fixes = {
                "paylaod": "payload",
                "payloads": "payload",
                "rec": "record",
                "records": "record",
                "ctx": "test_context",
                "context": "test_context",
                "caseId": "case_id",
            }
            replacement_var = known_var_fixes.get(bad_name)
            if replacement_var:
                repaired = re.sub(rf"\b{re.escape(bad_name)}\b", replacement_var, code)
                if repaired != code:
                    return RepairProposalDraft(
                        reason=(
                            f"修复未定义变量拼写错误：将 `{bad_name}` 修正为 "
                            f"`{replacement_var}`，不改变测试意图与断言。"
                        ),
                        business_impact=analysis.business_impact,
                        suggestion=analysis.suggestion,
                        proposed_code=repaired,
                        confident=True,
                        provider_used=self.provider_name,
                    )

        # For AssertionError or unrecognized runtime errors, never guess or delete assertions
        return RepairProposalDraft(
            reason=analysis.root_cause,
            business_impact=analysis.business_impact,
            suggestion=analysis.suggestion,
            proposed_code=code,
            confident=False,
            provider_used=self.provider_name,
        )

    @staticmethod
    def _infer_endpoint(req: dict[str, Any]) -> tuple[str, str]:
        text = f"{req.get('title', '')} {req.get('description', '')}"
        explicit = re.search(r"\b(GET|POST|PUT|PATCH|DELETE)\s+(/[A-Za-z0-9_/{}\-]+)", text)
        if explicit:
            return explicit.group(1), explicit.group(2)

        endpoint_hints = [
            (("优惠券", "券模板", "coupon"), ("POST", "/api/v1/coupons/templates")),
            (("订单", "下单", "order"), ("POST", "/api/v1/orders")),
            (("支付", "扣款", "payment", "pay"), ("POST", "/api/v1/payments")),
            (("登录", "验证码", "auth", "login"), ("POST", "/api/v1/auth/login")),
            (("用户", "账号", "user"), ("POST", "/api/v1/users")),
        ]
        lowered = text.lower()
        for keywords, target in endpoint_hints:
            if any(k in lowered for k in keywords):
                return target
        return "POST", "/api/v1/resources"

    @staticmethod
    def _extract_domain_rules(req: dict[str, Any]) -> dict[str, Any]:
        full_text = "\n".join(
            [
                str(req.get("title", "")),
                str(req.get("description", "")),
                " ".join(str(x) for x in req.get("business_rules", [])),
                " ".join(str(x) for x in req.get("constraints", [])),
            ]
        )
        statuses = re.findall(r"\b([A-Z][A-Z0-9_]{2,20})\b", full_text)
        unique_statuses = [
            s
            for s in dict.fromkeys(statuses)
            if s
            not in {"GET", "POST", "PUT", "PATCH", "DELETE", "HTTP", "API", "SQL", "XSS", "JWT"}
        ]
        quoted_msgs = re.findall(r"[“\"]([^”\"\n]{3,40})[”\"]", full_text)
        max_amount_match = re.search(r"面额[^\d]{0,12}(?:不超过|<=|最大|至)\s*(\d+)", full_text)
        max_total_match = re.search(
            r"(?:发放总量|总量|数量)[^\d]{0,12}(?:至|不超过|<=|-)(\d+)", full_text
        )
        return {
            "statuses": unique_statuses[:5],
            "error_messages": quoted_msgs[:5],
            "max_amount": int(max_amount_match.group(1)) if max_amount_match else 1000,
            "max_total": int(max_total_match.group(1)) if max_total_match else 100000,
        }

    @staticmethod
    def _inspect_primary_function(source_code: str) -> tuple[str, list[str]]:
        try:
            tree = ast.parse(source_code)
        except SyntaxError:
            return "", []
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and not node.name.startswith("_"):
                params = [arg.arg for arg in node.args.args]
                return node.name, params
        return "", []

    def _generate_unit_source_code(
        self,
        project_name: str,
        project_id: str,
        cases: list[dict[str, Any]],
        test_data_map: dict[str, dict[str, Any]],
        target_module_name: str,
        target_source_code: str,
    ) -> GeneratedPytestCodeDraft:
        func_name, params = self._inspect_primary_function(target_source_code)
        if not func_name:
            raise ValueError("目标源码中未检测到可测试的顶层函数定义")

        param_set = set(params)
        is_coupon_sig = {
            "amount",
            "threshold",
            "total_count",
            "per_user_limit",
            "role",
        }.issubset(param_set)

        enriched_data: dict[str, dict[str, Any]] = {k: dict(v) for k, v in test_data_map.items()}

        lines: list[str] = [
            '"""Real source-code data-driven pytest suite (unit-layer validation only).',
            "",
            f"Project: {project_name} ({project_id})",
            f"Target: {target_module_name}.{func_name}",
            f"Params: {', '.join(params)}",
            "Scope: 仅覆盖纯函数校验层，不替代 API/持久化/并发集成测试。",
            '"""',
            "",
            "from __future__ import annotations",
            "",
            "import json",
            "from pathlib import Path",
            "from typing import Any",
            "",
            "import pytest",
            "",
            f"from {target_module_name} import {func_name}",
            "",
            'DATA_FILE = Path(__file__).with_name("test_data.json")',
            "",
            "",
            "def _decode_value(val: Any) -> Any:",
            '    if val == "__NAN__":',
            '        return float("nan")',
            '    if val == "__INF__":',
            '        return float("inf")',
            '    if val == "__NINF__":',
            '        return float("-inf")',
            "    return val",
            "",
            "",
            "def _decode_kwargs(raw: dict[str, Any]) -> dict[str, Any]:",
            "    return {k: _decode_value(v) for k, v in raw.items()}",
            "",
            "",
            "@pytest.fixture(scope='module')",
            "def case_dataset() -> dict[str, dict[str, Any]]:",
            '    """Strict test_data.json loader (fails explicitly if missing)."""',
            "    if not DATA_FILE.exists():",
            '        pytest.fail(f"缺少测试数据文件: {DATA_FILE}，禁止静默回退默认值")',
            '    raw = DATA_FILE.read_text(encoding="utf-8")',
            "    loaded: dict[str, dict[str, Any]] = json.loads(raw)",
            "    return loaded",
            "",
        ]

        def _build_generic_kwargs(mode_kind: str) -> dict[str, Any]:
            defaults: dict[str, Any] = {}
            for p in params:
                pl = p.lower()
                if "role" in pl:
                    defaults[p] = "user" if mode_kind == "permission" else "admin"
                elif "amount" in pl or "price" in pl:
                    if mode_kind == "invalid":
                        defaults[p] = -10
                    elif mode_kind == "boundary":
                        defaults[p] = 1000
                    else:
                        defaults[p] = 50
                elif "threshold" in pl:
                    defaults[p] = 200
                elif "total" in pl or "stock" in pl:
                    defaults[p] = 100001 if mode_kind == "invalid" else 1000
                elif "limit" in pl or "count" in pl or "qty" in pl or "quantity" in pl:
                    defaults[p] = 2
                elif "flag" in pl or "vip" in pl or "is_" in pl:
                    defaults[p] = True
                else:
                    defaults[p] = 10
            return defaults

        for tc in cases:
            cid = str(tc["case_id"])
            fn_name = str(tc["fn_name"])
            case_type = str(tc["case_type"])

            # Build genuine data-driven samples stored directly in test_data.json
            samples: list[dict[str, Any]] = []
            if is_coupon_sig:
                if case_type == CaseType.PERMISSION.value:
                    for bad_role in (
                        "user",
                        "guest",
                        "Admin",
                        "ADMIN",
                        "admin ",
                        "",
                        None,
                        True,
                        False,
                        123,
                    ):
                        samples.append(
                            {
                                "kwargs": {
                                    "amount": -999,
                                    "threshold": 0,
                                    "total_count": 0,
                                    "per_user_limit": 0,
                                    "role": bad_role,
                                },
                                "expected_ok": False,
                                "expected_code": 403,
                                "expected_msg_sub": "权限",
                            }
                        )
                elif case_type == CaseType.SECURITY.value:
                    # Pure-function layer only validates input type & role rejection (no DB sink)
                    raw_in = tc.get("input") or {}
                    sql_s = str(raw_in.get("sql_payload", "' OR '1'='1"))
                    xss_s = str(raw_in.get("xss_payload", "<script>alert(1)</script>"))
                    samples.extend(
                        [
                            {
                                "kwargs": {
                                    "amount": 50,
                                    "threshold": 200,
                                    "total_count": 1000,
                                    "per_user_limit": 2,
                                    "role": sql_s,
                                },
                                "expected_ok": False,
                                "expected_code": 403,
                                "expected_msg_sub": "权限",
                            },
                            {
                                "kwargs": {
                                    "amount": xss_s,
                                    "threshold": 200,
                                    "total_count": 1000,
                                    "per_user_limit": 2,
                                    "role": "admin",
                                },
                                "expected_ok": False,
                                "expected_code": 400,
                                "expected_msg_sub": "数值",
                            },
                        ]
                    )
                elif case_type == CaseType.EXCEPTION.value:
                    invalid_rows: list[tuple[Any, Any, Any, Any, str]] = [
                        (0, 200, 1000, 2, "面额"),
                        (-0.01, 200, 1000, 2, "面额"),
                        (1000.01, 2000, 1000, 2, "面额"),
                        (1001, 2000, 1000, 99, "面额"),
                        (50, 49.99, 1000, 2, "门槛"),
                        (50, 0, 1000, 2, "门槛"),
                        (50, 200, 0, 2, "总量"),
                        (50, 200, 100001, 2, "总量"),
                        (50, 200, 1000, 0, "限领"),
                        (50, 200, 1000, 11, "限领"),
                        (True, 200, 1000, 2, "数值"),
                        (False, 200, 1000, 2, "数值"),
                        ("50", 200, 1000, 2, "数值"),
                        (None, 200, 1000, 2, "数值"),
                        ([10], 200, 1000, 2, "数值"),
                        ({"a": 1}, 200, 1000, 2, "数值"),
                        ("__NAN__", 200, 1000, 2, "数值"),
                        ("__INF__", 200, 1000, 2, "数值"),
                        ("__NINF__", 200, 1000, 2, "数值"),
                        (50, 200, 1.5, 2, "整数"),
                        (50, 200, True, 2, "整数"),
                        (50, 200, [1], 2, "整数"),
                        (50, 200, 1000, 1.5, "整数"),
                        (50, 200, 1000, False, "整数"),
                        (50, 200, 1000, {"a": 1}, "整数"),
                    ]
                    for amt, thr, total, lim, sub in invalid_rows:
                        samples.append(
                            {
                                "kwargs": {
                                    "amount": amt,
                                    "threshold": thr,
                                    "total_count": total,
                                    "per_user_limit": lim,
                                    "role": "admin",
                                },
                                "expected_ok": False,
                                "expected_code": 400,
                                "expected_msg_sub": sub,
                            }
                        )
                elif case_type == CaseType.BOUNDARY.value:
                    for amt, thr, total, lim, ratio in (
                        (1, 1, 1, 1, 1.0),
                        (1000, 1000, 100000, 10, 1.0),
                        (1, 3, 1, 1, 0.3333),
                    ):
                        samples.append(
                            {
                                "kwargs": {
                                    "amount": amt,
                                    "threshold": thr,
                                    "total_count": total,
                                    "per_user_limit": lim,
                                    "role": "admin",
                                },
                                "expected_ok": True,
                                "expected_code": 0,
                                "expected_status": "DRAFT",
                                "expected_ratio": ratio,
                            }
                        )
                else:
                    for amt, thr, total, lim, ratio in (
                        (50, 200, 1000, 2, 0.25),
                        (1, 3, 1, 1, 0.3333),
                    ):
                        samples.append(
                            {
                                "kwargs": {
                                    "amount": amt,
                                    "threshold": thr,
                                    "total_count": total,
                                    "per_user_limit": lim,
                                    "role": "admin",
                                },
                                "expected_ok": True,
                                "expected_code": 0,
                                "expected_status": "DRAFT",
                                "expected_ratio": ratio,
                            }
                        )
            else:
                mode_kind = (
                    "permission"
                    if case_type == CaseType.PERMISSION.value
                    else "invalid"
                    if case_type in {CaseType.EXCEPTION.value, CaseType.SECURITY.value}
                    else "boundary"
                    if case_type == CaseType.BOUNDARY.value
                    else "normal"
                )
                exp_ok = mode_kind in {"normal", "boundary"}
                exp_code = 403 if mode_kind == "permission" else (0 if exp_ok else 400)
                samples.append(
                    {
                        "kwargs": _build_generic_kwargs(mode_kind),
                        "expected_ok": exp_ok,
                        "expected_code": exp_code,
                    }
                )

            enriched_data[cid]["samples"] = samples

            lines.append(f"@pytest.mark.parametrize('case_id', [{cid!r}])")
            lines.append(
                f"def {fn_name}(case_dataset: dict[str, dict[str, Any]], case_id: str) -> None:"
            )
            layer_note = (
                "纯函数输入类型/权限防御，非 DB/API 注入 Sink"
                if case_type == CaseType.SECURITY.value
                else "数据驱动: 读取 test_data.json samples"
            )
            short_title = str(tc["title"])[:50]
            lines.append(f'    """{short_title}')
            lines.append(f"    Case {cid} / Req {tc['requirement_id']} ({layer_note})")
            lines.append('    """')
            lines.append("    record = case_dataset[case_id]")
            lines.append("    assert record['case_id'] == case_id")
            lines.append("    _input_meta = record['input']")
            lines.append("    assert isinstance(_input_meta, dict)")
            lines.append("    samples = record['samples']")
            lines.append("    assert samples, 'test_data.json 中缺少可执行样本 samples'")
            lines.append("    for sample in samples:")
            lines.append("        kwargs = _decode_kwargs(sample['kwargs'])")
            lines.append(f"        res = {func_name}(**kwargs)")
            lines.append("        if isinstance(res, dict):")
            lines.append("            assert res['ok'] is sample['expected_ok']")
            lines.append("            assert res['code'] == sample['expected_code']")
            lines.append("            if 'expected_msg_sub' in sample:")
            lines.append(
                "                assert sample['expected_msg_sub'] in str(res.get('message', ''))"
            )
            lines.append("            if 'expected_status' in sample:")
            lines.append("                assert res.get('status') == sample['expected_status']")
            lines.append("            if 'expected_ratio' in sample:")
            lines.append(
                "                assert res.get('discount_ratio') == sample['expected_ratio']"
            )
            lines.append("        else:")
            lines.append("            assert res is not None")
            lines.append("")

        return GeneratedPytestCodeDraft(
            code="\n".join(lines),
            provider_used=self.provider_name,
            test_data_map=enriched_data,
        )

    def generate_pytest_code(
        self,
        project_name: str,
        project_id: str,
        cases: list[dict[str, Any]],
        requirements_by_id: dict[str, dict[str, Any]],
        test_data_map: dict[str, dict[str, Any]],
        codegen_mode: str = "api_real",
        target_base_url: str = "",
        api_spec: str = "",
        target_module_name: str = "target_module",
        target_source_code: str = "",
    ) -> GeneratedPytestCodeDraft:
        if codegen_mode == "unit_source" and target_source_code.strip():
            return self._generate_unit_source_code(
                project_name=project_name,
                project_id=project_id,
                cases=cases,
                test_data_map=test_data_map,
                target_module_name=target_module_name,
                target_source_code=target_source_code,
            )

        default_req = next(iter(requirements_by_id.values()), {})
        _, default_path = self._infer_endpoint(default_req)
        domain_rules = self._extract_domain_rules(default_req)
        max_amount = domain_rules["max_amount"]
        max_total = domain_rules["max_total"]
        init_status = domain_rules["statuses"][0] if domain_rules["statuses"] else "CREATED"
        published_status = (
            domain_rules["statuses"][1] if len(domain_rules["statuses"]) > 1 else "PUBLISHED"
        )
        first_err_msg = (
            domain_rules["error_messages"][0] if domain_rules["error_messages"] else "参数校验失败"
        )

        lines: list[str] = [
            '"""Real-service pytest + httpx API test suite (zero fake mock server).',
            "",
            f"Project: {project_name} ({project_id})",
            "Usage: Configure TARGET_BASE_URL (and optional TARGET_AUTH_TOKEN) to test live API.",
            '"""',
            "",
            "from __future__ import annotations",
            "",
            "import json",
            "import os",
            "from pathlib import Path",
            "from typing import Any",
            "",
            "import httpx",
            "import pytest",
            "",
            'DATA_FILE = Path(__file__).with_name("test_data.json")',
            f"DEFAULT_BASE_URL = {target_base_url.strip()!r}",
            f"DEFAULT_ENDPOINT = {default_path!r}",
            f"MAX_AMOUNT = {max_amount}",
            f"MAX_TOTAL = {max_total}",
            f"INIT_STATUS = {init_status!r}",
            f"PUBLISHED_STATUS = {published_status!r}",
            f"EXPECTED_AMOUNT_ERROR = {first_err_msg!r}",
            "",
            "EMBEDDED_TEST_DATA: dict[str, dict[str, Any]] = "
            + pprint.pformat(
                {
                    k: {
                        **v,
                        "expected_result": str(v.get("expected_result", ""))[:28],
                    }
                    for k, v in test_data_map.items()
                },
                width=72,
                sort_dicts=False,
            ),
            "",
            _REAL_API_FIXTURES,
            "",
        ]

        for tc in cases:
            cid = str(tc["case_id"])
            fn_name = str(tc["fn_name"])
            req = requirements_by_id.get(str(tc["requirement_id"]), {})
            method, path = self._infer_endpoint(req)
            case_type = str(tc["case_type"])

            lines.append(f"@pytest.mark.parametrize('case_id', [{cid!r}])")
            lines.append(
                f"def {fn_name}("
                "api_client: httpx.Client, "
                "admin_headers: dict[str, str], "
                "case_dataset: dict[str, dict[str, Any]], "
                "case_id: str"
                ") -> None:"
            )
            lines.append(f'    """{tc["title"]}')
            lines.append("")
            lines.append(f"    Case ID: {cid} | Requirement ID: {tc['requirement_id']}")
            lines.append(
                f"    Module: {tc['module']} | Type: {case_type} | Priority: {tc['priority']}"
            )
            lines.append('    """')
            lines.append("    record = case_dataset[case_id]")
            lines.append("    payload = dict(record['input'])")
            lines.append(f"    endpoint = {path!r}")
            lines.append(f"    method = {method!r}")

            if case_type == CaseType.NORMAL.value:
                lines.extend(
                    [
                        "    request_body = {",
                        '        "name": f"自动化正常测试-{case_id}",',
                        '        "coupon_type": "FULL_REDUCTION",',
                        '        "amount": 50,',
                        '        "threshold": 200,',
                        '        "total_count": 1000,',
                        '        "per_user_limit": 2,',
                        '        "start_time": "2026-12-08T00:00:00Z",',
                        '        "end_time": "2026-12-31T23:59:59Z",',
                        "        **payload,",
                        "    }",
                        "    resp = api_client.request(",
                        "        method, endpoint, json=request_body, headers=admin_headers",
                        "    )",
                        "    assert resp.status_code in (200, 201), resp.text",
                        "    body = resp.json()",
                        '    assert body.get("code") == 0',
                        '    data = body.get("data", {})',
                        '    assert data.get("id") and data.get("status") == INIT_STATUS',
                    ]
                )
            elif case_type == CaseType.BOUNDARY.value:
                lines.extend(
                    [
                        "    valid_boundary = {",
                        '        "name": f"边界合法-{case_id}",',
                        '        "amount": MAX_AMOUNT,',
                        '        "total_count": MAX_TOTAL,',
                        '        "start_time": "2026-12-08T00:00:00Z",',
                        '        "end_time": "2026-12-31T23:59:59Z",',
                        "    }",
                        "    ok_resp = api_client.request(",
                        "        method, endpoint, json=valid_boundary, headers=admin_headers",
                        "    )",
                        "    assert ok_resp.status_code in (200, 201)",
                        "    overflow = {**valid_boundary, 'amount': MAX_AMOUNT + 1}",
                        "    bad_resp = api_client.request(",
                        "        method, endpoint, json=overflow, headers=admin_headers",
                        "    )",
                        "    assert bad_resp.status_code in (400, 422)",
                        '    assert bad_resp.json().get("code") != 0',
                    ]
                )
            elif case_type == CaseType.PERMISSION.value:
                lines.extend(
                    [
                        "    unauth = api_client.request(",
                        "        method, endpoint, json=payload, headers={}",
                        "    )",
                        "    assert unauth.status_code == 401",
                        '    guest_hdr = {"Authorization": "Bearer usr", "X-User-Role": "user"}',
                        "    forbid = api_client.request(",
                        "        method, endpoint, json=payload, headers=guest_hdr",
                        "    )",
                        "    assert forbid.status_code == 403",
                        '    assert "权限" in forbid.json().get("detail", "")',
                    ]
                )
            elif case_type == CaseType.STATE.value:
                lines.extend(
                    [
                        "    create_body = {",
                        "        'name': f'状态流转-{case_id}', 'amount': 20, 'total_count': 100",
                        "    }",
                        "    created = api_client.request(",
                        "        method, endpoint, json=create_body, headers=admin_headers",
                        "    )",
                        "    assert created.status_code in (200, 201)",
                        '    res_id = created.json()["data"]["id"]',
                        '    pub = api_client.patch(f"{endpoint}/{res_id}",',
                        '                           json={"action": "publish"},',
                        "                           headers=admin_headers)",
                        "    assert pub.status_code == 200",
                        '    assert pub.json()["data"]["status"] == PUBLISHED_STATUS',
                        '    illegal = api_client.patch(f"{endpoint}/{res_id}",',
                        '                               json={"amount": 99},',
                        "                               headers=admin_headers)",
                        "    assert illegal.status_code in (400, 409)",
                    ]
                )
            elif case_type == CaseType.PERFORMANCE.value:
                lines.extend(
                    [
                        '    idem_hdr = {**admin_headers, "Idempotency-Key": f"idem-{case_id}"}',
                        "    req_body = {",
                        "        'name': f'幂等验证-{case_id}', 'amount': 15, 'total_count': 50",
                        "    }",
                        "    first = api_client.request(",
                        "        method, endpoint, json=req_body, headers=idem_hdr",
                        "    )",
                        "    second = api_client.request(",
                        "        method, endpoint, json=req_body, headers=idem_hdr",
                        "    )",
                        "    assert first.status_code in (200, 201)",
                        "    assert second.status_code in (200, 201)",
                        '    assert first.json()["data"]["id"] == second.json()["data"]["id"]',
                    ]
                )
            elif case_type == CaseType.SECURITY.value:
                lines.extend(
                    [
                        "    attack_body = {",
                        '        "name": payload.get("xss_payload", "<script>alert(1)</script>"),',
                        '        "remark": payload.get("sql_payload", "\' OR \'1\'=\'1"),',
                        '        "amount": 10,',
                        "    }",
                        "    resp = api_client.request(",
                        "        method, endpoint, json=attack_body, headers=admin_headers",
                        "    )",
                        "    assert resp.status_code in (400, 422)",
                        '    assert "<script>" not in resp.text',
                    ]
                )
            else:
                lines.extend(
                    [
                        "    before = api_client.get(endpoint, headers=admin_headers).json()",
                        "    before_count = len(before.get('items', []))",
                        "    invalid_body = {'amount': 0, 'total_count': MAX_TOTAL + 1, **payload}",
                        "    resp = api_client.request(",
                        "        method, endpoint, json=invalid_body, headers=admin_headers",
                        "    )",
                        "    assert resp.status_code in (400, 422), resp.text",
                        "    err_body = resp.json()",
                        '    assert err_body.get("code") != 0',
                        '    assert bool(err_body.get("detail"))',
                        "    after = api_client.get(endpoint, headers=admin_headers).json()",
                        "    assert len(after.get('items', [])) == before_count",
                    ]
                )
            lines.append("")

        return GeneratedPytestCodeDraft(
            code="\n".join(lines),
            provider_used=self.provider_name,
        )


class OpenAICompatibleProvider(AIModelProvider):
    """OpenAI-compatible chat completions adapter with retries and safe fallback."""

    def __init__(self, settings: Settings, fallback: LocalRuleProvider | None = None) -> None:
        self.settings = settings
        self.fallback = fallback or LocalRuleProvider()
        self.provider_name = f"openai-compatible:{settings.llm_model}"
        self.last_error: str = ""

    @staticmethod
    def _strip_code_fences(raw: str) -> str:
        # Remove <think>...</think> blocks emitted by reasoning models
        text = re.sub(r"<think>[\s\S]*?</think>", "", raw, flags=re.IGNORECASE).strip()
        fenced = re.search(r"```(?:python|json)?\s*\n([\s\S]*?)```", text, flags=re.IGNORECASE)
        if fenced:
            return fenced.group(1).strip()
        if text.startswith("```"):
            text = re.sub(r"^```[a-zA-Z0-9_-]*\s*\n?", "", text)
            text = re.sub(r"\n?```\s*$", "", text)
        return text.strip()

    def _call_completion(
        self,
        system_prompt: str,
        user_prompt: str,
        json_mode: bool = True,
    ) -> str | None:
        api_key = self.settings.llm_api_key.get_secret_value().strip()
        if not api_key:
            self.last_error = "未配置 LLM_API_KEY"
            return None

        url = f"{self.settings.llm_base_url.rstrip('/')}/chat/completions"
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        candidate_models = [self.settings.llm_model] + [
            m.strip()
            for m in self.settings.llm_fallback_models.split(",")
            if m.strip() and m.strip() != self.settings.llm_model
        ]

        self.last_error = ""
        retryable_statuses = {429, 500, 502, 503, 504}
        timeout = httpx.Timeout(
            connect=15.0,
            read=self.settings.llm_timeout_seconds,
            write=30.0,
            pool=15.0,
        )
        for model_name in candidate_models:
            payload: dict[str, Any] = {
                "model": model_name,
                "temperature": 0.2,
                "stream": True,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
            }
            if json_mode:
                payload["response_format"] = {"type": "json_object"}

            for attempt in range(self.settings.llm_max_retries + 1):
                try:
                    chunks: list[str] = []
                    with (
                        httpx.Client(timeout=timeout) as client,
                        client.stream("POST", url, headers=headers, json=payload) as resp,
                    ):
                        if resp.status_code >= 400:
                            err_bytes = resp.read()
                            err_text = redact_secrets(
                                err_bytes.decode("utf-8", errors="ignore")[:200]
                            )
                            self.last_error = f"[{model_name}] HTTP {resp.status_code}: {err_text}"
                            logger.warning(
                                "LLM 请求失败 (%s attempt=%d/%d): %s",
                                model_name,
                                attempt + 1,
                                self.settings.llm_max_retries + 1,
                                self.last_error,
                            )
                            if resp.status_code not in retryable_statuses:
                                break
                            if attempt < self.settings.llm_max_retries:
                                time.sleep(1.5 * (attempt + 1))
                            continue

                        ctype = resp.headers.get("content-type", "").lower()
                        if "text/event-stream" not in ctype:
                            raw_body = resp.read().decode("utf-8", errors="ignore")
                            data = json.loads(raw_body)
                            choice0 = data["choices"][0]
                            if choice0.get("finish_reason") == "length":
                                self.last_error = (
                                    f"[{model_name}] 输出因长度/速率上限被截断"
                                    " (finish_reason=length)"
                                )
                                logger.warning(
                                    "LLM 响应被截断，尝试切换备用模型: %s", self.last_error
                                )
                                break
                            msg_content = str(choice0["message"].get("content") or "")
                            self.provider_name = f"openai-compatible:{model_name}"
                            return self._strip_code_fences(msg_content)

                        finish_reason = ""
                        for line in resp.iter_lines():
                            stripped = line.strip()
                            if not stripped or not stripped.startswith("data:"):
                                continue
                            data_str = stripped[5:].strip()
                            if data_str == "[DONE]":
                                break
                            try:
                                event = json.loads(data_str)
                            except json.JSONDecodeError:
                                continue
                            choices = event.get("choices")
                            if not isinstance(choices, list) or not choices:
                                continue
                            fr = choices[0].get("finish_reason")
                            if isinstance(fr, str) and fr:
                                finish_reason = fr
                            delta = choices[0].get("delta") or {}
                            piece = delta.get("content")
                            if isinstance(piece, str) and piece:
                                chunks.append(piece)

                    combined = "".join(chunks)
                    if finish_reason == "length":
                        self.last_error = (
                            f"[{model_name}] 流式输出因长度/速率上限被截断 (finish_reason=length)"
                        )
                        logger.warning("LLM 流式响应被截断，尝试切换备用模型: %s", self.last_error)
                        break
                    if combined.strip():
                        self.provider_name = f"openai-compatible:{model_name}"
                        return self._strip_code_fences(combined)
                    self.last_error = f"[{model_name}] LLM 流式响应未返回有效文本内容"
                except Exception as exc:
                    self.last_error = redact_secrets(f"[{model_name}] {type(exc).__name__}: {exc}")[
                        :200
                    ]
                    logger.warning(
                        "LLM 请求失败 (%s attempt=%d/%d): %s",
                        model_name,
                        attempt + 1,
                        self.settings.llm_max_retries + 1,
                        self.last_error,
                    )
                    if attempt < self.settings.llm_max_retries:
                        time.sleep(1.0 * (attempt + 1))
        return None

    def _call_json(self, system_prompt: str, user_prompt: str) -> dict[str, Any] | None:
        content = self._call_completion(system_prompt, user_prompt, json_mode=True)
        if not content:
            return None
        try:
            parsed = json.loads(content)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError as exc:
            self.last_error = f"JSONDecodeError: {exc.msg}"
        return None

    def extract_requirements(
        self, sections: list[DocumentSection]
    ) -> list[ExtractedRequirementDraft]:
        system_prompt = (
            "你是资深测试架构师。请从输入的需求片段中提取结构化需求，返回 JSON: "
            '{"requirements":[{"title":"","description":"","module":"","preconditions":[],'
            '"business_rules":[],"constraints":[],"ambiguities":[],"priority":"P0|P1|P2|P3",'
            '"source_location":""}]}。不确定的内容必须写入 ambiguities，禁止编造。'
        )
        section_payload = [
            {
                "title": s.title,
                "module_hint": s.module_hint,
                "source_location": s.source_location,
                "content": s.content[:2000],
            }
            for s in sections
        ]
        result = self._call_json(system_prompt, json.dumps(section_payload, ensure_ascii=False))
        if not result or not isinstance(result.get("requirements"), list):
            return self.fallback.extract_requirements(sections)

        source_file = sections[0].source_file if sections else "manual"
        drafts: list[ExtractedRequirementDraft] = []
        for item in result["requirements"]:
            if not isinstance(item, dict) or not item.get("title"):
                continue
            raw_prio = str(item.get("priority", "P1")).upper()
            prio = Priority(raw_prio) if raw_prio in {p.value for p in Priority} else Priority.P1
            drafts.append(
                ExtractedRequirementDraft(
                    title=str(item["title"])[:200],
                    description=str(item.get("description") or item["title"]),
                    module=str(item.get("module") or "核心模块")[:100],
                    preconditions=[str(x) for x in item.get("preconditions", []) if x],
                    business_rules=[str(x) for x in item.get("business_rules", []) if x],
                    constraints=[str(x) for x in item.get("constraints", []) if x],
                    ambiguities=[str(x) for x in item.get("ambiguities", []) if x],
                    priority=prio,
                    source_file=source_file,
                    source_location=str(item.get("source_location") or "AI 提取"),
                )
            )
        return drafts or self.fallback.extract_requirements(sections)

    def analyze_test_points(
        self,
        requirement: dict[str, Any],
        requested_dimensions: list[TestDimension] | None = None,
    ) -> list[GeneratedTestPointDraft]:
        allowed_dims = [d.value for d in (requested_dimensions or list(TestDimension))]
        allowed_methods = [m.value for m in DesignMethod]
        system_prompt = (
            "你是资深测试设计专家。请根据需求生成测试点 JSON: "
            '{"test_points":[{"title":"","dimension":"","design_method":"","description":"",'
            '"priority":"P0|P1|P2|P3"}]}。'
            f"dimension 必须取自 {allowed_dims}，design_method 必须取自 {allowed_methods}。"
        )
        result = self._call_json(system_prompt, json.dumps(requirement, ensure_ascii=False))
        if not result or not isinstance(result.get("test_points"), list):
            return self.fallback.analyze_test_points(requirement, requested_dimensions)

        drafts: list[GeneratedTestPointDraft] = []
        valid_dims = {d.value: d for d in TestDimension}
        valid_methods = {m.value: m for m in DesignMethod}
        for item in result["test_points"]:
            if not isinstance(item, dict) or not item.get("title"):
                continue
            dim = valid_dims.get(str(item.get("dimension")), TestDimension.FUNCTIONAL_NORMAL)
            method = valid_methods.get(str(item.get("design_method")), DesignMethod.SCENARIO)
            raw_prio = str(item.get("priority", "P1")).upper()
            prio = Priority(raw_prio) if raw_prio in {p.value for p in Priority} else Priority.P1
            drafts.append(
                GeneratedTestPointDraft(
                    title=str(item["title"])[:250],
                    module=str(requirement.get("module") or "核心模块")[:100],
                    dimension=dim,
                    design_method=method,
                    description=str(item.get("description") or item["title"]),
                    priority=prio,
                )
            )
        return drafts or self.fallback.analyze_test_points(requirement, requested_dimensions)

    def generate_test_case(
        self,
        requirement: dict[str, Any],
        test_point: dict[str, Any],
    ) -> GeneratedTestCaseDraft:
        system_prompt = (
            "你是资深自动化测试工程师。请根据需求与测试点生成结构化测试用例 JSON: "
            '{"title":"","case_type":"正常|异常|边界|安全|并发|权限|状态","priority":"P0|P1|P2|P3",'
            '"preconditions":[],"test_data":{},"steps":[],"expected_result":"","tags":[],'
            '"automation_status":"适合自动化|仅手工测试"}。'
            "steps 必须具体可执行，expected_result 必须可验证。"
        )
        user_prompt = json.dumps(
            {"requirement": requirement, "test_point": test_point}, ensure_ascii=False
        )
        result = self._call_json(system_prompt, user_prompt)
        if not result or not result.get("title") or not result.get("steps"):
            return self.fallback.generate_test_case(requirement, test_point)

        valid_types = {t.value: t for t in CaseType}
        valid_auto = {a.value: a for a in AutomationStatus}
        raw_prio = str(result.get("priority", "P1")).upper()
        prio = Priority(raw_prio) if raw_prio in {p.value for p in Priority} else Priority.P1
        test_data = result.get("test_data")
        if not isinstance(test_data, dict):
            test_data = {"input": test_data}
        return GeneratedTestCaseDraft(
            title=str(result["title"])[:250],
            module=str(test_point.get("module") or requirement.get("module") or "核心模块")[:100],
            case_type=valid_types.get(str(result.get("case_type")), CaseType.NORMAL),
            priority=prio,
            preconditions=[str(x) for x in result.get("preconditions", []) if x],
            test_data=test_data,
            steps=[str(x) for x in result.get("steps", []) if x],
            expected_result=str(result.get("expected_result") or ""),
            tags=[str(x) for x in result.get("tags", []) if x],
            automation_status=valid_auto.get(
                str(result.get("automation_status")), AutomationStatus.AUTOMATABLE
            ),
            source=self.provider_name,
        )

    def analyze_failure(self, failure_context: dict[str, Any]) -> FailureAnalysisDraft:
        system_prompt = (
            "你是资深自动化测试专家。请根据失败上下文分析失败原因，返回 JSON: "
            '{"root_cause":"","business_impact":"","suggestion":""}。'
            "禁止建议删除断言或修改原始需求。"
        )
        result = self._call_json(system_prompt, json.dumps(failure_context, ensure_ascii=False))
        if not result or not result.get("root_cause"):
            return self.fallback.analyze_failure(failure_context)
        return FailureAnalysisDraft(
            root_cause=str(result["root_cause"]),
            business_impact=str(result.get("business_impact") or "请核对关联业务模块"),
            suggestion=str(result.get("suggestion") or "请人工复核失败堆栈"),
        )

    def propose_repair(
        self,
        code: str,
        failure_context: dict[str, Any],
    ) -> RepairProposalDraft:
        system_prompt = (
            "你是资深测试开发工程师，请给出受控的 pytest 代码修复建议 JSON: "
            '{"reason":"","business_impact":"","suggestion":"","proposed_code":"",'
            '"confident":false}。铁律：1)必须保留原始测试意图和全部关键断言；'
            "2)严禁删除 assert、严禁使用 pytest.skip/xfail 或 except: pass 掩盖失败；"
            "3)若疑似被测业务缺陷，必须将 confident 设为 false 并保持原代码不变。"
        )
        user_payload = json.dumps(
            {"code": code, "failure_context": failure_context}, ensure_ascii=False
        )
        result = self._call_json(system_prompt, user_payload)
        if not result or not isinstance(result.get("proposed_code"), str):
            return self.fallback.propose_repair(code, failure_context)
        return RepairProposalDraft(
            reason=str(result.get("reason") or "AI 生成修复建议"),
            business_impact=str(result.get("business_impact") or "请核对关联业务规则"),
            suggestion=str(result.get("suggestion") or "请在人工确认 Diff 后应用"),
            proposed_code=result["proposed_code"],
            confident=bool(result.get("confident", False)),
            provider_used=self.provider_name,
        )

    @staticmethod
    def _extract_boundary_checklist(source_code: str) -> list[str]:
        """Extract comparison boundaries from target source AST to guide 100% mutant killing."""
        try:
            tree = ast.parse(source_code)
        except SyntaxError:
            return []
        items: list[str] = []
        seen: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Compare) and any(
                isinstance(op, (ast.Lt, ast.LtE, ast.Gt, ast.GtE)) for op in node.ops
            ):
                expr = ast.unparse(node)
                key = f"L{getattr(node, 'lineno', 0)}:{expr}"
                if key not in seen:
                    seen.add(key)
                    items.append(
                        f"L{getattr(node, 'lineno', 0)} `{expr}` -> "
                        "须同时覆盖等式合法边界与紧邻越界值以击杀 </<= 与 >/>= 变异"
                    )
        return items[:20]

    def generate_pytest_code(
        self,
        project_name: str,
        project_id: str,
        cases: list[dict[str, Any]],
        requirements_by_id: dict[str, dict[str, Any]],
        test_data_map: dict[str, dict[str, Any]],
        codegen_mode: str = "api_real",
        target_base_url: str = "",
        api_spec: str = "",
        target_module_name: str = "target_module",
        target_source_code: str = "",
    ) -> GeneratedPytestCodeDraft:
        if codegen_mode == "unit_source" and target_source_code.strip():
            boundary_checklist = self._extract_boundary_checklist(target_source_code)
            system_prompt = (
                "你是资深 Python 自动化测试与变异测试专家。请针对提供的【真实被测业务源码】"
                "编写达到质量门禁级（变异得分目标 100%、Ruff 0 错误）的 pytest 单元测试"
                "（用 ```python 包裹，不要输出解释）。\n"
                "强制工程铁律：\n"
                f"1. 仅导入公共接口 `from {target_module_name} import <公共函数>`，"
                "严禁导入 `_` 私有 helper，严禁重写/Mock 被测函数或使用 MockTransport！\n"
                "2. Ruff 零错误规范（必须严格遵守）：所有 import 全部置于文件顶部（严禁 E402），"
                "按标准库 → 第三方库 → 本地模块排序（I001），严禁未使用的 import（F401），"
                "所有代码行严格 ≤ 100 字符（E501）！\n"
                "3. 平台可追溯与数据契约：通过 `Path(__file__).with_name('test_data.json')` "
                "加载 `case_dataset` 覆盖传入的平台 `case_id`（严禁使用 CWD 相对路径 "
                "`Path('test_data.json')` 或不存在的 `record['test_data']` 键），"
                "并补充完整的边界/类型参数化矩阵以击杀所有变异体。\n"
                "4. 合法等式边界必测（击杀 100% 比较/常量变异的关键）：对 `boundary_checklist` "
                "中每一个 `<`/`<=`/`>`/`>=` 比较，必须同时覆盖【等式合法边界】"
                "（如 `x == MIN`、`x == MAX`、`threshold == amount` 预期成功）"
                "与【紧邻越界值】（如 `MIN-1`、`MAX+1`、`threshold < amount` 预期失败）！\n"
                "5. 权限优先于参数校验：必须包含一条【非授权角色 + 全非法/全 None 参数】用例，"
                "断言仍返回 403，确保鉴权确实先于参数校验执行！\n"
                "6. 均衡类型契约覆盖：对被测函数的【每一个入参】（不能只测第一个参数）"
                "分别覆盖 `None`、字符串、容器（`list`/`dict`）、`bool`、`float` 代替 `int`、"
                "`NaN`/`±Inf`。\n"
                "7. 独立字面量 Oracle 与清晰断言：预期值严禁复用实现公式（禁止写 `round(1 / 3, 4)` "
                "自证，必须写独立字面量 `0.3333` / `0.5` / `1.0`）；精确数值比较直接用 `==`，"
                "严禁 `math.isclose(..., rel_tol=0, abs_tol=0)`；严禁 `code in (400, 403)` 宽断言；"
                "错误分支断言 `code` + `ok` + 消息关键子串。\n"
                "8. 严禁导入 subprocess/shutil/socket/requests/urllib/ctypes/pickle，"
                "严禁 eval/exec/system、裸 except 或 except: pass。"
            )
            user_payload = json.dumps(
                {
                    "project_name": project_name,
                    "target_module_name": target_module_name,
                    "target_source_code": target_source_code,
                    "boundary_checklist": boundary_checklist,
                    "test_data_json_schema": {
                        "<case_id>": {
                            "case_id": "<case_id>",
                            "input": "<dict: 业务入参，固定键名 input，非 test_data>",
                            "expected_result": "<str>",
                        }
                    },
                    "requirements": list(requirements_by_id.values()),
                    "cases": cases,
                },
                ensure_ascii=False,
            )
        else:
            system_prompt = (
                "你是资深 Python 接口自动化测试开发专家。请根据需求、真实接口规格与用例，"
                "编写直接对接真实后端服务的生产级 pytest + httpx 测试源码"
                "（用 ```python 包裹，不要输出额外解释）。\n"
                "铁律：\n"
                "1. 严禁编写 httpx.MockTransport 或任何假服务端 Handler 自测自通！"
                "必须构建真实 httpx.Client(base_url=...)，从环境变量 TARGET_BASE_URL"
                "（回退 DEFAULT_BASE_URL）读取真实被测地址；地址为空时调用 pytest.fail()。\n"
                "2. 每个用例必须使用输入提供的 fn_name，保留 "
                "@pytest.mark.parametrize('case_id', ['<case_id>']) 并读取 "
                'Path(__file__).with_name("test_data.json") 的 case_dataset[case_id]。\n'
                "3. 严格依据 api_spec 与需求中的真实路径、字段名、错误码编写断言；"
                "若文档未明确某字段名，用 # TODO 注释标明，禁止用假 Mock 掩盖。\n"
                "4. 严禁导入 subprocess/shutil/socket/requests/urllib/ctypes/pickle，"
                "严禁调用 eval/exec/system，严禁使用裸 except 或 except: pass。"
            )
            user_payload = json.dumps(
                {
                    "project_name": project_name,
                    "project_id": project_id,
                    "target_base_url": target_base_url,
                    "api_spec": api_spec,
                    "requirements": list(requirements_by_id.values()),
                    "cases": cases,
                },
                ensure_ascii=False,
            )

        raw_code = self._call_completion(system_prompt, user_payload, json_mode=False)
        if isinstance(raw_code, str) and "def test_" in raw_code:
            return GeneratedPytestCodeDraft(code=raw_code, provider_used=self.provider_name)

        fallback_draft = self.fallback.generate_pytest_code(
            project_name=project_name,
            project_id=project_id,
            cases=cases,
            requirements_by_id=requirements_by_id,
            test_data_map=test_data_map,
            codegen_mode=codegen_mode,
            target_base_url=target_base_url,
            api_spec=api_spec,
            target_module_name=target_module_name,
            target_source_code=target_source_code,
        )
        fallback_draft.fallback_reason = (
            self.last_error or "外部 LLM 未返回有效 pytest 代码，已降级为本地规则代码生成器"
        )
        return fallback_draft

    def complete_json(self, system_prompt: str, user_prompt: str) -> dict[str, Any] | None:
        return self._call_json(system_prompt, user_prompt)

    def complete_code(self, system_prompt: str, user_prompt: str) -> str | None:
        return self._call_completion(system_prompt, user_prompt, json_mode=False)


def create_ai_provider(settings: Settings | None = None) -> AIModelProvider:
    cfg = settings or get_settings()
    if cfg.llm_provider.lower() == "openai_compatible" and cfg.has_api_key():
        return OpenAICompatibleProvider(cfg)
    return LocalRuleProvider()
