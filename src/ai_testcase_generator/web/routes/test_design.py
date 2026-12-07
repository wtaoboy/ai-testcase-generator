"""AI test design and test case management/export API endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from ai_testcase_generator.domain.schemas import (
    GenerateTestCasesRequest,
    GenerateTestPointsRequest,
    TestCaseCreate,
    TestCaseRead,
    TestCaseUpdate,
    TestPointRead,
)
from ai_testcase_generator.infrastructure.database import get_db_session
from ai_testcase_generator.services.export_service import ExportService
from ai_testcase_generator.services.test_design_service import TestDesignService
from ai_testcase_generator.services.testcase_service import TestCaseService

router = APIRouter(prefix="/api/projects/{project_id}", tags=["test-design"])


@router.get("/test-points", response_model=list[TestPointRead])
def list_test_points(
    project_id: str,
    requirement_id: str | None = None,
    db: Session = Depends(get_db_session),
) -> list[TestPointRead]:
    items = TestDesignService(db).list_test_points(project_id, requirement_id=requirement_id)
    return [TestPointRead.model_validate(item) for item in items]


@router.post("/test-points/generate", response_model=list[TestPointRead])
def generate_test_points(
    project_id: str,
    payload: GenerateTestPointsRequest | None = None,
    db: Session = Depends(get_db_session),
) -> list[TestPointRead]:
    req = payload or GenerateTestPointsRequest()
    items = TestDesignService(db).generate_test_points(
        project_id,
        requirement_ids=req.requirement_ids or None,
        dimensions=req.dimensions or None,
    )
    return [TestPointRead.model_validate(item) for item in items]


@router.post("/test-cases/generate", response_model=list[TestCaseRead])
def generate_test_cases(
    project_id: str,
    payload: GenerateTestCasesRequest | None = None,
    db: Session = Depends(get_db_session),
) -> list[TestCaseRead]:
    req = payload or GenerateTestCasesRequest()
    items = TestDesignService(db).generate_test_cases(
        project_id,
        requirement_ids=req.requirement_ids or None,
        test_point_ids=req.test_point_ids or None,
        overwrite_existing=req.overwrite_existing,
    )
    return [TestCaseRead.model_validate(item) for item in items]


@router.get("/test-cases", response_model=list[TestCaseRead])
def list_test_cases(
    project_id: str,
    module: str | None = None,
    priority: str | None = None,
    case_type: str | None = None,
    review_status: str | None = None,
    requirement_id: str | None = None,
    db: Session = Depends(get_db_session),
) -> list[TestCaseRead]:
    items = TestCaseService(db).list_test_cases(
        project_id,
        module=module,
        priority=priority,
        case_type=case_type,
        review_status=review_status,
        requirement_id=requirement_id,
    )
    return [TestCaseRead.model_validate(item) for item in items]


@router.post("/test-cases", response_model=TestCaseRead, status_code=status.HTTP_201_CREATED)
def create_test_case(
    project_id: str, payload: TestCaseCreate, db: Session = Depends(get_db_session)
) -> TestCaseRead:
    item = TestCaseService(db).create_test_case(project_id, payload)
    return TestCaseRead.model_validate(item)


@router.get("/test-cases/export")
def export_test_cases(
    project_id: str,
    fmt: str = Query(default="json", pattern="^(json|csv|xlsx)$"),
    module: str | None = None,
    priority: str | None = None,
    case_type: str | None = None,
    review_status: str | None = None,
    db: Session = Depends(get_db_session),
) -> Response:
    cases = TestCaseService(db).list_test_cases(
        project_id,
        module=module,
        priority=priority,
        case_type=case_type,
        review_status=review_status,
    )
    if fmt == "json":
        return Response(
            content=ExportService.to_json_bytes(cases),
            media_type="application/json; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{project_id}_testcases.json"'},
        )
    if fmt == "csv":
        return Response(
            content=ExportService.to_csv_bytes(cases),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{project_id}_testcases.csv"'},
        )
    if fmt == "xlsx":
        return Response(
            content=ExportService.to_excel_bytes(cases),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="{project_id}_testcases.xlsx"'},
        )
    raise HTTPException(status_code=400, detail="不支持的导出格式")


@router.patch("/test-cases/{case_id}", response_model=TestCaseRead)
def update_test_case(
    project_id: str,
    case_id: str,
    payload: TestCaseUpdate,
    db: Session = Depends(get_db_session),
) -> TestCaseRead:
    item = TestCaseService(db).update_test_case(project_id, case_id, payload)
    return TestCaseRead.model_validate(item)


@router.post("/test-cases/{case_id}/duplicate", response_model=TestCaseRead)
def duplicate_test_case(
    project_id: str, case_id: str, db: Session = Depends(get_db_session)
) -> TestCaseRead:
    item = TestCaseService(db).duplicate_test_case(project_id, case_id)
    return TestCaseRead.model_validate(item)


@router.post("/test-cases/{case_id}/regenerate", response_model=TestCaseRead)
def regenerate_test_case(
    project_id: str, case_id: str, db: Session = Depends(get_db_session)
) -> TestCaseRead:
    item = TestDesignService(db).regenerate_single_case(project_id, case_id)
    return TestCaseRead.model_validate(item)


@router.delete("/test-cases/{case_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_test_case(
    project_id: str, case_id: str, db: Session = Depends(get_db_session)
) -> Response:
    TestCaseService(db).delete_test_case(project_id, case_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
