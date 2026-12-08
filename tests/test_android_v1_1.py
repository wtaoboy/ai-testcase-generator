"""Comprehensive unit and E2E tests for v1.1.0 Android Automation Extension."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from ai_testcase_generator.domain.enums import (
    AndroidDeviceStatus,
    AndroidFailureCategory,
    AndroidFramework,
    AndroidLocatorStrategy,
    AndroidStabilityType,
)
from ai_testcase_generator.infrastructure.adb_client import AdbClient, AdbError
from ai_testcase_generator.services.android_log_service import (
    SAMPLE_LOGCAT_CONTENT,
    AndroidLogService,
)
from ai_testcase_generator.services.android_page_service import (
    SAMPLE_LOGIN_HIERARCHY_XML,
    AndroidPageService,
)
from ai_testcase_generator.services.android_ui_service import AndroidUIService


def test_adb_output_parsing_and_input_sanitization() -> None:
    raw = (
        "List of devices attached\n"
        "emulator-5554          device product:sdk_gphone64 model:Pixel_8 device:emu64a\n"
        "R58M123456A            unauthorized usb:1-1\n"
        "192.168.1.50:5555      offline\n"
    )
    devices = AdbClient.parse_devices_output(raw)
    assert len(devices) == 3
    assert devices[0].serial == "emulator-5554"
    assert devices[0].status == AndroidDeviceStatus.ONLINE
    assert devices[0].model == "Pixel 8"
    assert devices[0].is_emulator is True
    assert devices[1].status == AndroidDeviceStatus.UNAUTHORIZED
    assert devices[2].status == AndroidDeviceStatus.OFFLINE

    # Security: prevent shell injection in serial / package / activity
    with pytest.raises(AdbError):
        AdbClient.validate_serial("emulator-5554; rm -rf /")
    with pytest.raises(AdbError):
        AdbClient.validate_package("com.demo.shop && whoami")
    with pytest.raises(AdbError):
        AdbClient.validate_activity(".MainActivity | cat /etc/passwd")


def test_android_page_hierarchy_analysis_and_xxe_guard() -> None:
    pkg, total, elements, warnings, summary = AndroidPageService.parse_hierarchy_xml(
        SAMPLE_LOGIN_HIERARCHY_XML
    )
    assert pkg == "com.demo.shop"
    assert total >= 8
    assert len(elements) >= 6
    assert any(
        e.resource_id == "com.demo.shop:id/et_phone"
        and e.recommended_locator.strategy == AndroidLocatorStrategy.ID
        and e.recommended_locator.stability_score >= 90
        for e in elements
    )
    # Unlabeled ImageButton should trigger accessibility/testability warning
    assert len(warnings) >= 1
    assert "ImageButton" in "\n".join(warnings)
    assert "控件" in summary

    # XXE security guard
    with pytest.raises(ValueError, match="DOCTYPE"):
        AndroidPageService.parse_hierarchy_xml(
            '<!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><hierarchy/>'
        )


def test_logcat_crash_and_anr_deep_analysis() -> None:
    result = AndroidLogService.analyze_logcat_text(
        SAMPLE_LOGCAT_CONTENT,
        package_filter="com.demo.shop",
    )
    assert result["total_lines"] >= 20
    assert result["parsed_lines"] >= 20
    assert result["crash_count"] == 2  # 1 Java NPE + 1 Native SIGSEGV
    assert result["anr_count"] == 1
    assert len(result["network_errors"]) >= 2
    assert len(result["permission_errors"]) >= 1

    issues = result["stability_issues"]
    types = {i.issue_type for i in issues}
    assert types == {
        AndroidStabilityType.JAVA_CRASH,
        AndroidStabilityType.NATIVE_CRASH,
        AndroidStabilityType.ANR,
    }
    java_crash = next(i for i in issues if i.issue_type == AndroidStabilityType.JAVA_CRASH)
    assert "NullPointerException" in java_crash.exception_or_signal
    assert "LoginActivity.kt:142" in java_crash.top_frame

    anr = next(i for i in issues if i.issue_type == AndroidStabilityType.ANR)
    assert anr.process_name == "com.demo.shop"
    assert "Input dispatching timed out" in anr.reason


def test_android_script_static_and_security_validation() -> None:
    bad_code = "import subprocess\ndef test_bad():\n    subprocess.run(['adb'])\n    assert True\n"
    syn_ok, _, _, sec_ok, sec_findings = AndroidUIService.validate_android_script(
        bad_code, AndroidFramework.APPIUM_UIAUTOMATOR2
    )
    assert syn_ok is True
    assert sec_ok is False
    assert sec_findings


def test_android_v1_1_full_e2e_workflow(client: TestClient) -> None:
    # 0. Environment & Samples endpoints
    env_resp = client.get("/api/android/environment")
    assert env_resp.status_code == 200
    assert "adb_available" in env_resp.json()

    sample_xml = client.get("/api/android/samples/page-xml").json()
    sample_log = client.get("/api/android/samples/logcat").json()
    assert "com.demo.shop" in sample_xml["xml_content"]
    assert "FATAL EXCEPTION" in sample_log["logcat_content"]

    # Create project
    proj_id = client.post(
        "/api/projects",
        json={"name": "v1.1.0 Android 自动化端到端验证", "tech_stack": "Android + Appium"},
    ).json()["id"]

    # 1. ADB Device Management (register + list + discover)
    dev_resp = client.post(
        f"/api/projects/{proj_id}/android/devices",
        json={
            "serial": "emulator-5554",
            "model": "Pixel 8",
            "brand": "Google",
            "android_version": "14",
            "api_level": "34",
            "resolution": "1080x2400",
            "status": "device",
            "is_emulator": True,
        },
    )
    assert dev_resp.status_code == 201
    dev_id = dev_resp.json()["device_id"]
    assert len(client.get(f"/api/projects/{proj_id}/android/devices").json()) == 1

    # 2. Android Page Hierarchy Analysis
    page_resp = client.post(
        f"/api/projects/{proj_id}/android/pages/analyze",
        json={
            "page_name": sample_xml["page_name"],
            "package_name": sample_xml["package_name"],
            "activity_name": sample_xml["activity_name"],
            "device_serial": "emulator-5554",
            "xml_content": sample_xml["xml_content"],
        },
    )
    assert page_resp.status_code == 201
    page = page_resp.json()
    assert page["interactive_count"] >= 4
    page_id = page["page_id"]

    # 3. UI Test Step Design
    flow_resp = client.post(
        f"/api/projects/{proj_id}/android/flows/design",
        json={
            "page_id": page_id,
            "scenario_goal": "验证用户手机号密码登录成功并阻止空值提交",
            "include_negative_case": True,
        },
    )
    assert flow_resp.status_code == 201
    flow = flow_resp.json()
    assert len(flow["steps"]) >= 6
    flow_id = flow["flow_id"]

    # 4. UI Automation Code Generation (both Appium & UIAutomator2)
    appium_resp = client.post(
        f"/api/projects/{proj_id}/android/scripts/generate",
        json={
            "flow_id": flow_id,
            "framework": "appium_uiautomator2",
            "device_serial": "emulator-5554",
        },
    )
    assert appium_resp.status_code == 201
    appium_script = appium_resp.json()
    assert appium_script["syntax_valid"] is True
    assert appium_script["static_passed"] is True
    assert appium_script["security_passed"] is True
    assert "UiAutomator2Options" in appium_script["code"]

    u2_resp = client.post(
        f"/api/projects/{proj_id}/android/scripts/generate",
        json={
            "flow_id": flow_id,
            "framework": "uiautomator2_python",
            "device_serial": "emulator-5554",
        },
    )
    assert u2_resp.status_code == 201
    u2_script = u2_resp.json()
    assert u2_script["syntax_valid"] is True
    assert "import uiautomator2 as u2" in u2_script["code"]

    # Approve Appium script
    approve_resp = client.patch(
        f"/api/projects/{proj_id}/android/scripts/{appium_script['script_id']}",
        json={"review_status": "Approved"},
    )
    assert approve_resp.status_code == 200
    assert approve_resp.json()["review_status"] == "Approved"

    # 5. Execute in Dry-Run mode (valid locators -> Passed)
    exec_ok = client.post(
        f"/api/projects/{proj_id}/android/scripts/{appium_script['script_id']}/execute",
        json={"mode": "dry_run", "device_serial": "emulator-5554"},
    )
    assert exec_ok.status_code == 201
    assert exec_ok.json()["status"] == "Passed"

    # Introduce broken locator into script and re-run Dry-Run -> Failed + AI Locator Diagnosis
    broken_code = appium_script["code"].replace(
        "com.demo.shop:id/btn_login", "com.demo.shop:id/btn_login_v2"
    )
    client.patch(
        f"/api/projects/{proj_id}/android/scripts/{appium_script['script_id']}",
        json={"code": broken_code, "review_status": "Approved"},
    )
    exec_fail = client.post(
        f"/api/projects/{proj_id}/android/scripts/{appium_script['script_id']}/execute",
        json={"mode": "dry_run", "device_serial": "emulator-5554"},
    )
    assert exec_fail.status_code == 201
    assert exec_fail.json()["status"] == "Failed"
    fail_exec_id = exec_fail.json()["execution_id"]

    # 8a. AI Failure Analysis -> LOCATOR_NOT_FOUND with close match suggestion
    diag_loc = client.post(
        f"/api/projects/{proj_id}/android/failure-analysis",
        json={"execution_id": fail_exec_id},
    )
    assert diag_loc.status_code == 200
    diag_loc_body = diag_loc.json()
    assert diag_loc_body["category"] == AndroidFailureCategory.LOCATOR_NOT_FOUND.value
    assert any("com.demo.shop:id/btn_login" in d for d in diag_loc_body["locator_diagnostics"])

    # 8b. AI Failure Analysis with Logcat crash -> APP_CRASH takes priority
    diag_crash = client.post(
        f"/api/projects/{proj_id}/android/failure-analysis",
        json={
            "error_log": "NoSuchElementException: unable to find element",
            "logcat_content": sample_log["logcat_content"],
            "page_id": page_id,
        },
    )
    assert diag_crash.status_code == 200
    assert diag_crash.json()["category"] == AndroidFailureCategory.APP_CRASH.value
    assert len(diag_crash.json()["crash_anr_findings"]) == 3

    # 6 & 7. Logcat, Crash & ANR Analysis persistence
    log_resp = client.post(
        f"/api/projects/{proj_id}/android/logs/analyze",
        json={
            "title": sample_log["title"],
            "package_filter": sample_log["package_filter"],
            "logcat_content": sample_log["logcat_content"],
        },
    )
    assert log_resp.status_code == 201
    assert log_resp.json()["crash_count"] == 2
    assert log_resp.json()["anr_count"] == 1

    # Report Center includes Android v1.1.0 summary
    rc = client.get(f"/api/projects/{proj_id}/reports/center").json()
    assert rc["android_summary"]["device_count"] == 1
    assert rc["android_summary"]["page_snapshot_count"] == 1
    assert rc["android_summary"]["script_count"] == 2
    assert rc["android_summary"]["total_crashes"] == 2
    assert rc["android_summary"]["total_anrs"] == 1

    md_resp = client.get(f"/api/projects/{proj_id}/reports/export?fmt=md")
    assert md_resp.status_code == 200
    assert "Android 自动化与稳定性评估" in md_resp.text

    # Cleanup device deletion endpoint
    del_resp = client.delete(f"/api/projects/{proj_id}/android/devices/{dev_id}")
    assert del_resp.status_code == 204
