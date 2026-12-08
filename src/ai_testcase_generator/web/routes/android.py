"""v1.1.0 Android Automation API routes (ADB, UI, Codegen, Execution, Logcat & AI Analysis)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.orm import Session

from ai_testcase_generator.domain.schemas import (
    AndroidCodegenRequest,
    AndroidDeviceActionRequest,
    AndroidDeviceActionResponse,
    AndroidDeviceCreate,
    AndroidDeviceDiscoverResponse,
    AndroidDeviceRead,
    AndroidEnvironmentStatus,
    AndroidExecuteRequest,
    AndroidExecutionRead,
    AndroidFailureAnalysisRequest,
    AndroidFailureAnalysisResult,
    AndroidLogAnalysisRead,
    AndroidLogAnalyzeRequest,
    AndroidPageAnalyzeRequest,
    AndroidPageSnapshotRead,
    AndroidScriptRead,
    AndroidScriptUpdate,
    AndroidUIFlowDesignRequest,
    AndroidUIFlowRead,
    AndroidUIFlowUpdate,
)
from ai_testcase_generator.infrastructure.database import get_db_session
from ai_testcase_generator.services.android_device_service import AndroidDeviceService
from ai_testcase_generator.services.android_execution_service import AndroidExecutionService
from ai_testcase_generator.services.android_log_service import AndroidLogService
from ai_testcase_generator.services.android_page_service import AndroidPageService
from ai_testcase_generator.services.android_ui_service import AndroidUIService

router = APIRouter(tags=["android-v1.1"])


# ==================== Environment & Samples ====================


@router.get("/api/android/environment", response_model=AndroidEnvironmentStatus)
def check_android_environment(
    appium_server_url: str | None = None,
    db: Session = Depends(get_db_session),
) -> AndroidEnvironmentStatus:
    return AndroidDeviceService(db).check_environment(appium_server_url=appium_server_url)


@router.get("/api/android/samples/page-xml")
def get_android_sample_page_xml() -> dict[str, str]:
    return AndroidPageService.get_sample_xml()


@router.get("/api/android/samples/logcat")
def get_android_sample_logcat() -> dict[str, str]:
    return AndroidLogService.get_sample_logcat()


# ==================== 1. ADB Device Management ====================


@router.get("/api/projects/{project_id}/android/devices", response_model=list[AndroidDeviceRead])
def list_android_devices(
    project_id: str, db: Session = Depends(get_db_session)
) -> list[AndroidDeviceRead]:
    items = AndroidDeviceService(db).list_devices(project_id)
    return [AndroidDeviceRead.model_validate(item) for item in items]


@router.post(
    "/api/projects/{project_id}/android/devices",
    response_model=AndroidDeviceRead,
    status_code=status.HTTP_201_CREATED,
)
def register_android_device(
    project_id: str,
    payload: AndroidDeviceCreate,
    db: Session = Depends(get_db_session),
) -> AndroidDeviceRead:
    dev = AndroidDeviceService(db).register_device(project_id, payload)
    return AndroidDeviceRead.model_validate(dev)


@router.post(
    "/api/projects/{project_id}/android/devices/discover",
    response_model=AndroidDeviceDiscoverResponse,
)
def discover_android_devices(
    project_id: str, db: Session = Depends(get_db_session)
) -> AndroidDeviceDiscoverResponse:
    return AndroidDeviceService(db).discover_devices(project_id)


@router.delete(
    "/api/projects/{project_id}/android/devices/{device_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_android_device(
    project_id: str, device_id: str, db: Session = Depends(get_db_session)
) -> Response:
    AndroidDeviceService(db).delete_device(project_id, device_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/api/projects/{project_id}/android/devices/{serial}/action",
    response_model=AndroidDeviceActionResponse,
)
def execute_android_device_action(
    project_id: str,
    serial: str,
    payload: AndroidDeviceActionRequest,
    db: Session = Depends(get_db_session),
) -> AndroidDeviceActionResponse:
    return AndroidDeviceService(db).execute_device_action(project_id, serial, payload)


# ==================== 2. Android Page Hierarchy Analysis ====================


@router.post(
    "/api/projects/{project_id}/android/pages/analyze",
    response_model=AndroidPageSnapshotRead,
    status_code=status.HTTP_201_CREATED,
)
def analyze_android_page(
    project_id: str,
    payload: AndroidPageAnalyzeRequest,
    db: Session = Depends(get_db_session),
) -> AndroidPageSnapshotRead:
    page = AndroidPageService(db).analyze_and_save_page(project_id, payload)
    return AndroidPageSnapshotRead.model_validate(page)


@router.get(
    "/api/projects/{project_id}/android/pages",
    response_model=list[AndroidPageSnapshotRead],
)
def list_android_pages(
    project_id: str, db: Session = Depends(get_db_session)
) -> list[AndroidPageSnapshotRead]:
    items = AndroidPageService(db).list_pages(project_id)
    return [AndroidPageSnapshotRead.model_validate(item) for item in items]


@router.get(
    "/api/projects/{project_id}/android/pages/{page_id}",
    response_model=AndroidPageSnapshotRead,
)
def get_android_page(
    project_id: str, page_id: str, db: Session = Depends(get_db_session)
) -> AndroidPageSnapshotRead:
    page = AndroidPageService(db).get_page(project_id, page_id)
    return AndroidPageSnapshotRead.model_validate(page)


# ==================== 3. UI Test Step Design ====================


@router.post(
    "/api/projects/{project_id}/android/flows/design",
    response_model=AndroidUIFlowRead,
    status_code=status.HTTP_201_CREATED,
)
def design_android_ui_flow(
    project_id: str,
    payload: AndroidUIFlowDesignRequest,
    db: Session = Depends(get_db_session),
) -> AndroidUIFlowRead:
    flow = AndroidUIService(db).design_ui_flow(project_id, payload)
    return AndroidUIFlowRead.model_validate(flow)


@router.get("/api/projects/{project_id}/android/flows", response_model=list[AndroidUIFlowRead])
def list_android_ui_flows(
    project_id: str, db: Session = Depends(get_db_session)
) -> list[AndroidUIFlowRead]:
    items = AndroidUIService(db).list_flows(project_id)
    return [AndroidUIFlowRead.model_validate(item) for item in items]


@router.patch(
    "/api/projects/{project_id}/android/flows/{flow_id}",
    response_model=AndroidUIFlowRead,
)
def update_android_ui_flow(
    project_id: str,
    flow_id: str,
    payload: AndroidUIFlowUpdate,
    db: Session = Depends(get_db_session),
) -> AndroidUIFlowRead:
    flow = AndroidUIService(db).update_flow(project_id, flow_id, payload)
    return AndroidUIFlowRead.model_validate(flow)


@router.delete(
    "/api/projects/{project_id}/android/flows/{flow_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_android_ui_flow(
    project_id: str, flow_id: str, db: Session = Depends(get_db_session)
) -> Response:
    AndroidUIService(db).delete_flow(project_id, flow_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ==================== 4. UI Automation Code Generation ====================


@router.post(
    "/api/projects/{project_id}/android/scripts/generate",
    response_model=AndroidScriptRead,
    status_code=status.HTTP_201_CREATED,
)
def generate_android_script(
    project_id: str,
    payload: AndroidCodegenRequest,
    db: Session = Depends(get_db_session),
) -> AndroidScriptRead:
    script = AndroidUIService(db).generate_ui_script(project_id, payload)
    return AndroidScriptRead.model_validate(script)


@router.get(
    "/api/projects/{project_id}/android/scripts",
    response_model=list[AndroidScriptRead],
)
def list_android_scripts(
    project_id: str, db: Session = Depends(get_db_session)
) -> list[AndroidScriptRead]:
    items = AndroidUIService(db).list_scripts(project_id)
    return [AndroidScriptRead.model_validate(item) for item in items]


@router.get(
    "/api/projects/{project_id}/android/scripts/{script_id}",
    response_model=AndroidScriptRead,
)
def get_android_script(
    project_id: str, script_id: str, db: Session = Depends(get_db_session)
) -> AndroidScriptRead:
    script = AndroidUIService(db).get_script(project_id, script_id)
    return AndroidScriptRead.model_validate(script)


@router.patch(
    "/api/projects/{project_id}/android/scripts/{script_id}",
    response_model=AndroidScriptRead,
)
def update_android_script(
    project_id: str,
    script_id: str,
    payload: AndroidScriptUpdate,
    db: Session = Depends(get_db_session),
) -> AndroidScriptRead:
    script = AndroidUIService(db).update_script(project_id, script_id, payload)
    return AndroidScriptRead.model_validate(script)


# ==================== 5. Appium / UIAutomator2 Execution ====================


@router.post(
    "/api/projects/{project_id}/android/scripts/{script_id}/execute",
    response_model=AndroidExecutionRead,
    status_code=status.HTTP_201_CREATED,
)
def execute_android_script(
    project_id: str,
    script_id: str,
    payload: AndroidExecuteRequest,
    db: Session = Depends(get_db_session),
) -> AndroidExecutionRead:
    ex = AndroidExecutionService(db).execute_script(project_id, script_id, payload)
    return AndroidExecutionRead.model_validate(ex)


@router.get(
    "/api/projects/{project_id}/android/executions",
    response_model=list[AndroidExecutionRead],
)
def list_android_executions(
    project_id: str, db: Session = Depends(get_db_session)
) -> list[AndroidExecutionRead]:
    items = AndroidExecutionService(db).list_executions(project_id)
    return [AndroidExecutionRead.model_validate(item) for item in items]


@router.get(
    "/api/projects/{project_id}/android/executions/{execution_id}",
    response_model=AndroidExecutionRead,
)
def get_android_execution(
    project_id: str, execution_id: str, db: Session = Depends(get_db_session)
) -> AndroidExecutionRead:
    ex = AndroidExecutionService(db).get_execution(project_id, execution_id)
    return AndroidExecutionRead.model_validate(ex)


# ==================== 6 & 7. Logcat, Crash, and ANR Analysis ====================


@router.post(
    "/api/projects/{project_id}/android/logs/analyze",
    response_model=AndroidLogAnalysisRead,
    status_code=status.HTTP_201_CREATED,
)
def analyze_android_logs(
    project_id: str,
    payload: AndroidLogAnalyzeRequest,
    db: Session = Depends(get_db_session),
) -> AndroidLogAnalysisRead:
    record = AndroidLogService(db).analyze_and_save_logcat(project_id, payload)
    return AndroidLogAnalysisRead.model_validate(record)


@router.get(
    "/api/projects/{project_id}/android/logs",
    response_model=list[AndroidLogAnalysisRead],
)
def list_android_logs(
    project_id: str, db: Session = Depends(get_db_session)
) -> list[AndroidLogAnalysisRead]:
    items = AndroidLogService(db).list_log_analyses(project_id)
    return [AndroidLogAnalysisRead.model_validate(item) for item in items]


# ==================== 8. AI Android Automation Failure Analysis ====================


@router.post(
    "/api/projects/{project_id}/android/failure-analysis",
    response_model=AndroidFailureAnalysisResult,
)
def analyze_android_failure(
    project_id: str,
    payload: AndroidFailureAnalysisRequest,
    db: Session = Depends(get_db_session),
) -> AndroidFailureAnalysisResult:
    return AndroidExecutionService(db).analyze_failure(project_id, payload)
