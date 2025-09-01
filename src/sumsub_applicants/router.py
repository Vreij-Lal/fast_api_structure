from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from src.app.dependencies import get_db
from src.sumsub_applicants.models import (
    ApplicantCreated,
    ApplicantReviewed,
    SumsubStatusRequest,
)
from src.sumsub_applicants.service import (
    create_sumsub_applicant,
    review_sumsub_applicant,
    check_sumsub_applicant_steps,
)
from src.utils.response_builder import make_response
from src.utils.response_models import GenericResponse
from src.decorators.sumsub_decorator import require_sumsub

router = APIRouter(prefix="/sumsub/applicants", tags=["sumsub"])


@router.post(
    "/create",
    response_model=GenericResponse[None],
    dependencies=[Depends(require_sumsub)],
)
async def api_create_applicant(
    data: ApplicantCreated,
    db: AsyncSession = Depends(get_db),
):
    await create_sumsub_applicant(db, data)
    return JSONResponse(
        status_code=201,
        content=make_response(None, 201, "Applicant created successfully."),
    )


@router.post(
    "/review",
    response_model=GenericResponse[None],
    dependencies=[Depends(require_sumsub)],
)
async def api_review_applicant(
    data: ApplicantReviewed,
    db: AsyncSession = Depends(get_db),
):
    await review_sumsub_applicant(db, data)
    return JSONResponse(
        status_code=200,
        content=make_response(None, 200, "Applicant reviewed successfully."),
    )


@router.post(
    "/sumsub-status",
    response_model=GenericResponse[dict],
    dependencies=[Depends(require_sumsub)],
)
async def api_get_sumsub_status(
    data: SumsubStatusRequest, db: AsyncSession = Depends(get_db)
):
    result = await check_sumsub_applicant_steps(db, data.applicant_id)
    return JSONResponse(
        status_code=200,
        content=make_response(result, 200, "Sumsub statuses fetched successfully."),
    )
