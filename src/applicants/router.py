import os
from dotenv import load_dotenv
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from src.database.core import SessionLocal
from src.logger import logger
from src.applicants.models import ApplicantCreated, ApplicantReviewed
from src.applicants.service import (
    create_applicant,
    review_applicant,
    check_sumsub_steps,
)
from src.utils.exceptions import AppError
from src.utils.response_builder import make_response
from src.utils.response_models import GenericResponse

load_dotenv()
IS_DEV = os.getenv("ENV", "dev") == "dev"

router = APIRouter(prefix="/applicants", tags=["applicants"])


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@router.post(
    "/create",
    response_model=GenericResponse[None],
    responses={409: {"description": "Conflict"}},
)
def api_create_applicant(
    data: ApplicantCreated,
    db: Annotated[Session, Depends(get_db)],
):
    logger.info("Received request to create applicant")
    try:
        # call service; returns None
        create_applicant(db, data)
        logger.info(f"Applicant created successfully: {data.applicantId}")
        return JSONResponse(
            status_code=201,
            content=make_response(
                data=None,
                status=201,
                message="Applicant created successfully.",
            ),
        )
    except AppError as e:
        logger.warning(f"AppError during applicant creation: {e.message}")
        return JSONResponse(
            status_code=e.status_code,
            content=make_response(None, e.status_code, e.message),
        )
    except Exception as e:
        logger.exception("Unexpected error during applicant creation")
        return JSONResponse(
            status_code=500,
            content=make_response(
                None,
                500,
                str(e) if IS_DEV else "Internal server error",
            ),
        )


@router.post("/review", response_model=GenericResponse[None])
def api_review_applicant(
    data: ApplicantReviewed,
    db: Annotated[Session, Depends(get_db)],
):
    logger.info("Received request to review applicant")
    try:
        review_applicant(db, data)
        logger.info(f"Applicant reviewed successfully: {data.applicantId}")
        return JSONResponse(
            status_code=200,
            content=make_response(
                data=None,
                status=200,
                message="Applicant reviewed successfully.",
            ),
        )
    except AppError as e:
        logger.warning(f"AppError during applicant review: {e.message}")
        return JSONResponse(
            status_code=e.status_code,
            content=make_response(None, e.status_code, e.message),
        )
    except Exception as e:
        logger.exception("Unexpected error during applicant review")
        return JSONResponse(
            status_code=500,
            content=make_response(
                None,
                500,
                str(e) if IS_DEV else "Internal server error",
            ),
        )


@router.get("/{applicant_id}/sumsub-status", response_model=GenericResponse[dict])
def api_get_sumsub_status(
    applicant_id: str,
    db: Annotated[Session, Depends(get_db)],
):
    logger.info(f"Received request for Sumsub status of applicant: {applicant_id}")
    try:
        result = check_sumsub_steps(db, applicant_id)
        logger.info(f"Sumsub status fetched for applicant: {applicant_id}")
        return JSONResponse(
            status_code=200,
            content=make_response(
                data=result,
                status=200,
                message="Sumsub step statuses fetched successfully.",
            ),
        )
    except AppError as e:
        logger.warning(f"AppError fetching Sumsub status: {e.message}")
        return JSONResponse(
            status_code=e.status_code,
            content=make_response(None, e.status_code, e.message),
        )
    except Exception as e:
        logger.exception("Unexpected error fetching Sumsub status")
        return JSONResponse(
            status_code=500,
            content=make_response(
                None,
                500,
                str(e) if IS_DEV else "Internal server error",
            ),
        )
