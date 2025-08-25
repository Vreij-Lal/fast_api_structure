import time
import os
from fastapi import FastAPI, Request

from sqlalchemy import text
from sqlalchemy.exc import OperationalError, SQLAlchemyError, IntegrityError

from sqlalchemy import create_engine, text
from sqlalchemy.engine.url import make_url


from src.logger import logger

from src.middlewares.rate_limiter import RateLimiterMiddleware
from src.middlewares.sanitization import BlockMaliciousPayloadMiddleware

from src.sumsub_applicants.router import router as sumsub_applicants_router
from src.users.router import router as users_router
from src.sumsub_questionnaire.router import router as sumsub_questionnaire_router
from src.crm.router import router as crm_router
from src.sumsub_csv_import.router import router as csv_import_router

from src.app.config import settings
from src.app.error_handlers import register_exception_handlers

from src.sql.migrations.migrations import (
    sumsub_applicants_table,
    users_table,
    questionnaire_table,
    alter_questionnaire_table_add_crm_sync,
    # alter_sumsub_applicants_table_add_crm_sync,
)

from src.utils.response_builder import make_response

os.makedirs("logs", exist_ok=True)

app = FastAPI(root_path="/api")

app.add_middleware(BlockMaliciousPayloadMiddleware)
app.add_middleware(RateLimiterMiddleware, max_requests=10, period=60)

app.include_router(sumsub_applicants_router)
app.include_router(users_router)
app.include_router(sumsub_questionnaire_router)
app.include_router(crm_router)
app.include_router(csv_import_router)

register_exception_handlers(app)


@app.get("/")
def root():
    logger.info("Server test endpoint hit")
    return {"message": "Server Up"}


@app.get("/healthcheck")
def root():
    logger.info("Healthcheck endpoint hit")
    return {"message": "I AM ALIVE AND WELL!"}


schema_name = settings.schema_name


@app.on_event("startup")
async def initialize_database():
    max_retries = 10
    delay = 3

    url_obj = make_url(settings.database_url)
    db_name = url_obj.database

    admin_url = url_obj.set(database=schema_name)

    # admin_engine = create_engine(admin_url, echo=False, future=True)

    admin_engine = create_engine(url_obj.set(database=None), echo=False, future=True)

    with admin_engine.begin() as conn:
        conn.execute(
            text(
                f"CREATE DATABASE IF NOT EXISTS `{db_name}` "
                "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
            )
        )
    admin_engine.dispose()
    from src.database.core import engine

    for attempt in range(1, max_retries + 1):
        try:
            with engine.begin() as conn:
                conn.execute(text(sumsub_applicants_table))
                conn.execute(text(users_table))
                conn.execute(text(questionnaire_table))

                try:
                    conn.execute(text(alter_questionnaire_table_add_crm_sync))
                except SQLAlchemyError as e:
                    if "duplicate column name" in str(e).lower():
                        logger.info(
                            "Column crm_sync already exists, skipping migration"
                        )
                    else:
                        raise

                """try:
                    conn.execute(text(alter_sumsub_applicants_table_add_crm_sync))
                except SQLAlchemyError as e:
                    if "duplicate column name" in str(e).lower():
                        logger.info(
                            "Column crm_sync_reject_reason already exists, skipping migration"
                        )
                    else:
                        raise"""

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
        except OperationalError as e:
            logger.warning(
                f"Attempt {attempt}/{max_retries} - DB not ready (operational): {e}"
            )
            time.sleep(delay)

        except IntegrityError as e:
            logger.error(f"Seeding or migration integrity error (won't retry): {e}")
            raise

        except SQLAlchemyError as e:
            logger.error(f"SQL error (won't retry): {e}")
            raise

        except Exception as e:
            logger.error(f"Unexpected error: {e}")
            raise

    logger.error("Failed to initialize database after multiple retries")
    raise RuntimeError("Database initialization failed")


from pathlib import Path
from sqlalchemy.orm import Session
from src.database.core import SessionLocal
from src.sumsub_csv_import.service import import_applicants_from_csv_no_dir_check


@app.on_event("startup")
async def run_sumsub_csv_import() -> None:
    csv_path = Path(__file__).resolve().parent.parent / "applicants-stats.csv"
    if not csv_path.exists():
        logger.warning("CSV file %s not found – skipping import", csv_path)
        return

    logger.info("Starting Sumsub CSV import from %s", csv_path)
    with SessionLocal() as session:
        try:
            summary = import_applicants_from_csv_no_dir_check(session, csv_path)
            logger.info(
                "Sumsub CSV import finished ✔ Inserted %s, skipped %s",
                summary.inserted,
                summary.skipped,
            )
        except Exception as exc:
            logger.exception("Sumsub CSV import failed: %s", exc)
    try:
        csv_path.unlink()
        logger.info("Deleted CSV file %s after import", csv_path)
    except FileNotFoundError:
        logger.warning("CSV file %s was already deleted", csv_path)
    except Exception as exc:
        logger.exception("Failed to delete CSV file %s: %s", csv_path, exc)


@app.on_event("shutdown")
async def shutdown_db_engine():
    logger.info("Disposing database engine...")
    engine.dispose()
