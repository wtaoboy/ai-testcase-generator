"""End-to-end tests for v0.7.0 suites, v0.8.0 isolated execution, traceability & AI repair."""

from __future__ import annotations

import re

from fastapi.testclient import TestClient

from ai_testcase_generator.services.mutation_service import SAMPLE_TARGET_CODE


def _bootstrap_approved_cases(client: TestClient) -> tuple[str, str, list[str]]:
    proj_id = client.post(
        "/api/projects",
        json={"name": "v0.8.0 闭环测试项目", "description": "自动化执行与受控修复集成测试"},
    ).json()["id"]

    md = (
        "# 支付模块\n"
        "## 订单余额扣款\n"
        "- 前置条件：用户账户余额充足且处于正常状态\n"
        "- 业务规则：校验余额并扣款生成支付流水\n"
        "- 业务约束：单笔金额范围 1-10000 元\n"
    )
    req_resp = client.post(
        f"/api/projects/{proj_id}/requirements/parse-text",
        json={"source_name": "pay.md", "content": md},
    )
    assert req_resp.status_code == 201
    req_id = req_resp.json()["requirements"][0]["requirement_id"]

    client.post(f"/api/projects/{proj_id}/test-points/generate", json={})
    tcs = client.post(f"/api/projects/{proj_id}/test-cases/generate", json={}).json()
    assert len(tcs) >= 2

    approved_ids: list[str] = []
    for tc in tcs[:2]:
        res = client.patch(
            f"/api/projects/{proj_id}/test-cases/{tc['case_id']}",
            json={"review_status": "Approved"},
        )
        assert res.status_code == 200
        approved_ids.append(tc["case_id"])
    return proj_id, req_id, approved_ids


def test_suite_review_gate_execution_scopes_and_controlled_repair(client: TestClient) -> None:
    proj_id, req_id, approved_ids = _bootstrap_approved_cases(client)

    # 1. Generate persisted test suite targeting REAL business source code (no fake mock)
    gen = client.post(
        f"/api/projects/{proj_id}/codegen/pytest",
        json={
            "only_approved": True,
            "suite_name": "真实业务源码回归套件",
            "codegen_mode": "unit_source",
            "target_module_name": "target_module",
            "target_source_code": SAMPLE_TARGET_CODE,
            "save_suite": True,
        },
    )
    assert gen.status_code == 200
    suite_id = gen.json()["suite_id"]
    assert suite_id is not None
    assert "MockTransport" not in gen.json()["code"]
    assert "from target_module import validate_coupon_template" in gen.json()["code"]
    assert gen.json()["syntax_valid"] is True
    assert gen.json()["static_passed"] is True
    assert gen.json()["security_passed"] is True

    # 2. Unapproved suite MUST be rejected from execution
    blocked_exec = client.post(
        f"/api/projects/{proj_id}/suites/{suite_id}/execute",
        json={"scope": "all"},
    )
    assert blocked_exec.status_code == 400
    assert "禁止执行未经人工审核" in blocked_exec.json()["detail"]

    # 3. Approve suite and execute all
    approve = client.patch(
        f"/api/projects/{proj_id}/suites/{suite_id}",
        json={"review_status": "Approved", "change_note": "人工审核通过"},
    )
    assert approve.status_code == 200
    assert approve.json()["review_status"] == "Approved"

    exec_all = client.post(
        f"/api/projects/{proj_id}/suites/{suite_id}/execute",
        json={"scope": "all"},
    )
    assert exec_all.status_code == 201
    ex_body = exec_all.json()
    assert ex_body["status"] == "Passed"
    assert ex_body["passed_count"] == len(approved_ids)
    # Verify full reverse traceability chain
    first_item = ex_body["items"][0]
    assert first_item["trace"]["suite_id"] == suite_id
    assert first_item["trace"]["case_id"] in approved_ids
    assert first_item["trace"]["requirement_id"] == req_id
    assert first_item["trace"]["test_point_id"]

    # 4. Execute single case scope
    exec_single = client.post(
        f"/api/projects/{proj_id}/suites/{suite_id}/execute",
        json={"scope": "single", "case_ids": [approved_ids[0]]},
    )
    assert exec_single.status_code == 201
    assert exec_single.json()["total_count"] == 1
    assert exec_single.json()["items"][0]["case_id"] == approved_ids[0]

    # 5. Introduce a script typo (KeyError: 'inputs') to test failure analysis & controlled repair
    suite_detail = client.get(f"/api/projects/{proj_id}/suites/{suite_id}").json()
    broken_code = suite_detail["code"].replace("record['input']", "record['inputs']", 1)
    client.patch(
        f"/api/projects/{proj_id}/suites/{suite_id}",
        json={"code": broken_code, "review_status": "Approved", "change_note": "模拟脚本键名错误"},
    )

    failed_exec = client.post(
        f"/api/projects/{proj_id}/suites/{suite_id}/execute",
        json={"scope": "all"},
    )
    assert failed_exec.status_code == 201
    failed_id = failed_exec.json()["execution_id"]
    assert failed_exec.json()["status"] == "Failed"
    assert failed_exec.json()["failed_count"] >= 1

    # 6. AI Failure Analysis
    analysis = client.post(f"/api/projects/{proj_id}/executions/{failed_id}/analyze")
    assert analysis.status_code == 200
    assert analysis.json()["failed_count"] >= 1
    assert (
        "KeyError" in analysis.json()["analyses"][0]["root_cause"]
        or "字典键" in (analysis.json()["analyses"][0]["root_cause"])
    )

    # 7. Malicious proposal attempting to delete a real assertion MUST be rejected by AST Guard
    cheating_code = re.sub(r"\n    assert [^\n]+", "", broken_code, count=1)
    bad_repair = client.post(
        f"/api/projects/{proj_id}/executions/{failed_id}/repair",
        json={"auto_apply": True, "custom_proposed_code": cheating_code},
    )
    assert bad_repair.status_code == 201
    assert bad_repair.json()["guard_passed"] is False
    assert bad_repair.json()["applied"] is False
    assert bad_repair.json()["status"] == "不建议自动修复"

    # 8. Propose legitimate AI repair (manual review mode first)
    proposal = client.post(
        f"/api/projects/{proj_id}/executions/{failed_id}/repair",
        json={"auto_apply": False},
    )
    assert proposal.status_code == 201
    prop_body = proposal.json()
    assert prop_body["guard_passed"] is True
    assert prop_body["status"] == "需要人工确认"
    assert prop_body["applied"] is False
    assert "record['inputs']" in prop_body["diff_text"]
    assert "record['input']" in prop_body["diff_text"]

    # 9. Human applies repair -> automatic re-execution -> 修复成功
    applied = client.post(f"/api/projects/{proj_id}/repairs/{prop_body['repair_id']}/apply")
    assert applied.status_code == 200
    app_body = applied.json()
    assert app_body["applied"] is True
    assert app_body["status"] == "修复成功"
    assert app_body["rerun_execution_id"] is not None

    # 10. Verify api_real mode WITHOUT target_base_url fails explicitly (never fakes green)
    api_gen = client.post(
        f"/api/projects/{proj_id}/codegen/pytest",
        json={
            "only_approved": True,
            "suite_name": "真实接口未配地址套件",
            "codegen_mode": "api_real",
            "target_base_url": "",
            "save_suite": True,
        },
    )
    assert api_gen.status_code == 200
    assert "MockTransport" not in api_gen.json()["code"]
    api_suite_id = api_gen.json()["suite_id"]
    client.patch(
        f"/api/projects/{proj_id}/suites/{api_suite_id}",
        json={"review_status": "Approved"},
    )
    no_url_exec = client.post(
        f"/api/projects/{proj_id}/suites/{api_suite_id}/execute",
        json={"scope": "all"},
    )
    assert no_url_exec.status_code == 201
    assert no_url_exec.json()["status"] in {"Failed", "Error"}

    # 11. Dashboard reflects suites, executions, and repairs
    dash = client.get(f"/api/projects/{proj_id}/dashboard").json()
    assert dash["suite_count"] == 2
    assert dash["execution_count"] >= 5
    assert dash["repair_count"] >= 2


def test_execution_timeout_handling(client: TestClient) -> None:
    proj_id, _, _ = _bootstrap_approved_cases(client)
    gen = client.post(
        f"/api/projects/{proj_id}/codegen/pytest",
        json={"only_approved": True, "save_suite": True},
    )
    suite_id = gen.json()["suite_id"]
    slow_code = "import time\n\ndef test_slow_case() -> None:\n    time.sleep(6)\n    assert True\n"
    client.patch(
        f"/api/projects/{proj_id}/suites/{suite_id}",
        json={"code": slow_code, "review_status": "Approved"},
    )
    res = client.post(
        f"/api/projects/{proj_id}/suites/{suite_id}/execute",
        json={"scope": "all", "timeout_seconds": 3},
    )
    assert res.status_code == 201
    assert res.json()["status"] == "Timeout"
