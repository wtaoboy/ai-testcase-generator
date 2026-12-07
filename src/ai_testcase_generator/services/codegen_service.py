"""v0.7.0 Safe pytest automation code generator and suite lifecycle service (PRD 4.5)."""

from __future__ import annotations

import ast
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ai_testcase_generator.config import Settings, get_settings
from ai_testcase_generator.domain.enums import CodegenMode, ReviewStatus, SuiteReviewStatus
from ai_testcase_generator.domain.schemas import PytestCodegenResponse, TestSuiteUpdate
from ai_testcase_generator.infrastructure.ai_provider import (
    AIModelProvider,
    LocalRuleProvider,
    create_ai_provider,
)
from ai_testcase_generator.infrastructure.database import (
    ProjectORM,
    RequirementORM,
    TestCaseORM,
    TestSuiteORM,
    utc_now,
)
from ai_testcase_generator.services.project_service import NotFoundError, record_operation

_FORBIDDEN_IMPORTS = frozenset(
    {
        "subprocess",
        "shutil",
        "socket",
        "ctypes",
        "pickle",
        "pty",
        "urllib",
        "requests",
        "ftplib",
        "telnetlib",
        "multiprocessing",
    }
)
_FORBIDDEN_BUILTIN_CALLS = frozenset({"eval", "exec", "compile", "__import__", "input"})
_FORBIDDEN_ATTR_CALLS = frozenset(
    {
        "system",
        "popen",
        "unlink",
        "rmdir",
        "removedirs",
        "rmtree",
        "chmod",
        "chown",
        "kill",
        "fork",
    }
)
_OS_MODULES = frozenset({"os", "posix", "nt"})
_BUILTIN_MODULES = frozenset({"builtins", "__builtins__"})
_SENSITIVE_PATH_PATTERNS = (
    "/etc/",
    "/root/",
    "c:\\windows",
    "system32",
    ".ssh",
    ".env",
    "id_rsa",
)


class ValidationError(ValueError):
    """Raised when a suite fails security/static/business guardrails."""


class CodegenService:
    """Generates, validates, persists, and manages traceable pytest test suites."""

    def __init__(
        self,
        db: Session,
        provider: AIModelProvider | None = None,
        settings: Settings | None = None,
    ) -> None:
        self.db = db
        self.settings = settings or get_settings()
        self.provider = provider or create_ai_provider(self.settings)

    @staticmethod
    def _safe_identifier(raw: str) -> str:
        cleaned = re.sub(r"[^a-zA-Z0-9_]+", "_", raw).strip("_").lower()
        return cleaned or "case"

    @staticmethod
    def _collect_docstring_nodes(tree: ast.AST) -> set[int]:
        doc_ids: set[int] = set()
        for node in ast.walk(tree):
            if (
                isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
                and node.body
                and isinstance(node.body[0], ast.Expr)
                and isinstance(node.body[0].value, ast.Constant)
                and isinstance(node.body[0].value.value, str)
            ):
                doc_ids.add(id(node.body[0].value))
        return doc_ids

    @classmethod
    def check_syntax_and_security(cls, code: str) -> tuple[bool, bool, list[str]]:
        try:
            tree = ast.parse(code)
        except SyntaxError as exc:
            return False, False, [f"语法错误: {exc.msg} (line {exc.lineno})"]

        doc_ids = cls._collect_docstring_nodes(tree)
        findings: list[str] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    root = alias.name.split(".")[0]
                    if root in _FORBIDDEN_IMPORTS:
                        findings.append(f"禁止导入高风险模块: {root}")
            elif isinstance(node, ast.ImportFrom):
                root = (node.module or "").split(".")[0]
                if root in _FORBIDDEN_IMPORTS:
                    findings.append(f"禁止从高风险模块导入: {root}")
                elif root in _OS_MODULES:
                    for alias in node.names:
                        if alias.name in _FORBIDDEN_ATTR_CALLS or alias.name == "remove":
                            findings.append(f"禁止从 {root} 导入危险操作: {alias.name}")
                elif root in _BUILTIN_MODULES:
                    for alias in node.names:
                        if alias.name in _FORBIDDEN_BUILTIN_CALLS:
                            findings.append(f"禁止导入危险内置函数: {alias.name}")
            elif isinstance(node, ast.Call):
                if isinstance(node.func, ast.Name) and node.func.id in _FORBIDDEN_BUILTIN_CALLS:
                    findings.append(f"禁止调用危险函数: {node.func.id}")
                elif isinstance(node.func, ast.Attribute):
                    attr = node.func.attr
                    owner = node.func.value.id if isinstance(node.func.value, ast.Name) else ""
                    if attr in _FORBIDDEN_ATTR_CALLS:
                        findings.append(f"禁止调用危险方法: {attr}")
                    elif attr == "remove" and owner in _OS_MODULES:
                        findings.append("禁止调用危险方法: os.remove")
                    elif attr in _FORBIDDEN_BUILTIN_CALLS and owner in _BUILTIN_MODULES:
                        findings.append(f"禁止调用危险内置方法: {owner}.{attr}")
            elif (
                isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and id(node) not in doc_ids
            ):
                lowered = node.value.lower()
                for pattern in _SENSITIVE_PATH_PATTERNS:
                    if pattern in lowered:
                        findings.append(f"禁止访问宿主机敏感路径或凭据文件: {pattern}")

        return True, len(findings) == 0, findings

    @staticmethod
    def _is_pytest_fixture(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
        return any("fixture" in ast.unparse(dec).lower() for dec in node.decorator_list)

    @staticmethod
    def _has_assertion_or_raises(func: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
        for sub in ast.walk(func):
            if isinstance(sub, ast.Assert):
                return True
            if isinstance(sub, ast.Call) and "raises" in ast.unparse(sub.func):
                return True
        return False

    @classmethod
    def check_static_quality(cls, code: str) -> tuple[bool, list[str]]:
        """Static checks verifying test functions have assertions and do not swallow errors."""
        try:
            tree = ast.parse(code)
        except SyntaxError as exc:
            return False, [f"语法无法解析: {exc.msg}"]

        findings: list[str] = []
        test_funcs: list[ast.FunctionDef | ast.AsyncFunctionDef] = []
        for node in tree.body:
            if (
                isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                and node.name.startswith("test_")
                and not cls._is_pytest_fixture(node)
            ):
                test_funcs.append(node)
            elif isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
                for item in node.body:
                    if (
                        isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
                        and item.name.startswith("test_")
                        and not cls._is_pytest_fixture(item)
                    ):
                        test_funcs.append(item)

        if not test_funcs:
            findings.append("测试套件中未包含任何 test_* 测试函数")

        for func in test_funcs:
            if not cls._has_assertion_or_raises(func):
                findings.append(f"测试函数 {func.name} 缺少明确断言 (assert 或 pytest.raises)")
            for sub in ast.walk(func):
                if (
                    isinstance(sub, ast.Assert)
                    and isinstance(sub.test, ast.Compare)
                    and len(sub.test.ops) == 1
                    and isinstance(sub.test.ops[0], ast.In)
                    and isinstance(sub.test.comparators[0], (ast.Tuple, ast.List, ast.Set))
                ):
                    nums = {
                        elt.value
                        for elt in sub.test.comparators[0].elts
                        if isinstance(elt, ast.Constant) and isinstance(elt.value, int)
                    }
                    if 400 in nums and (401 in nums or 403 in nums):
                        findings.append(
                            f"测试函数 {func.name} 使用了混淆参数校验与权限错误的宽断言 "
                            f"({sorted(nums)})，请拆分为单一明确断言"
                        )
                if isinstance(sub, ast.ExceptHandler):
                    if sub.type is None:
                        findings.append(f"测试函数 {func.name} 使用了裸 except，可能掩盖真实失败")
                    if len(sub.body) == 1 and isinstance(sub.body[0], ast.Pass):
                        findings.append(f"测试函数 {func.name} 存在静默吞掉异常的 except: pass")

        seen_mock = False
        seen_test_data_key = False
        seen_cwd_path = False
        private_imports: list[str] = []

        for ast_node in ast.walk(tree):
            if not seen_mock and (
                (isinstance(ast_node, ast.Attribute) and ast_node.attr == "MockTransport")
                or (isinstance(ast_node, ast.Name) and ast_node.id == "MockTransport")
            ):
                findings.append(
                    "禁止伪造 MockTransport 假服务端自测自通，请对接真实源码或真实后端接口"
                )
                seen_mock = True
            if (
                not seen_test_data_key
                and isinstance(ast_node, ast.Subscript)
                and isinstance(ast_node.slice, ast.Constant)
                and ast_node.slice.value == "test_data"
            ):
                findings.append(
                    "数据契约错误：test_data.json 的用例入参键名为 'input' 而非 'test_data'，"
                    "请改用 ['input']"
                )
                seen_test_data_key = True
            if not seen_cwd_path and isinstance(ast_node, ast.Call):
                func_name = ""
                if isinstance(ast_node.func, ast.Name):
                    func_name = ast_node.func.id
                elif isinstance(ast_node.func, ast.Attribute):
                    func_name = ast_node.func.attr
                if func_name in {"Path", "open"} and ast_node.args:
                    first_arg = ast_node.args[0]
                    if (
                        isinstance(first_arg, ast.Constant)
                        and isinstance(first_arg.value, str)
                        and not Path(first_arg.value).is_absolute()
                        and first_arg.value.replace("\\", "/")
                        .lstrip("./")
                        .endswith("test_data.json")
                    ):
                        findings.append(
                            "路径可移植性错误：禁止使用依赖当前工作目录 (CWD) 的相对路径 "
                            f"{func_name}({first_arg.value!r})，请改用 "
                            "Path(__file__).with_name('test_data.json')"
                        )
                        seen_cwd_path = True
            if isinstance(ast_node, ast.ImportFrom) and ast_node.module != "__future__":
                for alias in ast_node.names:
                    name = alias.name
                    if (
                        name.startswith("_")
                        and not (name.startswith("__") and name.endswith("__"))
                        and name not in private_imports
                    ):
                        private_imports.append(name)

        if private_imports:
            joined = ", ".join(private_imports)
            findings.append(
                f"白盒耦合警告：禁止直接导入被测模块私有辅助函数 ({joined})，"
                "请仅通过公开接口覆盖对应边界与异常路径"
            )

        return len(findings) == 0, findings

    @staticmethod
    def _dry_run_unit_source(
        code: str,
        target_source_code: str,
        target_module_name: str,
        test_data_map: dict[str, dict[str, Any]],
        timeout_seconds: int = 12,
    ) -> tuple[bool, str]:
        """Pre-delivery isolated smoke test verifying generated unit_source code runs green.

        Runs pytest from a parent directory (CWD != suite_dir) to catch any CWD-dependent
        relative paths such as Path('test_data.json') before delivery.
        """
        sensitive = ("API_KEY", "SECRET", "TOKEN", "PASSWORD", "CREDENTIAL")
        with tempfile.TemporaryDirectory(prefix="atg_precheck_") as tmp_dir:
            root_dir = Path(tmp_dir)
            suite_dir = root_dir / "suite_pkg"
            suite_dir.mkdir(parents=True, exist_ok=True)
            (suite_dir / f"{target_module_name}.py").write_text(
                target_source_code, encoding="utf-8"
            )
            (suite_dir / "test_data.json").write_text(
                json.dumps(test_data_map, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            test_file = suite_dir / "test_suite.py"
            test_file.write_text(code, encoding="utf-8")

            env = {
                k: v for k, v in os.environ.items() if not any(s in k.upper() for s in sensitive)
            }
            env["PYTHONDONTWRITEBYTECODE"] = "1"
            env["PYTHONPATH"] = str(suite_dir)
            env["TMP"] = str(root_dir)
            env["TEMP"] = str(root_dir)
            try:
                proc = subprocess.run(
                    [
                        sys.executable,
                        "-m",
                        "pytest",
                        str(test_file),
                        "-o",
                        "addopts=",
                        "--noconftest",
                        "-x",
                        "-q",
                        "--tb=line",
                    ],
                    cwd=root_dir,
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=timeout_seconds,
                )
                if proc.returncode == 0:
                    return True, ""
                summary = (proc.stdout or proc.stderr).strip().splitlines()
                tail = " | ".join(summary[-3:])[:260]
                return False, f"交付前预跑失败 (exit={proc.returncode}): {tail}"
            except subprocess.TimeoutExpired:
                return False, f"交付前预跑超时 (>{timeout_seconds}s)"

    def _ensure_project(self, project_id: str) -> ProjectORM:
        project = self.db.get(ProjectORM, project_id)
        if project is None:
            raise NotFoundError(f"项目不存在: {project_id}")
        return project

    def list_suites(self, project_id: str) -> list[TestSuiteORM]:
        self._ensure_project(project_id)
        stmt = (
            select(TestSuiteORM)
            .where(TestSuiteORM.project_id == project_id)
            .order_by(TestSuiteORM.updated_at.desc())
        )
        return list(self.db.scalars(stmt).all())

    def get_suite(self, project_id: str, suite_id: str) -> TestSuiteORM:
        suite = self.db.scalar(
            select(TestSuiteORM).where(
                TestSuiteORM.project_id == project_id,
                TestSuiteORM.suite_id == suite_id,
            )
        )
        if suite is None:
            raise NotFoundError(f"自动化测试套件不存在: {suite_id}")
        return suite

    def generate_pytest_code(
        self,
        project_id: str,
        case_ids: list[str] | None = None,
        only_approved: bool = True,
        suite_name: str = "",
        codegen_mode: CodegenMode = CodegenMode.API_REAL,
        target_base_url: str = "",
        api_spec: str = "",
        target_module_name: str = "target_module",
        target_source_code: str = "",
        save_suite: bool = True,
    ) -> PytestCodegenResponse:
        project = self._ensure_project(project_id)

        mod_name = target_module_name.strip() or "target_module"
        if codegen_mode == CodegenMode.UNIT_SOURCE:
            if not target_source_code.strip():
                raise ValidationError(
                    "真实源码测试模式 (unit_source) 必须提供真实的被测 Python 业务代码"
                )
            if not re.match(r"^[a-zA-Z_][a-zA-Z0-9_]*$", mod_name):
                raise ValidationError(f"非法的目标模块名: {mod_name}")
            src_syn, src_sec, src_findings = self.check_syntax_and_security(target_source_code)
            if not src_syn or not src_sec:
                raise ValidationError(f"被测源码未通过语法/安全检查: {'; '.join(src_findings)}")

        stmt = select(TestCaseORM).where(TestCaseORM.project_id == project_id)
        if case_ids:
            stmt = stmt.where(TestCaseORM.case_id.in_(case_ids))
        if only_approved:
            stmt = stmt.where(TestCaseORM.review_status == ReviewStatus.APPROVED.value)
        stmt = stmt.order_by(TestCaseORM.case_id.asc())
        cases = list(self.db.scalars(stmt).all())

        if not cases:
            msg = "未找到已审核（Approved）的测试用例" if only_approved else "未找到可用的测试用例"
            raise NotFoundError(msg)

        req_ids = {tc.requirement_id for tc in cases}
        requirements = list(
            self.db.scalars(
                select(RequirementORM).where(RequirementORM.requirement_id.in_(req_ids))
            ).all()
        )
        requirements_by_id: dict[str, dict[str, Any]] = {
            r.requirement_id: {
                "requirement_id": r.requirement_id,
                "title": r.title,
                "module": r.module,
                "description": r.description,
                "preconditions": r.preconditions,
                "business_rules": r.business_rules,
                "constraints": r.constraints,
                "priority": r.priority,
            }
            for r in requirements
        }

        test_data_map: dict[str, dict[str, Any]] = {}
        case_mappings: dict[str, dict[str, str]] = {}
        case_payloads: list[dict[str, Any]] = []

        for tc in cases:
            fn_name = f"test_{self._safe_identifier(tc.case_id)}"
            test_data_map[tc.case_id] = {
                "case_id": tc.case_id,
                "requirement_id": tc.requirement_id,
                "test_point_id": tc.test_point_id or "",
                "module": tc.module,
                "case_type": tc.case_type,
                "priority": tc.priority,
                "tags": tc.tags,
                "input": tc.test_data,
                "expected_result": tc.expected_result,
            }
            case_mappings[fn_name] = {
                "case_id": tc.case_id,
                "requirement_id": tc.requirement_id,
                "test_point_id": tc.test_point_id or "",
                "module": tc.module,
                "tags": ",".join(tc.tags),
            }
            case_payloads.append(
                {
                    "case_id": tc.case_id,
                    "fn_name": fn_name,
                    "requirement_id": tc.requirement_id,
                    "test_point_id": tc.test_point_id or "",
                    "title": tc.title,
                    "module": tc.module,
                    "case_type": tc.case_type,
                    "priority": tc.priority,
                    "preconditions": tc.preconditions,
                    "input": tc.test_data,
                    "steps": tc.steps,
                    "expected_result": tc.expected_result,
                    "tags": tc.tags,
                }
            )

        draft = self.provider.generate_pytest_code(
            project_name=project.name,
            project_id=project.id,
            cases=case_payloads,
            requirements_by_id=requirements_by_id,
            test_data_map=test_data_map,
            codegen_mode=codegen_mode.value,
            target_base_url=target_base_url.strip(),
            api_spec=api_spec.strip(),
            target_module_name=mod_name,
            target_source_code=target_source_code,
        )
        code = draft.code
        provider_used = draft.provider_used
        fallback_reason = draft.fallback_reason
        effective_test_data = draft.test_data_map or test_data_map

        syntax_valid, security_passed, sec_findings = self.check_syntax_and_security(code)
        static_passed, static_findings = self.check_static_quality(code)

        # Pre-delivery smoke run for external LLM unit_source code (blocks KeyError/red delivery)
        precheck_failed_msg = ""
        if (
            codegen_mode == CodegenMode.UNIT_SOURCE
            and syntax_valid
            and security_passed
            and static_passed
            and provider_used != LocalRuleProvider.provider_name
        ):
            ok_run, run_err = self._dry_run_unit_source(
                code=code,
                target_source_code=target_source_code,
                target_module_name=mod_name,
                test_data_map=effective_test_data,
            )
            if not ok_run:
                precheck_failed_msg = run_err

        if (
            not (syntax_valid and security_passed and static_passed) or precheck_failed_msg
        ) and provider_used != LocalRuleProvider.provider_name:
            reasons = [*sec_findings, *static_findings]
            if precheck_failed_msg:
                reasons.append(precheck_failed_msg)
            fallback_draft = LocalRuleProvider().generate_pytest_code(
                project_name=project.name,
                project_id=project.id,
                cases=case_payloads,
                requirements_by_id=requirements_by_id,
                test_data_map=test_data_map,
                codegen_mode=codegen_mode.value,
                target_base_url=target_base_url.strip(),
                api_spec=api_spec.strip(),
                target_module_name=mod_name,
                target_source_code=target_source_code,
            )
            code = fallback_draft.code
            provider_used = fallback_draft.provider_used
            effective_test_data = fallback_draft.test_data_map or test_data_map
            fallback_reason = (
                f"外部模型生成的代码未通过门禁/预跑（{'; '.join(reasons[:2])}），"
                "已自动降级为本地真实数据驱动代码生成器"
            )
            syntax_valid, security_passed, sec_findings = self.check_syntax_and_security(code)
            static_passed, static_findings = self.check_static_quality(code)

        suite_id: str | None = None
        if save_suite:
            resolved_name = suite_name.strip() or f"{project.name} - Pytest 套件 ({len(cases)}条)"
            suite = TestSuiteORM(
                project_id=project_id,
                name=resolved_name[:150],
                framework="pytest",
                codegen_mode=codegen_mode.value,
                target_base_url=target_base_url.strip(),
                target_module_name=mod_name,
                target_source_code=target_source_code,
                api_spec=api_spec.strip(),
                code=code,
                test_data=effective_test_data,
                case_ids=[tc.case_id for tc in cases],
                case_mappings=case_mappings,
                syntax_valid=syntax_valid,
                static_passed=static_passed,
                static_findings=static_findings,
                security_passed=security_passed,
                security_findings=sec_findings,
                review_status=SuiteReviewStatus.DRAFT.value,
            )
            self.db.add(suite)
            self.db.flush()
            suite_id = suite.suite_id
            record_operation(
                self.db,
                project_id=project_id,
                action="generate_test_suite",
                target_type="test_suite",
                target_id=suite.suite_id,
                detail=(
                    f"生成[{codegen_mode.value}]测试套件 {suite.name}，"
                    f"包含 {len(cases)} 条用例 ({provider_used})"
                ),
            )
            self.db.commit()

        mode_warn = (
            "真实源码单元测试层：直接导入运行被测模块并由 test_data.json 驱动样本；"
            "仅验证单模块逻辑，不替代 API/持久化/并发集成测试。"
            if codegen_mode == CodegenMode.UNIT_SOURCE
            else "真实接口测试层：已禁用假 Mock 服务端，执行前请配置真实可访问的 TARGET_BASE_URL。"
        )
        return PytestCodegenResponse(
            project_id=project_id,
            suite_id=suite_id,
            codegen_mode=codegen_mode,
            generated_case_ids=[tc.case_id for tc in cases],
            code=code,
            test_data=effective_test_data,
            provider_used=provider_used,
            fallback_reason=fallback_reason,
            syntax_valid=syntax_valid,
            static_passed=static_passed,
            static_findings=static_findings,
            security_passed=security_passed,
            security_findings=sec_findings,
            warning=f"{mode_warn} 代码默认处于 Draft 状态，人工审核（Approved）后方可执行。",
        )

    def update_suite(
        self, project_id: str, suite_id: str, payload: TestSuiteUpdate
    ) -> TestSuiteORM:
        suite = self.get_suite(project_id, suite_id)
        data = payload.model_dump(exclude_unset=True)
        change_note = str(data.pop("change_note", "更新自动化测试套件"))

        if "name" in data and data["name"]:
            suite.name = str(data["name"]).strip()
        if "target_base_url" in data and data["target_base_url"] is not None:
            suite.target_base_url = str(data["target_base_url"]).strip()
        if "target_source_code" in data and data["target_source_code"] is not None:
            suite.target_source_code = str(data["target_source_code"])

        code_changed = False
        if "code" in data and data["code"] is not None:
            suite.code = str(data["code"])
            syntax_valid, security_passed, sec_findings = self.check_syntax_and_security(suite.code)
            static_passed, static_findings = self.check_static_quality(suite.code)
            suite.syntax_valid = syntax_valid
            suite.security_passed = security_passed
            suite.security_findings = sec_findings
            suite.static_passed = static_passed
            suite.static_findings = static_findings
            code_changed = True

        if "review_status" in data and data["review_status"] is not None:
            new_status = SuiteReviewStatus(data["review_status"])
            if new_status == SuiteReviewStatus.APPROVED and not (
                suite.syntax_valid and suite.static_passed and suite.security_passed
            ):
                raise ValidationError("代码未通过语法、静态或安全检查，禁止审核通过")
            suite.review_status = new_status.value
        elif code_changed:
            # Any unreviewed code edit resets review status to Draft for safety
            suite.review_status = SuiteReviewStatus.DRAFT.value

        suite.version += 1
        suite.updated_at = utc_now()
        record_operation(
            self.db,
            project_id=project_id,
            action="update_test_suite",
            target_type="test_suite",
            target_id=suite.suite_id,
            detail=f"v{suite.version} ({suite.review_status}): {change_note}",
        )
        self.db.commit()
        self.db.refresh(suite)
        return suite

    def delete_suite(self, project_id: str, suite_id: str) -> None:
        suite = self.get_suite(project_id, suite_id)
        name = suite.name
        self.db.delete(suite)
        record_operation(
            self.db,
            project_id=project_id,
            action="delete_test_suite",
            target_type="test_suite",
            target_id=suite_id,
            detail=f"删除自动化测试套件: {name}",
        )
        self.db.commit()
