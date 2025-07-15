import time
import os
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from sqlalchemy import text
from sqlalchemy.exc import OperationalError, SQLAlchemyError

from sqlalchemy import create_engine, text
from sqlalchemy.engine.url import make_url

from starlette.status import HTTP_422_UNPROCESSABLE_ENTITY

from src.database.core import engine
from src.logger import logger

from src.middlewares.rate_limiter import RateLimiterMiddleware
from src.middlewares.sanitization import BlockMaliciousPayloadMiddleware

from src.sumsub_applicants.router import router as sumsub_applicants_router
from src.users.router import router as users_router

from src.app.config import settings

from src.sql.migrations.migrations import sumsub_applicants_table, users_table

from src.utils.response_builder import make_response

os.makedirs("logs", exist_ok=True)

app = FastAPI(root_path="/api")

app.add_middleware(BlockMaliciousPayloadMiddleware)
app.add_middleware(RateLimiterMiddleware, max_requests=10, period=60)

app.include_router(sumsub_applicants_router)
app.include_router(users_router)


@app.exception_handler(RequestValidationError)
async def request_validation_exception_handler(
    request: Request, exc: RequestValidationError
):
    errors = exc.errors()
    logger.warning(f"Validation Error on {request.url}: {errors}")
    first_msg = (
        errors[0].get("msg", "Validation error.") if errors else "Validation error."
    )

    return JSONResponse(
        status_code=HTTP_422_UNPROCESSABLE_ENTITY,
        content=make_response(
            data=None, status=HTTP_422_UNPROCESSABLE_ENTITY, message=first_msg
        ),
    )


@app.get("/")
def root():
    logger.info("Server test endpoint hit")
    return {"message": "Server Up"}


@app.get("/healthcheck")
def root():
    logger.info("Healthcheck endpoint hit")
    return {"message": "I AM ALIVE"}


schema_name = settings.schema_name
###


@app.on_event("startup")
async def initialize_database():
    max_retries = 10
    delay = 3

    url_obj = make_url(settings.database_url)
    db_name = url_obj.database

    admin_url = url_obj.set(database=schema_name)
    admin_engine = create_engine(admin_url, echo=False, future=True)

    with admin_engine.begin() as conn:
        conn.execute(
            text(
                f"CREATE DATABASE IF NOT EXISTS `{db_name}` "
                "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
            )
        )
    admin_engine.dispose()

    for attempt in range(1, max_retries + 1):
        try:
            with engine.begin() as conn:
                conn.execute(text(sumsub_applicants_table))
                conn.execute(text(users_table))
            logger.info("Database tables initialized successfully")

            from src.database.core import SessionLocal
            from src.users.service import create_superadmin, create_sumsub_user

            db = SessionLocal()
            try:
                create_superadmin(db)
                create_sumsub_user(db)
            finally:
                db.close()
            return
        except (OperationalError, SQLAlchemyError) as e:
            logger.warning(f"Attempt {attempt}/{max_retries} - DB not ready: {e}")
            time.sleep(delay)

        except Exception as e:
            logger.error(f"Unexpected error: {e}")
            raise

    logger.error("Failed to initialize database after multiple retries")
    raise RuntimeError("Database initialization failed")
