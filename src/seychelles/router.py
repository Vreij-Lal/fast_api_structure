"""Seychelles (damanmarkets_seychelles) Sumsub -> FXBO sync.

Everything for Seychelles lives on this page. On each event:
1. the applicant row is saved to `sumsub_applicants` (the only thing saved);
2. approved documents (passport / ID, selfie, POA, others) are downloaded from
   Sumsub and uploaded straight to their own FXBO document type, named after
   what they are, in memory: nothing is written to disk or DB;
3. level move in Sumsub: Tier 1 approved and tagged Low / Medium Risk: wait
   10 seconds, then move to Tier 2. "SOW" / "Geo Location POA" never move;
4. the profile fields are always sent to FXBO; from Tier 2 on, nationality and
   residence come from the POI / POA. The client is verified in FXBO only when
   approved on "SOW", "Geo Location POA" or (not High Risk) "EDD POA Upload
   Level", and un-verified when rejected on SOW / Geo Location POA.
5. FXBO first: the risk level (Sumsub risk tag) and risk score are sent to
   FXBO before the documents, questionnaire and the rest of the profile.
Every request from Sumsub is written to sumsub_seychelles_sumsub_request_log,
and every request to FXBO to sumsub_seychelles_request_log (with what it was
for, e.g. "sync questionnaire", "upload document: Passport").
The Seychelles questionnaire uses a different schema from the Daman one, so it
is never saved: it is read live from Sumsub and only its values go to FXBO.
"""
import asyncio
import base64
from collections import defaultdict
from contextvars import ContextVar
import hashlib
import hmac
import json
import re
import time
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import urlencode

import httpx

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict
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
from src.crm.service import (
    alpha3_to_alpha2,
    answer,
    fetch_sumsub_applicant,
    post_to_crm_questionnaire,
    post_to_crm_update_user,
)
from src.database.core import SessionLocal, load_sql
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
    """Sumsub webhook payload; the fields this flow reads. Every other field is
    kept, so the whole request goes to the audit log."""

    model_config = ConfigDict(extra="allow")

    applicantId: str
    levelName: Optional[str] = None
    type: Optional[str] = None
    correlationId: Optional[str] = None
    sandboxMode: bool = False


class SeychellesSync(BaseModel):
    applicant_id: str


class SeychellesChangeLevel(BaseModel):
    model_config = ConfigDict(extra="allow")

    applicantId: str


# FXBO /rest/users/update (UserUpdateRequest in the FXBO swagger). Top-level
# keys are FXBO user fields, the rest go under "customFields".
FXBO_NATIONALITY = "nationality"
FXBO_COUNTRY_OF_RESIDENCE = "country"
FXBO_CITY = "city"
FXBO_ADDRESS = "address"
FXBO_ZIP_CODE = "zipCode"
# FXBO has no separate verify endpoint: a client is verified through
# /rest/users/update. The swagger exposes both flags, so both are sent.
FXBO_IS_VERIFIED = "isVerified"
FXBO_VERIFIED = "verified"
# Regulatory information, sent as top-level user fields like the Daman PEP sync
# (src/crm/service.py sync_user_pep_status): "pep" and "riskLevel".
FXBO_PEP = "pep"
FXBO_RISK_LEVEL = "riskLevel"
# Sumsub risk tag -> FXBO riskLevel.
# TODO (pending: FXBO values): confirm the values FXBO's risk dropdown uses.
SUMSUB_RISK_TAG_TO_FXBO = {
    "low risk": "low",
    "medium risk": "medium",
    "high risk": "high",
}
# FXBO custom fields (created in FXBO admin; custom_sumsub_reject_label is the
# same field the Daman sync uses). Names must match FXBO exactly.
# The questionnaire risk score goes to a custom field; the risk level (Sumsub
# risk tag) goes to FXBO's own "riskLevel" (see FXBO_RISK_LEVEL).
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
Q_ITEM_PEP = "areYouAPoliticallyEx"

# FXBO questionnaire (application) for the Seychelles Sumsub questionnaire;
# its fields are in docs/seychelles-questionnaire.yaml.
FXBO_SEYCHELLES_QUESTIONNAIRE_CONFIG_ID = 63
FXBO_SEYCHELLES_QUESTIONNAIRE_TITLE = "Seychelles Sumsub Questionnaire"
FXBO_APPLICATIONS_LIST_URL = f"{FX_BACK_OFFICE_REST_API_BASE_URL}/rest/applications"
# "type" filter of POST /rest/applications for questionnaires.
FXBO_APPLICATION_TYPE_QUESTIONNAIRE = "questionnaire"

_YES_NO = {"1": "Yes", "2": "No"}
# (Sumsub section, Sumsub item, FXBO field, "text" / "checkbox", option titles).
# Sumsub returns the option value ("1", "2", ...); FXBO gets its title.
SEYCHELLES_QUESTIONNAIRE_FIELDS = [
    ("aboutYou", "dateOfBirth", "date_of_birth", "text", None),
    ("aboutYou", "nationality", "nationality", "text", None),
    ("aboutYou", "countryOfResidence", "country_of_residence", "text", None),
    ("aboutYou", "areYouAPoliticallyEx", "politically_exposed_person", "checkbox", _YES_NO),
    ("yourFinancialBackgro", "currentEmploymentSta", "employment_status", "text", {
        "1": "Employed", "2": "Self-employed", "3": "Retired", "4": "Student", "5": "Unemployed",
    }),
    ("yourFinancialBackgro", "whichIndustry", "industry", "text", {
        "1": "Technology, Telecommunications & Education",
        "2": "Education, Healthcare, Pharmaceuticals & Insurance",
        "3": "Agriculture & Food Production",
        "4": "Retail, Wholesale, Hospitality, Tourism",
        "5": "Import/Export, Wholesale & International Trade",
        "6": "Manufacturing & Industrial Activities",
        "7": "Media, Advertising, Entertainment",
        "8": "Government, Defence & Public Administration",
        "9": "Other / Miscellaneous Activities",
        "10": "Financial Services, Banking, Securities & Asset Management",
        "11": "Virtual Assets, Online Trading Platforms, Money Services, FX & Remittance",
        "12": "Precious Metals, Gems, Mining & High-Value Goods Dealers",
        "13": "Lawyers, Notaries, Accounting, Audit & Corporate Services",
        "14": "Construction, Engineering & Real Estate (Agents/Brokers/Developers)",
        "15": "NPOs, NGOs & Charities",
        "16": "Shipping, Maritime & Port Services",
    }),
    ("yourFinancialBackgro", "22WhereWillTheMoneyY", "source_of_funds", "text", {
        "1": "Salary", "2": "Business Income", "3": "Savings", "4": "Investments",
        "5": "Pension", "6": "Inheritance", "7": "Loan", "8": "Other",
    }),
    ("yourFinancialBackgro", "whatIsYourAnnualInco", "annual_income", "text", {
        "1": "Below USD 10,000", "2": "10,000-50,000", "3": "50,000-250,000",
        "4": "250,000-500,000", "5": "Above 500,000",
    }),
    ("yourFinancialBackgro", "whatIsYourTotalLiqui", "total_liquid_wealth", "text", {
        "1": "Below USD 2,000", "2": "2,000–10,000", "3": "10,000–50,000",
        "4": "50,000–250,000", "5": "250,000–1,000,000", "6": "Above 1,000,000",
    }),
    ("yourFinancialBackgro", "doYouHaveATaxIdentif", "has_tin", "checkbox", _YES_NO),
    ("yourFinancialBackgro", "enterTin", "tin", "text", None),
    ("yourFinancialBackgro", "specifyReasonOfNotHa", "no_tin_reason", "text", {
        "1": "My country of tax residence doesn't issue TINs",
        "2": "I'm unable to obtain a TIN or equivalent number",
        "3": "No TIN required",
    }),
    ("yourFinancialBackgro", "enterReason", "no_tin_explanation", "text", None),
    ("yourFinancialBackgro", "crsSelfcertification", "crs_self_certification", "checkbox", None),
    ("yourTradingExperienc", "haveYouTradedCfdsOrF", "traded_leveraged_products", "checkbox", _YES_NO),
    ("yourTradingExperienc", "roughlyHowManyTrades", "trades_last_3_years", "text", {
        "1": "<10", "2": "10-40", "3": "40-100", "4": "100+",
    }),
    ("yourTradingExperienc", "professionalOrEducat", "financial_markets_experience", "text", {
        "1": "Work in financial services", "2": "Hold a qualification",
        "3": "Both", "4": "Neither",
    }),
    ("yourTradingExperienc", "riskAcknowledgement", "risk_acknowledgement", "checkbox", None),
]

TIER_1_MARKER = "tier 1"

# Sumsub idDocTypes used as proof of identity / proof of address.
POI_NATIONALITY_DOC_TYPES = {"PASSPORT", "ID_CARD"}
POA_DOC_TYPES = {
    "UTILITY_BILL", "UTILITY_BILL2", "BANK_STATEMENT", "PROOF_OF_RESIDENCE", "PROOF_OF_RESIDENCE2",
}

SOURCE_QUESTIONNAIRE = "questionnaire"
SOURCE_POI = "poi"
SOURCE_POA = "poa"

# Sumsub flow levels after Tier 2 (from the Seychelles Sumsub workflow).
# TODO (pending: Sumsub dashboard): confirm these are the exact level names.
SUMSUB_GEO_LOCATION_POA_LEVEL = "Geo Location POA"
SUMSUB_SOW_LEVEL = "SOW"
SUMSUB_EDD_POA_LEVEL = "EDD POA Upload Level"
SUMSUB_LOW_MEDIUM_RISK_TAGS = {"low risk", "medium risk"}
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
FXBO_USERS_UPDATE_URL = f"{FX_BACK_OFFICE_REST_API_BASE_URL}/rest/users/update"
FXBO_APPLICATIONS_NEW_URL = f"{FX_BACK_OFFICE_REST_API_BASE_URL}/rest/applications/new"
FXBO_HTTP_TIMEOUT = 30.0
FXBO_DOC_TAG = "SUMSUB:{resource_id}"
# FXBO document types (configs). Passport / ID, selfie and POA each go to
# their own document type; every other approved document goes to config 60.
FXBO_DOC_CONFIG_POI = 30
FXBO_DOC_CONFIG_SELFIE = 62
FXBO_DOC_CONFIG_POA = 31
FXBO_DOC_CONFIG_OTHER = CRM_APPLICANT_DOCUMENT_ID

# Data field keys of each FXBO document type: FXBO turns each field label of
# the config into a snake_case key ("Front Side" -> "front_side"), as its
# validation errors show.
FXBO_POI_FIELD_EXPIRY = "date_of_expiry"  # meta: sets the document's expiresAt
FXBO_POI_FIELD_NUMBER = "document_number"  # meta: sets idNumber
FXBO_POI_FIELD_TYPE = "type"  # meta: sets idType
FXBO_POI_FIELD_COUNTRY = "country_of_issue"  # meta: sets user.custom_country_of_birth
FXBO_POI_FIELD_FRONT = "front_side"
FXBO_POI_FIELD_BACK = "back_side"
FXBO_POA_FIELD_COUNTRY = "country"  # meta: user.country, only if empty
FXBO_POA_FIELD_CITY = "city"  # meta: user.city, only if empty
FXBO_POA_FIELD_ADDRESS = "address"  # meta: user.address, only if empty
FXBO_POA_FIELD_POSTCODE = "postal_code"  # meta: user.zipCode, only if empty
FXBO_FIELD_FILE = "file"
FXBO_FIELD_UPLOAD = "upload"
FXBO_OTHER_FIELD_FILE = FXBO_FIELD_FILE
FXBO_OTHER_FIELD_UPLOAD = FXBO_FIELD_UPLOAD

# Sumsub idDocType -> FXBO document type.
SUMSUB_POI_DOC_TYPES = {"PASSPORT", "ID_CARD", "RESIDENCE_PERMIT", "DRIVERS"}
SUMSUB_SELFIE_DOC_TYPES = {"SELFIE", "VIDEO_SELFIE"}
# Images Sumsub takes during liveness are the selfie, whatever their type.
SUMSUB_SELFIE_SOURCES = {"liveness"}

# Sumsub idDocType -> the "Type" choice in the FXBO passport / ID config.
FXBO_POI_TYPES = {
    "PASSPORT": "passport",
    "ID_CARD": "national id",
    "RESIDENCE_PERMIT": "residence permit",
    "DRIVERS": "driving license",
}

# File size limits from the FXBO configs (passport / ID and POA: 10MB).
MAX_DOCUMENT_BYTES_BY_CONFIG = {
    FXBO_DOC_CONFIG_POI: 10 * 1024 * 1024,
    FXBO_DOC_CONFIG_POA: 10 * 1024 * 1024,
}

# Sumsub idDocType / idDocSubType -> the name shown in FXBO. Types not listed
# use their Sumsub name in title case (e.g. "INCOME_SOURCE" -> "Income Source").
SUMSUB_DOC_NAMES = {
    "PASSPORT": "Passport",
    "ID_CARD": "ID Card",
    "DRIVERS": "Driving Licence",
    "RESIDENCE_PERMIT": "Residence Permit",
    "SELFIE": "Selfie",
    "VIDEO_SELFIE": "Video Selfie",
    "UTILITY_BILL": "Utility Bill",
    "UTILITY_BILL2": "Utility Bill",
    "BANK_STATEMENT": "Bank Statement",
    "PROOF_OF_RESIDENCE": "Proof of Address",
    "INCOME_SOURCE": "Proof of Income",
    "FILE_ATTACHMENT": "Questionnaire Attachment",
    "ARBITRARY_DOC": "Document",
    "OTHER": "Other Document",
    "DRIVERS_TRANSLATION": "Driving Licence Translation",
}
# Parts of Sumsub's own checks, not documents the client gave: the photo
# Sumsub cuts out of the passport and the video of the ID capture.
SUMSUB_NOT_A_DOCUMENT_TYPES = {"ID_DOC_PHOTO", "IDENTITY_VIDEO"}
SUMSUB_DOC_SIDES = {"FRONT_SIDE": "Front", "BACK_SIDE": "Back"}
MAX_DOCUMENT_BYTES = 40 * 1024 * 1024
FXBO_DOC_TAG_RE = re.compile(r"SUMSUB:(\S+)(?= )")

# FXBO document status follows the document's own Sumsub review result.
FXBO_DOC_APPROVED = "approved"
FXBO_DOC_DECLINED = "declined"
FXBO_DOC_PENDING = "pending"
FXBO_DOC_EXPIRED = "expired"
FXBO_DOCS_UPDATE_URL = f"{FX_BACK_OFFICE_REST_API_BASE_URL}/rest/documents/update"
# Sumsub reject label for an expired document ("Applicant uploaded an expired
# document", Sumsub docs: rejection-labels). With Ongoing document monitoring
# on, Sumsub re-checks expiry dates daily and asks for a new document
# (Resubmission requested) once one expires.
SUMSUB_EXPIRED_LABEL = "EXPIRATION_DATE"


# One sync at a time per applicant: Sumsub often sends two webhooks for the same
# client at once (e.g. review + tag changed), and both would see the
# questionnaire / documents as missing and send them twice. The app runs in a
# single uvicorn process, so an in-memory lock is enough.
_applicant_locks: Dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)

# Documents this process uploaded, by FXBO user and Sumsub resource id. A
# backstop for FXBO's document list: a document is never uploaded twice even
# when its SUMSUB tag cannot be read back from FXBO. Lost on restart, when the
# tags in FXBO are what prevents duplicates.
_uploaded_documents: Dict[int, Dict[str, dict]] = defaultdict(dict)


# --- Audit logs ------------------------------------------------------------------
# Every request Sumsub sends to these endpoints goes to
# sumsub_seychelles_sumsub_request_log, and every request this flow sends out
# goes to sumsub_seychelles_request_log with where it went (FXBO), what it was
# for (e.g. "sync Seychelles Tier 1 ...", "upload document: Passport") and the
# JSON: one row each time, with the time (UTC). Written in their own DB
# session, so a log row is kept whatever happens to the sync; a failed log
# write never stops the sync.
SQL_LOG_SUMSUB_REQUEST = load_sql("seychelles/insert_sumsub_request_log.sql")
SQL_INSERT_REQUEST = load_sql("seychelles/insert_request_log.sql")
REQUEST_DESTINATION_FXBO = "FXBO"
# The applicant (and its Sumsub level) the current sync is for, so request log
# rows carry them.
_log_applicant_id: ContextVar[Optional[str]] = ContextVar("seychelles_log_applicant_id", default=None)
_log_level_name: ContextVar[Optional[str]] = ContextVar("seychelles_log_level_name", default=None)

# What each FXBO request is for, when the call does not say it itself.
FXBO_REQUEST_PURPOSES = {
    "update_user": "sync {level}",
    "update_user_risk": "sync risk tag and score ({level})",
    "sync_questionnaire": "sync questionnaire",
    "list_questionnaires": "check questionnaire in FXBO",
    "document_approved": "approve document",
    "document_declined": "decline document",
    "document_expired": "expire document",
    "document_format_example": "read FXBO document format",
    "get": "read from FXBO",
}


# Log rows are written in the background, so the sync never waits for them.
# The task set keeps a reference to each until it finishes.
_log_tasks: set = set()

# One HTTP client (connection pool) per service for the whole app, so FXBO and
# Sumsub connections and their TLS handshakes are reused across requests.
_http_clients: Dict[str, Any] = {}


def _shared_http_client(name: str, timeout: float) -> Any:
    client = _http_clients.get(name)
    if client is None or getattr(client, "is_closed", False):
        client = httpx.AsyncClient(timeout=timeout)
        _http_clients[name] = client
    return client


class _SharedClient:
    """`async with _fxbo_client() as client:` hands out the shared client and
    leaves it open for the next request."""

    def __init__(self, name: str, timeout: float):
        self._name, self._timeout = name, timeout

    async def __aenter__(self) -> Any:
        return _shared_http_client(self._name, self._timeout)

    async def __aexit__(self, *exc: Any) -> bool:
        return False


def _fxbo_client() -> _SharedClient:
    return _SharedClient("fxbo", FXBO_HTTP_TIMEOUT)


def _sumsub_client() -> _SharedClient:
    return _SharedClient("sumsub", SUMSUB_TIMEOUT)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _json_or_none(value: Any) -> Optional[str]:
    if value is None:
        return None
    return json.dumps(_without_file_contents(value), default=str, ensure_ascii=False)


async def _insert_log(sql: str, params: Dict[str, Any]) -> None:
    try:
        async with SessionLocal() as log_session:
            await log_session.execute(text(sql), params)
            await log_session.commit()
    except SQLAlchemyError:
        logger.exception("Seychelles: audit log not written")


async def _write_log(sql: str, params: Dict[str, Any]) -> None:
    """Write one log row in the background; returns at once."""
    task = asyncio.get_running_loop().create_task(_insert_log(sql, params))
    _log_tasks.add(task)
    task.add_done_callback(_log_tasks.discard)


async def log_sumsub_request(payload: Dict[str, Any]) -> None:
    """A request from Sumsub, exactly as received."""
    await _write_log(SQL_LOG_SUMSUB_REQUEST, {
        "applicant_id": payload.get("applicantId"),
        "payload": json.dumps(payload, default=str, ensure_ascii=False),
        "created_at": _utc_now(),
    })


def _request_purpose(action: str, purpose: Optional[str]) -> str:
    if purpose:
        return purpose
    if action.startswith("list_documents_"):
        return "check documents in FXBO"
    template = FXBO_REQUEST_PURPOSES.get(action, action)
    return template.format(level=_log_level_name.get() or "applicant")


async def log_fxbo_request(
    action: str,
    method: str,
    url: str,
    body: Any,
    status: Optional[int],
    response_text: Optional[str],
    purpose: Optional[str] = None,
) -> None:
    """A request to FXBO; file contents are replaced by their size."""
    await _write_log(SQL_INSERT_REQUEST, {
        "applicant_id": _log_applicant_id.get(),
        "destination": REQUEST_DESTINATION_FXBO,
        "purpose": _request_purpose(action, purpose),
        "action": action,
        "method": method.upper(),
        "url": url,
        "request_body": _json_or_none(body),
        "response_status": status,
        "response_body": response_text,
        "created_at": _utc_now(),
    })


async def _fxbo_http(
    client: Any, action: str, method: str, url: str, purpose: Optional[str] = None, **kwargs: Any
) -> httpx.Response:
    """Send one FXBO request with the given httpx client and log it."""
    body = kwargs.get("json")
    try:
        resp = await getattr(client, method)(url, **kwargs)
    except httpx.HTTPError as exc:
        await log_fxbo_request(action, method, url, body, None, f"transport error: {exc}", purpose)
        raise
    await log_fxbo_request(action, method, url, body, resp.status_code, resp.text, purpose)
    return resp


async def _fxbo_shared_call(
    action: str, url: str, body: Dict[str, Any], send: Any, purpose: Optional[str] = None
) -> None:
    """Call one of the shared CRM helpers (they raise on failure) and log it."""
    try:
        await send(body)
    except AppError as exc:
        await log_fxbo_request(action, "post", url, body, getattr(exc, "status_code", None), str(exc), purpose)
        raise
    await log_fxbo_request(action, "post", url, body, 200, None, purpose)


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


def _tags(app_one: dict) -> set:
    """Applicant tags, lower-cased, so "Low Risk" and "low risk" both match."""
    return {
        str(tag).strip().casefold()
        for tag in (app_one.get("tags") or [])
        if isinstance(tag, str)
    }


def is_tier_1_approved(app_one: dict) -> bool:
    return is_tier_1_level(app_one.get("levelName")) and is_verified(app_one)


def is_low_or_medium_risk(app_one: dict) -> bool:
    return bool(_tags(app_one) & SUMSUB_LOW_MEDIUM_RISK_TAGS)


def fxbo_risk_level(app_one: dict) -> Optional[str]:
    """FXBO riskLevel from the applicant's Sumsub risk tag; None when untagged.

    The highest risk wins if Sumsub has more than one risk tag.
    """
    tags = _tags(app_one)
    for tag in ("high risk", "medium risk", "low risk"):
        if tag in tags:
            return SUMSUB_RISK_TAG_TO_FXBO[tag]
    return None


def fxbo_pep(app_one: dict) -> Optional[bool]:
    """PEP from the Seychelles questionnaire ("1" Yes / "2" No); None when unanswered."""
    answer_value = _questionnaire_value(app_one, Q_SECTION_ABOUT_YOU, Q_ITEM_PEP)
    return {"1": True, "2": False}.get(answer_value or "")


def fxbo_verification(app_one: dict) -> Optional[bool]:
    """True (verify) / False (reject) in FXBO, or None to leave it unchanged.

    Decided on "SOW" or "Geo Location POA": approved -> True, rejected ->
    False; and on "EDD POA Upload Level": approved and not High Risk -> True.
    Every other level leaves FXBO's verification alone.
    """
    level = _level(app_one)
    # "EDD POA Upload Level": verified once approved, unless tagged High Risk
    # (those go on to SOW); never un-verified here.
    if level == SUMSUB_EDD_POA_LEVEL.lower():
        return True if is_verified(app_one) and "high risk" not in _tags(app_one) else None
    if level not in FXBO_VERIFY_LEVELS:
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


def _address_parts(address: dict, raw_address: Optional[str] = None) -> Dict[str, Optional[str]]:
    """Country, city, street address and postcode from a Sumsub address."""
    address = address or {}
    street = " ".join(
        str(address[k]) for k in ("buildingNumber", "street", "flatNumber") if address.get(k)
    ) or address.get("streetEn")
    return {
        "country": address.get("country"),
        "city": address.get("town") or address.get("townEn"),
        "address": address.get("formattedAddress") or street or raw_address,
        "postcode": address.get("postCode"),
    }


def poa_address_parts(app_one: dict, poa_doc: Optional[dict] = None) -> Dict[str, Optional[str]]:
    """The proof-of-address address, field by field: from the POA document
    (its address, else the address line Sumsub read from it), and any field it
    lacks from the address Sumsub recognised for the applicant (e.g. Geo
    Location POA, which has no document)."""
    info = app_one.get("info") or {}
    if poa_doc is None:
        poa_doc = next(
            (d for d in info.get("idDocs") or [] if d.get("idDocType") in POA_DOC_TYPES), {}
        )
    parts = _address_parts(poa_doc.get("address") or {}, poa_doc.get("rawAddress"))
    for address in info.get("addresses") or []:
        for key, value in _address_parts(address).items():
            parts[key] = parts[key] or value
    return parts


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


def _questionnaire_raw(app_one: dict, section: str, item: str) -> Any:
    for q in reversed(app_one.get("questionnaires") or []):
        items = ((q.get("sections") or {}).get(section) or {}).get("items") or {}
        if item in items:
            return (items.get(item) or {}).get("value")
    return None


def build_seychelles_questionnaire_body(app_one: dict) -> Optional[Dict[str, Any]]:
    """The client's Sumsub questionnaire as an FXBO questionnaire (config 63).

    None when the applicant has no questionnaire. Option values are sent as
    their titles (e.g. "1" -> "Employed"); a multi-select as "Salary, Savings".
    """
    if not app_one.get("questionnaires"):
        return None
    answers = []
    for section, item, field, typ, titles in SEYCHELLES_QUESTIONNAIRE_FIELDS:
        raw = _questionnaire_raw(app_one, section, item)
        values = raw if isinstance(raw, list) else str(raw).split(",") if raw else []
        values = [str(v).strip() for v in values if str(v).strip()]
        if typ == "checkbox":
            value = values[0] if values else None
            if titles:
                value = titles.get(value) == "Yes"
            answers.append(answer(field, value, chk=True))
        else:
            answers.append(answer(field, ", ".join((titles or {}).get(v, v) for v in values)))
    return {
        "user": _crm_user_id(app_one),
        "configId": FXBO_SEYCHELLES_QUESTIONNAIRE_CONFIG_ID,
        "sections": [{"title": FXBO_SEYCHELLES_QUESTIONNAIRE_TITLE, "answers": answers}],
    }


def should_send_questionnaire(app_one: dict) -> bool:
    """The questionnaire is final once Tier 1 is approved or the client has
    moved past Tier 1; only then does it go to FXBO."""
    if not app_one.get("questionnaires"):
        return False
    return is_tier_1_approved(app_one) or not is_tier_1_level(app_one.get("levelName"))


async def _fxbo_has_seychelles_questionnaire(crm_user_id: int) -> bool:
    """Whether FXBO already has this client's questionnaire 63."""
    async with _fxbo_client() as client:
        try:
            resp = await _fxbo_http(
                client, "list_questionnaires", "post",
                FXBO_APPLICATIONS_LIST_URL,
                params={"version": FX_BACK_OFFICE_API_VERSION},
                headers=_fxbo_headers(),
                json={
                    "user": crm_user_id,
                    "type": FXBO_APPLICATION_TYPE_QUESTIONNAIRE,
                    "orders": [{"field": "id", "direction": "DESC"}],
                    "segment": {"limit": 500, "offset": 0},
                },
            )
        except httpx.HTTPError as exc:
            logger.error("Seychelles: FXBO application list transport error: %s", exc)
            raise AppError("CRM sync error (transport).", 502, safe_to_show=True)
    if resp.status_code != 200:
        logger.error("Seychelles: FXBO application list %s: %s", resp.status_code, resp.text)
        raise AppError(f"CRM application list rejected: {resp.text}", 502, safe_to_show=True)
    return any(
        (a or {}).get("configId") == FXBO_SEYCHELLES_QUESTIONNAIRE_CONFIG_ID
        for a in resp.json() or []
    )


async def sync_seychelles_questionnaire(app_one: dict) -> bool:
    """Send the questionnaire to FXBO questionnaire 63 once. True when sent now.

    Failures are logged and never stop the rest of the sync.
    """
    aid = app_one.get("id")
    if not should_send_questionnaire(app_one):
        return False
    body = build_seychelles_questionnaire_body(app_one)
    if not body:
        return False
    try:
        if await _fxbo_has_seychelles_questionnaire(body["user"]):
            return False
        await _fxbo_shared_call("sync_questionnaire", FXBO_APPLICATIONS_NEW_URL, body, post_to_crm_questionnaire)
        logger.info("Seychelles: questionnaire of %s sent to FXBO", aid)
        return True
    except (AppError, httpx.HTTPError) as e:
        logger.error("Seychelles: questionnaire of %s not sent to FXBO: %s", aid, e)
        return False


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
    # Address from the POA (document or Geo Location POA), Tier 2 onwards only.
    poa_address = {} if is_tier_1_level(level_name) and not verified else poa_address_parts(app_one)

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
    if risk_score is not None:
        body["customFields"][FXBO_CF_RISK_SCORE] = str(risk_score)

    tier_1 = tier_1_result(app_one)
    if tier_1:
        body["customFields"][FXBO_CF_SC_TIER1] = tier_1

    # Regulatory information: risk level from the Sumsub risk tag and PEP from
    # the questionnaire, like the Daman PEP sync. Only sent when known.
    risk_level = fxbo_risk_level(app_one)
    if risk_level:
        body[FXBO_RISK_LEVEL] = risk_level
    pep = fxbo_pep(app_one)
    if pep is not None:
        body[FXBO_PEP] = pep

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
    # City, address and postcode only when the POA has them, so FXBO is never blanked.
    poa_fields = {
        FXBO_CITY: poa_address.get("city"),
        FXBO_ADDRESS: poa_address.get("address"),
        FXBO_ZIP_CODE: poa_address.get("postcode"),
    }
    body.update({key: str(value) for key, value in poa_fields.items() if value})

    return {"sources": sources, "fxbo_verified": fxbo_verified, "body": body}


def build_seychelles_risk_payload(app_one: dict) -> Optional[Dict[str, Any]]:
    """The risk level (Sumsub risk tag) and risk score, alone, so FXBO has them
    before anything else of the sync; None when Sumsub has neither yet."""
    body: Dict[str, Any] = {"user": _crm_user_id(app_one)}
    risk_level = fxbo_risk_level(app_one)
    if risk_level:
        body[FXBO_RISK_LEVEL] = risk_level
    risk_score = extract_risk_score(app_one)
    if risk_score is not None:
        body["customFields"] = {FXBO_CF_RISK_SCORE: str(risk_score)}
    return body if len(body) > 1 else None


async def sync_seychelles_risk_first(app_one: dict) -> Optional[Dict[str, Any]]:
    """Send the risk tag and score to FXBO first. A failure is logged and the
    sync goes on (the full profile update at the end sends them again)."""
    body = build_seychelles_risk_payload(app_one)
    if not body:
        return None
    try:
        await _fxbo_shared_call("update_user_risk", FXBO_USERS_UPDATE_URL, body, post_to_crm_update_user)
    except AppError as e:
        logger.error("Seychelles: risk of %s not sent to FXBO first: %s", app_one.get("id"), e)
    return body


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
        async with _sumsub_client() as client:
            return await client.request(method, url, headers=headers)
    except httpx.RequestError:
        logger.exception("Seychelles: Sumsub %s %s failed", method, request_target)
        raise AppError("Unable to reach Sumsub API.", 502)


# --- Documents: Sumsub -> FXBO, in memory only ------------------------------


def _document_extension(content_type: str, file_name: Optional[str]) -> str:
    """File extension from the original file name, else the content type."""
    if file_name and "." in file_name:
        return "." + file_name.rsplit(".", 1)[-1].lower()
    ctype = (content_type or "").lower()
    for marker, ext in (("pdf", ".pdf"), ("png", ".png"), ("gif", ".gif"), ("jp", ".jpg")):
        if marker in ctype:
            return ext
    return ".pdf"


def fxbo_document_config(doc_type: Optional[str], source: Optional[str] = None) -> int:
    """FXBO document type for a Sumsub idDocType (and image source)."""
    if doc_type in SUMSUB_POI_DOC_TYPES:
        return FXBO_DOC_CONFIG_POI
    if doc_type in POA_DOC_TYPES:
        return FXBO_DOC_CONFIG_POA
    if doc_type in SUMSUB_SELFIE_DOC_TYPES or source in SUMSUB_SELFIE_SOURCES:
        return FXBO_DOC_CONFIG_SELFIE
    return FXBO_DOC_CONFIG_OTHER


def sumsub_document_name(item: dict) -> str:
    """What the document is, e.g. "Passport" or "ID Card - Front"."""
    id_doc_def = item.get("idDocDef") or {}
    doc_type = id_doc_def.get("idDocType") or item.get("source") or ""
    name = SUMSUB_DOC_NAMES.get(doc_type) or doc_type.replace("_", " ").title() or "Document"
    side = SUMSUB_DOC_SIDES.get(id_doc_def.get("idDocSubType") or "")
    return f"{name} - {side}" if side else name


def _parse_sumsub_date(value: Any) -> Optional[date]:
    try:
        return datetime.strptime(str(value)[:10], "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None


def sumsub_id_doc(item: dict, app_one: dict) -> dict:
    """The data Sumsub read from this document (its info.idDocs[] entry).

    Matched on document type, and on country when both sides have one.
    """
    id_doc_def = item.get("idDocDef") or {}
    doc_type = id_doc_def.get("idDocType")
    country = id_doc_def.get("country")
    if not doc_type:
        return {}
    same_type = [
        doc for doc in (app_one.get("info") or {}).get("idDocs") or []
        if doc.get("idDocType") == doc_type
    ]
    for doc in same_type:
        if not country or not doc.get("country") or doc["country"] == country:
            return doc
    # Country spelled differently on the two sides: same type is still the document.
    return same_type[0] if same_type else {}


def sumsub_document_valid_until(item: dict, app_one: dict) -> Optional[date]:
    """Expiry date Sumsub read from this document.

    extendedValidUntil (a prolonged document) wins over validUntil; a termless
    document has no expiry.
    """
    doc = sumsub_id_doc(item, app_one)
    if not doc or doc.get("termless") is True:
        return None
    return _parse_sumsub_date(doc.get("extendedValidUntil") or doc.get("validUntil"))


def is_document_expired(item: dict) -> bool:
    """Expired in Sumsub: the document was rejected with EXPIRATION_DATE."""
    labels = (item.get("reviewResult") or {}).get("rejectLabels") or []
    return SUMSUB_EXPIRED_LABEL in labels


def _file_value(file_name: str, payload: bytes) -> Dict[str, Any]:
    return {"value": {"name": file_name, "file": base64.b64encode(payload).decode("ascii")}}


def fxbo_document_data(
    config_id: int, files: List[tuple], item: dict, app_one: dict
) -> Dict[str, Any]:
    """The "data" of an FXBO document, filled for its document type.

    files: (idDocSubType, file name, bytes) of every image of this document;
    for passport / ID the front and back sides go to their own fields.
    """
    if config_id == FXBO_DOC_CONFIG_POI:
        doc_type = (item.get("idDocDef") or {}).get("idDocType")
        id_doc = sumsub_id_doc(item, app_one)
        data: Dict[str, Any] = {FXBO_FIELD_UPLOAD: {"value": True}}
        for side, file_name, payload in files:
            field = FXBO_POI_FIELD_BACK if side == "BACK_SIDE" else FXBO_POI_FIELD_FRONT
            data[field] = _file_value(file_name, payload)
        # FXBO's passport / ID config requires a back side; a one-sided
        # document (e.g. a passport) sends its only image for both sides.
        # TODO (FXBO config): make "Back Side" optional in config 30 and drop this.
        if FXBO_POI_FIELD_BACK not in data and FXBO_POI_FIELD_FRONT in data:
            data[FXBO_POI_FIELD_BACK] = data[FXBO_POI_FIELD_FRONT]
        # Date, text, choice and country fields take the plain value, as FXBO
        # stores them (e.g. "type": "national id"); a {"value": ...} wrapper is
        # rejected with "This value is not valid". Only file fields are wrapped.
        valid_until = sumsub_document_valid_until(item, app_one)
        if valid_until:
            data[FXBO_POI_FIELD_EXPIRY] = valid_until.isoformat()
        if id_doc.get("number"):
            data[FXBO_POI_FIELD_NUMBER] = str(id_doc["number"])
        if FXBO_POI_TYPES.get(doc_type):
            data[FXBO_POI_FIELD_TYPE] = FXBO_POI_TYPES[doc_type]
        country = alpha3_to_alpha2((item.get("idDocDef") or {}).get("country") or id_doc.get("country"))
        if country:
            data[FXBO_POI_FIELD_COUNTRY] = country
        return data

    if config_id == FXBO_DOC_CONFIG_OTHER:
        _, file_name, payload = files[0]
        return {
            FXBO_OTHER_FIELD_FILE: _file_value(file_name, payload),
            FXBO_OTHER_FIELD_UPLOAD: {"value": True},
        }

    _, file_name, payload = files[0]
    data = {FXBO_FIELD_FILE: _file_value(file_name, payload), FXBO_FIELD_UPLOAD: {"value": True}}
    if config_id == FXBO_DOC_CONFIG_POA:
        # Address read from the POA document, else the applicant's address.
        address = poa_address_parts(app_one, sumsub_id_doc(item, app_one))
        data[FXBO_POA_FIELD_COUNTRY] = alpha3_to_alpha2(
            address["country"] or (item.get("idDocDef") or {}).get("country")
        )
        # City, address and postal code are required in config 31; when Sumsub
        # did not read one (e.g. no postcode in the UAE), "N/A" is sent so the
        # document still reaches FXBO.
        # TODO (FXBO config): make City / Address / Postal Code optional in config 31.
        data[FXBO_POA_FIELD_CITY] = address["city"] or NOT_APPLICABLE
        data[FXBO_POA_FIELD_ADDRESS] = address["address"] or NOT_APPLICABLE
        data[FXBO_POA_FIELD_POSTCODE] = address["postcode"] or NOT_APPLICABLE
        if not data[FXBO_POA_FIELD_COUNTRY]:
            del data[FXBO_POA_FIELD_COUNTRY]
    return data


def _doc_key(item: dict) -> tuple:
    """Which document a Sumsub image is, so the same document goes to FXBO once.

    Sumsub keeps several images of one document (every capture, and later
    levels re-check it), each its own resource:
    - passport / ID: one per document type, its front and back together in
      that one FXBO document, however many times it was captured;
    - selfie: one, however many liveness images;
    - every other document: one per file (same name and size is the same file
      seen again), so different files of one type each reach FXBO.
    """
    id_doc_def = item.get("idDocDef") or {}
    doc_type = id_doc_def.get("idDocType")
    config_id = fxbo_document_config(doc_type, item.get("source"))
    if config_id == FXBO_DOC_CONFIG_POI:
        # Not the country: Sumsub's later re-check images of the same ID can
        # carry the issuing country differently from the first capture, which
        # made one ID card reach FXBO twice.
        return (config_id, doc_type)
    if config_id == FXBO_DOC_CONFIG_SELFIE:
        return (config_id, "SELFIE")
    meta = item.get("fileMetadata") or {}
    if meta.get("fileName") and meta.get("fileSize"):
        return (config_id, doc_type, meta["fileName"], meta["fileSize"])
    return (config_id, doc_type, str(item.get("id")))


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


# POST /rest/documents requires "status" (one value) and "orders", so the
# client's documents are listed once per status.
FXBO_DOC_LIST_STATUSES = ("approved", "pending", "declined", "rejected", "expired")


async def _fxbo_existing_documents(crm_user_id: int) -> Dict[str, dict]:
    """The client's FXBO documents uploaded by this sync, by Sumsub resource id.

    The lists for every status are asked for at the same time.
    """
    existing: Dict[str, dict] = {}
    async with _fxbo_client() as client:
        async def list_status(status: str) -> List[dict]:
            try:
                resp = await _fxbo_http(
                    client, f"list_documents_{status}", "post",
                    FXBO_DOCS_LIST_URL,
                    params={"version": FX_BACK_OFFICE_API_VERSION},
                    headers=_fxbo_headers(),
                    json={
                        "userIds": [crm_user_id],
                        "status": status,
                        "orders": [{"field": "createdAt", "direction": "DESC"}],
                        "segment": {"limit": 500, "offset": 0},
                    },
                )
            except httpx.HTTPError as exc:
                logger.error("Seychelles: FXBO document list transport error: %s", exc)
                raise AppError("CRM sync error (transport).", 502, safe_to_show=True)
            if resp.status_code != 200:
                logger.error(
                    "Seychelles: FXBO document list (%s) %s: %s", status, resp.status_code, resp.text
                )
                raise AppError(f"CRM document list rejected: {resp.text}", 502, safe_to_show=True)
            return resp.json() or []

        lists = await asyncio.gather(*(list_status(status) for status in FXBO_DOC_LIST_STATUSES))
        for docs in lists:
            for doc in docs:
                doc = doc or {}
                # The tags are in the description and the comment; a passport /
                # ID document carries one tag per side.
                tagged = f"{doc.get('description') or ''} {doc.get('comment') or ''} "
                for resource_id in FXBO_DOC_TAG_RE.findall(tagged):
                    existing[resource_id] = {"id": doc.get("id"), "status": doc.get("status")}
    for resource_id, doc in _uploaded_documents[crm_user_id].items():
        existing.setdefault(resource_id, doc)
    return existing


async def _set_fxbo_document_status(
    fxbo_doc_id: int, status: str, decline_reason: str, crm_user_id: Optional[int] = None
) -> None:
    """Approve, decline or expire an existing FXBO document."""
    method = "patch"
    if status == FXBO_DOC_EXPIRED:
        # FXBO has no expire endpoint: the status is set through documents/update.
        method = "post"
        url, body = FXBO_DOCS_UPDATE_URL, {
            "id": fxbo_doc_id,
            "user": crm_user_id,
            "status": FXBO_DOC_EXPIRED,
            "comment": "Expired in Sumsub",
        }
    elif status == FXBO_DOC_APPROVED:
        url, body = f"{FXBO_DOCS_LIST_URL}/{fxbo_doc_id}/approve", {"comment": "Approved in Sumsub"}
    elif status == FXBO_DOC_DECLINED:
        url, body = f"{FXBO_DOCS_LIST_URL}/{fxbo_doc_id}/decline", {
            "declineReason": decline_reason,
            "comment": "Rejected in Sumsub",
        }
    else:
        return
    async with _fxbo_client() as client:
        try:
            resp = await _fxbo_http(
                client, f"document_{status}", method,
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
    resource_ids: List[str],
    config_id: int,
    name: str,
    data: Dict[str, Any],
) -> None:
    """Upload an approved Sumsub document to its FXBO document type.

    The SUMSUB tags go in both the description and the comment, so the
    document is recognised in FXBO's list whichever field FXBO keeps.

    The expiry date goes in the "date_of_expiry" field (its meta sets the
    document's expiresAt): FXBO rejects a top-level "expiresAt" with "This form
    should not contain extra fields".
    """
    tags = " ".join(FXBO_DOC_TAG.format(resource_id=rid) for rid in resource_ids)
    body: Dict[str, Any] = {
        "user": crm_user_id,
        "config": config_id,
        "status": FXBO_DOC_APPROVED,
        "description": f"{tags} {name}",
        "comment": f"{tags} {name}",
        "isUploadedByClient": True,
        "data": data,
    }
    async with _fxbo_client() as client:
        try:
            resp = await _fxbo_http(
                client, "upload_document", "post",
                FXBO_DOCS_URL,
                purpose=f"upload document: {name}",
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
    try:
        fxbo_doc_id = (resp.json() or {}).get("id")
    except ValueError:
        fxbo_doc_id = None
    for rid in resource_ids:
        _uploaded_documents[crm_user_id][rid] = {"id": fxbo_doc_id, "status": FXBO_DOC_APPROVED}


async def _fxbo_config_format(config_id: int) -> Dict[str, Any]:
    """FXBO's field definitions for a document type, plus the data of one
    document FXBO already accepted on it (files left out), so a rejected
    field value can be matched to FXBO's own format. Never raises.
    """
    result: Dict[str, Any] = {}
    try:
        result["config"] = await _fxbo_get(f"/rest/documents/config/{config_id}")
    except AppError as e:
        result["config"] = str(e)
    try:
        async with _fxbo_client() as client:
            resp = await _fxbo_http(
                client, "document_format_example", "post",
                FXBO_DOCS_LIST_URL,
                params={"version": FX_BACK_OFFICE_API_VERSION},
                headers=_fxbo_headers(),
                json={
                    "configIds": [config_id],
                    "status": FXBO_DOC_APPROVED,
                    "orders": [{"field": "createdAt", "direction": "DESC"}],
                    "segment": {"limit": 1, "offset": 0},
                },
            )
        docs = resp.json() if resp.status_code == 200 else []
        result["example"] = _without_file_contents((docs or [None])[0])
    except (httpx.HTTPError, ValueError) as e:
        result["example"] = str(e)
    logger.error("Seychelles: FXBO format of document config %s: %s", config_id, result)
    return result


async def sync_seychelles_documents(app_one: dict) -> Dict[str, Any]:
    """Copy every approved Sumsub document to FXBO without saving it anywhere.

    Only documents approved (GREEN) in Sumsub are uploaded, once each, as
    approved, to their own FXBO document type (passport / ID, selfie, POA,
    else config 60) and named after what they are (e.g. "Passport"). A
    document already in FXBO follows Sumsub: approved, declined, or expired
    once it expires (e.g. an old ID after the client uploads a new one).
    Failures are logged per document and never stop the rest.
    """
    counts = {
        "uploaded": 0,
        "already_in_fxbo": 0,
        "status_updated": 0,
        "not_approved": 0,
        "failed": 0,
        # Why a document did not reach FXBO (FXBO's own error), shown in the
        # webhook response so a failure can be read without the server logs.
        "errors": [],
    }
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
        counts["errors"].append(str(e))
        return counts

    # Every approved document goes to FXBO once and is never re-uploaded (see
    # _doc_key for what counts as the same document); a new one only replaces
    # a copy that expired or was declined (e.g. a renewed passport).
    types_in_fxbo = {
        _doc_key(item)
        for item in items
        if existing.get(str(item.get("id") or "").strip())
        and existing[str(item.get("id")).strip()].get("status") not in (FXBO_DOC_EXPIRED, FXBO_DOC_DECLINED)
        and not is_document_expired(item)
    }

    new_documents: Dict[tuple, List[dict]] = {}
    for item in items:
        resource_id = str(item.get("id") or "").strip()
        if not resource_id:
            continue
        if (item.get("idDocDef") or {}).get("idDocType") in SUMSUB_NOT_A_DOCUMENT_TYPES:
            continue
        in_fxbo = existing.get(resource_id)
        expired = is_document_expired(item)
        deactivated = item.get("deactivated") is True
        # A deactivated document is only looked at to expire its FXBO copy.
        if deactivated and not (in_fxbo and expired):
            continue
        status = FXBO_DOC_EXPIRED if expired else fxbo_document_status(item)
        logger.info(
            "Seychelles: %s document %s (type=%s, source=%s, sumsub=%s, in_fxbo=%s)",
            aid,
            resource_id,
            (item.get("idDocDef") or {}).get("idDocType"),
            item.get("source"),
            status,
            bool(in_fxbo),
        )
        if in_fxbo:
            counts["already_in_fxbo"] += 1
            # Sumsub's decision changed: move the FXBO document to match.
            if status != FXBO_DOC_PENDING and in_fxbo.get("status") != status and in_fxbo.get("id"):
                try:
                    await _set_fxbo_document_status(
                        in_fxbo["id"], status, _sumsub_document_decline_reason(item), crm_user_id
                    )
                    counts["status_updated"] += 1
                except AppError as e:
                    counts["failed"] += 1
                    counts["errors"].append(f"{resource_id}: {e}")
                    logger.error(
                        "Seychelles: document %s of %s status not updated: %s", resource_id, aid, e
                    )
            continue

        # Only documents approved in Sumsub go to FXBO.
        if status != FXBO_DOC_APPROVED:
            counts["not_approved"] += 1
            continue

        key = _doc_key(item)
        if key in types_in_fxbo:
            counts["already_in_fxbo"] += 1
            continue
        new_documents.setdefault(key, []).append(item)

    def _added(i: dict) -> str:
        return str(i.get("addedDate") or "")

    for key, doc_items in new_documents.items():
        if key[0] == FXBO_DOC_CONFIG_POI:
            # One FXBO document for the ID: its latest front and its latest
            # back (a passport has only a front), even when Sumsub took the
            # two sides in different attempts.
            backs = [i for i in doc_items if (i.get("idDocDef") or {}).get("idDocSubType") == "BACK_SIDE"]
            fronts = [i for i in doc_items if i not in backs]
            new_documents[key] = [max(side, key=_added) for side in (fronts, backs) if side]
        else:
            # Every other document: its latest copy.
            new_documents[key] = [max(doc_items, key=_added)]

    for doc_items in new_documents.values():
        first = doc_items[0]
        resource_ids = [str(i.get("id")) for i in doc_items]
        doc_type = (first.get("idDocDef") or {}).get("idDocType")
        config_id = fxbo_document_config(doc_type, first.get("source"))
        max_bytes = MAX_DOCUMENT_BYTES_BY_CONFIG.get(config_id, MAX_DOCUMENT_BYTES)
        # A passport / ID is named after the document, not one of its sides.
        name = SUMSUB_DOC_NAMES.get(doc_type, "") if config_id == FXBO_DOC_CONFIG_POI else ""
        name = name or sumsub_document_name(first)
        async def download(i: dict, max_bytes: int = max_bytes) -> tuple:
            doc_resp = await _sumsub_request(
                "GET",
                SUMSUB_IMAGE_DOCUMENT_PATH.format(inspectionId=inspection_id, imageId=i.get("id")),
            )
            if doc_resp.status_code != 200:
                raise AppError(f"Sumsub returned {doc_resp.status_code}", 502)
            payload = doc_resp.content or b""
            if len(payload) > max_bytes:
                raise AppError(f"Document exceeds {max_bytes // (1024 * 1024)}MB limit.", 400)
            file_name = sumsub_document_name(i) + _document_extension(
                doc_resp.headers.get("Content-Type", ""),
                (i.get("fileMetadata") or {}).get("fileName"),
            )
            return ((i.get("idDocDef") or {}).get("idDocSubType"), file_name, payload)

        try:
            # The images of one document (e.g. the front and back of an ID)
            # are downloaded at the same time.
            files = list(await asyncio.gather(*(download(i) for i in doc_items)))
            await _upload_document_to_fxbo(
                crm_user_id,
                resource_ids,
                config_id,
                name,
                fxbo_document_data(config_id, files, first, app_one),
            )
            counts["uploaded"] += 1
        except AppError as e:
            counts["failed"] += 1
            counts["errors"].append(f"{name} {resource_ids} -> config {config_id}: {e}")
            logger.error("Seychelles: document %s of %s not synced: %s", resource_ids, aid, e)
            if "Validation Failed" in str(e):
                # FXBO rejected a field value: show the format FXBO itself uses.
                counts.setdefault("fxbo_format", {})[config_id] = await _fxbo_config_format(config_id)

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
    logger.info("Seychelles: moved %s from Tier 1 to %s", applicant_id, SUMSUB_SEYCHELLES_TIER_2_NAME)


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


async def _read_applicant_and_send_risk(aid: str, webhook_level_name: Optional[str]) -> dict:
    """Read the applicant from Sumsub and send its risk tag and score to FXBO
    straight away, before waiting for any other sync of the same applicant."""
    _use_seychelles_credentials()
    app_one = await fetch_sumsub_applicant(aid)
    # Sumsub's applicant data has no top-level "levelName": the current level is
    # in review.levelName. Normalise it so every step can read it.
    app_one = {**app_one, "levelName": current_level_name(app_one, webhook_level_name)}
    _log_level_name.set(app_one.get("levelName"))
    if is_seychelles_applicant(app_one):
        await sync_seychelles_risk_first(app_one)
    return app_one


async def _run_after_risk(sync: Any, session: AsyncSession, aid: str, **kwargs: Any) -> Dict[str, Any]:
    """FXBO first: the risk tag and score go out at once. The rest runs one
    sync at a time per applicant; it reuses the applicant data just read
    unless it had to wait for another sync, then it reads Sumsub again."""
    _log_applicant_id.set(aid)
    app_one = await _read_applicant_and_send_risk(aid, kwargs.get("webhook_level_name"))
    lock = _applicant_locks[aid]
    waited = lock.locked()
    async with lock:
        return await sync(session, aid, prefetched=None if waited else app_one, **kwargs)


async def sync_seychelles_applicant(
    session: AsyncSession, applicant_id: str, **kwargs: Any
) -> Dict[str, Any]:
    """Full sync, one at a time per applicant (the risk tag and score first)."""
    aid = (applicant_id or "").strip()
    if not aid:
        raise AppError("Missing applicant_id.", 400, safe_to_show=True)
    return await _run_after_risk(_sync_seychelles_applicant, session, aid, **kwargs)


async def _sync_seychelles_applicant(
    session: AsyncSession,
    aid: str,
    *,
    event_type: str,
    correlation_id: Optional[str] = None,
    sandbox_mode: bool = False,
    webhook_level_name: Optional[str] = None,
    prefetched: Optional[dict] = None,
) -> Dict[str, Any]:
    _use_seychelles_credentials()
    app_one = prefetched
    if app_one is None:
        app_one = await fetch_sumsub_applicant(aid)
        # Sumsub's applicant data has no top-level "levelName": the current level
        # is in review.levelName. Normalise it so every step below can read it.
        app_one = {**app_one, "levelName": current_level_name(app_one, webhook_level_name)}

    level_name = app_one.get("levelName")
    _log_level_name.set(level_name)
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

    # 1b) FXBO first: the risk tag and risk score were already sent, before this
    #     sync took its turn (see _run_after_risk).

    # 2) Documents (POI, POA, questionnaire files, ...): Sumsub -> FXBO in
    #    memory. Nothing is written to disk or to our DB.
    # TODO (pending: manager decision): documents are synced on every event.
    #   To sync them only after Sumsub approves the client, wrap this call in
    #   `if is_verified(app_one):`.
    documents = await sync_seychelles_documents(app_one)

    # 2b) Questionnaire answers to FXBO questionnaire 63, once: from the
    #     first event after Tier 1 is approved, unless FXBO already has it.
    questionnaire_sent = await sync_seychelles_questionnaire(app_one)

    # 3) Level move in Sumsub (Tier 1 -> Tier 2 only). A failure is raised after the FXBO update so
    #    Sumsub retries the webhook (every step is safe to repeat).
    move_reason: Optional[str] = None
    move_error: Optional[AppError] = None
    moved = False

    # An event for a later level (Tier 2, Geo Location POA, EDD, SOW) never moves.
    webhook_is_tier_1 = not webhook_level_name or is_tier_1_level(webhook_level_name)
    if is_tier_1_approved(app_one) and webhook_is_tier_1:
        # Tier 1 approved: wait for Sumsub's workflow to tag the risk, re-read
        # the tags, and move Low / Medium Risk clients to Tier 2.
        # await asyncio.sleep(TIER_1_TO_TIER_2_DELAY_SECONDS)
        fresh = await fetch_sumsub_applicant(aid)
        fresh = {**fresh, "levelName": current_level_name(fresh)}
        if not is_tier_1_approved(fresh):
            # Already moved on in Sumsub (e.g. a late or repeated Tier 1 webhook).
            logger.info(
                "Seychelles: %s is no longer on an approved Tier 1 (level=%s), not moved",
                aid,
                fresh.get("levelName"),
            )
        elif is_low_or_medium_risk(fresh):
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
    await _fxbo_shared_call("update_user", FXBO_USERS_UPDATE_URL, result["body"], post_to_crm_update_user)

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
        "questionnaire_sent": questionnaire_sent,
        "moved_to_tier_2": moved,
        "move_reason": move_reason,
    }


async def resync_seychelles_statuses(
    session: AsyncSession, applicant_id: str, **kwargs: Any
) -> Dict[str, Any]:
    """Everything except the level move, one at a time per applicant."""
    aid = (applicant_id or "").strip()
    if not aid:
        raise AppError("Missing applicant_id.", 400, safe_to_show=True)
    return await _run_after_risk(_resync_seychelles_statuses, session, aid, **kwargs)


async def _resync_seychelles_statuses(
    session: AsyncSession,
    aid: str,
    *,
    event_type: str,
    correlation_id: Optional[str] = None,
    sandbox_mode: bool = False,
    webhook_level_name: Optional[str] = None,
    prefetched: Optional[dict] = None,
) -> Dict[str, Any]:
    """Everything except the level move: the applicant row, any document or
    questionnaire not in FXBO yet, and the FXBO profile fields.
    """
    _use_seychelles_credentials()
    app_one = prefetched
    if app_one is None:
        app_one = await fetch_sumsub_applicant(aid)
        app_one = {**app_one, "levelName": current_level_name(app_one, webhook_level_name)}

    level_name = app_one.get("levelName")
    _log_level_name.set(level_name)
    if not is_seychelles_applicant(app_one):
        return {"status": "skipped", "reason": f"Not a Seychelles applicant ({level_name})."}

    await save_seychelles_applicant(
        session,
        app_one,
        event_type=event_type,
        correlation_id=correlation_id,
        sandbox_mode=sandbox_mode,
    )
    documents = await sync_seychelles_documents(app_one)
    questionnaire_sent = await sync_seychelles_questionnaire(app_one)
    result = build_seychelles_payload(app_one)
    await _fxbo_shared_call("update_user", FXBO_USERS_UPDATE_URL, result["body"], post_to_crm_update_user)

    logger.info("Seychelles applicant %s resynced (event=%s)", aid, event_type)
    return {
        "status": "synced",
        "fxbo_verified": result["fxbo_verified"],
        "synced": result["body"],
        "documents": documents,
        "questionnaire_sent": questionnaire_sent,
    }


async def _sync_from_webhook(
    data: SeychellesWebhook, db: AsyncSession, event: str
) -> JSONResponse:
    await log_sumsub_request(data.model_dump(exclude_unset=True))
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
    """applicantTagsChanged: resync everything except the level move."""
    await log_sumsub_request(data.model_dump(exclude_unset=True))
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


def _without_file_contents(value: Any) -> Any:
    """FXBO document data with every base64 file replaced by its size."""
    if isinstance(value, dict):
        return {
            k: (f"<file, {len(v)} base64 chars>" if k == "file" and isinstance(v, str) else _without_file_contents(v))
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [_without_file_contents(v) for v in value]
    return value


async def _fxbo_get(path: str) -> Any:
    async with _fxbo_client() as client:
        try:
            resp = await _fxbo_http(
                client, "get", "get",
                f"{FX_BACK_OFFICE_REST_API_BASE_URL}{path}",
                params={"version": FX_BACK_OFFICE_API_VERSION},
                headers=_fxbo_headers(),
            )
        except httpx.HTTPError as exc:
            raise AppError(f"CRM transport error: {exc}", 502, safe_to_show=True)
    if resp.status_code != 200:
        raise AppError(f"CRM {path} returned {resp.status_code}: {resp.text}", 502, safe_to_show=True)
    return resp.json()


@router.get(
    "/fxbo-document/{document_id}",
    response_model=GenericResponse[dict],
    dependencies=[Depends(require_superadmin)],
)
async def api_seychelles_fxbo_document(document_id: int):
    """An FXBO document and its upload config, without the file contents.

    Shows the exact data format FXBO stores for a document (e.g. one FXBO's
    own Sumsub integration created), to match it in our uploads.
    """
    document = _without_file_contents(await _fxbo_get(f"/rest/documents/{document_id}"))
    config = None
    if (document or {}).get("configId"):
        config = await _fxbo_get(f"/rest/documents/config/{document['configId']}")
    return JSONResponse(
        status_code=200,
        content=make_response(
            {"document": document, "config": config}, 200, f"FXBO document {document_id}."
        ),
    )


@router.post(
    "/change-lvl",
    response_model=GenericResponse[dict],
    dependencies=[Depends(require_sumsub)],
)
async def api_seychelles_change_level(data: SeychellesChangeLevel):
    """Wait 10 seconds, then move the client to Seychelles Tier 2 in Sumsub."""
    await log_sumsub_request(data.model_dump(exclude_unset=True))
    aid = data.applicantId.strip()
    if not aid:
        raise AppError("Missing applicantId.", 400, safe_to_show=True)
    _log_applicant_id.set(aid)

    #await asyncio.sleep(TIER_1_TO_TIER_2_DELAY_SECONDS)
    _use_seychelles_credentials()
    # Only from Tier 1: a client on Tier 2, Geo Location POA, EDD or SOW is
    # never sent back to Tier 2.
    app_one = await fetch_sumsub_applicant(aid)
    level_name = current_level_name(app_one)
    if not is_tier_1_level(level_name):
        logger.info("Seychelles: change-lvl for %s on %s, not moved", aid, level_name)
        return JSONResponse(
            status_code=200,
            content=make_response(
                {"applicantId": aid, "levelName": level_name, "moved": False},
                200,
                f"Applicant is on {level_name}, not moved to {SUMSUB_SEYCHELLES_TIER_2_NAME}.",
            ),
        )
    await move_to_tier_2(aid)
    return JSONResponse(
        status_code=200,
        content=make_response(
            {"applicantId": aid, "levelName": SUMSUB_SEYCHELLES_TIER_2_NAME},
            200,
            f"Applicant moved to {SUMSUB_SEYCHELLES_TIER_2_NAME}.",
        ),
    )