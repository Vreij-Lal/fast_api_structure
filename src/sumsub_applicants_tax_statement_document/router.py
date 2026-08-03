from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession
from src.app.dependencies import get_db
from src.sumsub_applicants_tax_statement_document.models import (
    SumsubApplicantTaxStatementRequest,
)
from src.sumsub_applicants_tax_statement_document.service import (
    download_sumsub_applicant_tax_statement_document,
)
from src.utils.response_builder import make_response
from src.decorators.sumsub_decorator import require_sumsub

router = APIRouter(
    prefix="/sumsub/applicants/tax-statement/document",
    tags=["tax statement document"],
)


@router.post(
    "/downloadsumsubapplicanttaxstatementdocument",
    summary="Download sumsub applicant tax statement (CRS) document",
    dependencies=[Depends(require_sumsub)],
)
async def api_download_sumsub_applicant_tax_statement_document(
    data: SumsubApplicantTaxStatementRequest,
    db: AsyncSession = Depends(get_db),
):
    result = await download_sumsub_applicant_tax_statement_document(
        data.applicant_id, db
    )
    if result == "already":
        return JSONResponse(
            status_code=200,
            content=make_response({}, 200, "Document is already downloaded"),
        )

    return JSONResponse(
        status_code=201,
        content=make_response(result, 201, "Document Downloaded Successfully."),
    )