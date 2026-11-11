import asyncio
import os
from pathlib import Path
from fastapi import FastAPI
from sqlalchemy import text, create_engine
from sqlalchemy.engine.url import make_url
from sqlalchemy.exc import OperationalError, SQLAlchemyError, IntegrityError
from anyio import to_thread
from src.logger import logger
from src.middlewares.rate_limiter import RateLimiterMiddleware
from src.middlewares.sanitization import BlockMaliciousPayloadMiddleware
from src.sumsub_applicants.router import router as sumsub_applicants_router
from src.users.router import router as users_router
from src.sumsub_questionnaire.router import router as sumsub_questionnaire_router
from src.crm.router import router as crm_router
from src.seychelles.router import router as seychelles_router
from src.sumsub_csv_import.router import router as csv_import_router
from src.sumsub_applicants_sow_level_document.router import (
    router as sow_level_document_router,
)
from src.sumsub_applicants_sow_document.router import (
    router as sumsub_applicants_sow_document,
)
from src.sumsub_applicants_document.router import (
    router as sumsub_applicants_document_router,
)
from src.sumsub_applicants_tax_statement_document.router import (
    router as sumsub_applicants_tax_statement_document_router,
)
from src.sumsub_applicants_tax_statement_document.service import (
    run_sumsub_tax_statement_download_then_sync,
)
from src.app.config import settings
from src.app.error_handlers import register_exception_handlers
from src.sql.migrations.migrations import (
    sumsub_applicants_table,
    users_table,
    questionnaire_table,
    alter_questionnaire_table_add_crm_sync,
    sumsub_applicants_sow_document_table,
    sow_level_applicants_table,
    sumsub_applicants_sow_level_document_table,
    sumsub_sow_level_questionnaire_table,
    alter_questionnaire_table_add_place_of_birth,
    alter_sumsub_applicants_selfie_status,
    alter_sumsub_applicants_table_is_in_reset,
    alter_questionnaire_drop_fk_and_unique,
    alter_questionnaire_add_non_unique_fk,
    alter_questionnaire_add_nationality_fields,
    alter_questionnaire_add_tax_fields,
    sumsub_applicants_document_table,
    alter_questionnaire_add_fatca_fields,
    alter_questionnaire_add_tax_statement_field,
    sumsub_applicants_tax_statement_document_table,
    sumsub_seychelles_sumsub_request_log_table,
    sumsub_seychelles_request_log_table,
)
from src.database.core import async_engine, SessionLocal
from src.users.service import create_superadmin, create_sumsub_user
from src.sumsub_applicants_sow_document.service import run_sumsub_sow_download_then_sync
from src.sumsub_csv_import.service import run_sumsub_csv_import
from src.crm.service import (
    run_sumsub_classification_sync_all,
    run_sumsub_applicant_dob_sync_all,
    run_sumsub_questionnaire_sync_all,
    run_sumsub_place_of_birth_sync_all
)
import src.sql.constants.sumsub_questionnaire_constants as questionnaire
from src.middlewares.sumsub_credentials import SumsubCredentialsMiddleware
os.makedirs("logs", exist_ok=True)

app = FastAPI(root_path="/api")

app.add_middleware(BlockMaliciousPayloadMiddleware)
app.add_middleware(RateLimiterMiddleware, max_requests=50, period=60)
app.add_middleware(SumsubCredentialsMiddleware)

app.include_router(sumsub_applicants_router)
app.include_router(users_router)
app.include_router(sumsub_questionnaire_router)
app.include_router(crm_router)
app.include_router(seychelles_router)
app.include_router(csv_import_router)
app.include_router(sumsub_applicants_sow_document)
app.include_router(sow_level_document_router)
app.include_router(sumsub_applicants_document_router)
app.include_router(sumsub_applicants_tax_statement_document_router)

register_exception_handlers(app)


@app.get("/")
async def root():
    logger.info("Server test endpoint hit")
    return {"message": "Server Up"}


@app.get("/healthcheck")
async def healthcheck():
    logger.info("Healthcheck endpoint hit")
    return {"message": "I AM ALIVE AND WELL AND HAPPY SO MUCHHH!:)"}


schema_name = settings.schema_name


@app.on_event("startup")
async def initialize_database():
    max_retries = 10
    delay = 3

    url_obj = make_url(settings.database_url)
    db_name = url_obj.database

    async def ensure_database_exists():
        def _create_db():
            admin_engine = create_engine(
                url_obj.set(database=None), echo=False, future=True
            )
            admin_engine = create_engine(
                url_obj.set(drivername="mysql+pymysql", database=None),
                echo=False,
                future=True,
            )
            with admin_engine.begin() as conn:
                conn.execute(
                    text(
                        f"CREATE DATABASE IF NOT EXISTS `{db_name}` "
                        "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
                    )
                )
            admin_engine.dispose()

        await to_thread.run_sync(_create_db)

    await ensure_database_exists()

    for attempt in range(1, max_retries + 1):
        try:
            async with async_engine.begin() as conn:
                await conn.execute(text(sumsub_applicants_table))
                await conn.execute(text(users_table))
                await conn.execute(text(questionnaire_table))
                await conn.execute(text(sumsub_applicants_sow_document_table))
                await conn.execute(text(sow_level_applicants_table))
                await conn.execute(text(sumsub_applicants_sow_level_document_table))
                await conn.execute(text(sumsub_sow_level_questionnaire_table))
                await conn.execute(text(sumsub_applicants_document_table))
                await conn.execute(text(sumsub_applicants_tax_statement_document_table))
                await conn.execute(text(sumsub_seychelles_sumsub_request_log_table))
                await conn.execute(text(sumsub_seychelles_request_log_table))

            try:
                async with async_engine.begin() as conn:
                    logger.info("Running crm_sync migration…")
                    await conn.execute(text(alter_questionnaire_table_add_crm_sync))
            except SQLAlchemyError as e:
                if "duplicate column name" in str(e).lower():
                    logger.info("crm_sync already exists — skipping")
                else:
                    logger.error(f"crm_sync migration failed: {e}")
                    raise

            try:
                async with async_engine.begin() as conn:
                    logger.info("Running place_of_birth migration…")
                    await conn.execute(
                        text(alter_questionnaire_table_add_place_of_birth)
                    )
            except SQLAlchemyError as e:
                if "duplicate column name" in str(e).lower():
                    logger.info("place_of_birth already exists — skipping")
                else:
                    logger.error(f"place_of_birth migration failed: {e}")
                    raise

            try:
                async with async_engine.begin() as conn:
                    logger.info("Running selfie_status migration…")
                    await conn.execute(text(alter_sumsub_applicants_selfie_status))
            except SQLAlchemyError as e:
                if "duplicate column name" in str(e).lower():
                    logger.info("selfie_status already exists — skipping")
                else:
                    logger.error(f"selfie_status migration failed: {e}")
                    raise

            try:
                async with async_engine.begin() as conn:
                    logger.info("Running is_in_reset migration…")
                    await conn.execute(text(alter_sumsub_applicants_table_is_in_reset))
            except SQLAlchemyError as e:
                if "duplicate column name" in str(e).lower():
                    logger.info("is_in_reset already exists — skipping")
                else:
                    logger.error(f"is_in_reset migration failed: {e}")
                    raise
            try:
                async with async_engine.begin() as conn:
                    logger.info("Running nationality_fields migration…")
                    await conn.execute(text(alter_questionnaire_add_nationality_fields))
            except SQLAlchemyError as e:
                if "duplicate column name" in str(e).lower():
                    logger.info("nationality_fields already exist — skipping")
                else:
                    logger.error(f"nationality_fields migration failed: {e}")
                    raise

            try:
                async with async_engine.begin() as conn:
                    logger.info("Running tax_fields migration…")
                    await conn.execute(text(alter_questionnaire_add_tax_fields))
            except SQLAlchemyError as e:
                if "duplicate column name" in str(e).lower():
                    logger.info("tax_fields already exist — skipping")
                else:
                    logger.error(f"tax_fields migration failed: {e}")
                    raise
            try:
                async with async_engine.begin() as conn:
                    logger.info("Running fatca_fields migration…")
                    await conn.execute(text(alter_questionnaire_add_fatca_fields))
            except SQLAlchemyError as e:
                if "duplicate column name" in str(e).lower():
                    logger.info("fatca_fields already exist — skipping")
                else:
                    logger.error(f"fatca_fields migration failed: {e}")
                    raise
            try:
                async with async_engine.begin() as conn:
                    logger.info("Running tax_statement_field migration…")
                    await conn.execute(text(alter_questionnaire_add_tax_statement_field))
            except SQLAlchemyError as e:
                if "duplicate column name" in str(e).lower():
                    logger.info("tax_statement_field already exists — skipping")
                else:
                    logger.error(f"tax_statement_field migration failed: {e}")
                    raise
            try:
                async with async_engine.begin() as conn:
                    # Check UNIQUE index
                    idx_result = await conn.execute(
                        text(
                            """
                            SELECT 1
                            FROM INFORMATION_SCHEMA.STATISTICS
                            WHERE TABLE_SCHEMA = DATABASE()
                            AND TABLE_NAME = :table
                            AND INDEX_NAME = 'uq_questionnaire_applicant_id'
                        """
                        ),
                        {"table": questionnaire.TABLE_QUESTIONNAIRE},
                    )
                    has_unique = idx_result.first() is not None

                    # Check FK constraint
                    fk_result = await conn.execute(
                        text(
                            """
                            SELECT 1
                            FROM INFORMATION_SCHEMA.TABLE_CONSTRAINTS
                            WHERE TABLE_SCHEMA = DATABASE()
                            AND TABLE_NAME = :table
                            AND CONSTRAINT_NAME = 'fk_questionnaire_applicant_id'
                            AND CONSTRAINT_TYPE = 'FOREIGN KEY'
                        """
                        ),
                        {"table": questionnaire.TABLE_QUESTIONNAIRE},
                    )
                    has_fk = fk_result.first() is not None
                if has_unique or has_fk:
                    logger.info("Running questionnaire 1:1 → 1:N migration…")

                    try:
                        # Step 1: Drop old constraints if present
                        async with async_engine.begin() as conn:
                            try:
                                await conn.execute(
                                    text(alter_questionnaire_drop_fk_and_unique)
                                )
                            except SQLAlchemyError as e:
                                # Safe ignore: already dropped
                                if "check that column/key exists" in str(e).lower():
                                    logger.info(
                                        "FK / unique already removed — skipping drop"
                                    )
                                else:
                                    raise

                        # Step 2: Add non-unique FK
                        async with async_engine.begin() as conn:
                            try:
                                await conn.execute(
                                    text(alter_questionnaire_add_non_unique_fk)
                                )
                            except SQLAlchemyError as e:
                                if "duplicate" in str(e).lower():
                                    logger.info(
                                        "Non-unique FK already exists — skipping add"
                                    )
                                else:
                                    raise

                        logger.info("questionnaire.applicant_id is now 1:N")

                    except SQLAlchemyError as e:
                        logger.error(f"questionnaire 1:N migration failed: {e}")
                        raise

                else:
                    logger.info("questionnaire already 1:N — skipping migration")
            except SQLAlchemyError as e:
                logger.error(f"Failed checking questionnaire constraint state: {e}")
                raise

            logger.info("Database tables initialized successfully")

            async with SessionLocal() as session:
                await create_superadmin(session)
                await create_sumsub_user(session)

            logger.info("DB ready ✅ Running background workers if any available")
            #asyncio.create_task(run_startup_jobs())

            return
        except OperationalError as e:
            logger.warning(
                f"Attempt {attempt}/{max_retries} - DB not ready (operational): {e}"
            )
            await asyncio.sleep(delay)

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


#async def run_startup_jobs() -> None:
    # await run_sumsub_csv_import()
    # await run_sumsub_sow_download_then_sync()
    # await run_sumsub_classification_sync_all()
    # await run_sumsub_applicant_dob_sync_all()
    # await run_sumsub_questionnaire_sync_all()
    # await run_sumsub_place_of_birth_sync_all()
    # await run_sumsub_tax_statement_download_then_sync()


@app.on_event("shutdown")
async def shutdown_db_engine():
    logger.info("Disposing database engine...")
    await async_engine.dispose()
