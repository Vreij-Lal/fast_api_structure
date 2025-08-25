from __future__ import annotations

from typing import Any, Dict, List, Sequence

import httpx
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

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
)

from src.sql.constants.sumsub_applicants_constants import (
    COL_ID,
    COL_APPLICANT_ID,
    COL_EXTERNAL_USER_ID,
    COL_PHONE_VERIFICATION_STATUS,
    COL_QUESTIONNAIRE_STATUS,
    COL_IDENTITY_VERIFICATION_STATUS,
    COL_PROOF_OF_RESIDENCE_STATUS,
    COL_REVIEW_RESULT,
)


CRM_URL = (
    f"{FX_BACK_OFFICE_REST_API_BASE_URL}"
    f"{FX_BACK_OFFICE_SUBMIT_APPLICATION_ENDPOINT}"
)
CRM_TOKEN = settings.fx_back_office_token
TIMEOUT = 10.0

ALLOWED_TYPES = {"text", "checkbox", "country", "date"}

SQL_FETCH = load_sql("sumsub_questionnaire/fetch_sumsub_questionnaire.sql")
SQL_UPDATE = load_sql("sumsub_questionnaire/mark_sumsub_questionnaire_synced.sql")

SQL_FETCH_REJECTION = load_sql(
    "sumsub_applicants/fetch_sumsub_applicant_rejection_reason.sql"
)

SQL_FETCH_REJECTION_BY_APPLICANT_ID = load_sql(
    "sumsub_applicants/fetch_sumsub_applicant_rejection_reason_by_applicant_id.sql"
)

SQL_FETCH_STEPS = load_sql("sumsub_applicants/fetch_sumsub_applicant_step_statuses.sql")

SQL_FETCH_STEPS_BY_APPLICANT_ID = load_sql(
    "sumsub_applicants/fetch_sumsub_applicant_step_statuses_by_applicant_id.sql"
)

SQL_FETCH_APPLICANT_PK_BY_APPLICANT_ID = load_sql(
    "sumsub_applicants/fetch_sumsub_applicant_pk_by_applicant_id.sql"
)

TRUE_SET = {"true", "t", "yes", "y", "1", "on", "checked"}
FALSE_SET = {"false", "f", "no", "n", "0", "off", "unchecked"}


def _to_bool_for_checkbox(raw: Any) -> bool:
    if raw is None:
        return False
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, (int, float)):
        return raw != 0
    s = str(raw).strip().lower()
    if s in TRUE_SET:
        return True
    if s in FALSE_SET:
        return False
    return False


"""def answer(
    question: str, raw: Any, *, typ: str = "text", chk: bool = False
) -> Dict[str, Any]:
    typ = "checkbox" if chk else typ
    if typ not in ALLOWED_TYPES:
        raise ValueError(f"type {typ} not allowed")
    value = (
        "true" if chk and raw else "false" if chk else ("" if raw is None else str(raw))
    )
    return {"question": question, "answer": {"type": typ, "value": value}}
"""


def answer(
    question: str, raw: Any, *, typ: str = "text", chk: bool = False
) -> Dict[str, Any]:
    typ = "checkbox" if chk else typ
    if typ not in ALLOWED_TYPES:
        raise ValueError(f"type {typ} not allowed")

    if chk:
        value = "true" if _to_bool_for_checkbox(raw) else "false"
    else:
        value = "" if raw is None else str(raw)

    return {"question": question, "answer": {"type": typ, "value": value}}


def post_to_crm_questionnaire(body: dict[str, Any]) -> None:
    response = httpx.post(
        CRM_URL,
        params={"version": FX_BACK_OFFICE_API_VERSION},
        headers={"Authorization": f"Bearer {CRM_TOKEN}"},
        json=body,
        timeout=TIMEOUT,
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


def sync_user_sumsub_questionnaire(session: Session, dto: CrmUserSync) -> str:
    q_pk: int = dto.id
    logger.debug("Sync attempt for applicants.id=%s", q_pk)

    try:
        row = session.execute(text(SQL_FETCH), {"id": q_pk}).mappings().first()
    except SQLAlchemyError:
        logger.exception("Database read error")
        raise AppError("Database error.", 500)

    if not row:
        raise AppError("No Sumsub questionnaire for this user.", 404)

    # if row["crm_sync"]:
    # return "already"

    if row.get("crm_sync"):
        return "already"

    """if (
        str(row["review_result"]).lower() != "green"
        or str(row["questionnaire_status"]).lower() != "green"
    ):"""

    if (
        str(row.get("review_result", "")).lower() != "green"
        or str(row.get("questionnaire_status", "")).lower() != "green"
    ):
        raise AppError("User is not fully verified in Sumsub.", 400)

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
    ]

    # ext_uid: str = row["external_user_id"] or ""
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
    post_to_crm_questionnaire(body)

    try:
        # session.execute(text(SQL_UPDATE), {"id": row["id"]})
        session.execute(text(SQL_UPDATE), {"id": row["questionnaire_id"]})
        session.commit()
    except SQLAlchemyError:
        session.rollback()
        logger.exception("DB update error")
        raise AppError("Database error.", 500)

    logger.info("User %s synced to CRM", q_pk)
    return "new"


def post_to_crm_update_user(body: dict[str, Any]) -> None:
    url = f"{FX_BACK_OFFICE_REST_API_BASE_URL}{FX_BACK_OFFICE_UPDATE_USER_ENDPOINT}"
    response = httpx.post(
        url,
        params={"version": FX_BACK_OFFICE_API_VERSION},
        headers={"Authorization": f"Bearer {CRM_TOKEN}"},
        json=body,
        timeout=TIMEOUT,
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


def sync_sumsub_user_reject_labels(session: Session, dto: CrmUserSync) -> str:
    a_pk: int = dto.id
    logger.debug("Sync attempt for applicants.id=%s (rejection reason)", a_pk)

    try:
        row = (
            session.execute(text(SQL_FETCH_REJECTION), {"id": a_pk}).mappings().first()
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
    post_to_crm_update_user(body)

    logger.info("User %s rejection reason synced to CRM custom field", a_pk)
    return "new"


def sync_sumsub_user_reject_labels_by_applicant_id(
    session: Session, applicant_id: str
) -> str:
    logger.debug("Sync attempt for applicants.id=%s (rejection reason)", applicant_id)

    try:
        row = (
            session.execute(
                text(SQL_FETCH_REJECTION_BY_APPLICANT_ID),
                {"applicant_id": applicant_id},
            )
            .mappings()
            .first()
        )
    except SQLAlchemyError:
        logger.exception("Database read error")
        raise AppError("Database error.", 500)

    if not row:
        raise AppError("No Sumsub applicant found for this user.", 404)

    """review_result = (row.get("review_result") or "").strip().lower()
    if review_result != "red":
        raise AppError("User is not rejected in Sumsub.", 400)"""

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
    post_to_crm_update_user(body)

    logger.info("User %s rejection reason synced to CRM custom field", applicant_id)
    return "new"


def sync_sumsub_user_reject_labels_by_applicant_id_bulk(
    session: Session,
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
            with session.begin_nested():
                sync_sumsub_user_reject_labels_by_applicant_id(session, aid)
            synced += 1
        except AppError as e:
            failed += 1
            logger.error("CRM bulk sync failed for %s: %s", aid, e)
        except Exception:
            failed += 1
            logger.exception("CRM bulk sync unexpected error for %s", aid)

    try:
        if commit:
            session.commit()
        else:
            session.flush()
    except Exception:
        session.rollback()
        logger.exception("CRM bulk sync final commit failed")
        raise

    logger.info("CRM bulk sync: %d synced, %d failed.", synced, failed)
    return {"synced": synced, "failed": failed}


# steps


def sync_sumsub_user_step_statuses(session: Session, dto: CrmUserSync) -> str:
    a_pk: int = dto.id
    logger.debug("CRM sync (steps) attempt for applicants.id=%s", a_pk)

    try:
        row = session.execute(text(SQL_FETCH_STEPS), {"id": a_pk}).mappings().first()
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

    # Normalize status values to strings (None -> "PENDING" for CRM)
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
        post_to_crm_update_user(body)
    except Exception:
        logger.exception("CRM sync (steps) failed for applicants.id=%s", a_pk)
        raise AppError("CRM sync error.", 502)

    return "ok"


def sync_sumsub_user_step_statuses_by_applicant_id(
    session: Session, applicant_id: str
) -> str:
    try:
        row = (
            session.execute(
                text(SQL_FETCH_STEPS_BY_APPLICANT_ID),
                {"applicant_id": applicant_id},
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
        post_to_crm_update_user(body)
    except Exception:
        logger.exception(
            "CRM sync (steps) failed for applicant_id=%s",
            applicant_id,
        )
        raise AppError("CRM sync error.", 502)

    return "ok"


def sync_sumsub_user_step_statuses_by_applicant_id_bulk(
    session: Session,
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
            with session.begin_nested():
                sync_sumsub_user_step_statuses_by_applicant_id(session, aid)
            synced += 1
        except AppError:
            failed += 1
            logger.exception("CRM steps bulk sync app error for %s", aid)
        except Exception:
            failed += 1
            logger.exception("CRM steps bulk sync unexpected error for %s", aid)

    try:
        if commit:
            session.commit()
        else:
            session.flush()
    except Exception:
        session.rollback()
        logger.exception("CRM steps bulk sync final commit failed")
        raise

    logger.info("CRM steps bulk sync: %d synced, %d failed.", synced, failed)
    return {"synced": synced, "failed": failed}


def sync_user_sumsub_questionnaire_by_applicant_id(
    session: Session, applicant_id: str
) -> str:
    aid = (applicant_id or "").strip()
    if not aid:
        raise AppError("Missing applicant_id.", 400)

    try:
        row = (
            session.execute(
                text(SQL_FETCH_APPLICANT_PK_BY_APPLICANT_ID),
                {"applicant_id": aid},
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
    return sync_user_sumsub_questionnaire(session, dto)


def sync_user_sumsub_questionnaire_by_applicant_id_bulk(
    session: Session,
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
            with session.begin_nested():
                sync_user_sumsub_questionnaire_by_applicant_id(session, aid)
            synced += 1
        except AppError as e:
            failed += 1
            logger.error("CRM questionnaire bulk sync failed for %s: %s", aid, e)
        except Exception:
            failed += 1
            logger.exception("CRM questionnaire bulk sync unexpected error for %s", aid)

    try:
        if commit:
            session.commit()
        else:
            session.flush()
    except Exception:
        session.rollback()
        logger.exception("CRM questionnaire bulk sync final commit failed")
        raise

    logger.info("CRM questionnaire bulk sync: %d synced, %d failed.", synced, failed)
    return {"synced": synced, "failed": failed}
