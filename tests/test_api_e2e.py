"""End-to-end API integration tests covering the full Phase 1 workflow."""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_full_local_workflow_e2e(client: TestClient) -> None:
    # 1. Health check & Web UI
    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"

    index_resp = client.get("/")
    assert index_resp.status_code == 200
    assert "AI Testcase Generator" in index_resp.text

    # 2. Create project
    proj_resp = client.post(
        "/api/projects",
        json={"name": "电商下单测试项目", "description": "端到端集成测试"},
    )
    assert proj_resp.status_code == 201
    project_id = proj_resp.json()["id"]

    # 3. Upload requirement markdown file
    md_content = (
        "# 订单模块\n"
        "## 订单提交与库存扣减\n"
        "- 前置条件：用户已登录且商品库存大于 0\n"
        "- 业务规则：用户提交订单后锁定库存并生成待支付订单，支持并发幂等校验\n"
        "- 业务约束：单次购买数量 1-99 件，超时 15 分钟未支付自动取消，其他规则待定\n"
    ).encode()
    upload_resp = client.post(
        f"/api/projects/{project_id}/requirements/parse-file",
        files={"file": ("order_req.md", md_content, "text/markdown")},
    )
    assert upload_resp.status_code == 201
    reqs = upload_resp.json()["requirements"]
    assert len(reqs) == 1
    req_id = reqs[0]["requirement_id"]
    assert reqs[0]["source_file"] == "order_req.md"
    assert len(reqs[0]["ambiguities"]) >= 1

    # 4. Confirm requirement
    confirm_resp = client.patch(
        f"/api/projects/{project_id}/requirements/{req_id}",
        json={"status": "confirmed", "change_note": "评审确认"},
    )
    assert confirm_resp.status_code == 200
    assert confirm_resp.json()["status"] == "confirmed"
    assert confirm_resp.json()["version"] == 2

    # 5. Generate test points & test cases
    tp_resp = client.post(f"/api/projects/{project_id}/test-points/generate", json={})
    assert tp_resp.status_code == 200
    tps = tp_resp.json()
    assert len(tps) >= 4

    tc_resp = client.post(f"/api/projects/{project_id}/test-cases/generate", json={})
    assert tc_resp.status_code == 200
    tcs = tc_resp.json()
    assert len(tcs) == len(tps)
    case_id = tcs[0]["case_id"]

    # 6. Approve first test case, duplicate & regenerate
    approve_resp = client.patch(
        f"/api/projects/{project_id}/test-cases/{case_id}",
        json={"review_status": "Approved"},
    )
    assert approve_resp.status_code == 200
    assert approve_resp.json()["review_status"] == "Approved"

    # 7. Quality, Coverage, and Dashboard reports
    quality = client.get(f"/api/projects/{project_id}/quality")
    assert quality.status_code == 200
    assert quality.json()["average_score"] >= 85

    coverage = client.get(f"/api/projects/{project_id}/coverage")
    assert coverage.status_code == 200
    assert coverage.json()["requirement_coverage_rate"] == 100.0
    assert coverage.json()["test_point_coverage_rate"] == 100.0

    dashboard = client.get(f"/api/projects/{project_id}/dashboard")
    assert dashboard.status_code == 200
    assert dashboard.json()["test_case_count"] == len(tcs)

    # 8. Export JSON / CSV / Excel
    for fmt in ("json", "csv", "xlsx"):
        exp = client.get(f"/api/projects/{project_id}/test-cases/export?fmt={fmt}")
        assert exp.status_code == 200
        assert len(exp.content) > 50

    # 9. Generate safe pytest code for approved cases
    codegen = client.post(
        f"/api/projects/{project_id}/codegen/pytest",
        json={"only_approved": True},
    )
    assert codegen.status_code == 200
    body = codegen.json()
    assert body["syntax_valid"] is True
    assert body["security_passed"] is True
    assert case_id in body["code"]

    # 10. Audit history & delete project
    history = client.get(f"/api/projects/{project_id}/history")
    assert history.status_code == 200
    assert len(history.json()) >= 4

    del_resp = client.delete(f"/api/projects/{project_id}")
    assert del_resp.status_code == 204
    assert client.get(f"/api/projects/{project_id}").status_code == 404
