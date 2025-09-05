from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession
from src.app.dependencies import get_db
from src.sumsub_applicants_sow_document.models import SumsubApplicantImagesRequest
from src.sumsub_applicants_sow_document.service import (
    download_sumsub_applicant_sow_document,
)
from src.utils.response_builder import make_response
from src.decorators.sumsub_decorator import require_sumsub
from src.app.constants import CRM_SOURCE_OF_WEALTH_ID

router = APIRouter(prefix="/sumsub/applicants/sow/document", tags=["sow document"])


@router.post(
    "/downloadsumsubaplicantsowdocument",
    summary="Download sumsub applicant SOW document",
    dependencies=[Depends(require_sumsub)],
)
async def api_download_sumsub_applicant_sow_document(
    data: SumsubApplicantImagesRequest,
    db: AsyncSession = Depends(get_db),
):
    result = await download_sumsub_applicant_sow_document(data.applicant_id, db)
    if result == "already":
        return JSONResponse(
            status_code=200,
            content=make_response({}, 200, "Document is already downloaded"),
        )

    return JSONResponse(
        status_code=201,
        content=make_response(result, 201, "Document Downloded Successfully."),
    )
