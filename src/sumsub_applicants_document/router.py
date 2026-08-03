from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from src.app.dependencies import get_db
from src.decorators.sumsub_decorator import require_sumsub
from src.decorators.superadmin_decorator import require_superadmin
from src.sumsub_applicants_document.models import (
    SumsubApplicantDocumentsRequest,
    SyncApplicantDocumentsRequest,
)
from src.sumsub_applicants_document.service import (
    download_applicant_documents,
    sync_applicant_documents,
)
from src.utils.response_builder import make_response


router = APIRouter(
    prefix="/sumsub/applicants/document", tags=["applicant document"]
)


@router.post(
    "/download",
    summary="Download applicant documents from Sumsub metadata/resources",
    dependencies=[Depends(require_sumsub)],
)
async def api_download_applicant_documents(
    data: SumsubApplicantDocumentsRequest,
    db: AsyncSession = Depends(get_db),
):
    result = await download_applicant_documents(data.applicant_id, db)
    if result is None or result.get("downloaded_count", 0) == 0:
        return JSONResponse(
            status_code=204,
            content=make_response({}, 204, "No new documents found."),
        )
    return JSONResponse(
        status_code=201,
        content=make_response(result, 201, "Documents downloaded successfully."),
    )


@router.post(
    "/sync",
    summary="Sync downloaded applicant documents to FX Back Office",
    dependencies=[Depends(require_superadmin)],
)
async def api_sync_applicant_documents(
    data: SyncApplicantDocumentsRequest,
    db: AsyncSession = Depends(get_db),
):
    result = await sync_applicant_documents(db, data.applicant_id)
    if result == "already":
        return JSONResponse(
            status_code=200,
            content=make_response({}, 200, "Documents are already synced to CRM."),
        )
    return JSONResponse(
        status_code=201,
        content=make_response(result, 201, "Documents synced to CRM successfully."),
    )