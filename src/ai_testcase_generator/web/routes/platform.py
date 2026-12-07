"""v0.9.0 & v1.0.0 API routes: Mutation Testing, Report Center, and Runtime Config."""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from ai_testcase_generator.domain.schemas import (
    LLMConnectivityResult,
    MutationTaskCreate,
    MutationTaskRead,
    ReportCenterResponse,
    RuntimeConfigRead,
    RuntimeConfigUpdate,
)
from ai_testcase_generator.infrastructure.database import get_db_session
from ai_testcase_generator.services.config_service import ConfigService
from ai_testcase_generator.services.mutation_service import MutationService
from ai_testcase_generator.services.report_service import ReportService

router = APIRouter(tags=["platform-v1"])


@router.get("/api/mutation/sample")
def get_mutation_sample() -> dict[str, str]:
    return MutationService.get_sample_template()


@router.post(
    "/api/projects/{project_id}/mutations/run",
    response_model=MutationTaskRead,
    status_code=status.HTTP_201_CREATED,
)
def run_mutation_task(
    project_id: str,
    payload: MutationTaskCreate,
    db: Session = Depends(get_db_session),
) -> MutationTaskRead:
    task = MutationService(db).run_mutation_task(project_id, payload)
    return MutationTaskRead.model_validate(task)


@router.get("/api/projects/{project_id}/mutations", response_model=list[MutationTaskRead])
def list_mutation_tasks(
    project_id: str, db: Session = Depends(get_db_session)
) -> list[MutationTaskRead]:
    items = MutationService(db).list_tasks(project_id)
    return [MutationTaskRead.model_validate(item) for item in items]


@router.get("/api/projects/{project_id}/mutations/{task_id}", response_model=MutationTaskRead)
def get_mutation_task(
    project_id: str, task_id: str, db: Session = Depends(get_db_session)
) -> MutationTaskRead:
    item = MutationService(db).get_task(project_id, task_id)
    return MutationTaskRead.model_validate(item)


@router.get("/api/projects/{project_id}/reports/center", response_model=ReportCenterResponse)
def get_report_center(
    project_id: str, db: Session = Depends(get_db_session)
) -> ReportCenterResponse:
    return ReportService(db).build_report_center(project_id)


@router.get("/api/projects/{project_id}/reports/export")
def export_report_center(
    project_id: str,
    fmt: str = Query(default="md", pattern="^(md|json)$"),
    db: Session = Depends(get_db_session),
) -> Response:
    svc = ReportService(db)
    if fmt == "json":
        report = svc.build_report_center(project_id)
        data = json.dumps(report.model_dump(mode="json"), ensure_ascii=False, indent=2).encode()
        return Response(
            content=data,
            media_type="application/json; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{project_id}_report.json"'},
        )
    return Response(
        content=svc.export_markdown_report(project_id),
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{project_id}_report.md"'},
    )


@router.get("/api/config/llm", response_model=RuntimeConfigRead)
def get_runtime_config() -> RuntimeConfigRead:
    return ConfigService().get_runtime_config()


@router.put("/api/config/llm", response_model=RuntimeConfigRead)
def update_runtime_config(payload: RuntimeConfigUpdate) -> RuntimeConfigRead:
    return ConfigService().update_runtime_config(payload)


@router.post("/api/config/llm/test", response_model=LLMConnectivityResult)
def test_llm_connectivity() -> LLMConnectivityResult:
    return ConfigService().test_connectivity()
