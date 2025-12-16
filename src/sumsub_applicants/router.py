from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from src.app.dependencies import get_db
from src.sumsub_applicants.models import (
    ApplicantCreated,
    ApplicantReviewed,
    SumsubStatusRequest,
    SumsubApplicantInspectionIdUpdateRequest,
    ApplicantTagsChanged,
    ApplicantLevelChanged,
    ApplicantReset,
)
from src.sumsub_applicants.service import (
    create_sumsub_applicant,
    review_sumsub_applicant,
    check_sumsub_applicant_steps,
    update_sumsub_applicant_inspection_id,
    applicant_tag_changed,
    change_sumsub_applicant_level,
    reset_sumsub_applicant,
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
    "/tag-changed",
    response_model=GenericResponse[None],
    dependencies=[Depends(require_sumsub)],
)
async def api_applicant_tag_changed(
    data: ApplicantTagsChanged,
    db: AsyncSession = Depends(get_db),
):
    await applicant_tag_changed(db, data)
    return JSONResponse(
        status_code=200,
        content=make_response(None, 200, "Applicant reviewed successfully."),
    )


@router.post(
    "/lvl-changed",
    response_model=GenericResponse[None],
    dependencies=[Depends(require_sumsub)],
)
async def api_review_applicant(
    data: ApplicantLevelChanged,
    db: AsyncSession = Depends(get_db),
):
    await change_sumsub_applicant_level(db, data)
    return JSONResponse(
        status_code=200,
        content=make_response(None, 200, "Applicant level changed successfully."),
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


@router.post(
    "/update-sumsub-applicant-inspection-id",
    response_model=GenericResponse[dict],
    dependencies=[Depends(require_sumsub)],
)
async def api_update_sumsub_applicant_inspection_id(
    data: SumsubApplicantInspectionIdUpdateRequest, db: AsyncSession = Depends(get_db)
):
    inspection_id = await update_sumsub_applicant_inspection_id(db, data.applicant_id)
    return JSONResponse(
        status_code=200,
        content=make_response(
            {"inspectionId": inspection_id},
            200,
            "Inspection ID fetched from Sumsub and saved successfully.",
        ),
    )


@router.post(
    "/reset",
    response_model=GenericResponse[dict],
    dependencies=[Depends(require_sumsub)],
)
async def api_reset_sumsub_applicant(
    data: ApplicantReset, db: AsyncSession = Depends(get_db)
):
    result = await reset_sumsub_applicant(
        db,
        data.applicantId,
        data.levelName,
        data.externalUserId,
        data.clientId,
        data.sandboxMode,
        data.inspectionId,
        data.correlationId,
        data.type,
        data.created_at,
        data.reviewStatus,
    )

    return JSONResponse(
        status_code=200,
        content=make_response(result, 200, "Sumsub applicant reseted successfully."),
    )
