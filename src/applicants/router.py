from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from src.app.dependencies import get_db
from src.applicants.models import ApplicantCreated, ApplicantReviewed
from src.applicants.service import (
    create_applicant,
    review_applicant,
    check_sumsub_steps,
)
from src.utils.exceptions import AppError
from src.utils.response_builder import make_response
from src.utils.response_models import GenericResponse
from src.decorators.sumsub_decorator import require_sumsub

router = APIRouter(prefix="/applicants", tags=["applicants"])


@router.post(
    "/create",
    response_model=GenericResponse[None],
    dependencies=[Depends(require_sumsub)],
)
def api_create_applicant(
    data: ApplicantCreated,
    db: Session = Depends(get_db),
):
    try:
        create_applicant(db, data)
        return JSONResponse(
            status_code=201,
            content=make_response(None, 201, "Applicant created successfully."),
        )
    except AppError as e:
        return JSONResponse(
            status_code=e.status_code,
            content=make_response(None, e.status_code, e.message),
        )
    except Exception as e:
        return JSONResponse(
            status_code=500,
            content=make_response(None, 500, str(e)),
        )


@router.post(
    "/review",
    response_model=GenericResponse[None],
    dependencies=[Depends(require_sumsub)],
)
def api_review_applicant(
    data: ApplicantReviewed,
    db: Session = Depends(get_db),
):
    try:
        review_applicant(db, data)
        return JSONResponse(
            status_code=200,
            content=make_response(None, 200, "Applicant reviewed successfully."),
        )
    except AppError as e:
        return JSONResponse(
            status_code=e.status_code,
            content=make_response(None, e.status_code, e.message),
        )
    except Exception as e:
        return JSONResponse(
            status_code=500,
            content=make_response(None, 500, str(e)),
        )


@router.get("/{applicant_id}/sumsub-status", response_model=GenericResponse[dict])
def api_get_sumsub_status(
    applicant_id: str,
    db: Session = Depends(get_db),
):
    try:
        result = check_sumsub_steps(db, applicant_id)
        return JSONResponse(
            status_code=200,
            content=make_response(result, 200, "Sumsub statuses fetched successfully."),
        )
    except AppError as e:
        return JSONResponse(
            status_code=e.status_code,
            content=make_response(None, e.status_code, e.message),
        )
    except Exception as e:
        return JSONResponse(
            status_code=500,
            content=make_response(None, 500, str(e)),
        )
