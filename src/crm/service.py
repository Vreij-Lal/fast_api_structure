from __future__ import annotations
from pathlib import Path
from typing import Any, Dict, List, Sequence, Optional
import base64
import mimetypes
import httpx
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from src.app.sumsub_context import sumsub_token, sumsub_secret, sumsub_base_url
from src.logger import logger
from src.crm.models import CrmUserSync
from src.app.config import settings
from src.database.core import load_sql
from src.utils.exceptions import AppError
from src.app.constants import (
    FX_BACK_OFFICE_REST_API_BASE_URL,
    FX_BACK_OFFICE_SUBMIT_APPLICATION_ENDPOINT,
    FX_BACK_OFFICE_API_VERSION,
    NOT_APPLICABLE,
    FX_BACK_OFFICE_UPDATE_USER_ENDPOINT,
    FX_BACK_OFFICE_SUBMIT_DOCUMENT_ENDPOINT,
    CRM_SOW_LEVEL_DOC_ID,
    SUMSUB_TIMEOUT,
)

from src.sql.constants.sumsub_applicants_constants import (
    COL_EXTERNAL_USER_ID,
    COL_PHONE_VERIFICATION_STATUS,
    COL_QUESTIONNAIRE_STATUS,
    COL_IDENTITY_VERIFICATION_STATUS,
    COL_PROOF_OF_RESIDENCE_STATUS,
    COL_REVIEW_RESULT,
    COL_SELFIE_STATUS,
)


CRM_URL = (
    f"{FX_BACK_OFFICE_REST_API_BASE_URL}"
    f"{FX_BACK_OFFICE_SUBMIT_APPLICATION_ENDPOINT}"
)

CRM_URL_DOCS = (
    f"{FX_BACK_OFFICE_REST_API_BASE_URL}" f"{FX_BACK_OFFICE_SUBMIT_DOCUMENT_ENDPOINT}"
)
CRM_TOKEN = settings.fx_back_office_token
TIMEOUT = 10.0

ALLOWED_TYPES = {"text", "checkbox", "country", "date"}

SQL_FETCH = load_sql("sumsub_questionnaire/fetch_sumsub_questionnaire.sql")
SQL_FETCH_LATEST_PEP = load_sql("sumsub_questionnaire/fetch_latest_pep_by_applicant_id.sql")
SQL_UPDATE = load_sql("sumsub_questionnaire/mark_sumsub_questionnaire_synced.sql")

SQL_FETCH_REJECTION = load_sql(
    "sumsub_applicants/fetch_sumsub_applicant_rejection_reason.sql"
)

SQL_FETCH_REJECTION_BY_APPLICANT_ID = load_sql(
    "sumsub_applicants/fetch_sumsub_applicant_rejection_reason_by_applicant_id.sql"
)

SQL_FETCH_STEPS = load_sql("sumsub_applicants/fetch_sumsub_applicant_step_statuses.sql")

SQL_FETCH_SELFIE_VERSION_STEPS = load_sql(
    "sumsub_applicants/fetch_sumsub_applicant_selfie_version_step_statuses.sql"
)

SQL_FETCH_STEPS_BY_APPLICANT_ID = load_sql(
    "sumsub_applicants/fetch_sumsub_applicant_step_statuses_by_applicant_id.sql"
)

SQL_FETCH_STEPS_SELFIE_VERSION_BY_APPLICANT_ID = load_sql(
    "sumsub_applicants/fetch_sumsub_applicant_selfie_version_step_statuses_by_applicant_id.sql"
)
SQL_FETCH_APPLICANT_PK_BY_APPLICANT_ID = load_sql(
    "sumsub_applicants/fetch_sumsub_applicant_pk_by_applicant_id.sql"
)

TRUE_ANSWER_SET = {"true", "t", "yes", "y", "1", "on", "checked"}
FALSE_ANSWER_SET = {"false", "f", "no", "n", "0", "off", "unchecked"}


def _to_bool_for_answer_checkbox(raw: Any) -> bool:
    if raw is None:
        return False
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, (int, float)):
        return raw != 0
    s = str(raw).strip().lower()
    if s in TRUE_ANSWER_SET:
        return True
    if s in FALSE_ANSWER_SET:
        return False
    return False


def answer(
    question: str, raw: Any, *, typ: str = "text", chk: bool = False
) -> Dict[str, Any]:
    typ = "checkbox" if chk else typ
    if typ not in ALLOWED_TYPES:
        raise ValueError(f"type {typ} not allowed")

    if chk:
        value = "true" if _to_bool_for_answer_checkbox(raw) else "false"
    else:
        value = "" if raw is None else str(raw)

    return {"question": question, "answer": {"type": typ, "value": value}}


async def post_to_crm_questionnaire(body: dict[str, Any]) -> None:
    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        response = await client.post(
            CRM_URL,
            params={"version": FX_BACK_OFFICE_API_VERSION},
            headers={"Authorization": f"Bearer {CRM_TOKEN}"},
            json=body,
        )

    if response.status_code not in (200, 201):
        logger.error(
            "CRM responded %s – raw body below\n%s",
            response.status_code,
            response.text,
        )
        raise AppError(
            f"CRM sync rejected. Raw body: {response.text}",
            502,
            safe_to_show=True,
        )


async def sync_user_sumsub_questionnaire(
    session: AsyncSession, dto: CrmUserSync
) -> str:
    q_pk: int = dto.id
    logger.debug("Sync attempt for questionnaire.id=%s", q_pk)

    try:
        row = (await session.execute(text(SQL_FETCH), {"id": q_pk})).mappings().first()
    except SQLAlchemyError:
        logger.exception("Database read error")
        raise AppError("Database error.", 500)

    if not row:
        raise AppError("No Sumsub questionnaire for this user.", 404)

    try:
        if _to_bool_for_checkbox(row.get("crm_sync")):
            return "already"
    except ValueError as e:
        logger.exception("crm_sync parse error for questionnaire.id=%s: %s", q_pk, e)
        raise AppError("Internal boolean parse error (crm_sync).", 500)

    if (
        str(row.get("review_result", "")).lower() != "green"
        or str(row.get("questionnaire_status", "")).lower() != "green"
    ):
        raise AppError("User is not fully verified in Sumsub.", 400)

    has_suitability_assessment = (
        row.get("fx_cfd_knowledge_level") is not None
        and row.get("cfd_trade_frequency") is not None
        and row.get("occupation_finance_background") is not None
    )

    if not has_suitability_assessment:
        logger.warning(
            "Questionnaire %s: Suitability Assessment incomplete. "
            "fx_cfd_knowledge_level=%s, cfd_trade_frequency=%s, occupation_finance_background=%s. "
            "Skipping entire Suitability Assessment section in sync.",
            q_pk,
            row.get("fx_cfd_knowledge_level"),
            row.get("cfd_trade_frequency"),
            row.get("occupation_finance_background")
        )

    answers: List[Dict[str, Any]] = [
        answer("residential_address", row.get("residential_address")),
        answer("politically_exposed_person", row.get("pep_status"), chk=True),
        answer("employment_status", row.get("employment_status")),
        answer("industry", row.get("industry")),
        answer("gross_annual_income", row.get("gross_annual_income")),
        answer("net_asset_value", row.get("net_asset_value")),
        answer("expected_investment", row.get("expected_investment")),
        answer("source_of_wealth", row.get("source_of_wealth")),
        answer(
            "sufficient_knowledge_and_experience_in_FX_and_CFDs",
            row.get("fx_knowledge"),
            chk=True,
        ),
        answer("assets_over_1.1_million", row.get("net_assets_over_1_1m"), chk=True),
        answer(
            "approved_or_acredited_by_financial_authority",
            row.get("accredited"),
            chk=True,
        ),
        answer(
            "employee_at_financial_institution",
            row.get("employee_of_licensed_body"),
            chk=True,
        ),
        answer(
            "classified_as_profesional_investor",
            row.get("classified_professional"),
            chk=True,
        ),
        answer(
            "classified_as_ordinary_client", row.get("classified_ordinary"), chk=True
        ),
    ]

    if has_suitability_assessment:
        answers.extend([
            answer(
                "knowledge_experience_cfds_trading",
                row.get("fx_cfd_knowledge_level")
            ),
            answer(
                "cfd_transaction_frequency_past_three_years",
                row.get("cfd_trade_frequency")
            ),
            answer(
                "occupation_educational_background_financial_products",
                row.get("occupation_finance_background")
            ),
            answer(
                "cfd_products_suitable",
                row.get("cfd_appropriate"),
                chk=True
            ),
            answer(
                "cfd_products_not_suitable",
                row.get("cfd_inappropriate"),
                chk=True
            ),
        ])

    answers.extend([
        answer("us_resident_or_citizen", row.get("us_taxpayer"), chk=True),
        answer("tin", row.get("us_tin")),
        answer("tax_residency", row.get("other_country_tax"), chk=True),
        answer("country_of_tax_residency", row.get("country_of_tax_residency")),
        answer("other_country_tax_number", row.get("other_country_tax_number")),
        answer("hold_other_nationalities", row.get("hold_other_nationalities"), chk=True),
        answer("other_nationality", row.get("other_nationality")),
        answer("hold_additional_nationalities", row.get("hold_additional_nationalities"), chk=True),
        answer("additional_nationality", row.get("additional_nationality")),
        answer("us_tin_fatca", row.get("us_tin_fatca")),
        answer("holds_tax_residency", row.get("holds_tax_residency"), chk=True),
        answer("country_of_tax_residency_primary", row.get("country_of_tax_residency_primary")),
        answer("has_tin", row.get("has_tin"), chk=True),
        answer("no_tin_reason", row.get("no_tin_reason")),
        answer("no_tin_explanation", row.get("no_tin_explanation")),
        answer("has_other_tax_country", row.get("has_other_tax_country"), chk=True),
        answer("has_tin_other_country", row.get("has_tin_other_country"), chk=True),
        answer("other_country_tin", row.get("other_country_tin")),
        answer("no_tin_other_reason", row.get("no_tin_other_reason")),
        answer("no_tin_other_explanation", row.get("no_tin_other_explanation")),
        answer("tax_residency_declaration_agree", row.get("tax_residency_declaration_agree"), chk=True),
        answer("account_currency", row.get("account_currency")),
        answer("client_declaration", row.get("client_declaration_agree"), chk=True),
        answer("place_of_birth", row.get("place_of_birth")),
    ])

    ext_uid: str = row.get("external_user_id") or ""
    try:
        crm_user_int = int(ext_uid.split(":")[-1])
    except ValueError:
        raise AppError("Malformed external_user_id.", 500)

    config_id_val = None
    
    if has_suitability_assessment:
        config_id_val = 56
        body = {
        "user": crm_user_int,
        "configId": config_id_val,
        "sections": [{"title": "Sumsub Questionnaire With Suitability", "answers": answers}],
    }
    else:
        config_id_val = 50
        body = {
            "user": crm_user_int,
            "configId": config_id_val,
            "sections": [{"title": "Sumsub Questionnaire", "answers": answers}],
        }

    await post_to_crm_questionnaire(body)

    try:
        await session.execute(text(SQL_UPDATE), {"id": q_pk})
        await session.commit()
    except SQLAlchemyError:
        await session.rollback()
        logger.exception("DB update error")
        raise AppError("Database error.", 500)

    logger.info("User %s synced to CRM", q_pk)
    return "new"


async def post_to_crm_update_user(body: dict[str, Any]) -> None:
    url = f"{FX_BACK_OFFICE_REST_API_BASE_URL}{FX_BACK_OFFICE_UPDATE_USER_ENDPOINT}"
    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        response = await client.post(
            url,
            params={"version": FX_BACK_OFFICE_API_VERSION},
            headers={"Authorization": f"Bearer {CRM_TOKEN}"},
            json=body,
        )

    if response.status_code not in (200, 201):
        logger.error(
            "CRM responded %s – raw body below\n%s",
            response.status_code,
            response.text,
        )
        raise AppError(
            f"CRM sync rejected. Raw body: {response.text}",
            502,
            safe_to_show=True,
        )


async def sync_sumsub_user_reject_labels(
    session: AsyncSession, dto: CrmUserSync
) -> str:
    a_pk: int = dto.id
    logger.debug("Sync attempt for applicants.id=%s (rejection reason)", a_pk)

    try:
        row = (
            (await session.execute(text(SQL_FETCH_REJECTION), {"id": a_pk}))
            .mappings()
            .first()
        )
    except SQLAlchemyError:
        logger.exception("Database read error")
        raise AppError("Database error.", 500)

    if not row:
        raise AppError("No Sumsub applicant found for this user.", 404)

    review_result = (row.get("review_result") or "").strip().lower()
    if review_result != "red":
        raise AppError("User is not rejected in Sumsub.", 400)

    rejection_text = (row.get("reject_labels") or NOT_APPLICABLE).strip()

    ext_uid: str = row.get("external_user_id") or ""
    try:
        crm_user_int = int(ext_uid.split(":")[-1])
    except ValueError:
        raise AppError("Malformed external_user_id.", 500)

    body = {
        "user": crm_user_int,
        "customFields": {  # <-- correct casing
            "custom_sumsub_reject_label": rejection_text,
        },
    }

    logger.debug("CRM /rest/users/update BODY = %s", body)
    await post_to_crm_update_user(body)

    logger.info("User %s rejection reason synced to CRM custom field", a_pk)
    return "new"


async def sync_sumsub_user_reject_labels_by_applicant_id(
    session: AsyncSession, applicant_id: str
) -> str:
    logger.debug("Sync attempt for applicants.id=%s (rejection reason)", applicant_id)

    try:
        row = (
            (
                await session.execute(
                    text(SQL_FETCH_REJECTION_BY_APPLICANT_ID),
                    {"applicant_id": applicant_id},
                )
            )
            .mappings()
            .first()
        )
    except SQLAlchemyError:
        logger.exception("Database read error")
        raise AppError("Database error.", 500)

    if not row:
        raise AppError("No Sumsub applicant found for this user.", 404)

    rejection_text = (row.get("reject_labels") or NOT_APPLICABLE).strip()

    ext_uid: str = row.get("external_user_id") or ""
    try:
        crm_user_int = int(ext_uid.split(":")[-1])
    except ValueError:
        raise AppError("Malformed external_user_id.", 500)

    body = {
        "user": crm_user_int,
        "customFields": {
            "custom_sumsub_reject_label": rejection_text,
        },
    }

    logger.debug("CRM /rest/users/update BODY = %s", body)
    await post_to_crm_update_user(body)

    logger.info("User %s rejection reason synced to CRM custom field", applicant_id)
    return "new"


async def sync_sumsub_user_reject_labels_by_applicant_id_bulk(
    session: AsyncSession,
    applicant_ids: Sequence[str],
    *,
    commit: bool = True,
) -> Dict[str, int]:
    unique = []
    seen = set()
    for aid in applicant_ids or []:
        aid = (aid or "").strip()
        if aid and aid not in seen:
            unique.append(aid)
            seen.add(aid)

    if not unique:
        logger.info("CRM bulk sync: nothing to do.")
        return {"synced": 0, "failed": 0}

    synced = 0
    failed = 0
    logger.info("CRM bulk sync: starting for %d applicants.", len(unique))

    for aid in unique:
        try:
            async with session.begin_nested():
                await sync_sumsub_user_reject_labels_by_applicant_id(session, aid)
            synced += 1
        except AppError as e:
            failed += 1
            logger.error("CRM bulk sync failed for %s: %s", aid, e)
        except Exception:
            failed += 1
            logger.exception("CRM bulk sync unexpected error for %s", aid)

    try:
        if commit:
            await session.commit()
        else:
            await session.flush()
    except Exception:
        await session.rollback()
        logger.exception("CRM bulk sync final commit failed")
        raise

    logger.info("CRM bulk sync: %d synced, %d failed.", synced, failed)
    return {"synced": synced, "failed": failed}


async def sync_sumsub_user_step_statuses(
    session: AsyncSession, dto: CrmUserSync
) -> str:
    a_pk: int = dto.id
    logger.debug("CRM sync (steps) attempt for applicants.id=%s", a_pk)

    try:
        row = (
            (await session.execute(text(SQL_FETCH_STEPS), {"id": a_pk}))
            .mappings()
            .first()
        )
    except SQLAlchemyError:
        logger.exception("Database read error")
        raise AppError("Database error.", 500)

    if not row:
        raise AppError("No Sumsub applicant found for this user.", 404)

    ext_uid: str = row.get(COL_EXTERNAL_USER_ID) or ""
    try:
        crm_user_int = int(ext_uid.split(":")[-1])
    except ValueError:
        raise AppError("Malformed external_user_id.", 500)

    def norm(val: object) -> str:
        v = (val or "").strip().upper()
        return v if v in {"GREEN", "RED", "PENDING"} else ("PENDING" if not v else v)

    body = {
        "user": crm_user_int,
        "customFields": {
            "custom_sumsub_phone_verification": norm(
                row.get(COL_PHONE_VERIFICATION_STATUS)
            ),
            "custom_sumsub_questionnaire": norm(row.get(COL_QUESTIONNAIRE_STATUS)),
            "custom_sumsub_identity_verification": norm(
                row.get(COL_IDENTITY_VERIFICATION_STATUS)
            ),
            "custom_sumsub_proof_of_residence": norm(
                row.get(COL_PROOF_OF_RESIDENCE_STATUS)
            ),
            "custom_sumsub_review_result": norm(row.get(COL_REVIEW_RESULT)),
        },
    }

    logger.info("CRM sync (steps) -> user=%s", crm_user_int)

    try:
        await post_to_crm_update_user(body)
    except Exception:
        logger.exception("CRM sync (steps) failed for applicants.id=%s", a_pk)
        raise AppError("CRM sync error.", 502)

    return "ok"


async def sync_sumsub_user_step_statuses_by_applicant_id(
    session: AsyncSession, applicant_id: str
) -> str:
    try:
        row = (
            (
                await session.execute(
                    text(SQL_FETCH_STEPS_BY_APPLICANT_ID),
                    {"applicant_id": applicant_id},
                )
            )
            .mappings()
            .first()
        )
    except SQLAlchemyError:
        logger.exception("Database read error")
        raise AppError("Database error.", 500)

    if not row:
        raise AppError("No Sumsub applicant found for this user.", 404)

    ext_uid: str = row.get(COL_EXTERNAL_USER_ID) or ""
    try:
        crm_user_int = int(ext_uid.split(":")[-1])
    except ValueError:
        raise AppError("Malformed external_user_id.", 500)

    def norm(val: object) -> str:
        v = (val or "").strip().upper()
        return v if v in {"GREEN", "RED", "PENDING"} else ("PENDING" if not v else v)

    body = {
        "user": crm_user_int,
        "customFields": {
            "custom_sumsub_phone_verification": norm(
                row.get(COL_PHONE_VERIFICATION_STATUS)
            ),
            "custom_sumsub_questionnaire": norm(row.get(COL_QUESTIONNAIRE_STATUS)),
            "custom_sumsub_identity_verification": norm(
                row.get(COL_IDENTITY_VERIFICATION_STATUS)
            ),
            "custom_sumsub_proof_of_residence": norm(
                row.get(COL_PROOF_OF_RESIDENCE_STATUS)
            ),
            "custom_sumsub_review_result": norm(row.get(COL_REVIEW_RESULT)),
        },
    }

    logger.info("CRM sync (steps) by applicant_id -> user=%s", crm_user_int)

    try:
        await post_to_crm_update_user(body)
    except Exception:
        logger.exception(
            "CRM sync (steps) failed for applicant_id=%s",
            applicant_id,
        )
        raise AppError("CRM sync error.", 502)

    return "ok"


async def sync_sumsub_user_step_statuses_by_applicant_id_bulk(
    session: AsyncSession,
    applicant_ids: Sequence[str | int],
    *,
    commit: bool = True,
) -> Dict[str, int]:

    unique = [str(aid) for aid in dict.fromkeys(applicant_ids) if str(aid).strip()]
    if not unique:
        logger.info("CRM steps bulk sync: nothing to do.")
        return {"synced": 0, "failed": 0}

    synced = 0
    failed = 0
    logger.info("CRM steps bulk sync: starting for %d applicants.", len(unique))

    for aid in unique:
        try:
            async with session.begin_nested():
                await sync_sumsub_user_step_statuses_by_applicant_id(session, aid)
            synced += 1
        except AppError:
            failed += 1
            logger.exception("CRM steps bulk sync app error for %s", aid)
        except Exception:
            failed += 1
            logger.exception("CRM steps bulk sync unexpected error for %s", aid)

    try:
        if commit:
            await session.commit()
        else:
            await session.flush()
    except Exception:
        await session.rollback()
        logger.exception("CRM steps bulk sync final commit failed")
        raise

    logger.info("CRM steps bulk sync: %d synced, %d failed.", synced, failed)
    return {"synced": synced, "failed": failed}


"""
async def sync_user_sumsub_questionnaire_by_applicant_id(
    session: AsyncSession, applicant_id: str
) -> str:
    aid = (applicant_id or "").strip()
    if not aid:
        raise AppError("Missing applicant_id.", 400)

    try:
        row = (
            (
                await session.execute(
                    text(SQL_FETCH_APPLICANT_PK_BY_APPLICANT_ID),
                    {"applicant_id": aid},
                )
            )
            .mappings()
            .first()
        )
    except SQLAlchemyError:
        logger.exception("Database read error resolving applicant_id=%s", aid)
        raise AppError("Database error.", 500)

    if not row or not row.get("id"):
        raise AppError("No Sumsub applicant found for this user.", 404)

    dto = CrmUserSync(id=int(row["id"]))
    logger.debug("Questionnaire sync via PK id=%s (applicant_id=%s)", dto.id, aid)
    return await sync_user_sumsub_questionnaire(session, dto)
"""


async def sync_user_sumsub_questionnaire_by_applicant_id(
    session: AsyncSession, applicant_id: str
) -> str:
    aid = (applicant_id or "").strip()
    if not aid:
        raise AppError("Missing applicant_id.", 400)

    try:
        rows = (
            (
                await session.execute(
                    text(
                        """
                        SELECT q.id
                        FROM sumsub_questionnaire q
                        JOIN sumsub_applicants a ON q.applicant_id = a.applicant_id
                        WHERE a.applicant_id = :applicant_id
                          AND a.is_active = 1
                          AND q.is_active = 1
                          AND (q.crm_sync = 0 OR q.crm_sync IS NULL)
                        ORDER BY q.created_at ASC
                        """
                    ),
                    {"applicant_id": aid},
                )
            )
            .mappings()
            .all()
        )
    except SQLAlchemyError:
        logger.exception("Database read error resolving applicant_id=%s", aid)
        raise AppError("Database error.", 500)

    if not rows:
        logger.info("No unsynced questionnaires found for applicant_id=%s", aid)
        return "already"

    synced_count = 0
    for row in rows:
        questionnaire_id = int(row["id"])
        dto = CrmUserSync(id=questionnaire_id)
        logger.debug(
            "Questionnaire sync via PK id=%s (applicant_id=%s)", questionnaire_id, aid
        )

        try:
            result = await sync_user_sumsub_questionnaire(session, dto)
            if result == "new":
                synced_count += 1
        except Exception as e:
            logger.error("Failed to sync questionnaire id=%s: %s", questionnaire_id, e)
            continue

    logger.info("Synced %s questionnaire(s) for applicant_id=%s", synced_count, aid)
    return "new" if synced_count > 0 else "already"


async def sync_user_sumsub_questionnaire_by_applicant_id_bulk(
    session: AsyncSession,
    applicant_ids: Sequence[str],
    *,
    commit: bool = True,
) -> Dict[str, int]:
    # de-dupe, preserve order
    unique: list[str] = []
    seen: set[str] = set()
    for aid in applicant_ids or []:
        aid = (aid or "").strip()
        if aid and aid not in seen:
            unique.append(aid)
            seen.add(aid)

    if not unique:
        logger.info("CRM questionnaire bulk sync: nothing to do.")
        return {"synced": 0, "failed": 0}

    synced = 0
    failed = 0
    logger.info("CRM questionnaire bulk sync: starting for %d applicants.", len(unique))

    for aid in unique:
        try:
            async with session.begin_nested():
                await sync_user_sumsub_questionnaire_by_applicant_id(session, aid)
            synced += 1
        except AppError as e:
            failed += 1
            logger.error("CRM questionnaire bulk sync failed for %s: %s", aid, e)
        except Exception:
            failed += 1
            logger.exception("CRM questionnaire bulk sync unexpected error for %s", aid)

    try:
        if commit:
            await session.commit()
        else:
            await session.flush()
    except Exception:
        await session.rollback()
        logger.exception("CRM questionnaire bulk sync final commit failed")
        raise

    logger.info("CRM questionnaire bulk sync: %d synced, %d failed.", synced, failed)
    return {"synced": synced, "failed": failed}


SQL_FETCH_SOW_DOCUMENT = load_sql(
    "sumsub_applicants_sow_document/fetch_sow_document.sql"
)

SQL_UPDATE_SOW_DOCUMENT = load_sql(
    "sumsub_applicants_sow_document/update_sow_document.sql"
)

ALLOWED_EXTS = {".jpg", ".jpeg", ".png", ".pdf", ".gif"}
MAX_BYTES = 40 * 1024 * 1024

TRUE_SET = {"true", "t", "yes", "y", "1", "on", "checked"}
FALSE_SET = {"false", "f", "no", "n", "0", "off", "unchecked"}


def _to_bool_for_checkbox(raw: Any) -> bool:
    if raw is None:
        return False
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, (int, float)):
        return raw != 0
    if isinstance(raw, (bytes, bytearray)):
        try:
            raw = raw.decode("utf-8", "ignore")
        except Exception:
            return int.from_bytes(raw, "big") != 0
    if isinstance(raw, str):
        s = raw.strip().lower()
        if s in TRUE_SET:
            return True
        if s in FALSE_SET:
            return False
        raise ValueError(f"Unexpected string for boolean: {raw!r}")
    raise ValueError(f"Unsupported type for boolean conversion: {type(raw).__name__}")


def _guess_mime_type(file_path: str) -> str:
    mime, _ = mimetypes.guess_type(file_path)
    return mime or "application/octet-stream"


def _validate_file_for_upload(file_path: str) -> tuple[Path, int, str]:
    p = Path(file_path)
    if not p.is_file():
        raise AppError("SOW document not found on server storage.", 404)

    ext = p.suffix.lower()
    if ext not in ALLOWED_EXTS:
        raise AppError(
            f"SOW document must be one of: {', '.join(sorted(ALLOWED_EXTS))}.", 400
        )

    try:
        size = p.stat().st_size
    except OSError:
        raise AppError("Cannot read SOW document size.", 500)

    if size > MAX_BYTES:
        raise AppError("SOW document exceeds 40MB limit.", 400)

    mime = _guess_mime_type(str(p))
    return p, size, mime


async def post_to_crm_sow_doc_file(
    *,
    user_id: int,
    config_id: int,
    file_path: str,
    doc_name: Optional[str] = None,
) -> None:
    p, _size, mime = _validate_file_for_upload(file_path)
    filename = (doc_name or p.name).strip() or p.name

    try:
        raw = p.read_bytes()
    except OSError as exc:
        logger.error("Failed reading SOW file %s: %s", p, exc)
        raise AppError("Cannot read SOW document bytes.", 500)

    b64 = base64.b64encode(raw).decode("ascii")
    logger.debug(
        "SOW upload: file=%s mime=%s size=%d b64_len=%d",
        filename,
        mime,
        len(raw),
        len(b64),
    )

    headers = {
        "Authorization": f"Bearer {CRM_TOKEN}",
        "Accept": "application/json",
        "Content-Type": "application/json",
    }
    params = {"version": FX_BACK_OFFICE_API_VERSION}
    url = CRM_URL_DOCS

    body = {
        "user": int(user_id),
        "config": int(config_id),
        "status": "approved",
        "description": f"SOW: {filename}",
        "isUploadedByClient": True,
        "data": {
            "file": {
                "value": {
                    "name": filename,
                    "file": b64,
                }
            },
            "upload": {"value": True},
        },
    }

    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        try:
            resp = await client.post(url, params=params, headers=headers, json=body)
        except httpx.HTTPError as exc:
            logger.error("CRM SOW upload transport error: %s", exc)
            raise AppError("CRM sync error (transport).", 502, safe_to_show=True)

    if resp.status_code in (200, 201):
        logger.info("SOW document uploaded successfully to CRM")
        return

    logger.error(
        "CRM responded %s for %s – body:\n%s", resp.status_code, url, resp.text
    )

    raise AppError(
        f"CRM sync rejected. Raw body: {resp.text}",
        502,
        safe_to_show=True,
    )


async def sync_applicant_sow_document(session: AsyncSession, dto: CrmUserSync) -> str:
    q_pk: int = dto.id
    logger.debug("Sync attempt for SOW document questionnaire.id=%s", q_pk)

    try:
        row = (await session.execute(text(SQL_FETCH), {"id": q_pk})).mappings().first()
    except SQLAlchemyError:
        logger.exception("Database read error")
        raise AppError("Database error.", 500)

    if not row:
        logger.info(
            "No row: id=%s matched q.id/a.id with both is_active=1 and a.applicant_id=q.applicant_id",
            q_pk,
        )
        raise AppError("No Sumsub questionnaire for this user.", 404)

    if (
        str(row.get("review_result", "")).lower() != "green"
        or str(row.get("questionnaire_status", "")).lower() != "green"
    ):
        raise AppError("User is not fully verified in Sumsub.", 400)

    app_id = row["questionnaire_applicant_id"]

    try:
        doc_row = (
            (await session.execute(text(SQL_FETCH_SOW_DOCUMENT), {"app_id": app_id}))
            .mappings()
            .first()
        )
    except SQLAlchemyError:
        logger.exception("Database read error")
        raise AppError("Database error.", 500)

    if not doc_row:
        raise AppError("No Sumsub SOW document for this user.", 404)

    if _to_bool_for_checkbox(doc_row.get("crm_sync")):
        return "already"

    if not _to_bool_for_checkbox(doc_row.get("is_active")):
        raise AppError("SOW document is not active.", 400)

    path = (doc_row.get("path") or "").strip()
    if not path:
        raise AppError("SOW document path is missing.", 400)

    p = Path(path)
    if not p.is_file():
        raise AppError("SOW document not found on server storage.", 404)

    _ext, _size, _mime = _validate_file_for_upload(p)

    ext = _ext or p.suffix.lower()
    size = _size
    doc_name = (doc_row.get("doc_name") or "").strip() or p.name

    ext_uid: str = row.get("external_user_id") or ""
    try:
        crm_user_int = int(ext_uid.split(":")[-1])
    except ValueError:
        raise AppError("Malformed external_user_id.", 500)

    logger.debug(
        "SOW ready to upload -> user=%s app_id=%s file=%s (%s, %d bytes)",
        crm_user_int,
        app_id,
        p.name,
        ext,
        size,
    )

    await post_to_crm_sow_doc_file(
        user_id=crm_user_int,
        config_id=52,
        file_path=str(p),
        doc_name=doc_name,
    )
    try:
        await session.execute(text(SQL_UPDATE_SOW_DOCUMENT), {"id": doc_row["id"]})
        await session.commit()
    except SQLAlchemyError:
        await session.rollback()
        logger.exception("DB update error")
        raise AppError("Database error.", 500)

    logger.info("User %s SOW document synced to CRM", q_pk)
    return "new"


SQL_FETCH_SOW_LEVEL_Q = load_sql(
    "sumsub_sow_level_questionnaire/fetch_sumsub_sow_level_questionnaire.sql"
)
SQL_UPDATE_SOW_LEVEL_Q = load_sql(
    "sumsub_sow_level_questionnaire/mark_sumsub_sow_level_questionnaire_synced.sql"
)


def _to_bool_for_answer_checkbox_sow(raw: Any) -> bool:
    return _to_bool_for_answer_checkbox(raw)  # reuse your helper


async def post_to_crm_sow_level_questionnaire(body: dict[str, Any]) -> None:
    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        response = await client.post(
            CRM_URL,
            params={"version": FX_BACK_OFFICE_API_VERSION},
            headers={"Authorization": f"Bearer {CRM_TOKEN}"},
            json=body,
        )

    if response.status_code not in (200, 201):
        logger.error(
            "CRM responded %s – raw body below\n%s",
            response.status_code,
            response.text,
        )
        raise AppError(
            f"CRM sync rejected. Raw body: {response.text}",
            502,
            safe_to_show=True,
        )


async def sync_user_sumsub_sow_level_questionnaire(
    session: AsyncSession, dto: CrmUserSync
) -> str:
    q_pk: int = dto.id
    # Fetch the row
    try:
        row = (
            (await session.execute(text(SQL_FETCH_SOW_LEVEL_Q), {"id": q_pk}))
            .mappings()
            .first()
        )
    except SQLAlchemyError:
        # log and re-raise
        raise AppError("Database error.", 500)

    if not row:
        raise AppError("No SOW-Level questionnaire for this user.", 404)

    try:
        if _to_bool_for_answer_checkbox_sow(row.get("crm_sync")):
            return "already"
    except ValueError:
        raise AppError("Internal boolean parse error (crm_sync).", 500)

    answers: List[Dict[str, Any]] = [
        answer("source_of_funds", row.get("source_of_funds")),
        answer("sow_details", row.get("sow_details")),
        answer("preferred_currency", row.get("sectionb_preferred_currency")),
        answer("total_net_worth_usd", row.get("total_net_worth_usd")),
        answer(
            "breakdown_employment_earnings", row.get("breakdown_employment_earnings")
        ),
        answer("breakdown_preferred_currency", row.get("breakdown_preferred_currency")),
        answer(
            "breakdown_employment_earning",
            row.get("breakdown_employment_earn_t7li2"),
        ),
        answer(
            "breakdown_investment_portfolio", row.get("breakdown_investment_portfolio")
        ),
        answer("breakdown_business_ventures", row.get("breakdown_business_ventures")),
        answer(
            "breakdown_real_estate_holdings", row.get("breakdown_real_estate_holdings")
        ),
        answer("breakdown_other", row.get("breakdown_other")),
        answer("occupation_profession", row.get("occupation_profession")),
        answer("salary_per_annum", row.get("salary_per_annum")),
        answer("employer_name", row.get("employer_name")),
        answer("attached_document", row.get("attached_document")),
        answer("declaration", row.get("declaration"), chk=True),
    ]

    ext_uid: str = row.get("external_user_id") or ""
    try:
        crm_user_int = int(ext_uid.split(":")[-1])
    except ValueError:
        raise AppError("Malformed external_user_id.", 500)

    body = {
        "user": crm_user_int,
        "configId": 53,
        "sections": [{"title": "Sumsub SOW-Level Questionnaire", "answers": answers}],
    }
    await post_to_crm_sow_level_questionnaire(body)

    # Mark questionnaire as synced
    try:
        await session.execute(
            text(SQL_UPDATE_SOW_LEVEL_Q), {"id": row["questionnaire_id"]}
        )
        await session.commit()
    except SQLAlchemyError:
        await session.rollback()
        raise AppError("Database error.", 500)

    return "new"


import base64
from pathlib import Path
from typing import Optional
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from src.logger import logger
from src.app.constants import FX_BACK_OFFICE_API_VERSION
from src.utils.exceptions import AppError
from src.app.config import settings
import httpx


async def post_to_crm_sow_doc_file(
    *,
    user_id: int,
    config_id: int,
    file_path: str,
    doc_name: Optional[str] = None,
) -> None:
    p, _size, mime = _validate_file_for_upload(file_path)
    filename = (doc_name or p.name).strip() or p.name

    try:
        raw = p.read_bytes()
    except OSError as exc:
        logger.error("Failed reading SOW file %s: %s", p, exc)
        raise AppError("Cannot read SOW document bytes.", 500)

    b64 = base64.b64encode(raw).decode("ascii")
    logger.debug(
        "SOW upload: file=%s mime=%s size=%d b64_len=%d",
        filename,
        mime,
        len(raw),
        len(b64),
    )

    headers = {
        "Authorization": f"Bearer {CRM_TOKEN}",
        "Accept": "application/json",
        "Content-Type": "application/json",
    }
    params = {"version": FX_BACK_OFFICE_API_VERSION}
    url = CRM_URL_DOCS

    body = {
        "user": int(user_id),
        "config": int(config_id),
        "status": "approved",
        "description": f"SOW: {filename}",
        "isUploadedByClient": True,
        "data": {
            "file": {
                "value": {
                    "name": filename,
                    "file": b64,
                }
            },
            "upload": {"value": True},
        },
    }

    async with httpx.AsyncClient(timeout=SUMSUB_TIMEOUT) as client:
        try:
            resp = await client.post(url, params=params, headers=headers, json=body)
        except httpx.HTTPError as exc:
            logger.error("CRM SOW upload transport error: %s", exc)
            raise AppError("CRM sync error (transport).", 502, safe_to_show=True)

    if resp.status_code in (200, 201):
        logger.info("SOW document uploaded successfully to CRM")
        return

    logger.error(
        "CRM responded %s for %s – body:\n%s", resp.status_code, url, resp.text
    )

    raise AppError(
        f"CRM sync rejected. Raw body: {resp.text}",
        502,
        safe_to_show=True,
    )


SQL_FETCH_SOW_LEVEL_DOCUMENT_BY_ID = load_sql(
    "sumsub_applicants_sow_level_document/fetch_sow_level_document_by_id.sql"
)

SQL_UPDATE_SOW_LEVEL_DOCUMENT = load_sql(
    "sumsub_applicants_sow_level_document/mark_sow_level_document_synced.sql"
)

import re
from pathlib import Path


async def sync_sow_level_document_by_id(session: AsyncSession, dto: CrmUserSync) -> str:
    doc_pk: int = dto.id
    logger.debug("Sync attempt for SOW-level document.id=%s", doc_pk)

    try:
        doc_row = (
            (
                await session.execute(
                    text(SQL_FETCH_SOW_LEVEL_DOCUMENT_BY_ID), {"id": doc_pk}
                )
            )
            .mappings()
            .first()
        )
    except SQLAlchemyError:
        logger.exception("Database read error")
        raise AppError("Database error.", 500)

    if not doc_row:
        raise AppError("No SOW-level document found for this ID.", 404)

    try:
        if _to_bool_for_checkbox(doc_row.get("crm_sync")):
            return "already"
    except ValueError:
        raise AppError("Internal boolean parse error (crm_sync).", 500)

    applicant_id = doc_row["applicant_id"]

    try:
        applicant_row = (
            (
                await session.execute(
                    text(
                        "SELECT external_user_id, review_result, questionnaire_status "
                        "FROM sumsub_applicants WHERE applicant_id = :aid AND is_active = 1"
                    ),
                    {"aid": applicant_id},
                )
            )
            .mappings()
            .first()
        )
    except SQLAlchemyError:
        logger.exception("Error fetching applicant")
        raise AppError("DB error", 500)

    if not applicant_row:
        raise AppError("Applicant not found", 404)

    ext_uid = applicant_row["external_user_id"]
    try:
        crm_user_id = int(ext_uid.split(":")[-1])
    except Exception:
        logger.error("Invalid external_user_id=%s", ext_uid)
        raise AppError("Invalid external_user_id", 500)

    path_field = (doc_row.get("path") or "").strip()
    if not path_field:
        raise AppError("SOW-level document path is missing.", 400)

    doc_name = (doc_row.get("doc_name") or "").strip()

    normalized = re.sub(r"\s*\bor\b\s*", ",", path_field, flags=re.IGNORECASE)
    normalized = normalized.replace("\r\n", ",").replace("\n", ",")
    tokens = [t.strip(" \"'") for t in normalized.split(",") if t.strip(" \"'")]

    seen = set()
    paths = []
    for t in tokens:
        if not t.startswith("/"):
            t = str(Path("/app/sow_level_document_downloads") / t)
        if t not in seen:
            seen.add(t)
            paths.append(t)

    if not paths:
        raise AppError("No valid file paths parsed from 'path' field.", 400)

    for p in paths:
        full_path = Path(p)
        if not full_path.is_absolute():
            full_path = Path("/app/sow_level_document_downloads") / full_path

        await post_to_crm_sow_doc_file(
            user_id=crm_user_id,
            config_id=CRM_SOW_LEVEL_DOC_ID,
            file_path=str(full_path),
            doc_name=doc_name,
        )

    try:
        await session.execute(text(SQL_UPDATE_SOW_LEVEL_DOCUMENT), {"id": doc_pk})
        await session.commit()
    except SQLAlchemyError:
        await session.rollback()
        logger.exception("DB update error")
        raise AppError("Database error.", 500)

    logger.info(
        "SOW-level document %s synced to CRM for applicant_id=%s", doc_pk, applicant_id
    )
    return "new"


async def sync_user_sumsub_questionnaire_by_applicant_id_for_high_risk(
    session: AsyncSession, applicant_id: str
) -> str:
    aid = (applicant_id or "").strip()
    if not aid:
        raise AppError("Missing applicant_id.", 400)

    try:
        row = (
            (
                await session.execute(
                    text(SQL_FETCH_APPLICANT_PK_BY_APPLICANT_ID),
                    {"applicant_id": aid},
                )
            )
            .mappings()
            .first()
        )
    except SQLAlchemyError:
        logger.exception("Database read error resolving applicant_id=%s", aid)
        raise AppError("Database error.", 500)

    if not row or not row.get("id"):
        raise AppError("No Sumsub applicant found for this user.", 404)

    dto = CrmUserSync(id=int(row["id"]))
    logger.debug("Questionnaire sync via PK id=%s (applicant_id=%s)", dto.id, aid)
    return await sync_user_sumsub_questionnaire_for_high_risk(session, dto)


async def sync_user_sumsub_questionnaire_for_high_risk(
    session: AsyncSession, dto: CrmUserSync
) -> str:
    q_pk: int = dto.id
    logger.debug("Sync attempt for questionnaire.id=%s", q_pk)

    try:
        row = (await session.execute(text(SQL_FETCH), {"id": q_pk})).mappings().first()
    except SQLAlchemyError:
        logger.exception("Database read error")
        raise AppError("Database error.", 500)

    if not row:
        raise AppError("No Sumsub questionnaire for this user.", 404)

    try:
        if _to_bool_for_checkbox(row.get("crm_sync")):
            return "already"
    except ValueError as e:
        logger.exception("crm_sync parse error for questionnaire.id=%s: %s", q_pk, e)
        raise AppError("Internal boolean parse error (crm_sync).", 500)

    answers: List[Dict[str, Any]] = [
        answer("residential_address", row.get("residential_address")),
        answer("politically_exposed_person", row.get("pep_status"), chk=True),
        answer("employment_status", row.get("employment_status")),
        answer("industry", row.get("industry")),
        answer("gross_annual_income", row.get("gross_annual_income")),
        answer("net_asset_value", row.get("net_asset_value")),
        answer("expected_investment", row.get("expected_investment")),
        answer("source_of_wealth", row.get("source_of_wealth")),
        answer("proof_of_source_of_wealth", row.get("proof_sow_url")),
        answer(
            "sufficient_knowledge_and_experience_in_FX_and_CFDs",
            row.get("fx_knowledge"),
            chk=True,
        ),
        answer("assets_over_1.1_million", row.get("net_assets_over_1_1m"), chk=True),
        answer(
            "approved_or_acredited_by_financial_authority",
            row.get("accredited"),
            chk=True,
        ),
        answer(
            "employee_at_financial_institution",
            row.get("employee_of_licensed_body"),
            chk=True,
        ),
        answer(
            "classified_as_profesional_investor",
            row.get("classified_professional"),
            chk=True,
        ),
        answer(
            "classified_as_ordinary_client", row.get("classified_ordinary"), chk=True
        ),
        answer("us_resident_or_citizen", row.get("us_taxpayer"), chk=True),
        answer("tin", row.get("us_tin")),
        answer("tax_residency", row.get("other_country_tax"), chk=True),
        answer("country_of_tax_residency", row.get("country_of_tax_residency")),
        answer("other_country_tax_number", row.get("other_country_tax_number")),
        answer("account_currency", row.get("account_currency")),
        answer("client_declaration", row.get("client_declaration_agree"), chk=True),
        answer("place_of_birth", row.get("place_of_birth")),
    ]

    ext_uid: str = row.get("external_user_id") or ""
    try:
        crm_user_int = int(ext_uid.split(":")[-1])
    except ValueError:
        raise AppError("Malformed external_user_id.", 500)

    body = {
        "user": crm_user_int,
        "configId": 50,
        "sections": [{"title": "Sumsub Questionnaire", "answers": answers}],
    }
    await post_to_crm_questionnaire(body)

    try:
        await session.execute(text(SQL_UPDATE), {"id": row["questionnaire_id"]})
        await session.commit()
    except SQLAlchemyError:
        await session.rollback()
        logger.exception("DB update error")
        raise AppError("Database error.", 500)

    logger.info("User %s synced to CRM", q_pk)
    return "new"


async def sync_applicant_sow_document_for_high_risk(
    session: AsyncSession, dto: CrmUserSync
) -> str:
    q_pk: int = dto.id
    logger.debug("Sync attempt for SOW document questionnaire.id=%s", q_pk)

    try:
        row = (await session.execute(text(SQL_FETCH), {"id": q_pk})).mappings().first()
    except SQLAlchemyError:
        logger.exception("Database read error")
        raise AppError("Database error.", 500)

    if not row:
        logger.info(
            "No row: id=%s matched q.id/a.id with both is_active=1 and a.applicant_id=q.applicant_id",
            q_pk,
        )
        raise AppError("No Sumsub questionnaire for this user.", 404)

    app_id = row["questionnaire_applicant_id"]

    try:
        doc_row = (
            (await session.execute(text(SQL_FETCH_SOW_DOCUMENT), {"app_id": app_id}))
            .mappings()
            .first()
        )
    except SQLAlchemyError:
        logger.exception("Database read error")
        raise AppError("Database error.", 500)

    if not doc_row:
        raise AppError("No Sumsub SOW document for this user.", 404)

    if _to_bool_for_checkbox(doc_row.get("crm_sync")):
        return "already"

    if not _to_bool_for_checkbox(doc_row.get("is_active")):
        raise AppError("SOW document is not active.", 400)

    path = (doc_row.get("path") or "").strip()
    if not path:
        raise AppError("SOW document path is missing.", 400)

    p = Path(path)
    if not p.is_file():
        raise AppError("SOW document not found on server storage.", 404)

    _ext, _size, _mime = _validate_file_for_upload(p)

    ext = _ext or p.suffix.lower()
    size = _size
    doc_name = (doc_row.get("doc_name") or "").strip() or p.name

    ext_uid: str = row.get("external_user_id") or ""
    try:
        crm_user_int = int(ext_uid.split(":")[-1])
    except ValueError:
        raise AppError("Malformed external_user_id.", 500)

    logger.debug(
        "SOW ready to upload -> user=%s app_id=%s file=%s (%s, %d bytes)",
        crm_user_int,
        app_id,
        p.name,
        ext,
        size,
    )

    await post_to_crm_sow_doc_file(
        user_id=crm_user_int,
        config_id=52,
        file_path=str(p),
        doc_name=doc_name,
    )
    try:
        await session.execute(text(SQL_UPDATE_SOW_DOCUMENT), {"id": doc_row["id"]})
        await session.commit()
    except SQLAlchemyError:
        await session.rollback()
        logger.exception("DB update error")
        raise AppError("Database error.", 500)

    logger.info("User %s SOW document synced to CRM", q_pk)
    return "new"


CUSTOM_CLASSIFICATION_FIELD = "custom_classification_questionnaire_field"
CUSTOM_PLACE_OF_BIRTH_FIELD = "custom_place_of_birth_field"
import src.sql.constants.sumsub_applicants_constants as applicant
import src.sql.constants.sumsub_questionnaire_constants as questionnaire


async def sync_user_sumsub_classification(
    session: AsyncSession, dto: CrmUserSync
) -> str:

    a_pk = int(dto.id)
    logger.debug("CRM classification sync attempt for applicants.id=%s", a_pk)

    SQL = """
    SELECT
        q.{q_id}                        AS questionnaire_id,
        q.{q_applicant_id}              AS questionnaire_applicant_id,
        a.{a_external_user_id}          AS external_user_id,
        a.{a_review_result}             AS review_result,
        a.{a_questionnaire_status}      AS questionnaire_status,
        q.{q_classified_professional}   AS classified_professional,
        q.{q_classified_ordinary}       AS classified_ordinary
    FROM `{q_table}` q
    JOIN `{a_table}` a
      ON a.{a_applicant_id} = q.{q_applicant_id}
    WHERE a.{a_applicant_id} = (
        SELECT {a_applicant_id}
        FROM `{a_table}`
        WHERE {a_id} = :applicant_pk
    )
      AND a.{a_is_active} = 1
      AND q.{q_is_active} = 1
    ORDER BY q.{q_created_at} DESC
    LIMIT 1;
    """.format(
        q_table=questionnaire.TABLE_QUESTIONNAIRE,
        q_id=questionnaire.COL_ID,
        q_applicant_id=questionnaire.COL_APPLICANT_ID,
        q_classified_professional=questionnaire.COL_CLASSIFIED_PROFESSIONAL,
        q_classified_ordinary=questionnaire.COL_CLASSIFIED_ORDINARY,
        q_created_at=questionnaire.COL_CREATED_AT,
        q_updated_at=questionnaire.COL_UPDATED_AT,
        q_is_active=questionnaire.COL_IS_ACTIVE,
        a_table=applicant.TABLE_SUMSUB_APPLICANTS,
        a_id=applicant.COL_ID,
        a_applicant_id=applicant.COL_APPLICANT_ID,
        a_external_user_id=applicant.COL_EXTERNAL_USER_ID,
        a_review_result=applicant.COL_REVIEW_RESULT,
        a_questionnaire_status=applicant.COL_QUESTIONNAIRE_STATUS,
        a_is_active=applicant.COL_IS_ACTIVE,
    )

    try:
        row = (
            (await session.execute(text(SQL), {"applicant_pk": a_pk}))
            .mappings()
            .first()
        )
    except SQLAlchemyError:
        logger.exception("Database read error")
        raise AppError("Database error.", 500)

    if not row:
        raise AppError("No active Sumsub questionnaire for this applicant.", 404)

    logger.debug(
        "SQL row (by applicants.id): q.id=%s app_id=%s",
        row.get("questionnaire_id"),
        row.get("questionnaire_applicant_id"),
    )

    TRUE_WORDS = {"true", "t", "yes", "y", "on", "checked", "1"}
    FALSE_WORDS = {"false", "f", "no", "n", "off", "unchecked", "0", ""}

    def _bool10(v: object) -> bool:
        if v is None:
            return False
        if isinstance(v, bool):
            return v
        if isinstance(v, (int, float)):
            return v != 0
        s = str(v).strip().lower()
        if s in TRUE_WORDS:
            return True
        if s in FALSE_WORDS:
            return False
        return s == "true"

    raw_prof = row.get("classified_professional")
    raw_ord = row.get("classified_ordinary")
    logger.debug("Raw flags: professional=%r ordinary=%r", raw_prof, raw_ord)

    is_professional = _bool10(raw_prof)
    is_ordinary = _bool10(raw_ord)

    if is_ordinary:
        classification = "Ordinary Client"
    elif is_professional:
        classification = "Professional Client"
    else:
        classification = "Ordinary Client"

    ext_uid = row.get("external_user_id") or ""
    try:
        crm_user_int = int(ext_uid.split(":")[-1])
    except (ValueError, AttributeError):
        raise AppError("Malformed external_user_id.", 500)

    body = {
        "user": crm_user_int,
        "customFields": {CUSTOM_CLASSIFICATION_FIELD: classification},
    }

    logger.debug(
        "CRM classification sync body for applicants.id=%s (q.id=%s): %s (resolved=%r)",
        a_pk,
        row.get("questionnaire_id"),
        body,
        classification,
    )

    await post_to_crm_update_user(body)

    logger.info(
        "User %s classification ('%s') synced to CRM (applicants.id=%s, q.id=%s)",
        crm_user_int,
        classification,
        a_pk,
        row.get("questionnaire_id"),
    )
    return "ok"


async def sync_user_sumsub_classification_by_applicant_id(
    session: AsyncSession, applicant_id: str
) -> str:
    aid = applicant_id.strip()
    if not aid:
        raise AppError("Missing applicant_id.", 400)

    row = (
        (
            await session.execute(
                text(SQL_FETCH_APPLICANT_PK_BY_APPLICANT_ID),
                {"applicant_id": aid},
            )
        )
        .mappings()
        .first()
    )
    if not row or not row.get("id"):
        raise AppError("No Sumsub applicant found for this user.", 404)

    dto = CrmUserSync(id=int(row["id"]))
    return await sync_user_sumsub_classification(session, dto)


import time, hmac, hashlib, httpx, asyncio
from src.database.core import SessionLocal


async def run_sumsub_classification_sync_all() -> dict:

    SQL_IDS = f"""
        SELECT DISTINCT a.`{applicant.COL_ID}` AS id
        FROM `{applicant.TABLE_SUMSUB_APPLICANTS}` a
        JOIN `{questionnaire.TABLE_QUESTIONNAIRE}` q
             ON q.`{questionnaire.COL_APPLICANT_ID}` = a.`{applicant.COL_APPLICANT_ID}`
        WHERE a.`{applicant.COL_IS_ACTIVE}` = 1
          AND q.`{questionnaire.COL_IS_ACTIVE}` = 1
        ORDER BY a.`{applicant.COL_ID}` ASC
    """

    total = ok = failed = 0
    throttle_ms = 40

    async with SessionLocal() as session:
        try:
            rows = (await session.execute(text(SQL_IDS))).mappings().all()
        except SQLAlchemyError:
            logger.exception("Bulk classification: failed to list applicants.")
            raise AppError("Database error while listing applicants.", 500)

        ids = [int(r["id"]) for r in rows]
        total = len(ids)

        logger.info("Bulk classification sync starting: total_applicants=%s", total)

        for aid in ids:
            dto = CrmUserSync(id=aid)
            try:
                await sync_user_sumsub_classification(session, dto)
                ok += 1
            except AppError as e:
                failed += 1
                logger.warning(
                    "Bulk classification: applicants.id=%s failed with AppError: %s",
                    aid,
                    e,
                )
            except Exception:
                failed += 1
                logger.exception(
                    "Bulk classification: applicants.id=%s unexpected failure", aid
                )

            if throttle_ms:
                await asyncio.sleep(throttle_ms / 1000.0)

    summary = {"total": total, "ok": ok, "failed": failed}
    logger.info("Bulk classification sync finished: %s", summary)
    return summary


CUSTOM_SUMSUB_APPLICANT_DOB_FIELD = "custom_sumsub_applicant_dob"
from src.app.constants import (
    SUMSUB_BASE_URL,
    SUMSUB_APPLICANT_RESOURCES_PATH,
    X_APP_TOKEN_HDR,
    X_APP_ACCESS_TS_HDR,
    X_APP_ACCESS_SIG_HDR,
    SUMSUB_TIMEOUT,
)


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


def _extract_dob(app_one: dict) -> Optional[str]:
    info = app_one.get("info") or {}
    dob = info.get("dob")
    if dob:
        return dob
    for doc in info.get("idDocs") or []:
        d = doc.get("dob")
        if d:
            return d
    return None


async def sync_user_sumsub_applicant_dob(
    session: AsyncSession, dto: CrmUserSync
) -> str:
    a_pk = int(dto.id)
    logger.debug("CRM DOB sync attempt for applicants.id=%s", a_pk)

    SQL = """
    SELECT
        a.{a_applicant_id}     AS applicant_id,
        a.{a_external_user_id} AS external_user_id
    FROM `{a_table}` a
    WHERE a.{a_id} = :applicant_pk
      AND a.{a_is_active} = 1
    LIMIT 1;
    """.format(
        a_table=applicant.TABLE_SUMSUB_APPLICANTS,
        a_id=applicant.COL_ID,
        a_applicant_id=applicant.COL_APPLICANT_ID,
        a_external_user_id=applicant.COL_EXTERNAL_USER_ID,
        a_is_active=applicant.COL_IS_ACTIVE,
    )

    try:
        row = (
            (await session.execute(text(SQL), {"applicant_pk": a_pk}))
            .mappings()
            .first()
        )
    except SQLAlchemyError:
        logger.exception("Database read error (applicant)")
        raise AppError("Database error.", 500)

    if not row:
        raise AppError("No active Sumsub applicant for this id.", 404)

    applicant_id = row["applicant_id"]
    ext_uid = row.get("external_user_id") or ""

    try:
        crm_user_int = int(ext_uid.split(":")[-1])
    except (ValueError, AttributeError):
        raise AppError("Malformed external_user_id.", 500)

    app_one = await fetch_sumsub_applicant(applicant_id)
    dob_iso = _extract_dob(app_one)
    dob_ddmmyyyy = _to_dd_mm_yyyy(dob_iso)

    if not dob_ddmmyyyy:
        logger.info(
            "No DOB found for applicants.id=%s (applicant_id=%s); skipping CRM update.",
            a_pk,
            applicant_id,
        )
        return "ok"

    payload = {"user": crm_user_int, "birthDate": dob_ddmmyyyy}

    payload.pop("customFields", None)

    logger.debug(
        "CRM DOB sync STRICT payload for applicants.id=%s (applicant_id=%s): %s",
        a_pk,
        applicant_id,
        payload,
    )

    await post_to_crm_update_user(payload)

    logger.info(
        "User %s birthDate ('%s') synced to CRM (applicants.id=%s, applicant_id=%s)",
        crm_user_int,
        dob_ddmmyyyy,
        a_pk,
        applicant_id,
    )
    return "ok"


SQL_FETCH_APPLICANT_PK_BY_APPLICANT_ID = """
    SELECT a.{a_id} AS id
    FROM `{a_table}` a
    WHERE a.{a_applicant_id} = :applicant_id
      AND a.{a_is_active} = 1
    LIMIT 1;
""".format(
    a_table=applicant.TABLE_SUMSUB_APPLICANTS,
    a_id=applicant.COL_ID,
    a_applicant_id=applicant.COL_APPLICANT_ID,
    a_is_active=applicant.COL_IS_ACTIVE,
)


async def sync_user_sumsub_applicant_dob_by_applicant_id(
    session: AsyncSession, sumsub_applicant_id: str
) -> str:
    aid = (sumsub_applicant_id or "").strip()
    if not aid:
        raise AppError("Missing applicant_id.", 400)

    row = (
        (
            await session.execute(
                text(SQL_FETCH_APPLICANT_PK_BY_APPLICANT_ID), {"applicant_id": aid}
            )
        )
        .mappings()
        .first()
    )
    if not row or not row.get("id"):
        raise AppError("No Sumsub applicant found for this applicant_id.", 404)

    dto = CrmUserSync(id=int(row["id"]))
    return await sync_user_sumsub_applicant_dob(session, dto)


async def run_sumsub_applicant_dob_sync_all() -> dict:
    SQL_IDS = f"""
        SELECT DISTINCT a.`{applicant.COL_ID}` AS id
        FROM `{applicant.TABLE_SUMSUB_APPLICANTS}` a
        WHERE a.`{applicant.COL_IS_ACTIVE}` = 1
        ORDER BY a.`{applicant.COL_ID}` ASC
    """

    total = ok = failed = 0
    throttle_ms = 40

    async with SessionLocal() as session:
        try:
            rows = (await session.execute(text(SQL_IDS))).mappings().all()
        except SQLAlchemyError:
            logger.exception("Bulk DOB: failed to list applicants.")
            raise AppError("Database error while listing applicants.", 500)

        ids = [int(r["id"]) for r in rows]
        total = len(ids)
        logger.info("Bulk DOB sync starting: total_applicants=%s", total)

        for aid in ids:
            dto = CrmUserSync(id=aid)
            try:
                await sync_user_sumsub_applicant_dob(session, dto)
                ok += 1
            except AppError as e:
                failed += 1
                logger.warning("Bulk DOB: applicants.id=%s AppError: %s", aid, e)
            except Exception:
                failed += 1
                logger.exception("Bulk DOB: applicants.id=%s unexpected failure", aid)

            if throttle_ms:
                await asyncio.sleep(throttle_ms / 1000.0)

    summary = {"total": total, "ok": ok, "failed": failed}
    logger.info("Bulk DOB sync finished: %s", summary)
    return summary


import re
from datetime import datetime
from typing import Optional, Any


def _extract_dob(app_one: dict) -> Optional[str]:
    def _to_iso_date(val: Any) -> Optional[str]:
        if val is None:
            return None
        s = str(val).strip()
        if not s:
            return None
        if "T" in s:
            s = s.split("T", 1)[0]
        m = re.search(r"\b(\d{4})[-/](\d{2})[-/](\d{2})\b", s)
        if m:
            return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
        for fmt in (
            "%Y-%m-%d",
            "%Y/%m/%d",
            "%d-%m-%Y",
            "%d/%m/%Y",
            "%m-%d-%Y",
            "%m/%d/%Y",
        ):
            try:
                return datetime.strptime(s, fmt).strftime("%Y-%m-%d")
            except ValueError:
                pass
        return None

    info = app_one.get("info") or {}
    dob = _to_iso_date(info.get("dob"))
    if dob:
        return dob

    for doc in info.get("idDocs") or []:
        dob = _to_iso_date(doc.get("dob"))
        if dob:
            return dob

    def _deep_find_dob(node: Any) -> Optional[str]:
        if isinstance(node, dict):
            for k, v in node.items():
                if str(k).lower() == "dob":
                    d = _to_iso_date(v)
                    if d:
                        return d
                found = _deep_find_dob(v)
                if found:
                    return found
        elif isinstance(node, list):
            for item in node:
                found = _deep_find_dob(item)
                if found:
                    return found
        return None

    return _deep_find_dob(app_one)


from datetime import datetime


def _to_dd_mm_yyyy(iso_str: str | None) -> str | None:
    if not iso_str:
        return None
    s = iso_str.strip()
    if "T" in s:
        s = s.split("T", 1)[0]
    try:
        return datetime.strptime(s, "%Y-%m-%d").strftime("%d-%m-%Y")
    except ValueError:
        pass
    for fmt in ("%Y/%m/%d", "%d-%m-%Y", "%d/%m/%Y", "%m-%d-%Y", "%m/%d/%Y"):
        try:
            return datetime.strptime(s, fmt).strftime("%d-%m-%Y")
        except ValueError:
            continue
    return None


async def sync_user_place_of_birth(session: AsyncSession, dto: CrmUserSync) -> str:
    a_pk = int(dto.id)
    logger.debug("CRM place_of_birth sync attempt for applicants.id=%s", a_pk)
    SQL = """
    SELECT
        q.{q_id}                  AS questionnaire_id,
        q.{q_applicant_id}        AS questionnaire_applicant_id,
        a.{a_external_user_id}    AS external_user_id,
        q.{q_place_of_birth}      AS place_of_birth
    FROM `{q_table}` q
    JOIN `{a_table}` a
      ON a.{a_applicant_id} = q.{q_applicant_id}
    WHERE a.{a_id} = :applicant_pk
      AND a.{a_is_active} = 1
      AND q.{q_is_active} = 1
    ORDER BY COALESCE(q.{q_updated_at}, q.{q_created_at}) DESC
    LIMIT 1;
    """.format(
        q_table=questionnaire.TABLE_QUESTIONNAIRE,
        q_id=questionnaire.COL_ID,
        q_applicant_id=questionnaire.COL_APPLICANT_ID,
        q_place_of_birth=questionnaire.COL_PLACE_OF_BIRTH,
        q_created_at=questionnaire.COL_CREATED_AT,
        q_updated_at=questionnaire.COL_UPDATED_AT,
        q_is_active=questionnaire.COL_IS_ACTIVE,
        a_table=applicant.TABLE_SUMSUB_APPLICANTS,
        a_id=applicant.COL_ID,
        a_applicant_id=applicant.COL_APPLICANT_ID,
        a_external_user_id=applicant.COL_EXTERNAL_USER_ID,
        a_is_active=applicant.COL_IS_ACTIVE,
    )

    try:

        row = (
            (await session.execute(text(SQL), {"applicant_pk": a_pk}))
            .mappings()
            .first()
        )

    except SQLAlchemyError:
        logger.exception("Database read error (place_of_birth)")
        raise AppError("Database error.", 500)

    if not row:

        raise AppError("No active Sumsub questionnaire for this applicant.", 404)

    logger.debug(
        "SQL row (by applicants.id): q.id=%s app_id=%s",
        row.get("questionnaire_id"),
        row.get("questionnaire_applicant_id"),
    )

    pob_raw = row.get("place_of_birth")
    place_of_birth = (str(pob_raw).strip() if pob_raw is not None else "") or "N/A"
    ext_uid = row.get("external_user_id") or ""

    try:

        crm_user_int = int(ext_uid.split(":")[-1])

    except (ValueError, AttributeError):

        raise AppError("Malformed external_user_id.", 500)

    if place_of_birth == "N/A":
        return "ok"
    else:
        alpha_2_POB = alpha3_to_alpha2(place_of_birth)
        body = {
            "user": crm_user_int,
            "countryOfBirth": alpha_2_POB
        }


    logger.debug(
        "CRM place_of_birth sync body for applicants.id=%s (q.id=%s): %s",
        a_pk,
        row.get("questionnaire_id"),
        body,
    )

    await post_to_crm_update_user(body)

    logger.info(
        "User %s place_of_birth ('%s') synced to CRM (applicants.id=%s, q.id=%s)",
        crm_user_int,
        place_of_birth,
        a_pk,
        row.get("questionnaire_id"),
    )
    return "ok"

async def sync_user_place_of_birth_by_applicant_id(
    session: AsyncSession,
    applicant_id: str,
) -> str:

    applicant_id = applicant_id.strip()

    logger.debug(
        "CRM place_of_birth sync attempt for SumSub applicant_id=%s",
        applicant_id,
    )

    SQL = """
    SELECT
        q.{q_id}               AS questionnaire_id,
        q.{q_applicant_id}     AS questionnaire_applicant_id,
        a.{a_external_user_id} AS external_user_id,
        q.{q_place_of_birth}   AS place_of_birth
    FROM `{q_table}` q
    JOIN `{a_table}` a
      ON a.{a_applicant_id} = q.{q_applicant_id}
    WHERE a.{a_applicant_id} = :applicant_id
      AND a.{a_is_active} = 1
      AND q.{q_is_active} = 1
    ORDER BY COALESCE(q.{q_updated_at}, q.{q_created_at}) DESC
    LIMIT 1;
    """.format(
        q_table=questionnaire.TABLE_QUESTIONNAIRE,
        q_id=questionnaire.COL_ID,
        q_applicant_id=questionnaire.COL_APPLICANT_ID,
        q_place_of_birth=questionnaire.COL_PLACE_OF_BIRTH,
        q_created_at=questionnaire.COL_CREATED_AT,
        q_updated_at=questionnaire.COL_UPDATED_AT,
        q_is_active=questionnaire.COL_IS_ACTIVE,
        a_table=applicant.TABLE_SUMSUB_APPLICANTS,
        a_applicant_id=applicant.COL_APPLICANT_ID,
        a_external_user_id=applicant.COL_EXTERNAL_USER_ID,
        a_is_active=applicant.COL_IS_ACTIVE,
    )

    try:
        row = (
            (await session.execute(text(SQL), {"applicant_id": applicant_id}))
            .mappings()
            .first()
        )

    except SQLAlchemyError:
        logger.exception("Database read error (place_of_birth)")
        raise AppError("Database error.", 500)

    if not row:
        raise AppError(
            "No active SumSub questionnaire for this applicant_id.",
            404,
        )

    logger.debug(
        "SQL row (by applicant_id): q.id=%s applicant_id=%s",
        row.get("questionnaire_id"),
        row.get("questionnaire_applicant_id"),
    )

    pob_raw = row.get("place_of_birth")
    place_of_birth = (str(pob_raw).strip() if pob_raw is not None else "") or "N/A"
    ext_uid = row.get("external_user_id") or ""

    try:
        crm_user_int = int(ext_uid.split(":")[-1])

    except (ValueError, AttributeError):
        raise AppError("Malformed external_user_id.", 500)

    if place_of_birth == "N/A":
        return "ok"
    else:
        alpha_2_POB = alpha3_to_alpha2(place_of_birth)
        body = {
            "user": crm_user_int,
            "countryOfBirth": alpha_2_POB
        }

    logger.debug(
        "CRM place_of_birth sync body for applicant_id=%s (q.id=%s): %s",
        applicant_id,
        row.get("questionnaire_id"),
        body,
    )

    await post_to_crm_update_user(body)

    logger.info(
        "User %s place_of_birth ('%s') synced to CRM (applicant_id=%s, q.id=%s)",
        crm_user_int,
        place_of_birth,
        applicant_id,
        row.get("questionnaire_id"),
    )

    return "ok"

async def run_sumsub_place_of_birth_sync_all() -> dict:

    SQL_IDS = f"""
        SELECT DISTINCT a.`{applicant.COL_ID}` AS id
        FROM `{applicant.TABLE_SUMSUB_APPLICANTS}` a
        JOIN `{questionnaire.TABLE_QUESTIONNAIRE}` q
             ON q.`{questionnaire.COL_APPLICANT_ID}` = a.`{applicant.COL_APPLICANT_ID}`
        WHERE a.`{applicant.COL_IS_ACTIVE}` = 1
          AND q.`{questionnaire.COL_IS_ACTIVE}` = 1
        ORDER BY a.`{applicant.COL_ID}` ASC
    """
    total = ok = failed = 0
    throttle_ms = 40
    async with SessionLocal() as session:
        try:
            rows = (await session.execute(text(SQL_IDS))).mappings().all()
        except SQLAlchemyError:
            logger.exception("Bulk place_of_birth: failed to list applicants.")
            raise AppError("Database error while listing applicants.", 500)
        ids = [int(r["id"]) for r in rows]
        total = len(ids)
        logger.info("Bulk place_of_birth sync starting: total_applicants=%s", total)
        for aid in ids:
            dto = CrmUserSync(id=aid)
            try:
                await sync_user_place_of_birth(session, dto)
                ok += 1
            except AppError as e:
                failed += 1
                logger.warning(
                    "Bulk place_of_birth: applicants.id=%s failed with AppError: %s",
                    aid,
                    e,
                )
            except Exception:
                failed += 1
                logger.exception(
                    "Bulk place_of_birth: applicants.id=%s unexpected failure", aid
                )
            if throttle_ms:
                await asyncio.sleep(throttle_ms / 1000.0)
    summary = {"total": total, "ok": ok, "failed": failed}
    logger.info("Bulk place_of_birth sync finished: %s", summary)
    return summary


async def sync_sumsub_user_selfie_version_step_statuses_by_applicant_id(
    session: AsyncSession, applicant_id: str
) -> str:
    try:
        row = (
            (
                await session.execute(
                    text(SQL_FETCH_STEPS_SELFIE_VERSION_BY_APPLICANT_ID),
                    {"applicant_id": applicant_id},
                )
            )
            .mappings()
            .first()
        )
    except SQLAlchemyError:
        logger.exception("Database read error")
        raise AppError("Database error.", 500)

    if not row:
        raise AppError("No Sumsub applicant found for this user.", 404)

    ext_uid: str = row.get(COL_EXTERNAL_USER_ID) or ""
    try:
        crm_user_int = int(ext_uid.split(":")[-1])
    except ValueError:
        raise AppError("Malformed external_user_id.", 500)

    def norm(val: object) -> str:
        v = (val or "").strip().upper()
        return v if v in {"GREEN", "RED", "PENDING"} else ("PENDING" if not v else v)

    body = {
        "user": crm_user_int,
        "customFields": {
            "custom_sumsub_phone_verification": norm(
                row.get(COL_PHONE_VERIFICATION_STATUS)
            ),
            "custom_sumsub_questionnaire": norm(row.get(COL_QUESTIONNAIRE_STATUS)),
            "custom_sumsub_identity_verification": norm(
                row.get(COL_IDENTITY_VERIFICATION_STATUS)
            ),
            "custom_sumsub_proof_of_residence": norm(
                row.get(COL_PROOF_OF_RESIDENCE_STATUS)
            ),
            "custom_sumsub_selfie": norm(row.get(COL_SELFIE_STATUS)),
            "custom_sumsub_review_result": norm(row.get(COL_REVIEW_RESULT)),
        },
    }

    logger.info("CRM sync (steps) by applicant_id -> user=%s", crm_user_int)

    try:
        await post_to_crm_update_user(body)
    except Exception:
        logger.exception(
            "CRM sync (steps) failed for applicant_id=%s",
            applicant_id,
        )
        raise AppError("CRM sync error.", 502)

    return "ok"


async def sync_sumsub_user_selfie_version_step_statuses(
    session: AsyncSession, dto: CrmUserSync
) -> str:
    a_pk: int = dto.id
    logger.debug("CRM sync (steps) attempt for applicants.id=%s", a_pk)

    try:
        row = (
            (await session.execute(text(SQL_FETCH_SELFIE_VERSION_STEPS), {"id": a_pk}))
            .mappings()
            .first()
        )
    except SQLAlchemyError:
        logger.exception("Database read error")
        raise AppError("Database error.", 500)

    if not row:
        raise AppError("No Sumsub applicant found for this user.", 404)

    ext_uid: str = row.get(COL_EXTERNAL_USER_ID) or ""
    try:
        crm_user_int = int(ext_uid.split(":")[-1])
    except ValueError:
        raise AppError("Malformed external_user_id.", 500)

    def norm(val: object) -> str:
        v = (val or "").strip().upper()
        return v if v in {"GREEN", "RED", "PENDING"} else ("PENDING" if not v else v)

    body = {
        "user": crm_user_int,
        "customFields": {
            "custom_sumsub_phone_verification": norm(
                row.get(COL_PHONE_VERIFICATION_STATUS)
            ),
            "custom_sumsub_questionnaire": norm(row.get(COL_QUESTIONNAIRE_STATUS)),
            "custom_sumsub_identity_verification": norm(
                row.get(COL_IDENTITY_VERIFICATION_STATUS)
            ),
            "custom_sumsub_proof_of_residence": norm(
                row.get(COL_PROOF_OF_RESIDENCE_STATUS)
            ),
            "custom_sumsub_selfie": norm(row.get(COL_SELFIE_STATUS)),
            "custom_sumsub_review_result": norm(row.get(COL_REVIEW_RESULT)),
        },
    }

    logger.info("CRM sync (steps) -> user=%s", crm_user_int)

    try:
        await post_to_crm_update_user(body)
    except Exception:
        logger.exception("CRM sync (steps) failed for applicants.id=%s", a_pk)
        raise AppError("CRM sync error.", 502)

    return "ok"

async def run_sumsub_questionnaire_sync_all() -> None:

    logger.info("🚀 Starting FORCE questionnaire sync (ALL records, no filters)...")
    
    try:
        SQL_GET_ALL = """
        SELECT id
        FROM sumsub_questionnaire
        ORDER BY id ASC
        """
        
        async with SessionLocal() as session:
            try:
                result = await session.execute(text(SQL_GET_ALL))
                all_ids = [row[0] for row in result.fetchall()]
            except SQLAlchemyError:
                logger.exception("Failed to fetch questionnaires")
                return
        
        if not all_ids:
            logger.info("✅ No questionnaires found in database")
            return
        
        total_count = len(all_ids)
        logger.info(f"📊 Found {total_count} questionnaires to force sync")
        
        synced = 0
        failed = 0
        errors = []
        
        for idx, q_id in enumerate(all_ids, 1):
            async with SessionLocal() as session:
                try:
                    dto = CrmUserSync(id=q_id)
                    await sync_user_sumsub_questionnaire(session, dto)
                    synced += 1

                    if idx % 10 == 0:
                        logger.info(f"Progress: {idx}/{total_count} ({synced} synced, {failed} failed)")
                        
                except AppError as e:
                    failed += 1
                    errors.append({"questionnaire_id": q_id, "message": str(e)})
                    logger.error("Failed questionnaire %s: %s", q_id, str(e))
                    
                except Exception as e:
                    failed += 1
                    errors.append({"questionnaire_id": q_id, "message": str(e)})
                    logger.exception("Unexpected error questionnaire %s", q_id)
            if idx < total_count:
                await asyncio.sleep(1)
        logger.info(
            f"✅ FORCE sync completed!\n"
            f"   Total: {total_count}\n"
            f"   Synced: {synced}\n"
            f"   Failed: {failed}"
        )
        
        if errors and len(errors) <= 20:
            logger.warning(f"Errors: {errors}")
        elif errors:
            logger.warning(f"Total errors: {len(errors)} (first 20):")
            for error in errors[:20]:
                logger.warning(f"  - Q{error['questionnaire_id']}: {error['message']}")
        
    except Exception as e:
        logger.exception("Fatal error in force questionnaire sync")

def alpha3_to_alpha2(alpha3_code):
    """
    Convert ISO 3166-1 alpha-3 country code to alpha-2 code.
    
    """
    
    alpha3_to_alpha2_mapping = {
        'AFG': 'AF', 'ALA': 'AX', 'ALB': 'AL', 'DZA': 'DZ', 'ASM': 'AS',
        'AND': 'AD', 'AGO': 'AO', 'AIA': 'AI', 'ATA': 'AQ', 'ATG': 'AG',
        'ARG': 'AR', 'ARM': 'AM', 'ABW': 'AW', 'AUS': 'AU', 'AUT': 'AT',
        'AZE': 'AZ', 'BHS': 'BS', 'BHR': 'BH', 'BGD': 'BD', 'BRB': 'BB',
        'BLR': 'BY', 'BEL': 'BE', 'BLZ': 'BZ', 'BEN': 'BJ', 'BMU': 'BM',
        'BTN': 'BT', 'BOL': 'BO', 'BIH': 'BA', 'BWA': 'BW', 'BVT': 'BV',
        'BRA': 'BR', 'IOT': 'IO', 'VGB': 'VG', 'BRN': 'BN', 'BGR': 'BG',
        'BFA': 'BF', 'BDI': 'BI', 'KHM': 'KH', 'CMR': 'CM', 'CAN': 'CA',
        'CPV': 'CV', 'BES': 'BQ', 'CYM': 'KY', 'CAF': 'CF', 'TCD': 'TD',
        'CHL': 'CL', 'CHN': 'CN', 'CXR': 'CX', 'CCK': 'CC', 'COL': 'CO',
        'COM': 'KM', 'COG': 'CG', 'COD': 'CD', 'COK': 'CK', 'CRI': 'CR',
        'CIV': 'CI', 'HRV': 'HR', 'CUB': 'CU', 'CUW': 'CW', 'CYP': 'CY',
        'CZE': 'CZ', 'DNK': 'DK', 'DJI': 'DJ', 'DMA': 'DM', 'DOM': 'DO',
        'ECU': 'EC', 'EGY': 'EG', 'SLV': 'SV', 'GNQ': 'GQ', 'ERI': 'ER',
        'EST': 'EE', 'SWZ': 'SZ', 'ETH': 'ET', 'FLK': 'FK', 'FRO': 'FO',
        'FJI': 'FJ', 'FIN': 'FI', 'FRA': 'FR', 'GUF': 'GF', 'PYF': 'PF',
        'ATF': 'TF', 'GAB': 'GA', 'GMB': 'GM', 'GEO': 'GE', 'DEU': 'DE',
        'GHA': 'GH', 'GIB': 'GI', 'GRC': 'GR', 'GRL': 'GL', 'GRD': 'GD',
        'GLP': 'GP', 'GUM': 'GU', 'GTM': 'GT', 'GGY': 'GG', 'GIN': 'GN',
        'GNB': 'GW', 'GUY': 'GY', 'HTI': 'HT', 'HMD': 'HM', 'HND': 'HN',
        'HKG': 'HK', 'HUN': 'HU', 'ISL': 'IS', 'IND': 'IN', 'IDN': 'ID',
        'IRN': 'IR', 'IRQ': 'IQ', 'IRL': 'IE', 'IMN': 'IM', 'ISR': 'IL',
        'ITA': 'IT', 'JAM': 'JM', 'JPN': 'JP', 'JEY': 'JE', 'JOR': 'JO',
        'KAZ': 'KZ', 'KEN': 'KE', 'KIR': 'KI', 'KWT': 'KW', 'KGZ': 'KG',
        'LAO': 'LA', 'LVA': 'LV', 'LBN': 'LB', 'LSO': 'LS', 'LBR': 'LR',
        'LBY': 'LY', 'LIE': 'LI', 'LTU': 'LT', 'LUX': 'LU', 'MAC': 'MO',
        'MDG': 'MG', 'MWI': 'MW', 'MYS': 'MY', 'MDV': 'MV', 'MLI': 'ML',
        'MLT': 'MT', 'MHL': 'MH', 'MTQ': 'MQ', 'MRT': 'MR', 'MUS': 'MU',
        'MYT': 'YT', 'MEX': 'MX', 'FSM': 'FM', 'MDA': 'MD', 'MCO': 'MC',
        'MNG': 'MN', 'MNE': 'ME', 'MSR': 'MS', 'MAR': 'MA', 'MOZ': 'MZ',
        'MMR': 'MM', 'NAM': 'NA', 'NRU': 'NR', 'NPL': 'NP', 'NLD': 'NL',
        'NCL': 'NC', 'NZL': 'NZ', 'NIC': 'NI', 'NER': 'NE', 'NGA': 'NG',
        'NIU': 'NU', 'NFK': 'NF', 'PRK': 'KP', 'MKD': 'MK', 'MNP': 'MP',
        'NOR': 'NO', 'OMN': 'OM', 'PAK': 'PK', 'PLW': 'PW', 'PSE': 'PS',
        'PAN': 'PA', 'PNG': 'PG', 'PRY': 'PY', 'PER': 'PE', 'PHL': 'PH',
        'PCN': 'PN', 'POL': 'PL', 'PRT': 'PT', 'PRI': 'PR', 'QAT': 'QA',
        'REU': 'RE', 'ROU': 'RO', 'RUS': 'RU', 'RWA': 'RW', 'WSM': 'WS',
        'SMR': 'SM', 'STP': 'ST', 'SAU': 'SA', 'SEN': 'SN', 'SRB': 'RS',
        'SYC': 'SC', 'SLE': 'SL', 'SGP': 'SG', 'SXM': 'SX', 'SVK': 'SK',
        'SVN': 'SI', 'SLB': 'SB', 'SOM': 'SO', 'ZAF': 'ZA', 'KOR': 'KR',
        'SSD': 'SS', 'ESP': 'ES', 'LKA': 'LK', 'BLM': 'BL', 'SHN': 'SH',
        'KNA': 'KN', 'LCA': 'LC', 'MAF': 'MF', 'SPM': 'PM', 'VCT': 'VC',
        'SDN': 'SD', 'SUR': 'SR', 'SJM': 'SJ', 'SWE': 'SE', 'CHE': 'CH',
        'SYR': 'SY', 'TWN': 'TW', 'TJK': 'TJ', 'TZA': 'TZ', 'THA': 'TH',
        'TLS': 'TL', 'TGO': 'TG', 'TKL': 'TK', 'TON': 'TO', 'TTO': 'TT',
        'TUN': 'TN', 'TUR': 'TR', 'TKM': 'TM', 'TCA': 'TC', 'TUV': 'TV',
        'UMI': 'UM', 'VIR': 'VI', 'UGA': 'UG', 'UKR': 'UA', 'ARE': 'AE',
        'GBR': 'GB', 'USA': 'US', 'URY': 'UY', 'UZB': 'UZ', 'VUT': 'VU',
        'VAT': 'VA', 'VEN': 'VE', 'VNM': 'VN', 'WLF': 'WF', 'ESH': 'EH',
        'YEM': 'YE', 'ZMB': 'ZM', 'ZWE': 'ZW'
    }
    
    alpha3_code = alpha3_code.upper().strip() if alpha3_code else None
    return alpha3_to_alpha2_mapping.get(alpha3_code)


def _pep_to_bool(raw: Any) -> Optional[bool]:
    if raw is None:
        return None
    if isinstance(raw, bool):
        return raw
    s = str(raw).strip().lower()
    if s in ("yes", "1", "true", "y"):
        return True
    if s in ("no", "2", "false", "n"):
        return False
    return None


async def sync_user_pep_status(session: AsyncSession, applicant_id: str) -> str:
    aid = (applicant_id or "").strip()
    if not aid:
        raise AppError("Missing applicant_id.", 400)

    try:
        row = (
            (await session.execute(text(SQL_FETCH_LATEST_PEP), {"applicant_id": aid}))
            .mappings()
            .first()
        )
    except SQLAlchemyError:
        logger.exception("Database read error resolving applicant_id=%s", aid)
        raise AppError("Database error.", 500)

    if not row:
        raise AppError("No Sumsub questionnaire found for this applicant.", 404)

    pep_value = _pep_to_bool(row.get("pep_status")) is True

    ext_uid: str = row.get("external_user_id") or ""
    try:
        crm_user_int = int(ext_uid.split(":")[-1])
    except ValueError:
        raise AppError("Malformed external_user_id.", 500)

    body = {
        "user": crm_user_int,
        "pep": pep_value,
    }

    logger.debug("CRM /rest/users/update BODY = %s", body)
    await post_to_crm_update_user(body)

    logger.info(
        "Applicant %s PEP=%s (questionnaire.id=%s) synced to CRM",
        aid,
        pep_value,
        row.get("questionnaire_id"),
    )
    return "new"

async def sync_user_pep_status_safe(session: AsyncSession, applicant_id: str) -> str:
    try:
        return await sync_user_pep_status(session, applicant_id)
    except AppError as e:
        if e.status_code in (400, 404):
            logger.info(
                "PEP sync skipped for applicant_id=%s: %s",
                applicant_id,
                getattr(e, "_original_message", e.message),
            )
            return "skip"
        raise