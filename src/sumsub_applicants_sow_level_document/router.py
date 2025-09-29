from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession
from src.app.dependencies import get_db
from src.utils.response_builder import make_response
from src.decorators.sumsub_decorator import require_sumsub
from src.sumsub_applicants_sow_level_document.models import (
    SumsubApplicantSowLevelDocumentsRequest,
)
from src.sumsub_applicants_sow_level_document.service import (
    download_sow_level_documents,
)

router = APIRouter(
    prefix="/sumsub/applicants/sow-level/document", tags=["sow level document"]
)


@router.post(
    "/downloadsumsubapplicantsowleveldocuments",
    summary="Download SOW-level questionnaire documents from Sumsub",
    dependencies=[Depends(require_sumsub)],
)
async def api_download_sow_level_documents(
    data: SumsubApplicantSowLevelDocumentsRequest,
    db: AsyncSession = Depends(get_db),
):
    result = await download_sow_level_documents(data.applicant_id, db)
    if result == "already":
        return JSONResponse(
            status_code=200,
            content=make_response({}, 200, "Documents are already downloaded"),
        )
    if result is None or result.get("downloaded_count", 0) == 0:
        return JSONResponse(
            status_code=204,
            content=make_response({}, 204, "No new documents found"),
        )
    return JSONResponse(
        status_code=201,
        content=make_response(result, 201, "Documents Downloaded Successfully."),
    )
