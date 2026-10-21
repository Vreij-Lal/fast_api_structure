"""Seychelles (damanmarkets_seychelles) Sumsub -> FXBO sync.

Everything for Seychelles lives on this page. On each event:
1. the applicant row is saved to `sumsub_applicants` (the only thing saved);
2. documents (POI, POA, questionnaire files, ...) are downloaded from Sumsub
   and uploaded straight to FXBO, in memory: nothing is written to disk or DB;
3. level move in Sumsub: Tier 1 approved and tagged Low / Medium Risk: wait
   10 seconds, then move to Tier 2. "SOW" / "Geo Location POA" never move;
4. the profile fields are always sent to FXBO; from Tier 2 on, nationality and
   residence come from the POI / POA. The client is verified in FXBO only when
   approved on "SOW" or "Geo Location POA", and un-verified when rejected there.
The Seychelles questionnaire uses a different schema from the Daman one, so it
is never saved: it is read live from Sumsub and only its values go to FXBO.
"""
import asyncio
import base64
import hashlib
import hmac
import re
import time
from datetime import datetime
from typing import Any, Dict, List, Optional
from urllib.parse import urlencode

import httpx

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from src.app.config import settings
from src.app.context import get_current_user_id
from src.app.dependencies import get_db
from src.app.constants import (
    CRM_APPLICANT_DOCUMENT_ID,
    FX_BACK_OFFICE_API_VERSION,
    FX_BACK_OFFICE_REST_API_BASE_URL,
    FX_BACK_OFFICE_SUBMIT_DOCUMENT_ENDPOINT,
    NOT_APPLICABLE,
    SUMSUB_APPLICANT_METADATA_RESOURCES_PATH,
    SUMSUB_CHANGE_LEVEL_PATH,
    SUMSUB_IMAGE_DOCUMENT_PATH,
    SUMSUB_SEYCHELLES_BASE_URL,
    SUMSUB_SEYCHELLES_TIER_1_NAME,
    SUMSUB_SEYCHELLES_TIER_2_NAME,
    SUMSUB_TIMEOUT,
    X_APP_ACCESS_SIG_HDR,
    X_APP_ACCESS_TS_HDR,
    X_APP_TOKEN_HDR,
)
from src.app.sumsub_context import sumsub_base_url, sumsub_secret, sumsub_token
from src.crm.service import alpha3_to_alpha2, fetch_sumsub_applicant, post_to_crm_update_user
from src.database.core import load_sql
from src.decorators.sumsub_decorator import require_sumsub
from src.decorators.superadmin_decorator import require_superadmin
from src.logger import logger
from src.utils.exceptions import AppError
from src.utils.response_builder import make_response
from src.utils.response_models import GenericResponse

# TODO (pending: Sumsub dashboard): point the Seychelles webhooks to
#   /api/sumsub/seychelles/create, /review and /lvl-changed. Until then they
#   still go to the old /api/sumsub/applicants/... endpoints.
router = APIRouter(prefix="/sumsub/seychelles", tags=["seychelles"])

SEYCHELLES_MARKER = "seychelles"
# Sumsub clientId of the Seychelles app (same value SumsubCredentialsMiddleware
# uses). In the Seychelles Sumsub flow the applicant moves to levels without
# "Seychelles" in the name (EDD POA Upload Level, SOW, Geo Location POA), so the
# clientId is what identifies a Seychelles applicant.
SEYCHELLES_CLIENT_ID = "damanmarkets_seychelles"


class SeychellesWebhook(BaseModel):
    """Sumsub webhook payload; only the fields this flow needs."""

    applicantId: str
    levelName: Optional[str] = None
    type: Optional[str] = None
    correlationId: Optional[str] = None
    sandboxMode: bool = False


class SeychellesSync(BaseModel):
    applicant_id: str


class SeychellesChangeLevel(BaseModel):
    applicantId: str


# FXBO /rest/users/update (UserUpdateRequest in the FXBO swagger). Top-level
# keys are FXBO user fields, the rest go under "customFields".
FXBO_NATIONALITY = "nationality"
FXBO_COUNTRY_OF_RESIDENCE = "country"
# FXBO has no separate verify endpoint: a client is verified through
# /rest/users/update. The swagger exposes both flags, so both are sent.
FXBO_IS_VERIFIED = "isVerified"
FXBO_VERIFIED = "verified"
# FXBO custom fields (created in FXBO admin; custom_sumsub_reject_label is the
# same field the Daman sync uses). Names must match FXBO exactly.
# TODO (pending: manager decision): risk score. FXBO also has its own
#   "riskLevel" field. To use it instead of the custom field, send the value
#   under "riskLevel" where the body is built in build_seychelles_payload()
#   (and map the score to FXBO's levels, e.g. Low/Medium/High, if required).
FXBO_CF_RISK_SCORE = "custom_sumsub_risk_score"
FXBO_CF_LEVEL_NAME = "custom_sumsub_level_name"
FXBO_CF_VERIFICATION_STATUS = "custom_sumsub_verification_status"
FXBO_CF_REJECT_LABEL = "custom_sumsub_reject_label"
FXBO_CF_REJECT_TYPE = "custom_sumsub_reject_type"
# Tier 1 result: only sent when the Tier 1 review is finished, so later
# Tier 2 events never overwrite it.
FXBO_CF_SC_TIER1 = "custom_sc_tier1"
SC_TIER1_VERIFIED = "Approved"
SC_TIER1_REJECTED = "Rejected"

# Questionnaire ids (Seychelles questionnaire, section "aboutYou").
Q_SECTION_ABOUT_YOU = "aboutYou"
Q_ITEM_NATIONALITY = "nationality"
Q_ITEM_COUNTRY_OF_RESIDENCE = "countryOfResidence"

TIER_1_MARKER = "tier 1"

# Sumsub idDocTypes used as proof of identity / proof of address.
POI_NATIONALITY_DOC_TYPES = {"PASSPORT", "ID_CARD"}
POA_DOC_TYPES = {"UTILITY_BILL", "UTILITY_BILL2", "BANK_STATEMENT", "PROOF_OF_RESIDENCE"}

SOURCE_QUESTIONNAIRE = "questionnaire"
SOURCE_POI = "poi"
SOURCE_POA = "poa"

# Sumsub flow levels after Tier 2 (from the Seychelles Sumsub workflow).
# TODO (pending: Sumsub dashboard): confirm these are the exact level names.
SUMSUB_GEO_LOCATION_POA_LEVEL = "Geo Location POA"
SUMSUB_SOW_LEVEL = "SOW"
SUMSUB_LOW_MEDIUM_RISK_TAGS = {"low Risk", "medium Risk"}
# Levels where the client gets verified / rejected in FXBO.
FXBO_VERIFY_LEVELS = {SUMSUB_GEO_LOCATION_POA_LEVEL.lower(), SUMSUB_SOW_LEVEL.lower()}
# Wait after Tier 1 is approved before moving to Tier 2, so Sumsub's workflow
# has added the risk tag (Low / Medium / High Risk) first.
TIER_1_TO_TIER_2_DELAY_SECONDS = 10

# FXBO documents. Uploads are tagged with the Sumsub resource id in the
# description, so a document already in FXBO is never uploaded twice even
# though nothing is stored on our side.
FXBO_DOCS_URL = f"{FX_BACK_OFFICE_REST_API_BASE_URL}{FX_BACK_OFFICE_SUBMIT_DOCUMENT_ENDPOINT}"
FXBO_DOCS_LIST_URL = f"{FX_BACK_OFFICE_REST_API_BASE_URL}/rest/documents"
FXBO_HTTP_TIMEOUT = 30.0
FXBO_DOC_TAG = "SUMSUB:{resource_id}"
# TODO (pending: FXBO document type): Seychelles documents use the same FXBO
#   document config as Daman (60). Change here if Seychelles needs its own.
FXBO_SEYCHELLES_DOCUMENT_CONFIG_ID = CRM_APPLICANT_DOCUMENT_ID
MAX_DOCUMENT_BYTES = 40 * 1024 * 1024
FXBO_DOC_TAG_RE = re.compile(r"SUMSUB:(\S+) ")

# FXBO document status follows the document's own Sumsub review result.
FXBO_DOC_APPROVED = "approved"
FXBO_DOC_DECLINED = "declined"
FXBO_DOC_PENDING = "pending"


def _use_seychelles_credentials() -> None:
    sumsub_token.set(settings.daman_seychelles_sumsub_app_token)
    sumsub_secret.set(settings.daman_seychelles_sumsub_secret)
    sumsub_base_url.set(SUMSUB_SEYCHELLES_BASE_URL)


def is_tier_1_level(level_name: Optional[str]) -> bool:
    name = (level_name or "").strip().lower()
    return name == SUMSUB_SEYCHELLES_TIER_1_NAME.lower() or TIER_1_MARKER in name


def is_verified(app_one: dict) -> bool:
    review = app_one.get("review") or {}
    answer = (review.get("reviewResult") or {}).get("reviewAnswer")
    return review.get("reviewStatus") == "completed" and answer == "GREEN"


def is_rejected(app_one: dict) -> bool:
    review = app_one.get("review") or {}
    answer = (review.get("reviewResult") or {}).get("reviewAnswer")
    return review.get("reviewStatus") == "completed" and answer == "RED"


def _level(app_one: dict) -> str:
    return (app_one.get("levelName") or "").strip().lower()


def _tags(app_one: dict) -> set[str]:
    return {
        str(tag).strip().casefold()
        for tag in (app_one.get("tags") or [])
        if isinstance(tag, str)
    }



def is_tier_1_approved(app_one: dict) -> bool:
    return is_tier_1_level(app_one.get("levelName")) and is_verified(app_one)


def is_low_or_medium_risk(app_one: dict) -> bool:
    return bool(
        _tags(app_one) & SUMSUB_LOW_MEDIUM_RISK_TAGS
    )


def fxbo_verification(app_one: dict) -> Optional[bool]:
    """True (verify) / False (reject) in FXBO, or None to leave it unchanged.

    Only decided on "SOW" or "Geo Location POA": approved -> True,
    rejected -> False. Every other level leaves FXBO's verification alone.
    """
    if _level(app_one) not in FXBO_VERIFY_LEVELS:
        return None
    if is_verified(app_one):
        return True
    if is_rejected(app_one):
        return False
    return None


def _questionnaire_value(app_one: dict, section: str, item: str) -> Optional[str]:
    for q in reversed(app_one.get("questionnaires") or []):
        value = (
            ((q.get("sections") or {}).get(section) or {})
            .get("items", {})
            .get(item, {})
            .get("value")
        )
        if value:
            return str(value)
    return None


def extract_risk_score(app_one: dict) -> Optional[float]:
    """Questionnaire score computed by Sumsub from the option scores.

    Falls back to summing the per-item scores when the total is absent.
    """
    for q in reversed(app_one.get("questionnaires") or []):
        if q.get("score") is not None:
            return round(float(q["score"]), 2)
        total, found = 0.0, False
        for section in (q.get("sections") or {}).values():
            for item in ((section or {}).get("items") or {}).values():
                score = (item or {}).get("score")
                if score is not None:
                    total += float(score)
                    found = True
        if found:
            return round(total, 2)
    return None


def extract_poi_nationality(app_one: dict) -> Optional[str]:
    info = app_one.get("info") or {}
    id_docs = info.get("idDocs") or []
    for doc in id_docs:
        if doc.get("idDocType") in POI_NATIONALITY_DOC_TYPES and doc.get("nationality"):
            return doc["nationality"]
    if info.get("nationality"):
        return info["nationality"]
    for doc in id_docs:
        if doc.get("idDocType") in POI_NATIONALITY_DOC_TYPES and doc.get("country"):
            return doc["country"]
    return None


# TODO (pending: sample applicant JSON): in the Sumsub flow, low/medium-risk
#   clients do "Geo Location POA" instead of uploading a POA document. Where
#   Sumsub stores that country is not confirmed yet; until then this falls back
#   to info.addresses, and if nothing is found the country is not sent.
def extract_poa_country(app_one: dict) -> Optional[str]:
    info = app_one.get("info") or {}
    for doc in info.get("idDocs") or []:
        if doc.get("idDocType") in POA_DOC_TYPES:
            country = doc.get("country") or (doc.get("address") or {}).get("country")
            if country:
                return country
    for address in info.get("addresses") or []:
        if address.get("country"):
            return address["country"]
    return None


def tier_1_result(app_one: dict) -> Optional[str]:
    """"Approved" / "Rejected" for a finished Tier 1 review, else None."""
    if not is_tier_1_level(app_one.get("levelName")):
        return None
    review = app_one.get("review") or {}
    if review.get("reviewStatus") != "completed":
        return None
    answer = (review.get("reviewResult") or {}).get("reviewAnswer")
    if answer == "GREEN":
        return SC_TIER1_VERIFIED
    if answer == "RED":
        return SC_TIER1_REJECTED
    return None


def extract_verification_status(app_one: dict) -> str:
    review = app_one.get("review") or {}
    status = review.get("reviewStatus")
    if status == "completed":
        return (review.get("reviewResult") or {}).get("reviewAnswer") or status
    return status or NOT_APPLICABLE


def build_seychelles_payload(
    app_one: dict, level_name_for_fxbo: Optional[str] = None
) -> Dict[str, Any]:
    """Profile update for FXBO. Built on every event, whatever the level.

    Tier 1 (not yet approved): nationality and residence from the questionnaire.
    Tier 2 onwards, or approved: from the POI and POA documents, which exist
    from Tier 2 on; a field whose document is not there yet (e.g. POA before
    Geo Location POA / EDD) falls back to the questionnaire answer.

    level_name_for_fxbo: the level to show in FXBO when the client was just
    moved (e.g. to Tier 2); every rule still uses the level the event was for.
    """
    level_name = app_one.get("levelName")
    verified = is_verified(app_one)
    q_nationality = _questionnaire_value(app_one, Q_SECTION_ABOUT_YOU, Q_ITEM_NATIONALITY)
    q_residence = _questionnaire_value(app_one, Q_SECTION_ABOUT_YOU, Q_ITEM_COUNTRY_OF_RESIDENCE)

    if is_tier_1_level(level_name) and not verified:
        nationality, nationality_source = q_nationality, SOURCE_QUESTIONNAIRE
        residence, residence_source = q_residence, SOURCE_QUESTIONNAIRE
    else:
        poi_nationality = extract_poi_nationality(app_one)
        poa_residence = extract_poa_country(app_one)
        nationality, nationality_source = (
            (poi_nationality, SOURCE_POI) if poi_nationality else (q_nationality, SOURCE_QUESTIONNAIRE)
        )
        residence, residence_source = (
            (poa_residence, SOURCE_POA) if poa_residence else (q_residence, SOURCE_QUESTIONNAIRE)
        )
    sources = {"nationality": nationality_source, "country": residence_source}

    crm_user_int = _crm_user_id(app_one)

    review_result = (app_one.get("review") or {}).get("reviewResult") or {}
    reject_labels = review_result.get("rejectLabels") or []
    risk_score = extract_risk_score(app_one)

    body: Dict[str, Any] = {
        "user": crm_user_int,
        "customFields": {
            FXBO_CF_LEVEL_NAME: level_name_for_fxbo or level_name or NOT_APPLICABLE,
            FXBO_CF_VERIFICATION_STATUS: extract_verification_status(app_one),
            FXBO_CF_REJECT_LABEL: ",".join(reject_labels) or NOT_APPLICABLE,
            FXBO_CF_REJECT_TYPE: review_result.get("reviewRejectType") or NOT_APPLICABLE,
        },
    }

    # Risk score: read from Sumsub (GET /applicants/{id}/one) on every sync, in
    # every tier, and sent whenever Sumsub returns it. It is only left out when
    # Sumsub has no score, so a later level never overwrites it with "N/A".
    # TODO (later): save the risk score to the database when it is first read
    #   (Tier 1) and read it from the database here, so every tier sends it
    #   even when Sumsub no longer returns the questionnaire score.
    # TODO (pending: manager decision): or send as top-level "riskLevel".
    if risk_score is not None:
        body["customFields"][FXBO_CF_RISK_SCORE] = str(risk_score)

    tier_1 = tier_1_result(app_one)
    if tier_1:
        body["customFields"][FXBO_CF_SC_TIER1] = tier_1

    # Verify / reject in FXBO only on "SOW" or "Geo Location POA".
    fxbo_verified = fxbo_verification(app_one)
    if fxbo_verified is not None:
        body[FXBO_IS_VERIFIED] = fxbo_verified
        body[FXBO_VERIFIED] = fxbo_verified

    # Countries are only sent when known, so a missing value never blanks FXBO.
    nationality_a2 = alpha3_to_alpha2(nationality)
    residence_a2 = alpha3_to_alpha2(residence)
    if nationality_a2:
        body[FXBO_NATIONALITY] = nationality_a2
    else:
        logger.warning("Seychelles sync: no nationality for applicant %s", app_one.get("id"))
    if residence_a2:
        body[FXBO_COUNTRY_OF_RESIDENCE] = residence_a2
    else:
        logger.warning(
            "Seychelles sync: no country of residence for applicant %s", app_one.get("id")
        )

    return {"sources": sources, "fxbo_verified": fxbo_verified, "body": body}


def _crm_user_id(app_one: dict) -> int:
    try:
        return int(str(app_one.get("externalUserId") or "").split(":")[-1])
    except ValueError:
        raise AppError("Malformed external_user_id.", 500)


def _fxbo_headers() -> Dict[str, str]:
    return {
        "Authorization": f"Bearer {settings.fx_back_office_token}",
        "Accept": "application/json",
        "Content-Type": "application/json",
    }


async def _sumsub_request(method: str, request_target: str) -> httpx.Response:
    """Signed Sumsub call with the Seychelles credentials set for this request."""
    ts = str(int(time.time()))
    sig = hmac.new(
        sumsub_secret.get().encode(),
        (ts + method + request_target).encode(),
        hashlib.sha256,
    ).hexdigest()
    headers = {
        X_APP_TOKEN_HDR: sumsub_token.get(),
        X_APP_ACCESS_TS_HDR: ts,
        X_APP_ACCESS_SIG_HDR: sig,
        "accept": "application/json",
    }
    url = f"{sumsub_base_url.get()}{request_target}"
    try:
        async with httpx.AsyncClient(timeout=SUMSUB_TIMEOUT) as client:
            return await client.request(method, url, headers=headers)
    except httpx.RequestError:
        logger.exception("Seychelles: Sumsub %s %s failed", method, request_target)
        raise AppError("Unable to reach Sumsub API.", 502)


# --- Documents: Sumsub -> FXBO, in memory only ------------------------------


def _document_extension(content_type: str, file_name: Optional[str]) -> str:
    if file_name and "." in file_name:
        return ""
    ctype = (content_type or "").lower()
    for marker, ext in (("pdf", ".pdf"), ("png", ".png"), ("gif", ".gif"), ("jp", ".jpg")):
        if marker in ctype:
            return ext
    return ".pdf"


def fxbo_document_status(item: dict) -> str:
    """Sumsub document result -> FXBO document status."""
    answer = (item.get("reviewResult") or {}).get("reviewAnswer")
    if answer == "GREEN":
        return FXBO_DOC_APPROVED
    if answer == "RED":
        return FXBO_DOC_DECLINED
    return FXBO_DOC_PENDING


def _sumsub_document_decline_reason(item: dict) -> str:
    review = item.get("reviewResult") or {}
    labels = review.get("rejectLabels") or []
    reason = review.get("clientComment") or ",".join(labels) or "Rejected in Sumsub"
    return str(reason)[:255]


async def _fxbo_existing_documents(crm_user_id: int) -> Dict[str, dict]:
    """The client's FXBO documents uploaded by this sync, by Sumsub resource id."""
    async with httpx.AsyncClient(timeout=FXBO_HTTP_TIMEOUT) as client:
        try:
            resp = await client.post(
                FXBO_DOCS_LIST_URL,
                params={"version": FX_BACK_OFFICE_API_VERSION},
                headers=_fxbo_headers(),
                json={"userIds": [crm_user_id], "segment": {"limit": 500, "offset": 0}},
            )
        except httpx.HTTPError as exc:
            logger.error("Seychelles: FXBO document list transport error: %s", exc)
            raise AppError("CRM sync error (transport).", 502, safe_to_show=True)
    if resp.status_code != 200:
        logger.error("Seychelles: FXBO document list %s: %s", resp.status_code, resp.text)
        raise AppError(f"CRM document list rejected: {resp.text}", 502, safe_to_show=True)

    existing: Dict[str, dict] = {}
    for doc in resp.json() or []:
        match = FXBO_DOC_TAG_RE.search(str((doc or {}).get("description") or ""))
        if match:
            existing[match.group(1)] = {"id": doc.get("id"), "status": doc.get("status")}
    return existing


async def _set_fxbo_document_status(fxbo_doc_id: int, status: str, decline_reason: str) -> None:
    """Approve or decline an existing FXBO document."""
    if status == FXBO_DOC_APPROVED:
        url, body = f"{FXBO_DOCS_LIST_URL}/{fxbo_doc_id}/approve", {"comment": "Approved in Sumsub"}
    elif status == FXBO_DOC_DECLINED:
        url, body = f"{FXBO_DOCS_LIST_URL}/{fxbo_doc_id}/decline", {
            "declineReason": decline_reason,
            "comment": "Rejected in Sumsub",
        }
    else:
        return
    async with httpx.AsyncClient(timeout=FXBO_HTTP_TIMEOUT) as client:
        try:
            resp = await client.patch(
                url,
                params={"version": FX_BACK_OFFICE_API_VERSION},
                headers=_fxbo_headers(),
                json=body,
            )
        except httpx.HTTPError as exc:
            logger.error("Seychelles: FXBO document status transport error: %s", exc)
            raise AppError("CRM sync error (transport).", 502, safe_to_show=True)
    if resp.status_code != 200:
        logger.error("Seychelles: FXBO document %s -> %s: %s %s", fxbo_doc_id, status, resp.status_code, resp.text)
        raise AppError(f"CRM document status rejected: {resp.text}", 502, safe_to_show=True)


async def _upload_document_to_fxbo(
    crm_user_id: int,
    resource_id: str,
    label: str,
    file_name: str,
    payload: bytes,
    status: str = FXBO_DOC_PENDING,
) -> None:
    body = {
        "user": crm_user_id,
        "config": FXBO_SEYCHELLES_DOCUMENT_CONFIG_ID,
        "status": status,
        "description": f"{FXBO_DOC_TAG.format(resource_id=resource_id)} {label}: {file_name}",
        "isUploadedByClient": True,
        "data": {
            "file": {"value": {"name": file_name, "file": base64.b64encode(payload).decode("ascii")}},
            "upload": {"value": True},
        },
    }
    async with httpx.AsyncClient(timeout=FXBO_HTTP_TIMEOUT) as client:
        try:
            resp = await client.post(
                FXBO_DOCS_URL,
                params={"version": FX_BACK_OFFICE_API_VERSION},
                headers=_fxbo_headers(),
                json=body,
            )
        except httpx.HTTPError as exc:
            logger.error("Seychelles: FXBO document upload transport error: %s", exc)
            raise AppError("CRM sync error (transport).", 502, safe_to_show=True)
    if resp.status_code not in (200, 201):
        logger.error("Seychelles: FXBO document upload %s: %s", resp.status_code, resp.text)
        raise AppError(f"CRM document upload rejected: {resp.text}", 502, safe_to_show=True)


async def sync_seychelles_documents(app_one: dict) -> Dict[str, int]:
    """Copy every active Sumsub document to FXBO without saving it anywhere.

    Each file is uploaded once, with the FXBO status matching its Sumsub result
    (GREEN -> approved, RED -> declined, otherwise pending). On later events a
    document already in FXBO is approved or declined when Sumsub's decision
    changes. Failures are logged per document and never stop the rest.
    """
    counts = {"uploaded": 0, "already_in_fxbo": 0, "status_updated": 0, "failed": 0}
    aid = app_one.get("id")
    inspection_id = app_one.get("inspectionId")
    if not inspection_id:
        logger.info("Seychelles: no inspectionId for %s, no documents to sync", aid)
        return counts

    try:
        crm_user_id = _crm_user_id(app_one)
        resp = await _sumsub_request(
            "GET", SUMSUB_APPLICANT_METADATA_RESOURCES_PATH.format(applicant_id=aid)
        )
        if resp.status_code != 200:
            raise AppError(f"Sumsub returned {resp.status_code}", 502)
        items: List[dict] = (resp.json() or {}).get("items") or []
        existing = await _fxbo_existing_documents(crm_user_id) if items else {}
    except AppError as e:
        logger.error("Seychelles: document sync for %s could not start: %s", aid, e)
        counts["failed"] = 1
        return counts

    for item in items:
        resource_id = str(item.get("id") or "").strip()
        if not resource_id or item.get("deactivated") is True:
            continue
        status = fxbo_document_status(item)
        in_fxbo = existing.get(resource_id)
        if in_fxbo:
            counts["already_in_fxbo"] += 1
            # Sumsub's decision changed: move the FXBO document to match.
            if status != FXBO_DOC_PENDING and in_fxbo.get("status") != status and in_fxbo.get("id"):
                try:
                    await _set_fxbo_document_status(
                        in_fxbo["id"], status, _sumsub_document_decline_reason(item)
                    )
                    counts["status_updated"] += 1
                except AppError as e:
                    counts["failed"] += 1
                    logger.error(
                        "Seychelles: document %s of %s status not updated: %s", resource_id, aid, e
                    )
            continue

        id_doc_def = item.get("idDocDef") or {}
        doc_type = id_doc_def.get("idDocType") or item.get("source") or "DOCUMENT"
        doc_subtype = id_doc_def.get("idDocSubType")
        label = f"{doc_type}/{doc_subtype}" if doc_subtype else doc_type
        original_name = (item.get("fileMetadata") or {}).get("fileName")

        try:
            doc_resp = await _sumsub_request(
                "GET",
                SUMSUB_IMAGE_DOCUMENT_PATH.format(
                    inspectionId=inspection_id, imageId=resource_id
                ),
            )
            if doc_resp.status_code != 200:
                raise AppError(f"Sumsub returned {doc_resp.status_code}", 502)
            payload = doc_resp.content or b""
            if len(payload) > MAX_DOCUMENT_BYTES:
                raise AppError("Document exceeds 40MB limit.", 400)
            file_name = original_name or resource_id
            file_name += _document_extension(doc_resp.headers.get("Content-Type", ""), original_name)
            await _upload_document_to_fxbo(
                crm_user_id, resource_id, label, file_name, payload, status
            )
            counts["uploaded"] += 1
        except AppError as e:
            counts["failed"] += 1
            logger.error("Seychelles: document %s of %s not synced: %s", resource_id, aid, e)

    logger.info("Seychelles: documents for %s: %s", aid, counts)
    return counts


# --- Level moves in Sumsub ----------------------------------------------------


async def move_to_tier_2(applicant_id: str) -> None:
    request_target = (
        SUMSUB_CHANGE_LEVEL_PATH.format(applicantId=applicant_id)
        + "?"
        + urlencode({"name": SUMSUB_SEYCHELLES_TIER_2_NAME})
    )
    resp = await _sumsub_request("POST", request_target)
    if resp.status_code != 200:
        logger.error(
            "Seychelles: moveToLevel Tier 2 failed %s for %s: %s",
            resp.status_code,
            applicant_id,
            resp.text,
        )
        raise AppError(f"Sumsub moveToLevel returned {resp.status_code}", 502)
    logger.info("Seychelles: moved %s back to %s", applicant_id, SUMSUB_SEYCHELLES_TIER_2_NAME)


def current_level_name(app_one: dict, webhook_level_name: Optional[str] = None) -> Optional[str]:
    review = app_one.get("review") or {}
    return app_one.get("levelName") or review.get("levelName") or webhook_level_name or None


def is_seychelles_level(level_name: Optional[str]) -> bool:
    return SEYCHELLES_MARKER in (level_name or "").lower()


def is_seychelles_applicant(app_one: dict) -> bool:
    client_id = app_one.get("clientId")
    if client_id:
        return client_id == SEYCHELLES_CLIENT_ID
    return is_seychelles_level(app_one.get("levelName"))


def _parse_sumsub_datetime(value: Optional[str]) -> datetime:
    try:
        return datetime.strptime(str(value), "%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        return datetime.now()


async def save_seychelles_applicant(
    session: AsyncSession,
    app_one: dict,
    *,
    event_type: str,
    correlation_id: Optional[str] = None,
    sandbox_mode: bool = False,
) -> None:
    """Upsert the applicant row only. The questionnaire is never saved."""
    review = app_one.get("review") or {}
    review_result = review.get("reviewResult") or {}
    reject_labels = review_result.get("rejectLabels") or []
    user_id = get_current_user_id()
    now = datetime.now()

    params = {
        "applicant_id": app_one.get("id"),
        "external_user_id": app_one.get("externalUserId") or "",
        "client_id": app_one.get("clientId"),
        "sandbox_mode": sandbox_mode,
        "inspection_id": app_one.get("inspectionId"),
        "correlation_id": correlation_id,
        "level_name": app_one.get("levelName"),
        "event_type": event_type,
        "created_at": _parse_sumsub_datetime(app_one.get("createdAt")),
        "review_status": review.get("reviewStatus"),
        "review_result": review_result.get("reviewAnswer"),
        "created_by": user_id,
        "updated_at": now,
        "updated_by": user_id,
        "is_active": True,
        "reject_labels": ",".join(reject_labels) or NOT_APPLICABLE,
    }
    try:
        await session.execute(
            text(load_sql("sumsub_applicants/create_sumsub_applicant.sql")), params
        )
        await session.commit()
    except SQLAlchemyError:
        await session.rollback()
        logger.exception("Seychelles: DB error saving applicant %s", app_one.get("id"))
        raise


async def sync_seychelles_applicant(
    session: AsyncSession,
    applicant_id: str,
    *,
    event_type: str,
    correlation_id: Optional[str] = None,
    sandbox_mode: bool = False,
    webhook_level_name: Optional[str] = None,
) -> Dict[str, Any]:
    aid = (applicant_id or "").strip()
    if not aid:
        raise AppError("Missing applicant_id.", 400, safe_to_show=True)

    _use_seychelles_credentials()
    app_one = await fetch_sumsub_applicant(aid)
    # Sumsub's applicant data has no top-level "levelName": the current level is
    # in review.levelName. Normalise it so every step below can read it.
    app_one = {**app_one, "levelName": current_level_name(app_one, webhook_level_name)}

    level_name = app_one.get("levelName")
    if not is_seychelles_applicant(app_one):
        logger.info(
            "Seychelles: skipping %s (clientId=%s, level=%s), not a Seychelles applicant",
            aid,
            app_one.get("clientId"),
            level_name,
        )
        return {"status": "skipped", "reason": f"Not a Seychelles applicant ({level_name})."}

    # 1) Applicant row (no questionnaire).
    await save_seychelles_applicant(
        session,
        app_one,
        event_type=event_type,
        correlation_id=correlation_id,
        sandbox_mode=sandbox_mode,
    )

    # 2) Documents (POI, POA, questionnaire files, ...): Sumsub -> FXBO in
    #    memory. Nothing is written to disk or to our DB.
    # TODO (pending: manager decision): documents are synced on every event.
    #   To sync them only after Sumsub approves the client, wrap this call in
    #   `if is_verified(app_one):`.
    documents = await sync_seychelles_documents(app_one)

    # 3) Level move in Sumsub (Tier 1 -> Tier 2 only). A failure is raised after the FXBO update so
    #    Sumsub retries the webhook (every step is safe to repeat).
    move_reason: Optional[str] = None
    move_error: Optional[AppError] = None
    moved = False

    if is_tier_1_approved(app_one):
        # Tier 1 approved: wait for Sumsub's workflow to tag the risk, re-read
        # the tags, and move Low / Medium Risk clients to Tier 2.
        # await asyncio.sleep(TIER_1_TO_TIER_2_DELAY_SECONDS)
        fresh = await fetch_sumsub_applicant(aid)
        if is_low_or_medium_risk(fresh):
            move_reason = "Tier 1 approved (Low / Medium Risk)"
        else:
            logger.info(
                "Seychelles: %s Tier 1 approved but not Low / Medium Risk (tags=%s), not moved",
                aid,
                fresh.get("tags"),
            )

    if move_reason:
        try:
            await move_to_tier_2(aid)
            moved = True
        except AppError as e:
            move_error = e

    # 4) Profile fields to FXBO on every event, from the questionnaire / POI / POA.
    #    Verified / rejected in FXBO only on "SOW" or "Geo Location POA".
    result = build_seychelles_payload(
        app_one, level_name_for_fxbo=SUMSUB_SEYCHELLES_TIER_2_NAME if moved else None
    )

    logger.debug("CRM /rest/users/update BODY (Seychelles) = %s", result["body"])
    await post_to_crm_update_user(result["body"])

    logger.info(
        "Seychelles applicant %s synced (event=%s, sources=%s, fxbo_verified=%s, moved=%s)",
        aid,
        event_type,
        result["sources"],
        result["fxbo_verified"],
        moved,
    )
    if move_error:
        raise move_error
    return {
        "status": "synced",
        "sources": result["sources"],
        "fxbo_verified": result["fxbo_verified"],
        "synced": result["body"],
        "documents": documents,
        "moved_to_tier_2": moved,
        "move_reason": move_reason,
    }


async def resync_seychelles_statuses(
    session: AsyncSession,
    applicant_id: str,
    *,
    event_type: str,
    correlation_id: Optional[str] = None,
    sandbox_mode: bool = False,
    webhook_level_name: Optional[str] = None,
) -> Dict[str, Any]:
    """Statuses only: the applicant row and the FXBO profile fields.

    No documents and no level move.
    """
    aid = (applicant_id or "").strip()
    if not aid:
        raise AppError("Missing applicant_id.", 400, safe_to_show=True)

    _use_seychelles_credentials()
    app_one = await fetch_sumsub_applicant(aid)
    app_one = {**app_one, "levelName": current_level_name(app_one, webhook_level_name)}

    level_name = app_one.get("levelName")
    if not is_seychelles_applicant(app_one):
        return {"status": "skipped", "reason": f"Not a Seychelles applicant ({level_name})."}

    await save_seychelles_applicant(
        session,
        app_one,
        event_type=event_type,
        correlation_id=correlation_id,
        sandbox_mode=sandbox_mode,
    )
    result = build_seychelles_payload(app_one)
    await post_to_crm_update_user(result["body"])

    logger.info("Seychelles applicant %s statuses resynced (event=%s)", aid, event_type)
    return {
        "status": "synced",
        "fxbo_verified": result["fxbo_verified"],
        "synced": result["body"],
    }


async def _sync_from_webhook(
    data: SeychellesWebhook, db: AsyncSession, event: str
) -> JSONResponse:
    result = await sync_seychelles_applicant(
        db,
        data.applicantId,
        event_type=data.type or event,
        correlation_id=data.correlationId,
        sandbox_mode=data.sandboxMode,
        webhook_level_name=data.levelName,
    )
    return JSONResponse(
        status_code=200,
        content=make_response(result, 200, f"Seychelles {event}: {result['status']}."),
    )


@router.post(
    "/create",
    response_model=GenericResponse[dict],
    dependencies=[Depends(require_sumsub)],
)
async def api_seychelles_create(data: SeychellesWebhook, db: AsyncSession = Depends(get_db)):
    return await _sync_from_webhook(data, db, "applicantCreated")


@router.post(
    "/review",
    response_model=GenericResponse[dict],
    dependencies=[Depends(require_sumsub)],
)
async def api_seychelles_review(data: SeychellesWebhook, db: AsyncSession = Depends(get_db)):
    return await _sync_from_webhook(data, db, "applicantReviewed")


@router.post(
    "/lvl-changed",
    response_model=GenericResponse[dict],
    dependencies=[Depends(require_sumsub)],
)
async def api_seychelles_level_changed(
    data: SeychellesWebhook, db: AsyncSession = Depends(get_db)
):
    return await _sync_from_webhook(data, db, "applicantLevelChanged")


@router.post(
    "/tag-changed",
    response_model=GenericResponse[dict],
    dependencies=[Depends(require_sumsub)],
)
async def api_seychelles_tag_changed(
    data: SeychellesWebhook, db: AsyncSession = Depends(get_db)
):
    """applicantTagsChanged: resync the applicant's statuses only."""
    result = await resync_seychelles_statuses(
        db,
        data.applicantId,
        event_type=data.type or "applicantTagsChanged",
        correlation_id=data.correlationId,
        sandbox_mode=data.sandboxMode,
        webhook_level_name=data.levelName,
    )
    return JSONResponse(
        status_code=200,
        content=make_response(result, 200, f"Seychelles applicantTagsChanged: {result['status']}."),
    )


@router.post(
    "/sync",
    response_model=GenericResponse[dict],
    dependencies=[Depends(require_superadmin)],
)
async def api_seychelles_manual_sync(data: SeychellesSync, db: AsyncSession = Depends(get_db)):
    result = await sync_seychelles_applicant(db, data.applicant_id, event_type="manualSync")
    return JSONResponse(
        status_code=200,
        content=make_response(result, 200, f"Seychelles manual sync: {result['status']}."),
    )


@router.post(
    "/change-lvl",
    response_model=GenericResponse[dict],
    dependencies=[Depends(require_sumsub)],
)
async def api_seychelles_change_level(data: SeychellesChangeLevel):
    """Wait 10 seconds, then move the client to Seychelles Tier 2 in Sumsub."""
    aid = data.applicantId.strip()
    if not aid:
        raise AppError("Missing applicantId.", 400, safe_to_show=True)

    await asyncio.sleep(TIER_1_TO_TIER_2_DELAY_SECONDS)
    _use_seychelles_credentials()
    await move_to_tier_2(aid)
    return JSONResponse(
        status_code=200,
        content=make_response(
            {"applicantId": aid, "levelName": SUMSUB_SEYCHELLES_TIER_2_NAME},
            200,
            f"Applicant moved to {SUMSUB_SEYCHELLES_TIER_2_NAME}.",
        ),
    )