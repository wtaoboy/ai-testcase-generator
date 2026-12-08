"""Unit tests for CodegenService syntax & security checks."""

from __future__ import annotations

from ai_testcase_generator.infrastructure.logging_utils import redact_secrets
from ai_testcase_generator.services.codegen_service import CodegenService


def test_security_checker_blocks_dangerous_imports_and_calls() -> None:
    unsafe_code = "import subprocess\ndef test_bad():\n    eval('1+1')\n"
    syntax_ok, security_ok, findings = CodegenService.check_syntax_and_security(unsafe_code)
    assert syntax_ok is True
    assert security_ok is False
    assert any("subprocess" in f for f in findings)
    assert any("eval" in f for f in findings)


def test_security_checker_accepts_safe_pytest_code() -> None:
    safe_code = (
        '"""Test suite (note: configure TARGET_BASE_URL in .env if needed)."""\n'
        "import re\n"
        "import pytest\n\n"
        "def test_ok() -> None:\n"
        "    pat = re.compile(r'^TPL-\\d+$')\n"
        "    items = ['a', 'b']\n"
        "    items.remove('a')\n"
        "    assert pat.match('TPL-001')\n"
        "    assert items == ['b']\n"
    )
    syntax_ok, security_ok, findings = CodegenService.check_syntax_and_security(safe_code)
    static_ok, static_findings = CodegenService.check_static_quality(safe_code)
    assert syntax_ok is True
    assert security_ok is True
    assert findings == []
    assert static_ok is True
    assert static_findings == []


def test_security_checker_still_blocks_builtin_compile_and_os_remove() -> None:
    bad_code = (
        "import os\n"
        "def test_bad() -> None:\n"
        "    compile('1+1', '<str>', 'eval')\n"
        "    os.remove('foo.txt')\n"
        "    assert True\n"
    )
    syntax_ok, security_ok, findings = CodegenService.check_syntax_and_security(bad_code)
    assert syntax_ok is True
    assert security_ok is False
    assert any("compile" in f for f in findings)
    assert any("os.remove" in f for f in findings)


def test_static_checker_blocks_fake_mock_transport() -> None:
    fake_mock_code = (
        "import httpx\n\n"
        "def test_fake() -> None:\n"
        "    transport = httpx.MockTransport(lambda req: httpx.Response(200))\n"
        "    assert transport is not None\n"
    )
    static_ok, findings = CodegenService.check_static_quality(fake_mock_code)
    assert static_ok is False
    assert any("MockTransport" in f for f in findings)


def test_static_checker_blocks_broad_400_403_assertion() -> None:
    ambiguous_code = (
        "def test_mixed() -> None:\n    res = {'code': 403}\n    assert res['code'] in (400, 403)\n"
    )
    static_ok, findings = CodegenService.check_static_quality(ambiguous_code)
    assert static_ok is False
    assert any("宽断言" in f for f in findings)


def test_static_checker_blocks_wrong_test_data_key() -> None:
    wrong_key_code = (
        "def test_tc_1(case_dataset, case_id) -> None:\n"
        "    val = case_dataset[case_id]['test_data']['role']\n"
        "    assert val == 'admin'\n"
    )
    static_ok, findings = CodegenService.check_static_quality(wrong_key_code)
    assert static_ok is False
    assert any("input" in f and "test_data" in f for f in findings)


def test_dry_run_unit_source_catches_runtime_keyerror() -> None:
    broken_test = (
        "import json\n"
        "from pathlib import Path\n"
        "from target_module import add\n\n"
        "def test_add() -> None:\n"
        "    data = json.loads(Path(__file__).with_name('test_data.json').read_text())\n"
        "    assert add(data['TC-1']['wrong_key'], 1) == 2\n"
    )
    ok, err = CodegenService._dry_run_unit_source(
        code=broken_test,
        target_source_code="def add(a: int, b: int) -> int:\n    return a + b\n",
        target_module_name="target_module",
        test_data_map={"TC-1": {"input": {"a": 1}}},
    )
    assert ok is False
    assert "交付前预跑失败" in err


def test_static_checker_blocks_cwd_path_and_private_imports() -> None:
    cwd_code = (
        "from pathlib import Path\n"
        "from target_module import _private_helper\n\n"
        "def test_bad() -> None:\n"
        "    p = Path('test_data.json')\n"
        "    assert _private_helper(1) and p.exists()\n"
    )
    static_ok, findings = CodegenService.check_static_quality(cwd_code)
    assert static_ok is False
    assert any("CWD" in f for f in findings)
    assert any("_private_helper" in f for f in findings)


def test_dry_run_unit_source_catches_cwd_dependent_path() -> None:
    cwd_dependent_test = (
        "import json\n"
        "from pathlib import Path\n"
        "from target_module import add\n\n"
        "def test_add() -> None:\n"
        "    data = json.loads(Path('test_data.json').read_text())\n"
        "    assert add(data['TC-1']['input']['a'], 1) == 2\n"
    )
    ok, err = CodegenService._dry_run_unit_source(
        code=cwd_dependent_test,
        target_source_code="def add(a: int, b: int) -> int:\n    return a + b\n",
        target_module_name="target_module",
        test_data_map={"TC-1": {"input": {"a": 1}}},
    )
    assert ok is False
    assert "交付前预跑失败" in err


def test_secret_redaction_hides_api_keys() -> None:
    raw = "Authorization: Bearer sk-1234567890abcdef api_key=mysecretvalue"
    redacted = redact_secrets(raw)
    assert "sk-1234567890abcdef" not in redacted
    assert "mysecretvalue" not in redacted
    assert "***REDACTED***" in redacted


def test_static_checker_blocks_e402_zero_isclose_and_self_oracle_round() -> None:
    bad_code = (
        "import math\n\n"
        "DATA = {'discount_ratio': round(1 / 3, 4)}\n"
        "from target_module import calc\n\n"
        "def test_oracle() -> None:\n"
        "    assert math.isclose(calc(), DATA['discount_ratio'], rel_tol=0, abs_tol=0)\n"
    )
    static_ok, findings = CodegenService.check_static_quality(bad_code)
    assert static_ok is False
    assert any("E402" in f for f in findings)
    assert any("isclose" in f for f in findings)
    assert any("round" in f for f in findings)


def test_ruff_normalizer_auto_fixes_unused_and_unsorted_imports() -> None:
    messy_code = (
        "import pytest\n"
        "import json\n"
        "from pathlib import Path\n\n"
        "def test_clean() -> None:\n"
        "    assert Path(__file__).name.endswith('.py') and pytest is not None\n"
    )
    cleaned, ruff_findings = CodegenService._normalize_and_check_ruff(messy_code)
    assert ruff_findings == []
    assert "import json" not in cleaned
    assert cleaned.index("from pathlib import Path") < cleaned.index("import pytest")


def test_extract_boundary_checklist_captures_all_comparisons() -> None:
    from ai_testcase_generator.infrastructure.ai_provider import OpenAICompatibleProvider
    from ai_testcase_generator.services.mutation_service import SAMPLE_TARGET_CODE

    checklist = OpenAICompatibleProvider._extract_boundary_checklist(SAMPLE_TARGET_CODE)
    joined = "\n".join(checklist)
    assert "amt > 1000" in joined
    assert "thr < amt" in joined
    assert "total < 1" in joined
    assert "total > 100000" in joined
    assert "limit > 10" in joined
