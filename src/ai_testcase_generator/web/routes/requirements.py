"""Requirement parsing and management API endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, Response, UploadFile, status
from sqlalchemy.orm import Session

from ai_testcase_generator.domain.schemas import (
    ParseDocumentResponse,
    ParseTextRequest,
    RequirementCreate,
    RequirementRead,
    RequirementUpdate,
)
from ai_testcase_generator.infrastructure.database import get_db_session
from ai_testcase_generator.services.requirement_service import RequirementService

router = APIRouter(prefix="/api/projects/{project_id}/requirements", tags=["requirements"])


@router.get("", response_model=list[RequirementRead])
def list_requirements(
    project_id: str, db: Session = Depends(get_db_session)
) -> list[RequirementRead]:
    items = RequirementService(db).list_requirements(project_id)
    return [RequirementRead.model_validate(item) for item in items]


@router.post("", response_model=RequirementRead, status_code=status.HTTP_201_CREATED)
def create_requirement(
    project_id: str, payload: RequirementCreate, db: Session = Depends(get_db_session)
) -> RequirementRead:
    item = RequirementService(db).create_requirement(project_id, payload)
    return RequirementRead.model_validate(item)


@router.post(
    "/parse-file", response_model=ParseDocumentResponse, status_code=status.HTTP_201_CREATED
)
async def parse_requirement_file(
    project_id: str,
    file: UploadFile = File(...),
    db: Session = Depends(get_db_session),
) -> ParseDocumentResponse:
    content = await file.read()
    filename = file.filename or "uploaded.txt"
    reqs, sections, provider = RequirementService(db).parse_and_create_from_file(
        project_id, filename, content
    )
    return ParseDocumentResponse(
        source_file=filename,
        extracted_sections=sections,
        requirements=[RequirementRead.model_validate(r) for r in reqs],
        provider_used=provider,
    )


@router.post(
    "/parse-text", response_model=ParseDocumentResponse, status_code=status.HTTP_201_CREATED
)
def parse_requirement_text(
    project_id: str,
    payload: ParseTextRequest,
    db: Session = Depends(get_db_session),
) -> ParseDocumentResponse:
    reqs, sections, provider = RequirementService(db).parse_and_create_from_text(
        project_id, payload.source_name, payload.content
    )
    return ParseDocumentResponse(
        source_file=payload.source_name,
        extracted_sections=sections,
        requirements=[RequirementRead.model_validate(r) for r in reqs],
        provider_used=provider,
    )


@router.patch("/{requirement_id}", response_model=RequirementRead)
def update_requirement(
    project_id: str,
    requirement_id: str,
    payload: RequirementUpdate,
    db: Session = Depends(get_db_session),
) -> RequirementRead:
    item = RequirementService(db).update_requirement(project_id, requirement_id, payload)
    return RequirementRead.model_validate(item)


@router.delete("/{requirement_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_requirement(
    project_id: str, requirement_id: str, db: Session = Depends(get_db_session)
) -> Response:
    RequirementService(db).delete_requirement(project_id, requirement_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
