from __future__ import annotations

from fastapi import APIRouter, Depends

from app.deps import AuthContext, get_current_auth
from app.schemas import SubmissionTemplateListResponse, SubmissionTemplateOut
from app.submissions.template_registry import list_templates

router = APIRouter(prefix="/submission-templates", tags=["submission-templates"])


@router.get("", response_model=SubmissionTemplateListResponse, summary="申请资料模板（只读，不自动发送）")
def get_submission_templates(auth: AuthContext = Depends(get_current_auth)) -> SubmissionTemplateListResponse:
    return SubmissionTemplateListResponse(items=[SubmissionTemplateOut(**item) for item in list_templates()])
