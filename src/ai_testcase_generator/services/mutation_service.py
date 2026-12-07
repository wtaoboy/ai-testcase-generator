"""v0.9.0 Mutation Testing engine: AST mutators, line coverage, isolated execution & reporting."""

from __future__ import annotations

import ast
import copy
import difflib
import json
import re
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ai_testcase_generator.config import Settings, get_settings
from ai_testcase_generator.domain.enums import (
    MutantStatus,
    MutationOperator,
    SuiteReviewStatus,
)
from ai_testcase_generator.domain.schemas import MutationTaskCreate
from ai_testcase_generator.infrastructure.database import (
    MutantResultORM,
    MutationTaskORM,
    ProjectORM,
    TestSuiteORM,
)
from ai_testcase_generator.services.codegen_service import CodegenService, ValidationError
from ai_testcase_generator.services.execution_service import TestExecutionService
from ai_testcase_generator.services.project_service import NotFoundError, record_operation

_MODULE_NAME_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")

_ARITHMETIC_MAP: dict[type[ast.operator], type[ast.operator]] = {
    ast.Add: ast.Sub,
    ast.Sub: ast.Add,
    ast.Mult: ast.Div,
    ast.Div: ast.Mult,
    ast.FloorDiv: ast.Mod,
    ast.Mod: ast.FloorDiv,
}

_COMPARISON_MAP: dict[type[ast.cmpop], type[ast.cmpop]] = {
    ast.Gt: ast.GtE,
    ast.GtE: ast.Gt,
    ast.Lt: ast.LtE,
    ast.LtE: ast.Lt,
    ast.Eq: ast.NotEq,
    ast.NotEq: ast.Eq,
}

_BOOLEAN_MAP: dict[type[ast.boolop], type[ast.boolop]] = {
    ast.And: ast.Or,
    ast.Or: ast.And,
}

_COVERAGE_CONFTEST = """
import json
import os
import sys
from pathlib import Path

TARGET_NAME = "{module_name}.py".lower()
TARGET_REAL = os.path.realpath(str(Path(__file__).with_name("{module_name}.py"))).lower()
COVERED: dict[int, set[str]] = {{}}
_current_test = "session"


def _line_tracer(frame, event, arg):
    if event == "line":
        COVERED.setdefault(frame.f_lineno, set()).add(_current_test)
    return _line_tracer


def _call_tracer(frame, event, arg):
    if event == "call":
        co_file = frame.f_code.co_filename
        if co_file.lower().endswith(TARGET_NAME):
            if os.path.realpath(co_file).lower() == TARGET_REAL:
                return _line_tracer
    return None


def pytest_runtest_setup(item):
    global _current_test
    _current_test = item.name
    sys.settrace(_call_tracer)


def pytest_runtest_teardown(item, nextitem):
    sys.settrace(None)


def pytest_sessionfinish(session, exitstatus):
    sys.settrace(None)
    payload = {{str(k): sorted(v) for k, v in COVERED.items()}}
    Path(__file__).with_name("coverage.json").write_text(
        json.dumps(payload, ensure_ascii=False), encoding="utf-8"
    )
""".strip()


SAMPLE_TARGET_CODE = '''"""优惠券模板业务规则校验模块（含严格类型契约与边界规则）."""

from __future__ import annotations

import math


def _is_finite_number(val: object) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val)


def _is_strict_int(val: object) -> bool:
    return isinstance(val, int) and not isinstance(val, bool)


def validate_coupon_template(
    amount: object,
    threshold: object,
    total_count: object,
    per_user_limit: object,
    role: object = "admin",
) -> dict[str, object]:
    """校验优惠券模板类型契约、权限与数值边界并返回创建结果."""
    if role != "admin":
        return {"ok": False, "code": 403, "message": "无权限操作"}

    if not _is_finite_number(amount) or not _is_finite_number(threshold):
        return {"ok": False, "code": 400, "message": "面额与使用门槛必须为有效数值"}

    if not _is_strict_int(total_count) or not _is_strict_int(per_user_limit):
        return {"ok": False, "code": 400, "message": "发放总量与每人限领必须为整数"}

    amt = float(amount)  # type: ignore[arg-type]
    thr = float(threshold)  # type: ignore[arg-type]
    total = int(total_count)  # type: ignore[arg-type]
    limit = int(per_user_limit)  # type: ignore[arg-type]

    if amt <= 0 or amt > 1000:
        return {"ok": False, "code": 400, "message": "面额必须在 (0, 1000] 范围内"}

    if thr < amt:
        return {"ok": False, "code": 400, "message": "使用门槛必须大于 0 且不小于面额"}

    if total < 1 or total > 100000:
        return {"ok": False, "code": 400, "message": "发放总量必须在 1 至 100000 之间"}

    if limit < 1 or limit > 10:
        return {"ok": False, "code": 400, "message": "每人限领数量必须在 1 至 10 之间"}

    discount_ratio = amt / thr
    return {
        "ok": True,
        "code": 0,
        "status": "DRAFT",
        "discount_ratio": round(discount_ratio, 4),
    }
'''

SAMPLE_TEST_CODE = '''"""优惠券校验单元测试（故意缺少部分边界断言以演示存活变异检测）."""

from target_module import validate_coupon_template


def test_valid_coupon_creation() -> None:
    res = validate_coupon_template(50, 200, 1000, 2, role="admin")
    assert res["ok"] is True
    assert res["code"] == 0
    assert res["status"] == "DRAFT"


def test_non_admin_forbidden() -> None:
    res = validate_coupon_template(50, 200, 1000, 2, role="user")
    assert res["ok"] is False
    assert res["code"] == 403


def test_invalid_amount_rejected() -> None:
    res = validate_coupon_template(-10, 200, 1000, 2, role="admin")
    assert res["ok"] is False
    assert res["code"] == 400


def test_invalid_total_count_rejected() -> None:
    res = validate_coupon_template(50, 200, 200000, 2, role="admin")
    assert res["ok"] is False
    assert res["code"] == 400
'''


@dataclass(slots=True)
class MutantCandidate:
    operator: MutationOperator
    lineno: int
    original_snippet: str
    mutated_snippet: str
    mutated_code: str
    diff_text: str
    invalid_reason: str = ""


class MutationService:
    """AST-based Mutation Testing service with coverage pruning & isolated execution."""

    def __init__(self, db: Session, settings: Settings | None = None) -> None:
        self.db = db
        self.settings = settings or get_settings()

    def _ensure_project(self, project_id: str) -> ProjectORM:
        project = self.db.get(ProjectORM, project_id)
        if project is None:
            raise NotFoundError(f"项目不存在: {project_id}")
        return project

    @staticmethod
    def get_sample_template() -> dict[str, str]:
        return {
            "name": "优惠券校验模块变异测试示例",
            "target_module_name": "target_module",
            "target_code": SAMPLE_TARGET_CODE,
            "test_code": SAMPLE_TEST_CODE,
        }

    @staticmethod
    def _build_suggestion(
        operator: MutationOperator,
        lineno: int,
        orig: str,
        mut: str,
        status: MutantStatus,
    ) -> str:
        if status == MutantStatus.NOT_COVERED:
            return f"第 {lineno} 行代码 `{orig}` 未被任何测试执行，请补充能够命中该分支的测试用例。"
        if status != MutantStatus.SURVIVED:
            return ""
        hints = {
            MutationOperator.COMPARISON: (
                f"第 {lineno} 行比较条件 `{orig}` 变异为 `{mut}` 后仍通过，"
                "说明缺少临界边界值用例，请补充等于临界点的断言。"
            ),
            MutationOperator.ARITHMETIC: (
                f"第 {lineno} 行算术表达式 `{orig}` 变异为 `{mut}` 后未被捕获，"
                "请对计算结果增加精确数值断言。"
            ),
            MutationOperator.BOOLEAN: (
                f"第 {lineno} 行布尔逻辑 `{orig}` 变异为 `{mut}` 后仍通过，"
                "请使用判定表补充单条件为真/假的组合用例。"
            ),
            MutationOperator.CONDITION: (
                f"第 {lineno} 行条件分支 `{orig}` 取反后未被发现，"
                "请补充正向与反向分支的结果差异断言。"
            ),
            MutationOperator.CONSTANT: (
                f"第 {lineno} 行常量 `{orig}` 替换为 `{mut}` 后测试仍通过，"
                "请校验该常量对应的业务约束与返回值。"
            ),
            MutationOperator.RETURN_VALUE: (
                f"第 {lineno} 行返回值 `{orig}` 替换为 `return None` 后未被发现，"
                "请补充对函数返回内容的关键字段断言。"
            ),
        }
        return hints.get(operator, f"第 {lineno} 行变异存活，请强化对应场景断言。")

    @staticmethod
    def generate_mutants(
        target_code: str,
        operators: list[MutationOperator] | None = None,
        max_mutants: int = 30,
    ) -> list[MutantCandidate]:
        """Generate single-point AST mutants across the 6 PRD operator categories."""
        tree = ast.parse(target_code)
        enabled = set(operators or list(MutationOperator))
        docstring_ids = CodegenService._collect_docstring_nodes(tree)
        source_lines = target_code.splitlines()

        # Collect paths to mutable AST nodes via DFS index in ast.walk order
        nodes = list(ast.walk(tree))
        candidates: list[MutantCandidate] = []

        def _make_diff(mut_code: str) -> str:
            return "".join(
                difflib.unified_diff(
                    target_code.splitlines(keepends=True),
                    mut_code.splitlines(keepends=True),
                    fromfile="original.py",
                    tofile="mutated.py",
                    n=1,
                )
            )

        def _add_candidate(
            idx: int,
            op_kind: MutationOperator,
            lineno: int,
            orig_expr: str,
            mut_expr: str,
            mutator_fn: Any,
        ) -> None:
            cloned = copy.deepcopy(tree)
            cloned_nodes = list(ast.walk(cloned))
            mutator_fn(cloned_nodes[idx])
            try:
                ast.fix_missing_locations(cloned)
                mut_code = ast.unparse(cloned) + "\n"
                ast.parse(mut_code)
            except Exception as exc:
                candidates.append(
                    MutantCandidate(
                        operator=op_kind,
                        lineno=lineno,
                        original_snippet=orig_expr,
                        mutated_snippet=mut_expr,
                        mutated_code="",
                        diff_text="",
                        invalid_reason=f"变异代码语法无效: {exc}",
                    )
                )
                return

            if mut_code.strip() == ast.unparse(tree).strip():
                candidates.append(
                    MutantCandidate(
                        operator=op_kind,
                        lineno=lineno,
                        original_snippet=orig_expr,
                        mutated_snippet=mut_expr,
                        mutated_code=mut_code,
                        diff_text="",
                        invalid_reason="等价变异（变异后 AST 与源码一致）",
                    )
                )
                return

            candidates.append(
                MutantCandidate(
                    operator=op_kind,
                    lineno=lineno,
                    original_snippet=orig_expr[:160],
                    mutated_snippet=mut_expr[:160],
                    mutated_code=mut_code,
                    diff_text=_make_diff(mut_code),
                )
            )

        for idx, node in enumerate(nodes):
            if len(candidates) >= max_mutants:
                break

            lineno = getattr(node, "lineno", 0)
            line_src = source_lines[lineno - 1].strip() if 0 < lineno <= len(source_lines) else ""

            if (
                MutationOperator.ARITHMETIC in enabled
                and isinstance(node, ast.BinOp)
                and type(node.op) in _ARITHMETIC_MAP
            ):
                new_op_cls = _ARITHMETIC_MAP[type(node.op)]
                orig = ast.unparse(node)
                preview = copy.deepcopy(node)
                preview.op = new_op_cls()
                _add_candidate(
                    idx,
                    MutationOperator.ARITHMETIC,
                    lineno,
                    orig,
                    ast.unparse(preview),
                    lambda n, cls=new_op_cls: setattr(n, "op", cls()),
                )

            elif (
                MutationOperator.COMPARISON in enabled
                and isinstance(node, ast.Compare)
                and len(node.ops) == 1
                and type(node.ops[0]) in _COMPARISON_MAP
            ):
                new_cmp_cls = _COMPARISON_MAP[type(node.ops[0])]
                orig = ast.unparse(node)
                preview_cmp = copy.deepcopy(node)
                preview_cmp.ops = [new_cmp_cls()]
                _add_candidate(
                    idx,
                    MutationOperator.COMPARISON,
                    lineno,
                    orig,
                    ast.unparse(preview_cmp),
                    lambda n, cls=new_cmp_cls: setattr(n, "ops", [cls()]),
                )

            elif (
                MutationOperator.BOOLEAN in enabled
                and isinstance(node, ast.BoolOp)
                and type(node.op) in _BOOLEAN_MAP
            ):
                new_bool_cls = _BOOLEAN_MAP[type(node.op)]
                orig = ast.unparse(node)
                preview_bool = copy.deepcopy(node)
                preview_bool.op = new_bool_cls()
                _add_candidate(
                    idx,
                    MutationOperator.BOOLEAN,
                    lineno,
                    orig,
                    ast.unparse(preview_bool),
                    lambda n, cls=new_bool_cls: setattr(n, "op", cls()),
                )

            elif MutationOperator.CONDITION in enabled and isinstance(node, ast.If):
                if "__name__" in line_src:
                    continue
                orig_test = ast.unparse(node.test)
                mut_test = f"not ({orig_test})"
                _add_candidate(
                    idx,
                    MutationOperator.CONDITION,
                    lineno,
                    f"if {orig_test}:",
                    f"if {mut_test}:",
                    lambda n: setattr(n, "test", ast.UnaryOp(op=ast.Not(), operand=n.test)),
                )

            elif (
                MutationOperator.RETURN_VALUE in enabled
                and isinstance(node, ast.Return)
                and node.value is not None
                and not (isinstance(node.value, ast.Constant) and node.value.value is None)
            ):
                orig_ret = ast.unparse(node)
                _add_candidate(
                    idx,
                    MutationOperator.RETURN_VALUE,
                    lineno,
                    orig_ret,
                    "return None",
                    lambda n: setattr(n, "value", ast.Constant(value=None)),
                )

            elif (
                MutationOperator.CONSTANT in enabled
                and isinstance(node, ast.Constant)
                and id(node) not in docstring_ids
                and isinstance(node.value, (bool, int, float))
            ):
                orig_val = node.value
                if isinstance(orig_val, bool):
                    new_val: Any = not orig_val
                elif isinstance(orig_val, int):
                    new_val = 1 if orig_val == 0 else orig_val + 1
                else:
                    new_val = 1.0 if orig_val == 0.0 else orig_val + 1.0
                _add_candidate(
                    idx,
                    MutationOperator.CONSTANT,
                    lineno,
                    repr(orig_val),
                    repr(new_val),
                    lambda n, v=new_val: setattr(n, "value", v),
                )

        return candidates[:max_mutants]

    @staticmethod
    def _parse_killed_tests(junit_path: Path) -> tuple[list[str], bool]:
        """Returns (failed_test_names, had_collection_or_runtime_error)."""
        if not junit_path.exists():
            return [], True
        tree = ET.parse(junit_path)
        root = tree.getroot()
        failed_tests: list[str] = []
        has_error = False
        for tc in root.iter("testcase"):
            name = tc.attrib.get("name", "unknown")
            if tc.find("failure") is not None:
                failed_tests.append(name)
            elif tc.find("error") is not None:
                has_error = True
        return failed_tests, has_error

    def run_mutation_task(self, project_id: str, payload: MutationTaskCreate) -> MutationTaskORM:
        self._ensure_project(project_id)

        mod_name = payload.target_module_name.strip()
        if not _MODULE_NAME_RE.match(mod_name):
            raise ValidationError(f"非法的目标模块名称: {mod_name}")

        test_code = payload.test_code.strip()
        case_mappings: dict[str, dict[str, str]] = {}
        suite_test_data: dict[str, Any] | None = None
        if payload.suite_id:
            suite = self.db.scalar(
                select(TestSuiteORM).where(
                    TestSuiteORM.project_id == project_id,
                    TestSuiteORM.suite_id == payload.suite_id,
                )
            )
            if suite is None:
                raise NotFoundError(f"关联测试套件不存在: {payload.suite_id}")
            if not test_code:
                if suite.review_status != SuiteReviewStatus.APPROVED.value:
                    raise ValidationError("关联的测试套件尚未审核通过 (Approved)，禁止执行")
                test_code = suite.code
            case_mappings = suite.case_mappings or {}
            suite_test_data = suite.test_data or {}

        if not test_code:
            raise ValidationError("请提供用于变异测试的 pytest 测试代码或选择已审核测试套件")

        # Security & syntax checks on both target code and test code
        t_syn, t_sec, t_findings = CodegenService.check_syntax_and_security(payload.target_code)
        if not t_syn or not t_sec:
            raise ValidationError(f"目标代码未通过语法/安全检查: {'; '.join(t_findings)}")

        tc_syn, tc_sec, tc_findings = CodegenService.check_syntax_and_security(test_code)
        if not tc_syn or not tc_sec:
            raise ValidationError(f"测试代码未通过语法/安全检查: {'; '.join(tc_findings)}")

        candidates = self.generate_mutants(
            payload.target_code,
            operators=payload.operators or None,
            max_mutants=payload.max_mutants,
        )
        if not candidates:
            raise ValidationError("未从目标代码中提取到可变异节点，请检查目标代码内容")

        results: list[MutantResultORM] = []
        excluded_reasons: Counter[str] = Counter()

        with tempfile.TemporaryDirectory(prefix="atg_mut_") as tmp_dir:
            work_dir = Path(tmp_dir)
            target_file = work_dir / f"{mod_name}.py"
            test_file = work_dir / "test_mutation_target.py"
            conftest_file = work_dir / "conftest.py"
            cov_file = work_dir / "coverage.json"
            baseline_xml = work_dir / "baseline.xml"
            env = TestExecutionService._build_sanitized_env(work_dir)
            env["PYTHONPATH"] = str(work_dir)

            target_file.write_text(payload.target_code, encoding="utf-8")
            test_file.write_text(test_code, encoding="utf-8")
            if suite_test_data is not None:
                (work_dir / "test_data.json").write_text(
                    json.dumps(suite_test_data, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
            conftest_file.write_text(
                _COVERAGE_CONFTEST.format(module_name=mod_name), encoding="utf-8"
            )

            # Step 1: Baseline run with line coverage
            try:
                base_proc = subprocess.run(
                    [
                        sys.executable,
                        "-m",
                        "pytest",
                        str(test_file),
                        "-o",
                        "addopts=",
                        f"--junitxml={baseline_xml}",
                        "-q",
                    ],
                    cwd=work_dir,
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=max(10, payload.timeout_per_mutant * 3),
                )
            except subprocess.TimeoutExpired as exc:
                raise ValidationError("基线测试执行超时，请先优化测试代码再进行变异测试") from exc

            if base_proc.returncode != 0:
                detail = (base_proc.stdout or base_proc.stderr).strip()[-400:]
                raise ValidationError(
                    f"原始基线测试未通过（exit={base_proc.returncode}），"
                    f"请先确保原始测试全绿再运行变异测试：{detail}"
                )

            line_to_tests: dict[int, list[str]] = {}
            if cov_file.exists():
                raw_cov = json.loads(cov_file.read_text(encoding="utf-8"))
                line_to_tests = {int(k): list(v) for k, v in raw_cov.items()}

            # Remove conftest for fast mutant runs
            conftest_file.unlink(missing_ok=True)

            # Step 2: Evaluate each mutant
            for idx, cand in enumerate(candidates, start=1):
                if cand.invalid_reason:
                    excluded_reasons[cand.invalid_reason] += 1
                    results.append(
                        MutantResultORM(
                            operator=cand.operator.value,
                            lineno=cand.lineno,
                            original_snippet=cand.original_snippet,
                            mutated_snippet=cand.mutated_snippet,
                            diff_text=cand.diff_text,
                            status=MutantStatus.INVALID.value,
                            duration_ms=0,
                            killed_by=[],
                            related_case_ids=[],
                            exclude_reason=cand.invalid_reason,
                            suggestion="",
                        )
                    )
                    continue

                covering_tests = line_to_tests.get(cand.lineno, [])
                related_cases = [
                    case_mappings[t]["case_id"]
                    for t in covering_tests
                    if t in case_mappings and case_mappings[t].get("case_id")
                ] or covering_tests

                if line_to_tests and not covering_tests:
                    results.append(
                        MutantResultORM(
                            operator=cand.operator.value,
                            lineno=cand.lineno,
                            original_snippet=cand.original_snippet,
                            mutated_snippet=cand.mutated_snippet,
                            diff_text=cand.diff_text,
                            status=MutantStatus.NOT_COVERED.value,
                            duration_ms=0,
                            killed_by=[],
                            related_case_ids=[],
                            exclude_reason="",
                            suggestion=self._build_suggestion(
                                cand.operator,
                                cand.lineno,
                                cand.original_snippet,
                                cand.mutated_snippet,
                                MutantStatus.NOT_COVERED,
                            ),
                        )
                    )
                    continue

                target_file.write_text(cand.mutated_code, encoding="utf-8")
                mutant_xml = work_dir / f"mutant_{idx}.xml"
                t0 = time.perf_counter()
                m_status = MutantStatus.SURVIVED
                killed_by: list[str] = []
                ex_reason = ""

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
                            f"--junitxml={mutant_xml}",
                            "-q",
                        ],
                        cwd=work_dir,
                        env=env,
                        capture_output=True,
                        text=True,
                        timeout=payload.timeout_per_mutant,
                    )
                    if proc.returncode == 0:
                        m_status = MutantStatus.SURVIVED
                    elif proc.returncode == 1:
                        failed_names, had_err = self._parse_killed_tests(mutant_xml)
                        if failed_names:
                            m_status = MutantStatus.KILLED
                            killed_by = failed_names
                        elif had_err:
                            m_status = MutantStatus.ERROR
                            ex_reason = "变异触发测试收集或运行环境异常"
                            excluded_reasons[ex_reason] += 1
                        else:
                            m_status = MutantStatus.KILLED
                    else:
                        m_status = MutantStatus.ERROR
                        ex_reason = f"变异导致导入/收集错误 (exit={proc.returncode})"
                        excluded_reasons[ex_reason] += 1
                except subprocess.TimeoutExpired:
                    m_status = MutantStatus.TIMEOUT
                    ex_reason = f"变异执行超时 (>{payload.timeout_per_mutant}s，疑似死循环)"
                    excluded_reasons[ex_reason] += 1

                elapsed = int((time.perf_counter() - t0) * 1000)
                results.append(
                    MutantResultORM(
                        operator=cand.operator.value,
                        lineno=cand.lineno,
                        original_snippet=cand.original_snippet,
                        mutated_snippet=cand.mutated_snippet,
                        diff_text=cand.diff_text,
                        status=m_status.value,
                        duration_ms=elapsed,
                        killed_by=killed_by,
                        related_case_ids=related_cases,
                        exclude_reason=ex_reason,
                        suggestion=self._build_suggestion(
                            cand.operator,
                            cand.lineno,
                            cand.original_snippet,
                            cand.mutated_snippet,
                            m_status,
                        ),
                    )
                )

        killed = sum(1 for r in results if r.status == MutantStatus.KILLED.value)
        survived = sum(1 for r in results if r.status == MutantStatus.SURVIVED.value)
        not_covered = sum(1 for r in results if r.status == MutantStatus.NOT_COVERED.value)
        err_cnt = sum(1 for r in results if r.status == MutantStatus.ERROR.value)
        timeout_cnt = sum(1 for r in results if r.status == MutantStatus.TIMEOUT.value)
        invalid_cnt = sum(1 for r in results if r.status == MutantStatus.INVALID.value)

        # PRD 4.7.5: exclude Invalid / Error / Timeout from valid denominator and document why
        valid_mutants = killed + survived + not_covered
        score = round((killed / valid_mutants) * 100, 2) if valid_mutants > 0 else 0.0

        recommendations: list[str] = []
        if survived > 0:
            recommendations.append(
                f"共有 {survived} 个存活变异未被测试套件捕获，"
                "建议按下方明细优先补充边界值与条件分支断言。"
            )
        if not_covered > 0:
            recommendations.append(
                f"共有 {not_covered} 个变异位于未覆盖代码行，请补充覆盖这些分支的测试用例。"
            )
        excluded_total = err_cnt + timeout_cnt + invalid_cnt
        if excluded_total > 0:
            recommendations.append(
                f"已排除 {excluded_total} 个无效/异常/超时变异，"
                f"Mutation Score 仅基于 {valid_mutants} 个有效变异计算。"
            )
        if not recommendations:
            recommendations.append(
                f"当前目标模块的 {valid_mutants} 个有效变异体已全部检出（100%）。"
            )
        recommendations.append(
            "口径说明：Mutation Score 仅衡量当前单模块在 6 类 AST 算子（不含字符串/字典键变异）"
            "下的缺陷检出率，不代表 API、持久化、状态流转或并发闭环无缺陷。"
        )

        task = MutationTaskORM(
            project_id=project_id,
            suite_id=payload.suite_id,
            name=payload.name.strip(),
            target_module_name=mod_name,
            target_code=payload.target_code,
            test_code=test_code,
            total_mutants=len(results),
            valid_mutants=valid_mutants,
            killed_count=killed,
            survived_count=survived,
            error_count=err_cnt,
            timeout_count=timeout_cnt,
            not_covered_count=not_covered,
            invalid_count=invalid_cnt,
            excluded_reasons=dict(excluded_reasons),
            mutation_score=score,
            baseline_passed=True,
            recommendations=recommendations,
            mutants=results,
        )
        self.db.add(task)
        self.db.flush()
        record_operation(
            self.db,
            project_id=project_id,
            action="run_mutation_testing",
            target_type="mutation_task",
            target_id=task.task_id,
            detail=(
                f"完成变异测试 {task.name}: Score={score}% "
                f"(Killed={killed}, Survived={survived}, NotCovered={not_covered})"
            ),
        )
        self.db.commit()
        self.db.refresh(task)
        return task

    def list_tasks(self, project_id: str) -> list[MutationTaskORM]:
        self._ensure_project(project_id)
        stmt = (
            select(MutationTaskORM)
            .where(MutationTaskORM.project_id == project_id)
            .order_by(MutationTaskORM.created_at.desc())
        )
        return list(self.db.scalars(stmt).all())

    def get_task(self, project_id: str, task_id: str) -> MutationTaskORM:
        task = self.db.scalar(
            select(MutationTaskORM).where(
                MutationTaskORM.project_id == project_id,
                MutationTaskORM.task_id == task_id,
            )
        )
        if task is None:
            raise NotFoundError(f"变异测试任务不存在: {task_id}")
        return task
