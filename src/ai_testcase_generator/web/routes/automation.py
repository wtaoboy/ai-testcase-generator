"""v0.7.0 & v0.8.0 Automation suites, isolated execution, and controlled AI repair APIs."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.orm import Session

from ai_testcase_generator.domain.schemas import (
    ExecuteSuiteRequest,
    FailureAnalysisReport,
    RepairRecordRead,
    RepairRequest,
    TestExecutionRead,
    TestSuiteRead,
    TestSuiteUpdate,
)
from ai_testcase_generator.infrastructure.database import get_db_session
from ai_testcase_generator.services.codegen_service import CodegenService
from ai_testcase_generator.services.execution_service import TestExecutionService
from ai_testcase_generator.services.repair_service import RepairService

router = APIRouter(prefix="/api/projects/{project_id}", tags=["automation"])


@router.get("/suites", response_model=list[TestSuiteRead])
def list_suites(project_id: str, db: Session = Depends(get_db_session)) -> list[TestSuiteRead]:
    items = CodegenService(db).list_suites(project_id)
    return [TestSuiteRead.model_validate(item) for item in items]


@router.get("/suites/{suite_id}", response_model=TestSuiteRead)
def get_suite(
    project_id: str, suite_id: str, db: Session = Depends(get_db_session)
) -> TestSuiteRead:
    item = CodegenService(db).get_suite(project_id, suite_id)
    return TestSuiteRead.model_validate(item)


@router.patch("/suites/{suite_id}", response_model=TestSuiteRead)
def update_suite(
    project_id: str,
    suite_id: str,
    payload: TestSuiteUpdate,
    db: Session = Depends(get_db_session),
) -> TestSuiteRead:
    item = CodegenService(db).update_suite(project_id, suite_id, payload)
    return TestSuiteRead.model_validate(item)


@router.delete("/suites/{suite_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_suite(project_id: str, suite_id: str, db: Session = Depends(get_db_session)) -> Response:
    CodegenService(db).delete_suite(project_id, suite_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/suites/{suite_id}/execute",
    response_model=TestExecutionRead,
    status_code=status.HTTP_201_CREATED,
)
def execute_suite(
    project_id: str,
    suite_id: str,
    payload: ExecuteSuiteRequest | None = None,
    db: Session = Depends(get_db_session),
) -> TestExecutionRead:
    svc = TestExecutionService(db)
    execution = svc.execute_suite(project_id, suite_id, req=payload)
    return svc.to_read_schema(execution)


@router.get("/executions", response_model=list[TestExecutionRead])
def list_executions(
    project_id: str,
    suite_id: str | None = None,
    db: Session = Depends(get_db_session),
) -> list[TestExecutionRead]:
    svc = TestExecutionService(db)
    items = svc.list_executions(project_id, suite_id=suite_id)
    return [svc.to_read_schema(item) for item in items]


@router.get("/executions/{execution_id}", response_model=TestExecutionRead)
def get_execution(
    project_id: str,
    execution_id: str,
    db: Session = Depends(get_db_session),
) -> TestExecutionRead:
    svc = TestExecutionService(db)
    execution = svc.get_execution(project_id, execution_id)
    return svc.to_read_schema(execution)


@router.post("/executions/{execution_id}/analyze", response_model=FailureAnalysisReport)
def analyze_execution_failures(
    project_id: str,
    execution_id: str,
    db: Session = Depends(get_db_session),
) -> FailureAnalysisReport:
    return RepairService(db).analyze_execution_failures(project_id, execution_id)


@router.post(
    "/executions/{execution_id}/repair",
    response_model=RepairRecordRead,
    status_code=status.HTTP_201_CREATED,
)
def propose_or_apply_repair(
    project_id: str,
    execution_id: str,
    payload: RepairRequest | None = None,
    db: Session = Depends(get_db_session),
) -> RepairRecordRead:
    record = RepairService(db).propose_or_apply_repair(project_id, execution_id, req=payload)
    return RepairRecordRead.model_validate(record)


@router.post("/repairs/{repair_id}/apply", response_model=RepairRecordRead)
def apply_repair(
    project_id: str,
    repair_id: str,
    db: Session = Depends(get_db_session),
) -> RepairRecordRead:
    record = RepairService(db).apply_repair_record(project_id, repair_id)
    return RepairRecordRead.model_validate(record)


@router.get("/repairs", response_model=list[RepairRecordRead])
def list_repairs(
    project_id: str,
    suite_id: str | None = None,
    db: Session = Depends(get_db_session),
) -> list[RepairRecordRead]:
    items = RepairService(db).list_repair_records(project_id, suite_id=suite_id)
    return [RepairRecordRead.model_validate(item) for item in items]
