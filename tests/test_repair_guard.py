"""Unit tests for v0.8.0 RepairService AST guardrails (PRD 4.6.4)."""

from __future__ import annotations

from ai_testcase_generator.services.repair_service import RepairService

BASE_CODE = """
def test_tc_001():
    record = {"input": {"a": 1}, "expected_result": "ok"}
    payload = record["inputs"]
    assert isinstance(payload, dict)
    assert record["expected_result"] == "ok"
""".strip()


def test_guard_blocks_deleting_assertion() -> None:
    bad_code = """
def test_tc_001():
    record = {"input": {"a": 1}, "expected_result": "ok"}
    payload = record["input"]
    assert isinstance(payload, dict)
""".strip()
    passed, findings = RepairService.validate_repair_guard(BASE_CODE, bad_code)
    assert passed is False
    assert any("断言数量减少" in f for f in findings)


def test_guard_blocks_trivial_assert_true() -> None:
    bad_code = """
def test_tc_001():
    record = {"input": {"a": 1}, "expected_result": "ok"}
    payload = record["input"]
    assert isinstance(payload, dict)
    assert True
""".strip()
    passed, findings = RepairService.validate_repair_guard(BASE_CODE, bad_code)
    assert passed is False
    assert any("恒真断言" in f for f in findings)


def test_guard_blocks_pytest_skip_hiding_failure() -> None:
    bad_code = """
import pytest

def test_tc_001():
    pytest.skip("skip failing test")
    record = {"input": {"a": 1}, "expected_result": "ok"}
    payload = record["input"]
    assert isinstance(payload, dict)
    assert record["expected_result"] == "ok"
""".strip()
    passed, findings = RepairService.validate_repair_guard(BASE_CODE, bad_code)
    assert passed is False
    assert any("skip/xfail" in f for f in findings)


def test_guard_blocks_deleting_test_function() -> None:
    bad_code = """
def test_other():
    assert 1 == 1
""".strip()
    passed, findings = RepairService.validate_repair_guard(BASE_CODE, bad_code)
    assert passed is False
    assert any("禁止删除已有测试函数" in f for f in findings)


def test_guard_accepts_intent_preserving_key_typo_fix() -> None:
    good_code = BASE_CODE.replace('record["inputs"]', 'record["input"]')
    passed, findings = RepairService.validate_repair_guard(BASE_CODE, good_code)
    assert passed is True
    assert findings == []
