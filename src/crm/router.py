from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession
from src.crm.service import (
    sync_user_sumsub_questionnaire,
    sync_sumsub_user_reject_labels,
    sync_sumsub_user_step_statuses,
    sync_applicant_sow_document,
    sync_user_sumsub_sow_level_questionnaire,
    sync_sow_level_document_by_id,
    sync_user_sumsub_classification,
    sync_user_sumsub_applicant_dob,
    sync_user_place_of_birth,
    sync_sumsub_user_selfie_version_step_statuses,
    sync_user_pep_status,
)
from src.utils.response_builder import make_response
from src.decorators.superadmin_decorator import require_superadmin
from src.crm.models import CrmUserSync, CrmApplicantSync
from fastapi import APIRouter, Depends
from src.utils.response_models import GenericResponse
from src.users.models import TokenResponse
from src.app.dependencies import get_db
from src.decorators.superadmin_decorator import require_superadmin

router = APIRouter(prefix="/crm", tags=["crm"])


@router.post(
    "/syncuserquestionnaire",
    response_model=GenericResponse[TokenResponse],
    dependencies=[Depends(require_superadmin)],
)
async def sync_user_questionnaire(
    userId: CrmUserSync, db: AsyncSession = Depends(get_db)
):
    result = await sync_user_sumsub_questionnaire(db, userId)
    if result == "already":
        return JSONResponse(
            status_code=200,
            content=make_response({}, 200, "User is already synced to CRM."),
        )
    return JSONResponse(
        status_code=201,
        content=make_response({}, 201, "User synced to CRM successfully."),
    )


@router.post(
    "/syncuserrejectlabels",
    response_model=GenericResponse[TokenResponse],
    dependencies=[Depends(require_superadmin)],
)
async def sync_sumsub__user_reject_labels(
    userId: CrmUserSync, db: AsyncSession = Depends(get_db)
):
    result = await sync_sumsub_user_reject_labels(db, userId)
    if result == "already":
        return JSONResponse(
            status_code=200,
            content=make_response({}, 200, "User is already synced to CRM."),
        )
    return JSONResponse(
        status_code=201,
        content=make_response({}, 201, "User synced to CRM successfully."),
    )


@router.post(
    "/syncusersteps",
    response_model=GenericResponse[TokenResponse],
    dependencies=[Depends(require_superadmin)],
)
async def sync_user_steps(userId: CrmUserSync, db: AsyncSession = Depends(get_db)):
    result = await sync_sumsub_user_step_statuses(db, userId)
    if result == "already":
        return JSONResponse(
            status_code=200,
            content=make_response({}, 200, "User is already synced to CRM."),
        )
    return JSONResponse(
        status_code=201,
        content=make_response({}, 201, "User synced to CRM successfully."),
    )


@router.post(
    "/syncsowdocument",
    response_model=GenericResponse[TokenResponse],
    dependencies=[Depends(require_superadmin)],
)
async def sync_sumsub_applicant_sow_document(
    userId: CrmUserSync, db: AsyncSession = Depends(get_db)
):
    result = await sync_applicant_sow_document(db, userId)
    if result == "already":
        return JSONResponse(
            status_code=200,
            content=make_response({}, 200, "SOW document is already synced to CRM."),
        )
    return JSONResponse(
        status_code=201,
        content=make_response({}, 201, "SOW document synced to CRM successfully."),
    )


@router.post(
    "/syncsowlevelquestionnaire",
    response_model=GenericResponse[TokenResponse],
    dependencies=[Depends(require_superadmin)],
)
async def sync_sow_level_questionnaire(
    userId: CrmUserSync, db: AsyncSession = Depends(get_db)
):
    result = await sync_user_sumsub_sow_level_questionnaire(db, userId)
    if result == "already":
        return JSONResponse(
            status_code=200,
            content=make_response(
                {}, 200, "SOW-Level questionnaire is already synced to CRM."
            ),
        )
    return JSONResponse(
        status_code=201,
        content=make_response(
            {}, 201, "SOW-Level questionnaire synced to CRM successfully."
        ),
    )


@router.post(
    "/syncsowleveldocuments",
    response_model=GenericResponse[TokenResponse],
    dependencies=[Depends(require_superadmin)],
)
async def sync_sow_level_document(
    docId: CrmUserSync, db: AsyncSession = Depends(get_db)
):
    result = await sync_sow_level_document_by_id(db, docId)
    if result == "already":
        return JSONResponse(
            status_code=200,
            content=make_response(
                {}, 200, "SOW-Level document is already synced to CRM."
            ),
        )
    return JSONResponse(
        status_code=201,
        content=make_response(
            {}, 201, "SOW-Level document synced to CRM successfully."
        ),
    )


@router.post(
    "/syncuserclassification",
    response_model=GenericResponse[TokenResponse],
    dependencies=[Depends(require_superadmin)],
)
async def sync_user_classification(
    userId: CrmUserSync, db: AsyncSession = Depends(get_db)
):
    await sync_user_sumsub_classification(db, userId)
    return JSONResponse(
        status_code=201,
        content=make_response(
            {}, 201, "User classification synced to CRM successfully."
        ),
    )


@router.post(
    "/syncuserdob",
    response_model=GenericResponse[TokenResponse],
    dependencies=[Depends(require_superadmin)],
)
async def sync_user_dob(userId: CrmUserSync, db: AsyncSession = Depends(get_db)):
    await sync_user_sumsub_applicant_dob(db, userId)
    return JSONResponse(
        status_code=201,
        content=make_response({}, 201, "User DOB synced to CRM successfully."),
    )


@router.post(
    "/syncuserplaceofbirth",
    response_model=GenericResponse[TokenResponse],
    dependencies=[Depends(require_superadmin)],
)
async def sync_user_place_of_birth_endpoint(
    userId: CrmUserSync, db: AsyncSession = Depends(get_db)
):

    await sync_user_place_of_birth(db, userId)

    return JSONResponse(
        status_code=201,
        content=make_response(
            {}, 201, "User place_of_birth synced to CRM successfully."
        ),
    )


@router.post(
    "/syncselfieusersteps",
    response_model=GenericResponse[TokenResponse],
    dependencies=[Depends(require_superadmin)],
)
async def sync_user_steps(userId: CrmUserSync, db: AsyncSession = Depends(get_db)):
    result = await sync_sumsub_user_selfie_version_step_statuses(db, userId)
    if result == "already":
        return JSONResponse(
            status_code=200,
            content=make_response({}, 200, "User is already synced to CRM."),
        )
    return JSONResponse(
        status_code=201,
        content=make_response({}, 201, "User synced to CRM successfully."),
    )

@router.post(
    "/syncuserpep",
    response_model=GenericResponse[TokenResponse],
    dependencies=[Depends(require_superadmin)],
)
async def sync_user_pep(
    data: CrmApplicantSync, db: AsyncSession = Depends(get_db)
):
    await sync_user_pep_status(db, data.applicant_id)
    return JSONResponse(
        status_code=201,
        content=make_response({}, 201, "User PEP status synced to CRM successfully."),
    )