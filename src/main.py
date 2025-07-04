from dotenv import load_dotenv

load_dotenv()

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
from src.applicants.router import router as applicants_router

from src.sql.migrations.migrations import (
    audit_logs,
    users,
    applicants_table,
)

from src.users.router import router as user_router
from src.utils.response_builder import make_response

os.makedirs("logs", exist_ok=True)
app = FastAPI()

app.add_middleware(BlockMaliciousPayloadMiddleware)
app.add_middleware(RateLimiterMiddleware, max_requests=10, period=60)

app.include_router(user_router)
app.include_router(applicants_router)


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


@app.get("/airflow-health")
def airflow_health():
    logger.info("Airflow healthcheck endpoint hit")
    return {"message": "HITTING AIRFLOW ENDPOINT"}


schema_name = "fastapi_db"

DATABASE_URL = os.getenv("DATABASE_URL")
if not DATABASE_URL:
    raise ValueError("DATABASE_URL environment variable is not set")


@app.on_event("startup")
async def initialize_database():
    max_retries = 10
    delay = 3

    url_obj = make_url(DATABASE_URL)
    db_name = url_obj.database

    admin_url = url_obj.set(database="mysql")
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
                conn.execute(text(users))
                conn.execute(text(audit_logs))
                conn.execute(text(applicants_table))
            logger.info("Database tables initialized successfully")
            return
        except (OperationalError, SQLAlchemyError) as e:
            logger.warning(f"Attempt {attempt}/{max_retries} - DB not ready: {e}")
            time.sleep(delay)
        except Exception as e:
            logger.error(f"Unexpected error: {e}")
            raise

    logger.error("Failed to initialize database after multiple retries")
    raise RuntimeError("Database init failed")
