from __future__ import annotations

from fastapi import APIRouter, Depends, UploadFile, File
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from src.app.dependencies import get_db
from src.utils.response_builder import make_response
from src.utils.response_models import GenericResponse
from src.decorators.sumsub_decorator import require_sumsub

from .models import CSVImportSummary
from .service import import_applicants_from_csv

router = APIRouter(prefix="/sumsub/csv-import", tags=["sumsub", "csv-import"])


@router.post(
    "",
    response_model=GenericResponse[CSVImportSummary],
    dependencies=[Depends(require_sumsub)],
)
async def api_import_sumsub_csv(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
) -> JSONResponse:
    summary = await import_applicants_from_csv(db, file.file)

    return JSONResponse(
        status_code=200,
        content=make_response(
            summary.dict(),
            200,
            (
                "CSV imported successfully. "
                f"{summary.inserted} applicants inserted, "
                f"{summary.skipped} applicants skipped, "
                f"{summary.questionnaires} questionnaires saved."
            ),
        ),
    )
