"""Quality assessment, coverage traceability, dashboard, and codegen API endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ai_testcase_generator.domain.schemas import (
    CoverageReport,
    ProjectDashboardReport,
    PytestCodegenRequest,
    PytestCodegenResponse,
    QualityReport,
)
from ai_testcase_generator.infrastructure.database import get_db_session
from ai_testcase_generator.services.codegen_service import CodegenService
from ai_testcase_generator.services.quality_service import QualityService

router = APIRouter(prefix="/api/projects/{project_id}", tags=["quality"])


@router.get("/quality", response_model=QualityReport)
def get_quality_report(project_id: str, db: Session = Depends(get_db_session)) -> QualityReport:
    return QualityService(db).evaluate_quality(project_id)


@router.get("/coverage", response_model=CoverageReport)
def get_coverage_report(project_id: str, db: Session = Depends(get_db_session)) -> CoverageReport:
    return QualityService(db).analyze_coverage(project_id)


@router.get("/dashboard", response_model=ProjectDashboardReport)
def get_dashboard(project_id: str, db: Session = Depends(get_db_session)) -> ProjectDashboardReport:
    return QualityService(db).build_dashboard_report(project_id)


@router.post("/codegen/pytest", response_model=PytestCodegenResponse)
def generate_pytest_code(
    project_id: str,
    payload: PytestCodegenRequest | None = None,
    db: Session = Depends(get_db_session),
) -> PytestCodegenResponse:
    req = payload or PytestCodegenRequest()
    return CodegenService(db).generate_pytest_code(
        project_id,
        case_ids=req.case_ids or None,
        only_approved=req.only_approved,
        suite_name=req.suite_name,
        codegen_mode=req.codegen_mode,
        target_base_url=req.target_base_url,
        api_spec=req.api_spec,
        target_module_name=req.target_module_name,
        target_source_code=req.target_source_code,
        save_suite=req.save_suite,
    )
