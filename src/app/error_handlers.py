from typing import Dict, Tuple
from fastapi import FastAPI, Request, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm.exc import NoResultFound
from src.utils.exceptions import AppError
from src.utils.response_builder import make_response
from src.logger import logger


def register_exception_handlers(app: FastAPI) -> None:

    @app.exception_handler(AppError)
    async def _app_error_handler(request: Request, exc: AppError):
        msg = getattr(exc, "message", str(exc))
        logger.warning(f"AppError on {request.url}: {msg}")
        return JSONResponse(
            status_code=exc.status_code,
            content=make_response(None, exc.status_code, msg),
        )

    @app.exception_handler(HTTPException)
    async def _http_error_handler(request: Request, exc: HTTPException):
        msg = exc.detail or str(exc)
        logger.info(f"HTTPException on {request.url}: {msg}")
        return JSONResponse(
            status_code=exc.status_code,
            content=make_response(None, exc.status_code, msg),
        )

    @app.exception_handler(RequestValidationError)
    async def _validation_error_handler(request: Request, exc: RequestValidationError):
        errors = exc.errors()
        msg = (
            errors[0].get("msg", "Validation error.") if errors else "Validation error."
        )
        logger.warning(f"Validation error on {request.url}: {errors}")
        return JSONResponse(
            status_code=422,
            content=make_response(None, 422, msg),
        )

    _INTEGRITY_MAP: Dict[int, Tuple[int, str]] = {
        1062: (409, "Duplicate entry."),
        1048: (400, "Null value in non‑nullable column."),
        1452: (400, "Foreign‑key constraint fails."),
    }
    _OP_ERR_MAP: Dict[int, Tuple[int, str]] = {
        2006: (503, "Database connection lost. Try again later."),
        2013: (503, "Database connection lost. Try again later."),
    }

    @app.exception_handler(IntegrityError)
    async def _integrity_error_handler(request: Request, exc: IntegrityError):
        code = getattr(exc.orig, "args", [None])[0]
        status, msg = _INTEGRITY_MAP.get(code, (500, "Database integrity error."))
        logger.warning(f"IntegrityError[{code}] on {request.url}: {exc}")
        return JSONResponse(
            status_code=status,
            content=make_response(None, status, msg),
        )

    @app.exception_handler(NoResultFound)
    async def _no_result_handler(request: Request, exc: NoResultFound):
        logger.info(f"NoResultFound on {request.url}")
        return JSONResponse(
            status_code=404,
            content=make_response(None, 404, "Resource not found."),
        )

    @app.exception_handler(OperationalError)
    async def _operational_error_handler(request: Request, exc: OperationalError):
        code = getattr(exc.orig, "args", [None])[0]
        status, msg = _OP_ERR_MAP.get(code, (503, "Database temporarily unavailable."))
        logger.error(f"OperationalError[{code}] on {request.url}: {exc}")
        return JSONResponse(
            status_code=status,
            content=make_response(None, status, msg),
        )

    @app.exception_handler(Exception)
    async def _unhandled_exception_handler(request: Request, exc: Exception):
        msg = str(exc)
        logger.error(f"Unhandled exception on {request.url}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content=make_response(None, 500, msg),
        )
