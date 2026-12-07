"""Unit and E2E tests for v0.9.0 Mutation Testing and v1.0.0 Report Center & Config."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ai_testcase_generator.config import get_settings
from ai_testcase_generator.domain.enums import MutantStatus, MutationOperator
from ai_testcase_generator.domain.schemas import RuntimeConfigUpdate
from ai_testcase_generator.services.config_service import ConfigService
from ai_testcase_generator.services.mutation_service import MutationService


def test_ast_mutator_covers_all_six_operator_categories() -> None:
    sample_code = """
def calc(x: int, y: int, flag: bool) -> int:
    if x > 0 and flag:
        return x + y
    return 0
""".strip()
    mutants = MutationService.generate_mutants(sample_code, max_mutants=50)
    ops_found = {m.operator for m in mutants if not m.invalid_reason}
    assert {
        MutationOperator.ARITHMETIC,
        MutationOperator.COMPARISON,
        MutationOperator.BOOLEAN,
        MutationOperator.CONDITION,
        MutationOperator.CONSTANT,
        MutationOperator.RETURN_VALUE,
    }.issubset(ops_found)
    assert all(m.diff_text for m in mutants if not m.invalid_reason)


def test_mutation_testing_and_report_center_e2e(client: TestClient) -> None:
    proj_id = client.post(
        "/api/projects",
        json={"name": "v1.0.0 变异与报告中心测试", "description": "全平台集成验证"},
    ).json()["id"]

    # Seed requirement + test points + test cases
    client.post(
        f"/api/projects/{proj_id}/requirements/parse-text",
        json={
            "source_name": "coupon.md",
            "content": "# 优惠券模块\n## 优惠券校验\n- 业务约束：面额大于 0 且不超过 1000\n",
        },
    )
    client.post(f"/api/projects/{proj_id}/test-cases/generate", json={})

    # 1. Security guardrail blocks unsafe target code
    unsafe_resp = client.post(
        f"/api/projects/{proj_id}/mutations/run",
        json={
            "name": "危险代码测试",
            "target_code": "import subprocess\ndef f():\n    return 1\n",
            "test_code": "def test_f():\n    assert True\n",
        },
    )
    assert unsafe_resp.status_code == 400
    assert "安全检查" in unsafe_resp.json()["detail"]

    # 2. Failing baseline test is rejected before mutating
    bad_base = client.post(
        f"/api/projects/{proj_id}/mutations/run",
        json={
            "name": "失败基线测试",
            "target_code": "def add(a, b):\n    return a + b\n",
            "test_code": (
                "from target_module import add\ndef test_add():\n    assert add(1, 1) == 3\n"
            ),
        },
    )
    assert bad_base.status_code == 400
    assert "原始基线测试未通过" in bad_base.json()["detail"]

    # 3. Run real Mutation Testing with covered killed, survived, and uncovered lines
    target_code = """
def discount(price: int, vip: bool) -> int:
    if price <= 0:
        return 0
    if vip and price >= 100:
        return price - 20
    if price > 10000:
        return price - 500
    return price
""".strip()
    test_code = """
from target_module import discount

def test_normal_price() -> None:
    assert discount(50, False) == 50

def test_vip_discount() -> None:
    assert discount(200, True) == 180

def test_zero_price() -> None:
    assert discount(0, False) == 0
""".strip()

    mut_resp = client.post(
        f"/api/projects/{proj_id}/mutations/run",
        json={
            "name": "折扣函数变异测试",
            "target_module_name": "target_module",
            "target_code": target_code,
            "test_code": test_code,
            "max_mutants": 20,
            "timeout_per_mutant": 5,
        },
    )
    assert mut_resp.status_code == 201
    body = mut_resp.json()
    assert body["baseline_passed"] is True
    assert body["killed_count"] >= 1
    assert body["survived_count"] >= 1 or body["not_covered_count"] >= 1
    assert body["valid_mutants"] == (
        body["killed_count"] + body["survived_count"] + body["not_covered_count"]
    )
    expected_score = round((body["killed_count"] / body["valid_mutants"]) * 100, 2)
    assert body["mutation_score"] == expected_score
    assert any(
        m["status"] in {MutantStatus.SURVIVED.value, MutantStatus.NOT_COVERED.value}
        and bool(m["suggestion"])
        for m in body["mutants"]
    )

    # 4. Report Center aggregates all 6 reports & exports MD / JSON
    center = client.get(f"/api/projects/{proj_id}/reports/center")
    assert center.status_code == 200
    c_body = center.json()
    assert c_body["requirement_summary"]["total"] == 1
    assert c_body["mutation_summary"]["total_tasks"] == 1
    assert c_body["mutation_summary"]["latest_score"] == expected_score

    md_exp = client.get(f"/api/projects/{proj_id}/reports/export?fmt=md")
    assert md_exp.status_code == 200
    assert "Mutation Testing" in md_exp.text

    json_exp = client.get(f"/api/projects/{proj_id}/reports/export?fmt=json")
    assert json_exp.status_code == 200
    assert json_exp.json()["mutation_summary"]["total_tasks"] == 1


def test_runtime_config_service_masking_and_isolated_persist(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("LLM_PROVIDER=local\nLLM_MODEL=old-model\n", encoding="utf-8")
    monkeypatch.setenv("LLM_PROVIDER", "local")
    monkeypatch.setenv("LLM_API_KEY", "")
    get_settings.cache_clear()

    svc = ConfigService(env_file=env_file)
    assert svc.mask_api_key("sk-1234567890abcdef") == "sk-1****cdef"
    assert svc.mask_api_key("short") == "****"

    updated = svc.update_runtime_config(
        RuntimeConfigUpdate(
            llm_provider="openai_compatible",
            llm_api_key="sk-testsecretkey9999",
            llm_model="demo-model",
            llm_fallback_models="backup-model",
        )
    )
    assert updated.has_api_key is True
    assert updated.api_key_masked == "sk-t****9999"
    assert "sk-testsecretkey9999" not in updated.model_dump_json()
    assert updated.llm_model == "demo-model"
    assert "LLM_MODEL=demo-model" in env_file.read_text(encoding="utf-8")
    get_settings.cache_clear()
