from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession
from src.app.dependencies import get_db
from src.sumsub_questionnaire.models import QuestionnaireFetchRequest
from src.sumsub_questionnaire.service import (
    fetch_and_save_sumsub_questionnaire,
    fetch_and_save_sumsub_sow_level_questionnaire,
)
from src.utils.response_builder import make_response
from src.decorators.sumsub_decorator import require_sumsub

router = APIRouter(prefix="/questionnaire", tags=["questionnaire"])


@router.post(
    "/get",
    summary="Fetch and insert questionnaire from Sumsub, given applicant_id",
    dependencies=[Depends(require_sumsub)],
)
async def api_fetch_and_save_questionnaire(
    data: QuestionnaireFetchRequest,
    db: AsyncSession = Depends(get_db),
):
    result = await fetch_and_save_sumsub_questionnaire(data.applicant_id, db)
    return JSONResponse(
        status_code=201,
        content=make_response(
            result, 201, "Questionnaire fetched and saved successfully."
        ),
    )


@router.post(
    "/get-sow-level",
    summary="Fetch and insert SOW-Level questionnaire from Sumsub, given applicant_id",
    dependencies=[Depends(require_sumsub)],
)
async def api_fetch_and_save_sow_level_questionnaire(
    data: QuestionnaireFetchRequest,
    db: AsyncSession = Depends(get_db),
):
    result = await fetch_and_save_sumsub_sow_level_questionnaire(data.applicant_id, db)
    return JSONResponse(
        status_code=201,
        content=make_response(
            result, 201, "SOW-Level questionnaire fetched and saved successfully."
        ),
    )
