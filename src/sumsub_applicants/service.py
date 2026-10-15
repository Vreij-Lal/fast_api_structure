from src.app.config import settings
from datetime import datetime
import time, hmac, hashlib
import httpx
from src.app.sumsub_context import sumsub_token, sumsub_secret, sumsub_base_url
from typing import Any, Dict, Union, Sequence, List, Optional
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from src.database.core import load_sql
from src.sumsub_applicants.models import (
    ApplicantCreated,
    ApplicantReviewed,
    ApplicantTagsChanged,
    ApplicantLevelChanged,
    ApplicantReset,
)
from src.logger import logger
from src.utils.exceptions import AppError
from src.app.context import get_current_user_id
from src.sumsub_questionnaire.service import (
    fetch_and_save_sumsub_questionnaire,
    fetch_and_save_sumsub_sow_level_questionnaire,
    fetch_and_save_sumsub_questionnaire_for_reseted_applicant,
)
from src.crm.service import (
    sync_sumsub_user_reject_labels_by_applicant_id,
    sync_sumsub_user_step_statuses_by_applicant_id,
    sync_user_sumsub_questionnaire_by_applicant_id,
    sync_applicant_sow_document,
    sync_user_sumsub_sow_level_questionnaire,
    sync_sow_level_document_by_id,
    sync_user_sumsub_questionnaire_by_applicant_id_for_high_risk,
    sync_applicant_sow_document_for_high_risk,
    sync_user_sumsub_classification_by_applicant_id,
    sync_user_sumsub_applicant_dob_by_applicant_id,
    sync_sumsub_user_selfie_version_step_statuses_by_applicant_id,
    sync_user_place_of_birth_by_applicant_id,
    sync_user_pep_status_safe,
)
from src.sumsub_applicants_document.service import (
    download_and_sync_applicant_documents_safe,
)
from src.sumsub_applicants_tax_statement_document.service import (
    download_and_sync_tax_statement_safe,
)
from src.sumsub_applicants_sow_document.service import (
    download_sumsub_applicant_sow_document,
)
from src.sumsub_applicants_sow_level_document.service import (
    download_sow_level_documents,
)
from src.crm.models import CrmUserSync
from src.app.constants import (
    SUMSUB_BASE_URL,
    REQUIRED_DOCS_STATUS_PATH,
    X_APP_TOKEN_HDR,
    X_APP_ACCESS_TS_HDR,
    X_APP_ACCESS_SIG_HDR,
    SUMSUB_TIMEOUT,
    NOT_APPLICABLE,
    SUMSUB_APPLICANT_RESOURCES_PATH,
    SUMSUB_SOW_LEVELNAME,
    SUMSUB_CHANGE_LEVEL_PATH,
    SUMSUB_CRM_LEVELNAME,
    SUMSUB_DAMAN2025_LEVELNAME,
    SUMSUB_DAMAN2025_NO_OTP_LEVELNAME,
    SUMSUB_DAMAN2025_SELFIE_VERSION_LEVELNAME,
    SUMSUB_DAMAN2025_SELFIE_NO_OTP_VERSION_LEVELNAME,
    SUMSUB_CRM_WITHOUT_OTP_LEVELNAME,
    SUMSUB_SEYCHELLES_TIER_1_NAME,
    SUMSUB_SEYCHELLES_TIER_2_NAME
)

from src.app.mappings import STEP_COLUMN_MAP, STEP_COLUMN_MAP_SELFIE_VERSION
from src.sql.constants.sumsub_applicants_constants import (
    COL_APPLICANT_ID,
    COL_EXTERNAL_USER_ID,
    COL_CLIENT_ID,
    COL_SANDBOX_MODE,
    COL_INSPECTION_ID,
    COL_CORRELATION_ID,
    COL_LEVEL_NAME,
    COL_EVENT_TYPE,
    COL_CREATED_AT,
    COL_REVIEW_STATUS,
    COL_REVIEW_RESULT,
    COL_CREATED_BY,
    COL_UPDATED_AT,
    COL_UPDATED_BY,
    COL_IS_ACTIVE,
    COL_REJECT_LABEL,
)


async def create_sumsub_applicant(
    session: AsyncSession, data: ApplicantCreated
) -> None:
    user_id = get_current_user_id()
    logger.debug(f"Creating applicant with data: {data}")

    if (
        data.levelName == SUMSUB_DAMAN2025_SELFIE_VERSION_LEVELNAME
        or data.levelName == SUMSUB_DAMAN2025_SELFIE_NO_OTP_VERSION_LEVELNAME
    ):
        try:
            stmt = text(load_sql("sumsub_applicants/create_sumsub_applicant.sql"))
            await session.execute(
                stmt,
                {
                    COL_APPLICANT_ID: data.applicantId,
                    COL_EXTERNAL_USER_ID: data.externalUserId,
                    COL_CLIENT_ID: data.clientId,
                    COL_SANDBOX_MODE: data.sandboxMode,
                    COL_INSPECTION_ID: data.inspectionId,
                    COL_CORRELATION_ID: data.correlationId,
                    COL_LEVEL_NAME: data.levelName,
                    COL_EVENT_TYPE: data.type,
                    COL_CREATED_AT: data.created_at,
                    COL_REVIEW_STATUS: data.reviewStatus,
                    COL_REVIEW_RESULT: None,
                    COL_CREATED_BY: user_id,
                    COL_UPDATED_AT: data.created_at,
                    COL_UPDATED_BY: user_id,
                    COL_IS_ACTIVE: True,
                    COL_REJECT_LABEL: NOT_APPLICABLE,
                },
            )
            await session.commit()
            logger.info(f"Applicant created successfully: {data.applicantId}")

            try:
                _ = await check_sumsub_applicant_selfie_version_steps(
                    session, data.applicantId
                )
            except Exception:
                logger.exception(
                    "Failed to fetch initial Sumsub steps for applicant_id=%s",
                    data.applicantId,
                )

            try:
                await sync_sumsub_user_selfie_version_step_statuses_by_applicant_id(
                    session, data.applicantId
                )
            except AppError as e:
                logger.error(
                    "CRM steps sync (create) failed for applicant_id=%s: %s",
                    data.applicantId,
                    e,
                )
            except Exception:
                logger.exception(
                    "Unexpected error during CRM steps sync (create) for applicant_id=%s",
                    data.applicantId,
                )

            try:
                await sync_user_sumsub_questionnaire_by_applicant_id(
                    session, data.applicantId
                )
            except AppError as e:
                logger.error(
                    "CRM questionnaire sync (create) skipped/failed for applicant_id=%s: %s",
                    data.applicantId,
                    e,
                )
            except Exception:
                logger.exception(
                    "Unexpected error during CRM questionnaire sync (create) for applicant_id=%s",
                    data.applicantId,
                )

        except SQLAlchemyError as e:
            await session.rollback()
            logger.exception("Database error during applicant creation")
            raise

    if (
        data.levelName == SUMSUB_DAMAN2025_LEVELNAME
        or data.levelName == SUMSUB_DAMAN2025_NO_OTP_LEVELNAME
    ):
        try:
            stmt = text(load_sql("sumsub_applicants/create_sumsub_applicant.sql"))
            await session.execute(
                stmt,
                {
                    COL_APPLICANT_ID: data.applicantId,
                    COL_EXTERNAL_USER_ID: data.externalUserId,
                    COL_CLIENT_ID: data.clientId,
                    COL_SANDBOX_MODE: data.sandboxMode,
                    COL_INSPECTION_ID: data.inspectionId,
                    COL_CORRELATION_ID: data.correlationId,
                    COL_LEVEL_NAME: data.levelName,
                    COL_EVENT_TYPE: data.type,
                    COL_CREATED_AT: data.created_at,
                    COL_REVIEW_STATUS: data.reviewStatus,
                    COL_REVIEW_RESULT: None,
                    COL_CREATED_BY: user_id,
                    COL_UPDATED_AT: data.created_at,
                    COL_UPDATED_BY: user_id,
                    COL_IS_ACTIVE: True,
                    COL_REJECT_LABEL: NOT_APPLICABLE,
                },
            )
            await session.commit()
            logger.info(f"Applicant created successfully: {data.applicantId}")

            try:
                _ = await check_sumsub_applicant_steps(session, data.applicantId)
            except Exception:
                logger.exception(
                    "Failed to fetch initial Sumsub steps for applicant_id=%s",
                    data.applicantId,
                )

            try:
                await sync_sumsub_user_step_statuses_by_applicant_id(
                    session, data.applicantId
                )
            except AppError as e:
                logger.error(
                    "CRM steps sync (create) failed for applicant_id=%s: %s",
                    data.applicantId,
                    e,
                )
            except Exception:
                logger.exception(
                    "Unexpected error during CRM steps sync (create) for applicant_id=%s",
                    data.applicantId,
                )

            try:
                await sync_user_sumsub_questionnaire_by_applicant_id(
                    session, data.applicantId
                )
            except AppError as e:
                logger.error(
                    "CRM questionnaire sync (create) skipped/failed for applicant_id=%s: %s",
                    data.applicantId,
                    e,
                )
            except Exception:
                logger.exception(
                    "Unexpected error during CRM questionnaire sync (create) for applicant_id=%s",
                    data.applicantId,
                )

        except SQLAlchemyError as e:
            await session.rollback()
            logger.exception("Database error during applicant creation")
            raise
    if (
        data.levelName == SUMSUB_SEYCHELLES_TIER_1_NAME
    ):
        try:
            stmt = text(load_sql("sumsub_applicants/create_sumsub_applicant.sql"))
            await session.execute(
                stmt,
                {
                    COL_APPLICANT_ID: data.applicantId,
                    COL_EXTERNAL_USER_ID: data.externalUserId,
                    COL_CLIENT_ID: data.clientId,
                    COL_SANDBOX_MODE: data.sandboxMode,
                    COL_INSPECTION_ID: data.inspectionId,
                    COL_CORRELATION_ID: data.correlationId,
                    COL_LEVEL_NAME: data.levelName,
                    COL_EVENT_TYPE: data.type,
                    COL_CREATED_AT: data.created_at,
                    COL_REVIEW_STATUS: data.reviewStatus,
                    COL_REVIEW_RESULT: None,
                    COL_CREATED_BY: user_id,
                    COL_UPDATED_AT: data.created_at,
                    COL_UPDATED_BY: user_id,
                    COL_IS_ACTIVE: True,
                    COL_REJECT_LABEL: NOT_APPLICABLE,
                },
            )
            await session.commit()
            logger.info(f"Applicant created successfully: {data.applicantId}")

            try:
                _ = await check_sumsub_applicant_steps(session, data.applicantId)
            except Exception:
                logger.exception(
                    "Failed to fetch initial Sumsub steps for applicant_id=%s",
                    data.applicantId,
                )

            try:
                await sync_sumsub_user_step_statuses_by_applicant_id(
                    session, data.applicantId
                )
            except AppError as e:
                logger.error(
                    "CRM steps sync (create) failed for applicant_id=%s: %s",
                    data.applicantId,
                    e,
                )
            except Exception:
                logger.exception(
                    "Unexpected error during CRM steps sync (create) for applicant_id=%s",
                    data.applicantId,
                )

            try:
                await sync_user_sumsub_questionnaire_by_applicant_id(
                    session, data.applicantId
                )
            except AppError as e:
                logger.error(
                    "CRM questionnaire sync (create) skipped/failed for applicant_id=%s: %s",
                    data.applicantId,
                    e,
                )
            except Exception:
                logger.exception(
                    "Unexpected error during CRM questionnaire sync (create) for applicant_id=%s",
                    data.applicantId,
                )

        except SQLAlchemyError as e:
            await session.rollback()
            logger.exception("Database error during applicant creation")
            raise        

async def review_sumsub_applicant(
    session: AsyncSession, data: ApplicantReviewed
) -> None:

    logger.debug(f"Reviewing applicant with data: {data}")
    if data.levelName == SUMSUB_SOW_LEVELNAME:

        sumsub_applicant = await session.execute(
            text("SELECT id FROM sumsub_applicants WHERE applicant_id = :applicant_id"),
            {"applicant_id": data.applicantId},
        )
        sumsub_applicant_id = sumsub_applicant.first()
        if not sumsub_applicant_id:
            raise AppError(
                f"No sumsub applicant found applicant_id={data.applicantId}",
                404,
            )
        row = (
            (
                await session.execute(
                    text(
                        load_sql(
                            "sumsub_applicants/fetch_sumsub_applicant_level_name_by_applicant_id.sql"
                        )
                    ),
                    {"applicant_id": data.applicantId},
                )
            )
            .mappings()
            .first()
        )
        if not row or not row.get("level_name"):
            raise AppError("No Sumsub applicant found for this user.", 404)

        if not is_review_answer_green(data.reviewResult):
            labels = data.reviewResult.get("rejectLabels", [])
            reject_labels_str = concat_reject_labels(labels)

            user_id = get_current_user_id()
            now = datetime.now()

            params = {
                COL_APPLICANT_ID: data.applicantId,
                COL_EVENT_TYPE: data.type,
                COL_REVIEW_STATUS: data.reviewStatus,
                COL_REVIEW_RESULT: "ON HOLD / SOW",
                COL_REJECT_LABEL: reject_labels_str,
                COL_CREATED_AT: data.created_at,
                COL_UPDATED_AT: now,
                COL_UPDATED_BY: user_id,
                COL_IS_ACTIVE: True,
            }

            if (
                row["level_name"] == SUMSUB_DAMAN2025_LEVELNAME
                or row["level_name"] == SUMSUB_DAMAN2025_NO_OTP_LEVELNAME
            ):
                for _, col_name in STEP_COLUMN_MAP.items():
                    params[col_name] = "GREEN"
                stmt = text(
                    load_sql("sumsub_applicants/update_sumsub_sow_applicant.sql")
                )
                await session.execute(stmt, params)
                await session.commit()

            if (
                row["level_name"] == SUMSUB_DAMAN2025_SELFIE_VERSION_LEVELNAME
                or row["level_name"] == SUMSUB_DAMAN2025_SELFIE_NO_OTP_VERSION_LEVELNAME
            ):
                for _, col_name in STEP_COLUMN_MAP_SELFIE_VERSION.items():
                    params[col_name] = "GREEN"
                stmt = text(
                    load_sql(
                        "sumsub_applicants/update_sumsub_sow_applicant_selfie_version.sql"
                    )
                )
                await session.execute(stmt, params)
                await session.commit()

            logger.info(
                "review_sumsub_applicant (SOW-level, non-GREEN): set all steps=GREEN, "
                "review_result='ON HOLD / SOW', reject_labels='%s' for applicant_id=%s",
                reject_labels_str,
                data.applicantId,
            )
            return

        from urllib.parse import urlencode

        token = sumsub_token.get()
        secret = sumsub_secret.get()
        path = SUMSUB_CHANGE_LEVEL_PATH.format(applicantId=data.applicantId)
        qs = urlencode({"name": row["level_name"]})
        request_target = f"{path}?{qs}"
        url = f"{sumsub_base_url.get()}{request_target}"

        ts = str(int(time.time()))
        sig_base = ts + "POST" + request_target
        sig = hmac.new(secret.encode(), sig_base.encode(), hashlib.sha256).hexdigest()

        headers = {
            X_APP_TOKEN_HDR: token,
            X_APP_ACCESS_TS_HDR: ts,
            X_APP_ACCESS_SIG_HDR: sig,
            "accept": "application/json",
        }

        try:
            async with httpx.AsyncClient(timeout=SUMSUB_TIMEOUT) as client:
                resp = await client.post(url, headers=headers)
        except httpx.RequestError:
            logger.exception(
                "review_sumsub_applicant: HTTP error moveToLevel for %s",
                data.applicantId,
            )
            return

        if resp.status_code != 200:
            logger.error(
                "review_sumsub_applicant: moveToLevel failed %s for %s: %s",
                resp.status_code,
                data.applicantId,
                resp.text,
            )
            return

        logger.info(
            "review_sumsub_applicant: moved applicant_id=%s back to Daman2025 (Sumsub level)",
            data.applicantId,
        )

        user_id = get_current_user_id()
        now = datetime.now()
        sow_stmt = text(load_sql("sow_level_applicants/insert_sow_level_applicant.sql"))
        await session.execute(
            sow_stmt,
            {
                "daman_2025_applicant_id": data.applicantId,
                "is_ongoing": False,
                "created_at": now,
                "created_by": user_id,
                "updated_at": now,
                "updated_by": user_id,
                "is_active": True,
            },
        )
        await session.commit()
        logger.info(
            "applicant_tag_changed: sow_level_applicants upserted (ongoing=false) for %s",
            data.applicantId,
        )

        user_id = get_current_user_id()
        now = datetime.now()

        params = {
            COL_APPLICANT_ID: data.applicantId,
            COL_EVENT_TYPE: data.type,
            COL_REVIEW_STATUS: data.reviewStatus,
            COL_REVIEW_RESULT: "GREEN",
            COL_REJECT_LABEL: "N/A",
            COL_CREATED_AT: data.created_at,
            COL_UPDATED_AT: now,
            COL_UPDATED_BY: user_id,
            COL_IS_ACTIVE: True,
        }

        if (
            row["level_name"] == SUMSUB_DAMAN2025_LEVELNAME
            or row["level_name"] == SUMSUB_DAMAN2025_NO_OTP_LEVELNAME
        ):
            for _, col_name in STEP_COLUMN_MAP.items():
                params[col_name] = "GREEN"
            stmt = text(load_sql("sumsub_applicants/update_sumsub_sow_applicant.sql"))
            await session.execute(stmt, params)
            await session.commit()

        if (
            row["level_name"] == SUMSUB_DAMAN2025_SELFIE_VERSION_LEVELNAME
            or row["level_name"] == SUMSUB_DAMAN2025_SELFIE_NO_OTP_VERSION_LEVELNAME
        ):
            for _, col_name in STEP_COLUMN_MAP_SELFIE_VERSION.items():
                params[col_name] = "GREEN"
            stmt = text(
                load_sql(
                    "sumsub_applicants/update_sumsub_sow_applicant_selfie_version.sql"
                )
            )
            await session.execute(stmt, params)
            await session.commit()

        await fetch_and_save_sumsub_sow_level_questionnaire(data.applicantId, session)

        ress = await session.execute(
            text(
                "SELECT id FROM sumsub_sow_level_questionnaire WHERE applicant_id = :applicant_id"
            ),
            {"applicant_id": data.applicantId},
        )
        roww = ress.first()

        if roww:
            idd = CrmUserSync(id=roww.id)
            await sync_user_sumsub_sow_level_questionnaire(session, idd)
        else:
            logger.info(
                "review_sumsub_applicant: sumsub_sow_level_questionnaire not found for applicant_id: %s",
                data.applicantId,
            )

        await sync_user_sumsub_classification_by_applicant_id(session, data.applicantId)
        await sync_user_pep_status_safe(session, data.applicantId)
        await download_and_sync_applicant_documents_safe(session, data.applicantId)
        await download_and_sync_tax_statement_safe(session, data.applicantId)
        await sync_user_sumsub_applicant_dob_by_applicant_id(session, data.applicantId)

        await download_sow_level_documents(data.applicantId, session)

        ressz = await session.execute(
            text(
                "SELECT id FROM sumsub_applicants_sow_level_document WHERE applicant_id = :applicant_id"
            ),
            {"applicant_id": data.applicantId},
        )
        rowwz = ressz.first()

        if rowwz:
            iddz = CrmUserSync(id=rowwz.id)
            await sync_sow_level_document_by_id(session, iddz)
        else:
            logger.info(
                "review_sumsub_applicants_sow_level_document not found for applicant_id %s",
                data.applicantId,
            )

        if (
            row["level_name"] == SUMSUB_DAMAN2025_LEVELNAME
            or row["level_name"] == SUMSUB_DAMAN2025_NO_OTP_LEVELNAME
        ):
            await sync_sumsub_user_step_statuses_by_applicant_id(
                session, data.applicantId
            )
        if (
            row["level_name"] == SUMSUB_DAMAN2025_SELFIE_VERSION_LEVELNAME
            or row["level_name"] == SUMSUB_DAMAN2025_SELFIE_NO_OTP_VERSION_LEVELNAME
        ):
            await sync_sumsub_user_selfie_version_step_statuses_by_applicant_id(
                session, data.applicantId
            )
        return

    if (
        data.levelName == SUMSUB_DAMAN2025_LEVELNAME
        or data.levelName == SUMSUB_DAMAN2025_NO_OTP_LEVELNAME
    ):
        try:
            user_id = get_current_user_id()
            green = is_review_answer_green(data.reviewResult)
            stmt = text(load_sql("sumsub_applicants/update_sumsub_applicant.sql"))
            result_str = "GREEN" if green else "RED"
            if result_str == "GREEN":
                params = {
                    COL_APPLICANT_ID: data.applicantId,
                    COL_EVENT_TYPE: data.type,
                    COL_REVIEW_STATUS: data.reviewStatus,
                    COL_REVIEW_RESULT: result_str,
                    COL_CREATED_AT: data.created_at,
                    COL_UPDATED_AT: datetime.now(),
                    COL_UPDATED_BY: user_id,
                    COL_IS_ACTIVE: True,
                    COL_REJECT_LABEL: NOT_APPLICABLE,
                    COL_LEVEL_NAME: data.levelName,
                }
                for _, col_name in STEP_COLUMN_MAP.items():
                    params[col_name] = result_str if green else None
            else:
                labels = data.reviewResult.get("rejectLabels", [])
                reject_labels_str = concat_reject_labels(labels)
                logger.debug(
                    f"Reject labels for applicant {data.applicantId}: "
                    f"{reject_labels_str}"
                )
                params = {
                    COL_APPLICANT_ID: data.applicantId,
                    COL_EVENT_TYPE: data.type,
                    COL_REVIEW_STATUS: data.reviewStatus,
                    COL_REVIEW_RESULT: result_str,
                    COL_REJECT_LABEL: reject_labels_str,
                    COL_CREATED_AT: data.created_at,
                    COL_UPDATED_AT: datetime.now(),
                    COL_UPDATED_BY: user_id,
                    COL_IS_ACTIVE: True,
                    COL_LEVEL_NAME: data.levelName,
                }
                for _, col_name in STEP_COLUMN_MAP.items():
                    params[col_name] = result_str if green else None

            await session.execute(stmt, params)
            await session.commit()

            try:
                await sync_sumsub_user_reject_labels_by_applicant_id(
                    session, data.applicantId
                )
            except AppError as e:
                logger.error(f"Failed to sync SumSub reject labels: {e}")
            except Exception:
                logger.exception("Unexpected error during SumSub sync")

            try:
                step_statuses = await check_sumsub_applicant_steps(
                    session, data.applicantId
                )
                try:
                    await sync_sumsub_user_step_statuses_by_applicant_id(
                        session, data.applicantId
                    )
                except AppError as e:
                    logger.error(
                        "CRM steps sync (review) failed for applicant_id=%s: %s",
                        data.applicantId,
                        e,
                    )
                except Exception:
                    logger.exception(
                        "Unexpected error during CRM steps sync (review) for applicant_id=%s",
                        data.applicantId,
                    )
                logger.debug(f"SumSub steps updated for applicant {data.applicantId}")
                questionnaire_status = step_statuses.get("questionnaire")

                if await get_applicant_reset_state(session, data.applicantId):
                    if (
                        str(questionnaire_status).upper() == "GREEN"
                    ) and result_str.upper() == "GREEN":
                        await fetch_and_save_sumsub_questionnaire_for_reseted_applicant(
                            data.applicantId, session
                        )
                    await change_applicant_reset_state(session, False, data.applicantId)
                if (
                    str(questionnaire_status).upper() == "GREEN"
                ) and result_str.upper() == "GREEN":
                    await fetch_and_save_sumsub_questionnaire(data.applicantId, session)
                    await sync_user_sumsub_classification_by_applicant_id(
                        session, data.applicantId
                    )
                    await sync_user_pep_status_safe(session, data.applicantId)
                    await download_and_sync_applicant_documents_safe(session, data.applicantId)
                    await download_and_sync_tax_statement_safe(session, data.applicantId)
                    await sync_user_sumsub_applicant_dob_by_applicant_id(
                        session, data.applicantId
                    )
                    try:
                        await sync_user_sumsub_questionnaire_by_applicant_id(
                            session, data.applicantId
                        )
                    except AppError as e:
                        logger.error(
                            "CRM questionnaire sync (review) skipped/failed for applicant_id=%s: %s",
                            data.applicantId,
                            e,
                        )
                    except Exception:
                        logger.exception(
                            "Unexpected error during CRM questionnaire sync (review) for applicant_id=%s",
                            data.applicantId,
                        )
                    """
                    try:
                        await download_sumsub_applicant_sow_document(
                            data.applicantId, session
                        )
                    except AppError as e:
                        logger.error(
                            "Download for applicant sow document skipped for applicant_id=%s: %s",
                            data.applicantId,
                            e,
                        )
                    except Exception:
                        logger.exception(
                            "Unexpected error downloading applicant sow document (review) for applicant_id=%s",
                            data.applicantId,
                        )
                    try:

                        res = await session.execute(
                            text(
                                "SELECT id FROM sumsub_questionnaire WHERE applicant_id = :applicant_id"
                            ),
                            {"applicant_id": data.applicantId},
                        )
                        row = res.first()
                        if not row:
                            raise AppError(
                                f"No questionnaire found for applicant_id={data.applicantId}",
                                404,
                            )
                        questionnaire_id = CrmUserSync(id=row.id)
                        await sync_applicant_sow_document(session, questionnaire_id)
                    except AppError as e:
                        logger.error(
                            "sow applicant document sync (review) skipped for applicant_id=%s: %s",
                            data.applicantId,
                            e,
                        )
                    except Exception:
                        logger.exception(
                            "Unexpected error during sow applicant document sync (review) for applicant_id=%s",
                            data.applicantId,
                        )
                    """
            except AppError as e:
                logger.error(f"Failed to sync SumSub steps after review: {e}")
            except Exception:
                logger.exception("Unexpected error during SumSub steps sync")
        except SQLAlchemyError as e:
            await session.rollback()
            logger.exception("Database error during applicant review")
            raise
    if (
        data.levelName == SUMSUB_DAMAN2025_SELFIE_VERSION_LEVELNAME
        or data.levelName == SUMSUB_DAMAN2025_SELFIE_NO_OTP_VERSION_LEVELNAME
    ):
        try:
            user_id = get_current_user_id()
            green = is_review_answer_green(data.reviewResult)
            stmt = text(
                load_sql(
                    "sumsub_applicants/update_sumsub_sow_applicant_selfie_version.sql"
                )
            )
            result_str = "GREEN" if green else "RED"
            if result_str == "GREEN":
                params = {
                    COL_APPLICANT_ID: data.applicantId,
                    COL_EVENT_TYPE: data.type,
                    COL_REVIEW_STATUS: data.reviewStatus,
                    COL_REVIEW_RESULT: result_str,
                    COL_CREATED_AT: data.created_at,
                    COL_UPDATED_AT: datetime.now(),
                    COL_UPDATED_BY: user_id,
                    COL_IS_ACTIVE: True,
                    COL_REJECT_LABEL: NOT_APPLICABLE,
                }
                for _, col_name in STEP_COLUMN_MAP_SELFIE_VERSION.items():
                    params[col_name] = result_str if green else None
            else:
                labels = data.reviewResult.get("rejectLabels", [])
                reject_labels_str = concat_reject_labels(labels)
                logger.debug(
                    f"Reject labels for applicant {data.applicantId}: "
                    f"{reject_labels_str}"
                )
                params = {
                    COL_APPLICANT_ID: data.applicantId,
                    COL_EVENT_TYPE: data.type,
                    COL_REVIEW_STATUS: data.reviewStatus,
                    COL_REVIEW_RESULT: result_str,
                    COL_REJECT_LABEL: reject_labels_str,
                    COL_CREATED_AT: data.created_at,
                    COL_UPDATED_AT: datetime.now(),
                    COL_UPDATED_BY: user_id,
                    COL_IS_ACTIVE: True,
                    COL_LEVEL_NAME: data.levelName,
                }
                for _, col_name in STEP_COLUMN_MAP_SELFIE_VERSION.items():
                    params[col_name] = result_str if green else None
            await session.execute(stmt, params)
            await session.commit()

            try:
                await sync_sumsub_user_reject_labels_by_applicant_id(
                    session, data.applicantId
                )
            except AppError as e:
                logger.error(f"Failed to sync SumSub reject labels: {e}")
            except Exception:
                logger.exception("Unexpected error during SumSub sync")

            try:
                step_statuses = await check_sumsub_applicant_selfie_version_steps(
                    session, data.applicantId
                )
                try:
                    await sync_sumsub_user_selfie_version_step_statuses_by_applicant_id(
                        session, data.applicantId
                    )
                except AppError as e:
                    logger.error(
                        "CRM steps sync (review) failed for applicant_id=%s: %s",
                        data.applicantId,
                        e,
                    )
                except Exception:
                    logger.exception(
                        "Unexpected error during CRM steps sync (review) for applicant_id=%s",
                        data.applicantId,
                    )
                logger.debug(f"SumSub steps updated for applicant {data.applicantId}")
                questionnaire_status = step_statuses.get("questionnaire")
                if await get_applicant_reset_state(session, data.applicantId):
                    if (
                        str(questionnaire_status).upper() == "GREEN"
                    ) and result_str.upper() == "GREEN":
                        await fetch_and_save_sumsub_questionnaire_for_reseted_applicant(
                            data.applicantId, session
                        )
                        await sync_user_place_of_birth_by_applicant_id(session, data.applicantId)
                    await change_applicant_reset_state(session, False, data.applicantId)
                if (
                    str(questionnaire_status).upper() == "GREEN"
                ) and result_str.upper() == "GREEN":
                    await fetch_and_save_sumsub_questionnaire(data.applicantId, session)
                    await sync_user_sumsub_classification_by_applicant_id(
                        session, data.applicantId
                    )
                    await sync_user_pep_status_safe(session, data.applicantId)
                    await download_and_sync_applicant_documents_safe(session, data.applicantId)
                    await download_and_sync_tax_statement_safe(session, data.applicantId)
                    await sync_user_sumsub_applicant_dob_by_applicant_id(
                        session, data.applicantId
                    )
                    try:
                        await sync_user_sumsub_questionnaire_by_applicant_id(
                            session, data.applicantId
                        )
                        await sync_user_place_of_birth_by_applicant_id(session, data.applicantId)
                    except AppError as e:
                        logger.error(
                            "CRM questionnaire sync (review) skipped/failed for applicant_id=%s: %s",
                            data.applicantId,
                            e,
                        )
                    except Exception:
                        logger.exception(
                            "Unexpected error during CRM questionnaire sync (review) for applicant_id=%s",
                            data.applicantId,
                        )
            except AppError as e:
                logger.error(f"Failed to sync SumSub steps after review: {e}")
            except Exception:
                logger.exception("Unexpected error during SumSub steps sync")
        except SQLAlchemyError as e:
            await session.rollback()
            logger.exception("Database error during applicant review")
            raise


async def check_sumsub_applicant_steps(
    session: AsyncSession, applicant_id: str
) -> Dict[str, Any]:
    logger.info(f"Fetching Sumsub statuses for applicant {applicant_id}")
    try:
        token = sumsub_token.get()
        secret = sumsub_secret.get()

        path = REQUIRED_DOCS_STATUS_PATH.format(applicant_id=applicant_id)
        url = f"{sumsub_base_url.get()}{path}"

        ts = str(int(time.time()))
        sig = hmac.new(
            secret.encode(), (ts + "GET" + path).encode(), hashlib.sha256
        ).hexdigest()

        headers = {
            X_APP_TOKEN_HDR: token,
            X_APP_ACCESS_TS_HDR: ts,
            X_APP_ACCESS_SIG_HDR: sig,
        }

        async with httpx.AsyncClient(timeout=SUMSUB_TIMEOUT) as client:
            resp = await client.get(url, headers=headers)

        if resp.status_code != 200:
            logger.error(f"SumSub API error {resp.status_code}: {resp.text}")
            raise AppError(f"Sumsub returned {resp.status_code}", resp.status_code)

        data = resp.json()

        step_values: Dict[str, Union[str, None]] = {
            step: None for step in STEP_COLUMN_MAP.keys()
        }

        for step in STEP_COLUMN_MAP.keys():

            step_data = dict(data.get(step) or {})
            ans = step_data.get("reviewResult", {}).get("reviewAnswer")

            if ans in ("GREEN", "RED"):
                step_values[step] = ans
            elif ans is None:
                step_values[step] = "PENDING"
            else:
                step_values[step] = ans

        stmt = text(load_sql("sumsub_applicants/update_sumsub_applicant_steps.sql"))
        params = {
            COL_APPLICANT_ID: applicant_id,
            COL_UPDATED_AT: datetime.now(),
            COL_UPDATED_BY: get_current_user_id(),
        }
        for step, col in STEP_COLUMN_MAP.items():
            params[col] = step_values[step]

        await session.execute(stmt, params)
        await session.commit()

        return {step.lower(): step_values[step] for step in STEP_COLUMN_MAP.keys()}

    except httpx.RequestError:
        logger.exception("HTTP error calling Sumsub")
        raise AppError("Unable to reach Sumsub API", 502)
    except SQLAlchemyError as e:
        await session.rollback()
        logger.exception("DB error saving Sumsub statuses")
        raise


async def check_sumsub_applicant_selfie_version_steps(
    session: AsyncSession, applicant_id: str
) -> Dict[str, Any]:
    logger.info(f"Fetching Sumsub statuses for applicant {applicant_id}")
    try:
        token = sumsub_token.get()
        secret = sumsub_secret.get()

        path = REQUIRED_DOCS_STATUS_PATH.format(applicant_id=applicant_id)
        url = f"{sumsub_base_url.get()}{path}"

        ts = str(int(time.time()))
        sig = hmac.new(
            secret.encode(), (ts + "GET" + path).encode(), hashlib.sha256
        ).hexdigest()

        headers = {
            X_APP_TOKEN_HDR: token,
            X_APP_ACCESS_TS_HDR: ts,
            X_APP_ACCESS_SIG_HDR: sig,
        }

        async with httpx.AsyncClient(timeout=SUMSUB_TIMEOUT) as client:
            resp = await client.get(url, headers=headers)

        if resp.status_code != 200:
            logger.error(f"SumSub API error {resp.status_code}: {resp.text}")
            raise AppError(f"Sumsub returned {resp.status_code}", resp.status_code)

        data = resp.json()

        step_values: Dict[str, Union[str, None]] = {
            step: None for step in STEP_COLUMN_MAP.keys()
        }

        for step in STEP_COLUMN_MAP_SELFIE_VERSION.keys():

            step_data = dict(data.get(step) or {})
            ans = step_data.get("reviewResult", {}).get("reviewAnswer")

            if ans in ("GREEN", "RED"):
                step_values[step] = ans
            elif ans is None:
                step_values[step] = "PENDING"
            else:
                step_values[step] = ans

        stmt = text(
            load_sql(
                "sumsub_applicants/update_sumsub_applicant_selfie_version_steps.sql"
            )
        )
        params = {
            COL_APPLICANT_ID: applicant_id,
            COL_UPDATED_AT: datetime.now(),
            COL_UPDATED_BY: get_current_user_id(),
        }
        for step, col in STEP_COLUMN_MAP_SELFIE_VERSION.items():
            params[col] = step_values[step]

        await session.execute(stmt, params)
        await session.commit()

        return {
            step.lower(): step_values[step]
            for step in STEP_COLUMN_MAP_SELFIE_VERSION.keys()
        }

    except httpx.RequestError:
        logger.exception("HTTP error calling Sumsub")
        raise AppError("Unable to reach Sumsub API", 502)
    except SQLAlchemyError as e:
        await session.rollback()
        logger.exception("DB error saving Sumsub statuses")
        raise


def is_review_answer_green(review_result):
    if review_result.get("reviewAnswer") == "GREEN":
        return True
    nested = review_result.get("reviewResult")
    if isinstance(nested, dict) and nested.get("reviewAnswer") == "GREEN":
        return True
    return False


def concat_reject_labels(labels: Sequence[str]) -> str:
    if not labels:
        return NOT_APPLICABLE
    return ",".join(labels)


async def create_sumsub_applicant_bulk(
    session: AsyncSession,
    data: ApplicantCreated,
    rev_res: str,
    reject_labels: str,
    *,
    commit: bool = True,
) -> str:

    user_id = 1
    logger.debug(f"Creating applicant with data: {data}")
    try:
        stmt = text(
            load_sql("sumsub_applicants/create_sumsub_applicant_with_reject_labels.sql")
        )
        await session.execute(
            stmt,
            {
                COL_APPLICANT_ID: data.applicantId,
                COL_EXTERNAL_USER_ID: data.externalUserId,
                COL_CLIENT_ID: data.clientId,
                COL_SANDBOX_MODE: data.sandboxMode,
                COL_INSPECTION_ID: data.inspectionId,
                COL_CORRELATION_ID: data.correlationId,
                COL_LEVEL_NAME: data.levelName,
                COL_EVENT_TYPE: data.type,
                COL_CREATED_AT: data.created_at,
                COL_REVIEW_STATUS: data.reviewStatus,
                COL_REVIEW_RESULT: rev_res,
                COL_CREATED_BY: user_id,
                COL_UPDATED_AT: data.created_at,
                COL_UPDATED_BY: user_id,
                COL_IS_ACTIVE: True,
                COL_REJECT_LABEL: reject_labels,
            },
        )
        if commit:
            await session.commit()
        else:
            await session.flush()
        logger.info(f"Applicant created successfully: {data.applicantId}")
        return data.applicantId
    except SQLAlchemyError:
        await session.rollback()
        logger.exception("Database error during applicant creation")
        raise


async def check_sumsub_applicant_steps_bulk(
    session: AsyncSession,
    applicant_id: str,
    *,
    commit: bool = True,
) -> Dict[str, Any]:

    logger.info(f"Fetching Sumsub statuses for applicant {applicant_id}")
    try:
        token = sumsub_token.get()
        secret = sumsub_secret.get()

        path = REQUIRED_DOCS_STATUS_PATH.format(applicant_id=applicant_id)
        url = f"{sumsub_base_url.get()}{path}"
        ts = str(int(time.time()))
        sig = hmac.new(
            secret.encode(), (ts + "GET" + path).encode(), hashlib.sha256
        ).hexdigest()

        headers = {
            X_APP_TOKEN_HDR: token,
            X_APP_ACCESS_TS_HDR: ts,
            X_APP_ACCESS_SIG_HDR: sig,
        }

        async with httpx.AsyncClient(timeout=SUMSUB_TIMEOUT) as client:
            resp = await client.get(url, headers=headers)

        if resp.status_code != 200:
            logger.error(f"SumSub API error {resp.status_code}: {resp.text}")
            raise AppError(f"Sumsub returned {resp.status_code}", resp.status_code)

        try:
            data = resp.json()
        except Exception as e:
            logger.exception(
                "Invalid JSON from Sumsub for applicant %s: %s", applicant_id, e
            )
            return {step.lower(): "PENDING" for step in STEP_COLUMN_MAP.keys()}

        if not isinstance(data, dict):
            logger.warning(
                "Unexpected response structure from Sumsub for applicant %s: %s",
                applicant_id,
                data,
            )
            return {step.lower(): "PENDING" for step in STEP_COLUMN_MAP.keys()}

        step_values: Dict[str, Any] = {step: None for step in STEP_COLUMN_MAP.keys()}
        for step in STEP_COLUMN_MAP.keys():
            step_data = data.get(step)
            if not isinstance(step_data, dict):
                step_data = {}

            review_result = step_data.get("reviewResult")
            if not isinstance(review_result, dict):
                review_result = {}
            ans = review_result.get("reviewAnswer")
            if ans in ("GREEN", "RED"):
                step_values[step] = ans
            elif ans is None:
                step_values[step] = "PENDING"
            else:
                step_values[step] = str(ans)

        logger.debug(f"Step statuses for applicant {applicant_id}: {step_values}")

        stmt = text(load_sql("sumsub_applicants/update_sumsub_applicant_steps.sql"))
        params = {
            COL_APPLICANT_ID: applicant_id,
            COL_UPDATED_AT: datetime.now(),
            COL_UPDATED_BY: 1,
        }
        for step, col in STEP_COLUMN_MAP.items():
            params[col] = step_values[step]

        await session.execute(stmt, params)
        if commit:
            await session.commit()
        else:
            await session.flush()

        return {step.lower(): step_values[step] for step in STEP_COLUMN_MAP.keys()}

    except httpx.RequestError:
        logger.exception("HTTP error calling Sumsub")
        raise AppError("Unable to reach Sumsub API", 502)
    except SQLAlchemyError:
        await session.rollback()
        logger.exception("DB error saving Sumsub statuses")
        raise


async def update_sumsub_applicant_inspection_id(
    session: AsyncSession, applicant_id: str
) -> str:
    logger.info("Refreshing inspectionId for applicant_id=%s", applicant_id)
    token = sumsub_token.get()
    secret = sumsub_secret.get()
    path = SUMSUB_APPLICANT_RESOURCES_PATH.format(applicant_id=applicant_id)

    url = f"{sumsub_base_url.get()}{path}"

    ts = str(int(time.time()))
    sig = hmac.new(
        secret.encode(), (ts + "GET" + path).encode(), hashlib.sha256
    ).hexdigest()

    headers = {
        X_APP_TOKEN_HDR: token,
        X_APP_ACCESS_TS_HDR: ts,
        X_APP_ACCESS_SIG_HDR: sig,
        "accept": "application/json",
    }

    try:
        async with httpx.AsyncClient(timeout=SUMSUB_TIMEOUT) as client:
            resp = await client.get(url, headers=headers)
    except httpx.RequestError:
        logger.exception("HTTP error calling Sumsub for applicant_id=%s", applicant_id)
        raise AppError("Unable to reach Sumsub API", 502)

    if resp.status_code != 200:
        logger.error(
            "Sumsub Get Applicant Data error %s for applicant_id=%s: %s",
            resp.status_code,
            applicant_id,
            resp.text,
        )
        raise AppError(f"Sumsub returned {resp.status_code}", resp.status_code)

    try:
        payload = resp.json()
    except Exception:
        logger.exception(
            "Invalid JSON from Sumsub Get Applicant Data for applicant_id=%s",
            applicant_id,
        )
        raise AppError("Invalid response from Sumsub", 502)

    inspection_id = payload.get("inspectionId")
    if not inspection_id:
        logger.warning(
            "No inspectionId in Sumsub response for applicant_id=%s", applicant_id
        )
        raise AppError("No inspectionId found for applicant", 404)

    try:
        stmt = text(
            load_sql("sumsub_applicants/update_sumsub_applicant_inspection_id.sql")
        )
        await session.execute(
            stmt,
            {
                COL_APPLICANT_ID: applicant_id,
                COL_INSPECTION_ID: inspection_id,
                COL_UPDATED_AT: datetime.now(),
                COL_UPDATED_BY: get_current_user_id(),
            },
        )
        await session.commit()
        logger.info(
            "inspectionId=%s saved for applicant_id=%s", inspection_id, applicant_id
        )
        return inspection_id
    except SQLAlchemyError:
        await session.rollback()
        logger.exception(
            "DB error saving inspectionId for applicant_id=%s", applicant_id
        )
        raise


async def create_sumsub_applicant_from_crm_to_daman2025(
    session: AsyncSession,
    data: ApplicantCreated,
    rev_res: str,
    reject_labels: str,
    *,
    commit: bool = True,
) -> str:

    user_id = 2
    logger.debug(f"Creating applicant with data: {data}")
    try:
        stmt = text(
            load_sql("sumsub_applicants/create_sumsub_applicant_with_reject_labels.sql")
        )
        await session.execute(
            stmt,
            {
                COL_APPLICANT_ID: data.applicantId,
                COL_EXTERNAL_USER_ID: data.externalUserId,
                COL_CLIENT_ID: data.clientId,
                COL_SANDBOX_MODE: data.sandboxMode,
                COL_INSPECTION_ID: data.inspectionId,
                COL_CORRELATION_ID: data.correlationId,
                COL_LEVEL_NAME: data.levelName,
                COL_EVENT_TYPE: data.type,
                COL_CREATED_AT: data.created_at,
                COL_REVIEW_STATUS: data.reviewStatus,
                COL_REVIEW_RESULT: rev_res,
                COL_CREATED_BY: user_id,
                COL_UPDATED_AT: data.created_at,
                COL_UPDATED_BY: user_id,
                COL_IS_ACTIVE: True,
                COL_REJECT_LABEL: reject_labels,
            },
        )
        if commit:
            await session.commit()
        else:
            await session.flush()
        logger.info(f"Applicant created successfully: {data.applicantId}")
        return data.applicantId
    except SQLAlchemyError:
        await session.rollback()
        logger.exception("Database error during applicant creation")
        raise


async def applicant_tag_changed(
    session: AsyncSession, data: ApplicantTagsChanged
) -> None:

    applicant_id = getattr(data, "applicantId", None)
    if not applicant_id:
        logger.error("applicant_tag_changed: missing applicantId in payload: %s", data)
        return

    token = sumsub_token.get()
    secret = sumsub_secret.get()
    path = SUMSUB_APPLICANT_RESOURCES_PATH.format(applicant_id=applicant_id)
    url = f"{sumsub_base_url.get()}{path}"

    ts = str(int(time.time()))
    sig = hmac.new(
        secret.encode(), (ts + "GET" + path).encode(), hashlib.sha256
    ).hexdigest()
    headers = {
        X_APP_TOKEN_HDR: token,
        X_APP_ACCESS_TS_HDR: ts,
        X_APP_ACCESS_SIG_HDR: sig,
        "accept": "application/json",
    }

    try:
        async with httpx.AsyncClient(timeout=SUMSUB_TIMEOUT) as client:
            resp = await client.get(url, headers=headers)
    except httpx.RequestError:
        logger.exception(
            "applicant_tag_changed: HTTP error calling Sumsub for %s", applicant_id
        )
        return

    if resp.status_code != 200:
        logger.error(
            "applicant_tag_changed: Sumsub error %s for %s: %s",
            resp.status_code,
            applicant_id,
            resp.text,
        )
        return

    try:
        payload = resp.json()
    except Exception:
        logger.exception(
            "applicant_tag_changed: invalid JSON from Sumsub for %s", applicant_id
        )
        return

    tags = payload.get("tags", []) if isinstance(payload.get("tags"), list) else []
    is_high_risk = any(str(t).strip().lower() == "high risk" for t in tags)
    logger.info(
        "applicant_tag_changed: applicant_id=%s tags=%s high_risk=%s",
        applicant_id,
        tags,
        is_high_risk,
    )
    if not is_high_risk:
        return

    try:
        user_id = get_current_user_id()
        now = datetime.now()

        params = {
            COL_APPLICANT_ID: applicant_id,
            COL_EVENT_TYPE: data.type,
            COL_REVIEW_STATUS: getattr(data, "reviewStatus", None),
            COL_REVIEW_RESULT: "ON HOLD / SOW",
            COL_CREATED_AT: getattr(data, "created_at", now),
            COL_UPDATED_AT: now,
            COL_UPDATED_BY: user_id,
            COL_REJECT_LABEL: "N/A",
            COL_IS_ACTIVE: True,
        }

        row = (
            (
                await session.execute(
                    text(
                        load_sql(
                            "sumsub_applicants/fetch_sumsub_applicant_level_name_by_applicant_id.sql"
                        )
                    ),
                    {"applicant_id": applicant_id},
                )
            )
            .mappings()
            .first()
        )
        if not row or not row.get("level_name"):
            raise AppError("No Sumsub applicant found for this user.", 404)

        if (
            row["level_name"] == SUMSUB_DAMAN2025_LEVELNAME
            or row["level_name"] == SUMSUB_DAMAN2025_NO_OTP_LEVELNAME
        ):
            for _, col_name in STEP_COLUMN_MAP.items():
                params[col_name] = None

            for key in (
                "PHONE_VERIFICATION",
                "QUESTIONNAIRE",
                "IDENTITY",
                "PROOF_OF_RESIDENCE",
            ):
                col = STEP_COLUMN_MAP.get(key)
                if col:
                    params[col] = "GREEN"
                else:
                    logger.warning("STEP_COLUMN_MAP missing expected key: %s", key)
            stmt = text(load_sql("sumsub_applicants/update_sumsub_sow_applicant.sql"))
            await session.execute(stmt, params)
            await session.commit()
            logger.info(
                "applicant_tag_changed: %s -> review_result='ON HOLD / SOW', "
                "PHONE_VERIFICATION/QUESTIONNAIRE/IDENTITY/PROOF_OF_RESIDENCE='GREEN', reject_labels='GREEN'",
                applicant_id,
            )

        if (
            row["level_name"] == SUMSUB_DAMAN2025_SELFIE_VERSION_LEVELNAME
            or row["level_name"] == SUMSUB_DAMAN2025_SELFIE_NO_OTP_VERSION_LEVELNAME
        ):
            for _, col_name in STEP_COLUMN_MAP_SELFIE_VERSION.items():
                params[col_name] = None

            for key in (
                "PHONE_VERIFICATION",
                "QUESTIONNAIRE",
                "IDENTITY",
                "PROOF_OF_RESIDENCE",
                "SELFIE",
            ):
                col = STEP_COLUMN_MAP_SELFIE_VERSION.get(key)
                if col:
                    params[col] = "GREEN"
                else:
                    logger.warning("STEP_COLUMN_MAP missing expected key: %s", key)

            stmt = text(
                load_sql(
                    "sumsub_applicants/update_sumsub_sow_applicant_selfie_version.sql"
                )
            )
            await session.execute(stmt, params)
            await session.commit()
            logger.info(
                "applicant_tag_changed: %s -> review_result='ON HOLD / SOW', "
                "PHONE_VERIFICATION/QUESTIONNAIRE/IDENTITY/PROOF_OF_RESIDENCE='GREEN', reject_labels='GREEN'",
                applicant_id,
            )

        sow_stmt = text(load_sql("sow_level_applicants/insert_sow_level_applicant.sql"))
        await session.execute(
            sow_stmt,
            {
                "daman_2025_applicant_id": applicant_id,
                "is_ongoing": True,
                "created_at": now,
                "created_by": user_id,
                "updated_at": now,
                "updated_by": user_id,
                "is_active": True,
            },
        )
        await session.commit()
        logger.info(
            "applicant_tag_changed: sow_level_applicants upserted (ongoing=false) for %s",
            applicant_id,
        )

        await fetch_and_save_sumsub_questionnaire(applicant_id, session)
        await sync_user_sumsub_classification_by_applicant_id(session, data.applicantId)
        await sync_user_pep_status_safe(session, data.applicantId)
        await download_and_sync_applicant_documents_safe(session, data.applicantId)
        await download_and_sync_tax_statement_safe(session, data.applicantId)
        await sync_user_sumsub_applicant_dob_by_applicant_id(session, data.applicantId)
        try:
            await sync_user_sumsub_questionnaire_by_applicant_id_for_high_risk(
                session, applicant_id
            )
        except AppError as e:
            logger.error(
                "CRM questionnaire sync (tag_changed) skipped/failed for applicant_id=%s: %s",
                applicant_id,
                e,
            )
        except Exception:
            logger.exception(
                "Unexpected error during CRM questionnaire sync (tag_changed) for applicant_id=%s",
                applicant_id,
            )

        """
        try:
            await download_sumsub_applicant_sow_document(applicant_id, session)
        except AppError as e:
            logger.error(
                "Download SOW document (tag_changed) skipped for applicant_id=%s: %s",
                applicant_id,
                e,
            )
        except Exception:
            logger.exception(
                "Unexpected error downloading SOW document (tag_changed) for applicant_id=%s",
                applicant_id,
            )
        """

        """
        try:
            res = await session.execute(
                text(
                    "SELECT id FROM sumsub_questionnaire WHERE applicant_id = :applicant_id"
                ),
                {"applicant_id": applicant_id},
            )
            row = res.first()
            if not row:
                raise AppError(
                    f"No questionnaire found for applicant_id={applicant_id}", 404
                )

            questionnaire_id = CrmUserSync(id=row.id)
            await sync_applicant_sow_document_for_high_risk(session, questionnaire_id)

        except AppError as e:
            logger.error(
                "SOW applicant document sync (tag_changed) skipped for applicant_id=%s: %s",
                applicant_id,
                e,
            )
        except Exception:
            logger.exception(
                "Unexpected error during SOW applicant document sync (tag_changed) for applicant_id=%s",
                applicant_id,
            )
        """

        try:
            await sync_sumsub_user_reject_labels_by_applicant_id(session, applicant_id)
        except AppError as e:
            logger.error(
                "applicant_tag_changed: CRM reject-label sync failed for %s: %s",
                applicant_id,
                e,
            )
        except Exception:
            logger.exception(
                "applicant_tag_changed: unexpected error syncing reject labels for %s",
                applicant_id,
            )

        try:
            if (
                row["level_name"] == SUMSUB_DAMAN2025_LEVELNAME
                or row["level_name"] == SUMSUB_DAMAN2025_NO_OTP_LEVELNAME
            ):
                await sync_sumsub_user_step_statuses_by_applicant_id(
                    session, applicant_id
                )
            if (
                row["level_name"] == SUMSUB_DAMAN2025_SELFIE_VERSION_LEVELNAME
                or row["level_name"] == SUMSUB_DAMAN2025_SELFIE_NO_OTP_VERSION_LEVELNAME
            ):
                await sync_sumsub_user_selfie_version_step_statuses_by_applicant_id(
                    session, applicant_id
                )
        except AppError as e:
            logger.error(
                "applicant_tag_changed: CRM steps sync failed for %s: %s",
                applicant_id,
                e,
            )
        except Exception:
            logger.exception(
                "applicant_tag_changed: unexpected error during steps sync for %s",
                applicant_id,
            )

    except SQLAlchemyError:
        await session.rollback()
        logger.exception(
            "applicant_tag_changed: DB error updating applicant %s", applicant_id
        )
        return

    return


async def change_sumsub_applicant_level(
    session: AsyncSession, data: ApplicantLevelChanged
) -> None:

    # from DamanCRM or DamanCRM-WithoutOTP to Daman2025 or DamanCRM to Daman2025 - no otp
    if (
        data.previousLevelName == SUMSUB_CRM_LEVELNAME
        or data.previousLevelName == SUMSUB_CRM_WITHOUT_OTP_LEVELNAME
    ) and (
        data.levelName == SUMSUB_DAMAN2025_LEVELNAME
        or data.levelName == SUMSUB_DAMAN2025_NO_OTP_LEVELNAME
    ):

        try:

            from types import SimpleNamespace

            created_like = SimpleNamespace(
                applicantId=data.applicantId,
                externalUserId=getattr(data, "externalUserId", None),
                clientId=getattr(data, "clientId", None),
                sandboxMode=getattr(data, "sandboxMode", None),
                inspectionId=getattr(data, "inspectionId", None),
                correlationId=getattr(data, "correlationId", None),
                levelName=getattr(data, "levelName", None),
                type=data.type,
                created_at=data.created_at,
                reviewStatus=data.reviewStatus,
            )

            rjct_lbls = await fetch_sumsub_applicant(data.applicantId)
            labels = (
                rjct_lbls.get("review", {})
                .get("reviewResult", {})
                .get("rejectLabels", [])
            )
            reject_labels_str = concat_reject_labels(labels)

            result_str = await evaluate_sumsub_overall(data.applicantId, data.levelName)
            await create_sumsub_applicant_from_crm_to_daman2025(
                session,
                created_like,
                rev_res=result_str,
                reject_labels=reject_labels_str,
                commit=True,
            )
            await session.commit()
            logger.info(
                "Applicant upserted successfully: %s",
                data.applicantId,
            )

            try:
                await sync_sumsub_user_reject_labels_by_applicant_id(
                    session, data.applicantId
                )
            except AppError as e:
                logger.error(f"Failed to sync SumSub reject labels: {e}")
            except Exception:
                logger.exception("Unexpected error during SumSub sync")

            try:
                step_statuses = await check_sumsub_applicant_steps(
                    session, data.applicantId
                )

                try:
                    await sync_sumsub_user_step_statuses_by_applicant_id(
                        session, data.applicantId
                    )
                except AppError as e:
                    logger.error(
                        "CRM steps sync (review) failed for applicant_id=%s: %s",
                        data.applicantId,
                        e,
                    )
                except Exception:
                    logger.exception(
                        "Unexpected error during CRM steps sync (review) for applicant_id=%s",
                        data.applicantId,
                    )

                logger.debug(f"SumSub steps updated for applicant {data.applicantId}")
                questionnaire_status = step_statuses.get("questionnaire")

                if (
                    str(questionnaire_status).upper() == "GREEN"
                ) and result_str.upper() == "GREEN":
                    await fetch_and_save_sumsub_questionnaire(data.applicantId, session)
                    await sync_user_sumsub_classification_by_applicant_id(
                        session, data.applicantId
                    )
                    await sync_user_pep_status_safe(session, data.applicantId)
                    await download_and_sync_applicant_documents_safe(session, data.applicantId)
                    await download_and_sync_tax_statement_safe(session, data.applicantId)
                    await sync_user_sumsub_applicant_dob_by_applicant_id(
                        session, data.applicantId
                    )
                    try:
                        await sync_user_sumsub_questionnaire_by_applicant_id(
                            session, data.applicantId
                        )
                        await sync_user_place_of_birth_by_applicant_id(session, data.applicantId)
                    except AppError as e:
                        logger.error(
                            "CRM questionnaire sync (review) skipped/failed for applicant_id=%s: %s",
                            data.applicantId,
                            e,
                        )
                    except Exception:
                        logger.exception(
                            "Unexpected error during CRM questionnaire sync (review) for applicant_id=%s",
                            data.applicantId,
                        )

            except AppError as e:
                logger.error(f"Failed to sync SumSub steps after review: {e}")
            except Exception:
                logger.exception("Unexpected error during SumSub steps sync")
        except SQLAlchemyError as e:
            await session.rollback()
            logger.exception("Database error during applicant review")
            raise

    # from Daman2025 or to Daman2025 - no otp
    if (
        data.previousLevelName == SUMSUB_DAMAN2025_LEVELNAME
        and data.levelName == SUMSUB_DAMAN2025_NO_OTP_LEVELNAME
    ):
        try:

            from types import SimpleNamespace

            created_like = SimpleNamespace(
                applicantId=data.applicantId,
                externalUserId=getattr(data, "externalUserId", None),
                clientId=getattr(data, "clientId", None),
                sandboxMode=getattr(data, "sandboxMode", None),
                inspectionId=getattr(data, "inspectionId", None),
                correlationId=getattr(data, "correlationId", None),
                levelName=getattr(data, "levelName", None),
                type=data.type,
                created_at=data.created_at,
                reviewStatus=data.reviewStatus,
            )

            rjct_lbls = await fetch_sumsub_applicant(data.applicantId)
            labels = (
                rjct_lbls.get("review", {})
                .get("reviewResult", {})
                .get("rejectLabels", [])
            )
            reject_labels_str = concat_reject_labels(labels)

            result_str = await evaluate_sumsub_overall(data.applicantId, data.levelName)
            await create_sumsub_applicant_from_crm_to_daman2025(
                session,
                created_like,
                rev_res=result_str,
                reject_labels=reject_labels_str,
                commit=True,
            )
            await session.commit()
            logger.info(
                "Applicant upserted successfully: %s",
                data.applicantId,
            )

            try:
                await sync_sumsub_user_reject_labels_by_applicant_id(
                    session, data.applicantId
                )
            except AppError as e:
                logger.error(f"Failed to sync SumSub reject labels: {e}")
            except Exception:
                logger.exception("Unexpected error during SumSub sync")

            try:
                step_statuses = await check_sumsub_applicant_steps(
                    session, data.applicantId
                )

                try:
                    await sync_sumsub_user_step_statuses_by_applicant_id(
                        session, data.applicantId
                    )
                except AppError as e:
                    logger.error(
                        "CRM steps sync (review) failed for applicant_id=%s: %s",
                        data.applicantId,
                        e,
                    )
                except Exception:
                    logger.exception(
                        "Unexpected error during CRM steps sync (review) for applicant_id=%s",
                        data.applicantId,
                    )

                logger.debug(f"SumSub steps updated for applicant {data.applicantId}")
                questionnaire_status = step_statuses.get("questionnaire")

                if (
                    str(questionnaire_status).upper() == "GREEN"
                ) and result_str.upper() == "GREEN":
                    await fetch_and_save_sumsub_questionnaire(data.applicantId, session)
                    await sync_user_sumsub_classification_by_applicant_id(
                        session, data.applicantId
                    )
                    await sync_user_pep_status_safe(session, data.applicantId)
                    await download_and_sync_applicant_documents_safe(session, data.applicantId)
                    await download_and_sync_tax_statement_safe(session, data.applicantId)
                    await sync_user_sumsub_applicant_dob_by_applicant_id(
                        session, data.applicantId
                    )
                    try:
                        await sync_user_sumsub_questionnaire_by_applicant_id(
                            session, data.applicantId
                        )
                        await sync_user_place_of_birth_by_applicant_id(session, data.applicantId)
                    except AppError as e:
                        logger.error(
                            "CRM questionnaire sync (review) skipped/failed for applicant_id=%s: %s",
                            data.applicantId,
                            e,
                        )
                    except Exception:
                        logger.exception(
                            "Unexpected error during CRM questionnaire sync (review) for applicant_id=%s",
                            data.applicantId,
                        )

            except AppError as e:
                logger.error(f"Failed to sync SumSub steps after review: {e}")
            except Exception:
                logger.exception("Unexpected error during SumSub steps sync")
        except SQLAlchemyError as e:
            await session.rollback()
            logger.exception("Database error during applicant review")
            raise

    # Daman2025 - no otp to Daman2025
    if (
        data.previousLevelName == SUMSUB_DAMAN2025_NO_OTP_LEVELNAME
        and data.levelName == SUMSUB_DAMAN2025_LEVELNAME
    ):
        try:

            from types import SimpleNamespace

            created_like = SimpleNamespace(
                applicantId=data.applicantId,
                externalUserId=getattr(data, "externalUserId", None),
                clientId=getattr(data, "clientId", None),
                sandboxMode=getattr(data, "sandboxMode", None),
                inspectionId=getattr(data, "inspectionId", None),
                correlationId=getattr(data, "correlationId", None),
                levelName=getattr(data, "levelName", None),
                type=data.type,
                created_at=data.created_at,
                reviewStatus=data.reviewStatus,
            )

            rjct_lbls = await fetch_sumsub_applicant(data.applicantId)
            labels = (
                rjct_lbls.get("review", {})
                .get("reviewResult", {})
                .get("rejectLabels", [])
            )
            reject_labels_str = concat_reject_labels(labels)

            result_str = await evaluate_sumsub_overall(data.applicantId, data.levelName)
            await create_sumsub_applicant_from_crm_to_daman2025(
                session,
                created_like,
                rev_res=result_str,
                reject_labels=reject_labels_str,
                commit=True,
            )
            await session.commit()
            logger.info(
                "Applicant upserted successfully: %s",
                data.applicantId,
            )

            try:
                await sync_sumsub_user_reject_labels_by_applicant_id(
                    session, data.applicantId
                )
            except AppError as e:
                logger.error(f"Failed to sync SumSub reject labels: {e}")
            except Exception:
                logger.exception("Unexpected error during SumSub sync")

            try:
                step_statuses = await check_sumsub_applicant_steps(
                    session, data.applicantId
                )

                try:
                    await sync_sumsub_user_step_statuses_by_applicant_id(
                        session, data.applicantId
                    )
                except AppError as e:
                    logger.error(
                        "CRM steps sync (review) failed for applicant_id=%s: %s",
                        data.applicantId,
                        e,
                    )
                except Exception:
                    logger.exception(
                        "Unexpected error during CRM steps sync (review) for applicant_id=%s",
                        data.applicantId,
                    )

                logger.debug(f"SumSub steps updated for applicant {data.applicantId}")
                questionnaire_status = step_statuses.get("questionnaire")

                if (
                    str(questionnaire_status).upper() == "GREEN"
                ) and result_str.upper() == "GREEN":
                    await fetch_and_save_sumsub_questionnaire(data.applicantId, session)
                    await sync_user_sumsub_classification_by_applicant_id(
                        session, data.applicantId
                    )
                    await sync_user_pep_status_safe(session, data.applicantId)
                    await download_and_sync_applicant_documents_safe(session, data.applicantId)
                    await download_and_sync_tax_statement_safe(session, data.applicantId)
                    await sync_user_sumsub_applicant_dob_by_applicant_id(
                        session, data.applicantId
                    )
                    try:
                        await sync_user_sumsub_questionnaire_by_applicant_id(
                            session, data.applicantId
                        )
                        await sync_user_place_of_birth_by_applicant_id(session, data.applicantId)
                    except AppError as e:
                        logger.error(
                            "CRM questionnaire sync (review) skipped/failed for applicant_id=%s: %s",
                            data.applicantId,
                            e,
                        )
                    except Exception:
                        logger.exception(
                            "Unexpected error during CRM questionnaire sync (review) for applicant_id=%s",
                            data.applicantId,
                        )

            except AppError as e:
                logger.error(f"Failed to sync SumSub steps after review: {e}")
            except Exception:
                logger.exception("Unexpected error during SumSub steps sync")
        except SQLAlchemyError as e:
            await session.rollback()
            logger.exception("Database error during applicant review")
            raise

    # from DamanCRM or DamanCRM-WithoutOTP to Daman2025SelfieVersion or Daman2025 - No OTP with Selfie
    if (
        data.previousLevelName == SUMSUB_CRM_LEVELNAME
        or data.previousLevelName == SUMSUB_CRM_WITHOUT_OTP_LEVELNAME
    ) and (
        data.levelName == SUMSUB_DAMAN2025_SELFIE_VERSION_LEVELNAME
        or data.levelName == SUMSUB_DAMAN2025_SELFIE_NO_OTP_VERSION_LEVELNAME
    ):
        try:

            from types import SimpleNamespace

            created_like = SimpleNamespace(
                applicantId=data.applicantId,
                externalUserId=getattr(data, "externalUserId", None),
                clientId=getattr(data, "clientId", None),
                sandboxMode=getattr(data, "sandboxMode", None),
                inspectionId=getattr(data, "inspectionId", None),
                correlationId=getattr(data, "correlationId", None),
                levelName=getattr(data, "levelName", None),
                type=data.type,
                created_at=data.created_at,
                reviewStatus=data.reviewStatus,
            )

            rjct_lbls = await fetch_sumsub_applicant(data.applicantId)
            labels = (
                rjct_lbls.get("review", {})
                .get("reviewResult", {})
                .get("rejectLabels", [])
            )
            reject_labels_str = concat_reject_labels(labels)

            result_str = await evaluate_sumsub_overall(data.applicantId, data.levelName)
            await create_sumsub_applicant_from_crm_to_daman2025(
                session,
                created_like,
                rev_res=result_str,
                reject_labels=reject_labels_str,
                commit=True,
            )
            await session.commit()
            logger.info(
                "Applicant upserted successfully: %s",
                data.applicantId,
            )

            try:
                await sync_sumsub_user_reject_labels_by_applicant_id(
                    session, data.applicantId
                )
            except AppError as e:
                logger.error(f"Failed to sync SumSub reject labels: {e}")
            except Exception:
                logger.exception("Unexpected error during SumSub sync")

            try:
                step_statuses = await check_sumsub_applicant_selfie_version_steps(
                    session, data.applicantId
                )

                try:
                    await sync_sumsub_user_selfie_version_step_statuses_by_applicant_id(
                        session, data.applicantId
                    )
                except AppError as e:
                    logger.error(
                        "CRM steps sync (review) failed for applicant_id=%s: %s",
                        data.applicantId,
                        e,
                    )
                except Exception:
                    logger.exception(
                        "Unexpected error during CRM steps sync (review) for applicant_id=%s",
                        data.applicantId,
                    )

                logger.debug(f"SumSub steps updated for applicant {data.applicantId}")
                questionnaire_status = step_statuses.get("questionnaire")

                if (
                    str(questionnaire_status).upper() == "GREEN"
                ) and result_str.upper() == "GREEN":
                    await fetch_and_save_sumsub_questionnaire(data.applicantId, session)
                    await sync_user_sumsub_classification_by_applicant_id(
                        session, data.applicantId
                    )
                    await sync_user_pep_status_safe(session, data.applicantId)
                    await download_and_sync_applicant_documents_safe(session, data.applicantId)
                    await download_and_sync_tax_statement_safe(session, data.applicantId)
                    await sync_user_sumsub_applicant_dob_by_applicant_id(
                        session, data.applicantId
                    )
                    try:
                        await sync_user_sumsub_questionnaire_by_applicant_id(
                            session, data.applicantId
                        )
                        await sync_user_place_of_birth_by_applicant_id(session, data.applicantId)
                    except AppError as e:
                        logger.error(
                            "CRM questionnaire sync (review) skipped/failed for applicant_id=%s: %s",
                            data.applicantId,
                            e,
                        )
                    except Exception:
                        logger.exception(
                            "Unexpected error during CRM questionnaire sync (review) for applicant_id=%s",
                            data.applicantId,
                        )

            except AppError as e:
                logger.error(f"Failed to sync SumSub steps after review: {e}")
            except Exception:
                logger.exception("Unexpected error during SumSub steps sync")
        except SQLAlchemyError as e:
            await session.rollback()
            logger.exception("Database error during applicant review")
            raise

    # from Daman2025 or to Daman2025 - no otp to Daman2025SelfieVersion or Daman2025Selfieversion - No OTP with Selfie
    if (
        data.previousLevelName == SUMSUB_DAMAN2025_LEVELNAME
        or data.previousLevelName == SUMSUB_DAMAN2025_NO_OTP_LEVELNAME
    ) and (
        data.levelName == SUMSUB_DAMAN2025_SELFIE_VERSION_LEVELNAME
        or data.levelName == SUMSUB_DAMAN2025_SELFIE_NO_OTP_VERSION_LEVELNAME
    ):
        try:

            from types import SimpleNamespace

            created_like = SimpleNamespace(
                applicantId=data.applicantId,
                externalUserId=getattr(data, "externalUserId", None),
                clientId=getattr(data, "clientId", None),
                sandboxMode=getattr(data, "sandboxMode", None),
                inspectionId=getattr(data, "inspectionId", None),
                correlationId=getattr(data, "correlationId", None),
                levelName=getattr(data, "levelName", None),
                type=data.type,
                created_at=data.created_at,
                reviewStatus=data.reviewStatus,
            )

            rjct_lbls = await fetch_sumsub_applicant(data.applicantId)
            labels = (
                rjct_lbls.get("review", {})
                .get("reviewResult", {})
                .get("rejectLabels", [])
            )
            reject_labels_str = concat_reject_labels(labels)

            result_str = await evaluate_sumsub_overall(data.applicantId, data.levelName)
            await create_sumsub_applicant_from_crm_to_daman2025(
                session,
                created_like,
                rev_res=result_str,
                reject_labels=reject_labels_str,
                commit=True,
            )
            await session.commit()
            logger.info(
                "Applicant upserted successfully: %s",
                data.applicantId,
            )

            try:
                await sync_sumsub_user_reject_labels_by_applicant_id(
                    session, data.applicantId
                )
            except AppError as e:
                logger.error(f"Failed to sync SumSub reject labels: {e}")
            except Exception:
                logger.exception("Unexpected error during SumSub sync")

            try:
                step_statuses = await check_sumsub_applicant_selfie_version_steps(
                    session, data.applicantId
                )

                try:
                    await sync_sumsub_user_selfie_version_step_statuses_by_applicant_id(
                        session, data.applicantId
                    )
                except AppError as e:
                    logger.error(
                        "CRM steps sync (review) failed for applicant_id=%s: %s",
                        data.applicantId,
                        e,
                    )
                except Exception:
                    logger.exception(
                        "Unexpected error during CRM steps sync (review) for applicant_id=%s",
                        data.applicantId,
                    )

                logger.debug(f"SumSub steps updated for applicant {data.applicantId}")
                questionnaire_status = step_statuses.get("questionnaire")

                if (
                    str(questionnaire_status).upper() == "GREEN"
                ) and result_str.upper() == "GREEN":
                    await fetch_and_save_sumsub_questionnaire(data.applicantId, session)
                    await sync_user_sumsub_classification_by_applicant_id(
                        session, data.applicantId
                    )
                    await sync_user_pep_status_safe(session, data.applicantId)
                    await download_and_sync_applicant_documents_safe(session, data.applicantId)
                    await download_and_sync_tax_statement_safe(session, data.applicantId)
                    await sync_user_sumsub_applicant_dob_by_applicant_id(
                        session, data.applicantId
                    )
                    try:
                        await sync_user_sumsub_questionnaire_by_applicant_id(
                            session, data.applicantId
                        )
                        await sync_user_place_of_birth_by_applicant_id(session, data.applicantId)
                    except AppError as e:
                        logger.error(
                            "CRM questionnaire sync (review) skipped/failed for applicant_id=%s: %s",
                            data.applicantId,
                            e,
                        )
                    except Exception:
                        logger.exception(
                            "Unexpected error during CRM questionnaire sync (review) for applicant_id=%s",
                            data.applicantId,
                        )

            except AppError as e:
                logger.error(f"Failed to sync SumSub steps after review: {e}")
            except Exception:
                logger.exception("Unexpected error during SumSub steps sync")
        except SQLAlchemyError as e:
            await session.rollback()
            logger.exception("Database error during applicant review")
            raise
    
    # from SOWv2 to Daman2025SelfieVersion or Daman2025Selfieversion - No OTP with Selfie
    if (
        data.previousLevelName == SUMSUB_SOW_LEVELNAME
        or data.previousLevelName == SUMSUB_SOW_LEVELNAME
    ) and (
        data.levelName == SUMSUB_DAMAN2025_SELFIE_VERSION_LEVELNAME
        or data.levelName == SUMSUB_DAMAN2025_SELFIE_NO_OTP_VERSION_LEVELNAME
    ):
        try:

            from types import SimpleNamespace

            created_like = SimpleNamespace(
                applicantId=data.applicantId,
                externalUserId=getattr(data, "externalUserId", None),
                clientId=getattr(data, "clientId", None),
                sandboxMode=getattr(data, "sandboxMode", None),
                inspectionId=getattr(data, "inspectionId", None),
                correlationId=getattr(data, "correlationId", None),
                levelName=getattr(data, "levelName", None),
                type=data.type,
                created_at=data.created_at,
                reviewStatus=data.reviewStatus,
            )

            rjct_lbls = await fetch_sumsub_applicant(data.applicantId)
            labels = (
                rjct_lbls.get("review", {})
                .get("reviewResult", {})
                .get("rejectLabels", [])
            )
            reject_labels_str = concat_reject_labels(labels)

            result_str = await evaluate_sumsub_overall(data.applicantId, data.levelName)
            await create_sumsub_applicant_from_crm_to_daman2025(
                session,
                created_like,
                rev_res=result_str,
                reject_labels=reject_labels_str,
                commit=True,
            )
            await session.commit()
            logger.info(
                "Applicant upserted successfully: %s",
                data.applicantId,
            )

            try:
                await sync_sumsub_user_reject_labels_by_applicant_id(
                    session, data.applicantId
                )
            except AppError as e:
                logger.error(f"Failed to sync SumSub reject labels: {e}")
            except Exception:
                logger.exception("Unexpected error during SumSub sync")

            try:
                step_statuses = await check_sumsub_applicant_selfie_version_steps(
                    session, data.applicantId
                )

                try:
                    await sync_sumsub_user_selfie_version_step_statuses_by_applicant_id(
                        session, data.applicantId
                    )
                except AppError as e:
                    logger.error(
                        "CRM steps sync (review) failed for applicant_id=%s: %s",
                        data.applicantId,
                        e,
                    )
                except Exception:
                    logger.exception(
                        "Unexpected error during CRM steps sync (review) for applicant_id=%s",
                        data.applicantId,
                    )

                logger.debug(f"SumSub steps updated for applicant {data.applicantId}")
                questionnaire_status = step_statuses.get("questionnaire")

                if (
                    str(questionnaire_status).upper() == "GREEN"
                ) and result_str.upper() == "GREEN":
                    await fetch_and_save_sumsub_questionnaire(data.applicantId, session)
                    await sync_user_sumsub_classification_by_applicant_id(
                        session, data.applicantId
                    )
                    await sync_user_pep_status_safe(session, data.applicantId)
                    await download_and_sync_applicant_documents_safe(session, data.applicantId)
                    await download_and_sync_tax_statement_safe(session, data.applicantId)
                    await sync_user_sumsub_applicant_dob_by_applicant_id(
                        session, data.applicantId
                    )
                    try:
                        await sync_user_sumsub_questionnaire_by_applicant_id(
                            session, data.applicantId
                        )
                        await sync_user_place_of_birth_by_applicant_id(session, data.applicantId)
                    except AppError as e:
                        logger.error(
                            "CRM questionnaire sync (review) skipped/failed for applicant_id=%s: %s",
                            data.applicantId,
                            e,
                        )
                    except Exception:
                        logger.exception(
                            "Unexpected error during CRM questionnaire sync (review) for applicant_id=%s",
                            data.applicantId,
                        )

            except AppError as e:
                logger.error(f"Failed to sync SumSub steps after review: {e}")
            except Exception:
                logger.exception("Unexpected error during SumSub steps sync")
        except SQLAlchemyError as e:
            await session.rollback()
            logger.exception("Database error during applicant review")
            raise

async def fetch_sumsub_applicant(applicant_id: str) -> dict:
    path = SUMSUB_APPLICANT_RESOURCES_PATH.format(applicant_id=applicant_id)
    url = f"{sumsub_base_url.get()}{path}"

    token = sumsub_token.get()
    secret = sumsub_secret.get()
    ts = str(int(time.time()))
    sig = hmac.new(
        secret.encode(), (ts + "GET" + path).encode(), hashlib.sha256
    ).hexdigest()

    headers = {
        X_APP_TOKEN_HDR: token,
        X_APP_ACCESS_TS_HDR: ts,
        X_APP_ACCESS_SIG_HDR: sig,
    }
    async with httpx.AsyncClient() as client:
        resp = await client.get(url, headers=headers, timeout=SUMSUB_TIMEOUT)
    if resp.status_code != 200:
        raise AppError(
            f"Sumsub returned {resp.status_code}: {resp.text}", resp.status_code
        )
    return resp.json()


async def evaluate_sumsub_overall(applicant_id: str, levelname: str) -> str:

    allow_phone_exception = False

    if levelname == SUMSUB_CRM_WITHOUT_OTP_LEVELNAME:
        allow_phone_exception = True

    if levelname == SUMSUB_DAMAN2025_NO_OTP_LEVELNAME:
        allow_phone_exception = True

    if levelname == SUMSUB_DAMAN2025_SELFIE_NO_OTP_VERSION_LEVELNAME:
        allow_phone_exception = True

    try:
        token = sumsub_token.get()
        secret = sumsub_secret.get()

        path = REQUIRED_DOCS_STATUS_PATH.format(applicant_id=applicant_id)
        url = f"{sumsub_base_url.get()}{path}"


        ts = str(int(time.time()))
        sig = hmac.new(
            secret.encode(), (ts + "GET" + path).encode(), hashlib.sha256
        ).hexdigest()

        headers = {
            X_APP_TOKEN_HDR: token,
            X_APP_ACCESS_TS_HDR: ts,
            X_APP_ACCESS_SIG_HDR: sig,
        }

        async with httpx.AsyncClient(timeout=SUMSUB_TIMEOUT) as client:
            resp = await client.get(url, headers=headers)

        if resp.status_code != 200:
            logger.error(f"SumSub API error {resp.status_code}: {resp.text}")
            raise AppError(f"Sumsub returned {resp.status_code}", resp.status_code)

        data = resp.json()

        for step in STEP_COLUMN_MAP.keys():
            step_data = dict(data.get(step) or {})
            ans = step_data.get("reviewResult", {}).get("reviewAnswer")

            if ans not in ("GREEN", "RED"):
                ans = "PENDING"

            if allow_phone_exception and step == "PHONE_VERIFICATION":
                continue
            if ans != "GREEN":
                return "RED"

        return "GREEN"

    except httpx.RequestError:
        logger.exception("HTTP error calling Sumsub")
        raise AppError("Unable to reach Sumsub API", 502)


async def reset_sumsub_applicant(
    session: AsyncSession,
    applicantId: str,
    levelname: str,
    externalUserId: str,
    clientId: str,
    sandboxMode: str,
    inspectionId: str,
    correlationId: str,
    type: str,
    created_at: str,
    reviewStatus: str,
) -> str:

    if (
        levelname == SUMSUB_DAMAN2025_LEVELNAME
        or levelname == SUMSUB_DAMAN2025_NO_OTP_LEVELNAME
    ):

        try:

            from types import SimpleNamespace

            created_like = SimpleNamespace(
                applicantId=applicantId,
                externalUserId=externalUserId,
                clientId=clientId,
                sandboxMode=sandboxMode,
                inspectionId=inspectionId,
                correlationId=correlationId,
                levelName=levelname,
                type=type,
                created_at=created_at,
                reviewStatus=reviewStatus,
            )

            rjct_lbls = await fetch_sumsub_applicant(applicantId)
            labels = (
                rjct_lbls.get("review", {})
                .get("reviewResult", {})
                .get("rejectLabels", [])
            )
            reject_labels_str = concat_reject_labels(labels)

            result_str = await evaluate_sumsub_overall(applicantId, levelname)
            await create_sumsub_applicant_from_crm_to_daman2025(
                session,
                created_like,
                rev_res=result_str,
                reject_labels=reject_labels_str,
                commit=True,
            )
            await session.commit()
            await change_applicant_reset_state(session, True, applicantId)
            logger.info(
                "Applicant upserted successfully: %s",
                applicantId,
            )

            try:
                await sync_sumsub_user_reject_labels_by_applicant_id(
                    session, applicantId
                )
            except AppError as e:
                logger.error(f"Failed to sync SumSub reject labels: {e}")
            except Exception:
                logger.exception("Unexpected error during SumSub sync")

            try:
                step_statuses = await check_sumsub_applicant_steps(session, applicantId)

                try:
                    await sync_sumsub_user_step_statuses_by_applicant_id(
                        session, applicantId
                    )
                except AppError as e:
                    logger.error(
                        "CRM steps sync (review) failed for applicant_id=%s: %s",
                        applicantId,
                        e,
                    )
                except Exception:
                    logger.exception(
                        "Unexpected error during CRM steps sync (review) for applicant_id=%s",
                        applicantId,
                    )

                logger.debug(f"SumSub steps updated for applicant {applicantId}")
                questionnaire_status = step_statuses.get("questionnaire")

                if (
                    str(questionnaire_status).upper() == "GREEN"
                ) and result_str.upper() == "GREEN":
                    await fetch_and_save_sumsub_questionnaire(applicantId, session)
                    await sync_user_sumsub_classification_by_applicant_id(
                        session, applicantId
                    )
                    await sync_user_pep_status_safe(session, applicantId)
                    await download_and_sync_applicant_documents_safe(session, applicantId)
                    await download_and_sync_tax_statement_safe(session, applicantId)
                    await sync_user_sumsub_applicant_dob_by_applicant_id(
                        session, applicantId
                    )
                    try:
                        await sync_user_sumsub_questionnaire_by_applicant_id(
                            session, applicantId
                        )
                    except AppError as e:
                        logger.error(
                            "CRM questionnaire sync (review) skipped/failed for applicant_id=%s: %s",
                            applicantId,
                            e,
                        )
                    except Exception:
                        logger.exception(
                            "Unexpected error during CRM questionnaire sync (review) for applicant_id=%s",
                            applicantId,
                        )

            except AppError as e:
                logger.error(f"Failed to sync SumSub steps after review: {e}")
            except Exception:
                logger.exception("Unexpected error during SumSub steps sync")
        except SQLAlchemyError as e:
            await session.rollback()
            logger.exception("Database error during applicant review")
            raise

    if (
        levelname == SUMSUB_DAMAN2025_SELFIE_VERSION_LEVELNAME
        or levelname == SUMSUB_DAMAN2025_SELFIE_NO_OTP_VERSION_LEVELNAME
    ):
        try:

            from types import SimpleNamespace

            created_like = SimpleNamespace(
                applicantId=applicantId,
                externalUserId=externalUserId,
                clientId=clientId,
                sandboxMode=sandboxMode,
                inspectionId=inspectionId,
                correlationId=correlationId,
                levelName=levelname,
                type=type,
                created_at=created_at,
                reviewStatus=reviewStatus,
            )

            rjct_lbls = await fetch_sumsub_applicant(applicantId)
            labels = (
                rjct_lbls.get("review", {})
                .get("reviewResult", {})
                .get("rejectLabels", [])
            )
            reject_labels_str = concat_reject_labels(labels)

            result_str = await evaluate_sumsub_overall(applicantId, levelname)
            await create_sumsub_applicant_from_crm_to_daman2025(
                session,
                created_like,
                rev_res=result_str,
                reject_labels=reject_labels_str,
                commit=True,
            )
            await session.commit()
            await change_applicant_reset_state(session, True, applicantId)
            logger.info(
                "Applicant upserted successfully: %s",
                applicantId,
            )

            try:
                await sync_sumsub_user_reject_labels_by_applicant_id(
                    session, applicantId
                )
            except AppError as e:
                logger.error(f"Failed to sync SumSub reject labels: {e}")
            except Exception:
                logger.exception("Unexpected error during SumSub sync")

            try:
                step_statuses = await check_sumsub_applicant_selfie_version_steps(
                    session, applicantId
                )

                try:
                    await sync_sumsub_user_selfie_version_step_statuses_by_applicant_id(
                        session, applicantId
                    )
                except AppError as e:
                    logger.error(
                        "CRM steps sync (review) failed for applicant_id=%s: %s",
                        applicantId,
                        e,
                    )
                except Exception:
                    logger.exception(
                        "Unexpected error during CRM steps sync (review) for applicant_id=%s",
                        applicantId,
                    )

                logger.debug(f"SumSub steps updated for applicant {applicantId}")
                questionnaire_status = step_statuses.get("questionnaire")

                if (
                    str(questionnaire_status).upper() == "GREEN"
                ) and result_str.upper() == "GREEN":
                    await fetch_and_save_sumsub_questionnaire(applicantId, session)
                    await sync_user_sumsub_classification_by_applicant_id(
                        session, applicantId
                    )
                    await sync_user_pep_status_safe(session, applicantId)
                    await download_and_sync_applicant_documents_safe(session, applicantId)
                    await download_and_sync_tax_statement_safe(session, applicantId)
                    await sync_user_sumsub_applicant_dob_by_applicant_id(
                        session, applicantId
                    )
                    try:
                        await sync_user_sumsub_questionnaire_by_applicant_id(
                            session, applicantId
                        )
                    except AppError as e:
                        logger.error(
                            "CRM questionnaire sync (review) skipped/failed for applicant_id=%s: %s",
                            applicantId,
                            e,
                        )
                    except Exception:
                        logger.exception(
                            "Unexpected error during CRM questionnaire sync (review) for applicant_id=%s",
                            applicantId,
                        )

            except AppError as e:
                logger.error(f"Failed to sync SumSub steps after review: {e}")
            except Exception:
                logger.exception("Unexpected error during SumSub steps sync")
        except SQLAlchemyError as e:
            await session.rollback()
            logger.exception("Database error during applicant review")
            raise


async def change_applicant_reset_state(
    session: AsyncSession, in_reset: bool, applicant_id: str
) -> str:

    try:
        stmt = text("sumsub_applicants/update_sumsub_applicant_reset_state.sql")
        stmt = text(load_sql("sumsub_applicants/update_sumsub_applicant_reset_state.sql"))
        await session.execute(
            stmt,
            {
                "in_reset": 1 if in_reset else 0,
                "applicant_id": applicant_id,
            },
        )
        await session.commit()
        logger.info(f"Applicant reset state changed to {in_reset} for {applicant_id}")
    except SQLAlchemyError:
        await session.rollback()
        logger.exception("Database error during applicant reset state change")
        raise


async def get_applicant_reset_state(session: AsyncSession, applicant_id: str) -> bool:
    try:
        stmt = text(
            """
            SELECT is_in_reset
            FROM sumsub_applicants
            WHERE applicant_id = :applicant_id
            """
        )
        result = await session.execute(stmt, {"applicant_id": applicant_id})
        row = result.fetchone()

        if not row:
            logger.warning(f"Applicant {applicant_id} not found")
            return False

        is_in_reset = bool(row[0])
        logger.info(f"Applicant {applicant_id} reset state: {is_in_reset}")
        return is_in_reset

    except SQLAlchemyError:
        logger.exception(f"Database error getting reset state for {applicant_id}")
        raise
