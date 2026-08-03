from __future__ import annotations

import base64
import hashlib
import hmac
import mimetypes
import os
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from src.app.constants import (
    CRM_APPLICANT_DOCUMENT_ID,
    FX_BACK_OFFICE_API_VERSION,
    FX_BACK_OFFICE_REST_API_BASE_URL,
    FX_BACK_OFFICE_SUBMIT_DOCUMENT_ENDPOINT,
    SUMSUB_APPLICANT_METADATA_RESOURCES_PATH,
    SUMSUB_IMAGE_DOCUMENT_PATH,
    SUMSUB_TIMEOUT,
    X_APP_ACCESS_SIG_HDR,
    X_APP_ACCESS_TS_HDR,
    X_APP_TOKEN_HDR,
)
from src.app.config import settings
from src.app.context import get_current_user_id
from src.app.sumsub_context import sumsub_base_url, sumsub_secret, sumsub_token
from src.database.core import load_sql
from src.logger import logger
from src.utils.exceptions import AppError

_IMAGE_SAVE_DIR = os.path.join("/app", "applicant_document_downloads")
os.makedirs(_IMAGE_SAVE_DIR, exist_ok=True)

ALLOWED_EXTS = {".jpg", ".jpeg", ".png", ".pdf", ".gif"}
MAX_BYTES = 40 * 1024 * 1024

CRM_URL_DOCS = (
    f"{FX_BACK_OFFICE_REST_API_BASE_URL}{FX_BACK_OFFICE_SUBMIT_DOCUMENT_ENDPOINT}"
)
CRM_TOKEN = settings.fx_back_office_token
CRM_HTTP_TIMEOUT = 10.0

SQL_INSERT = load_sql("sumsub_applicants_document/insert_sumsub_applicants_document.sql")
SQL_EXISTS = load_sql("sumsub_applicants_document/exists_document.sql")
SQL_FETCH_UNSYNCED = load_sql(
    "sumsub_applicants_document/fetch_unsynced_documents_by_applicant_id.sql"
)
SQL_MARK_SYNCED = load_sql("sumsub_applicants_document/mark_document_synced.sql")


# --------------------------------------------------------------------------- #
# Sumsub helpers
# --------------------------------------------------------------------------- #
def _sumsub_headers(method: str, path: str) -> Dict[str, str]:
    """Build the signed X-App-* headers for a Sumsub request.

    Credentials are pulled from the per-request contextvars that
    SumsubCredentialsMiddleware sets from the body's `clientId`.
    """
    token = sumsub_token.get()
    secret = sumsub_secret.get()
    ts = str(int(time.time()))
    sig = hmac.new(
        secret.encode(), (ts + method + path).encode(), hashlib.sha256
    ).hexdigest()
    return {
        X_APP_TOKEN_HDR: token,
        X_APP_ACCESS_TS_HDR: ts,
        X_APP_ACCESS_SIG_HDR: sig,
    }


def _guess_extension(content_type: str, file_type: Optional[str], payload: bytes) -> str:
    ctype = (content_type or "").lower()
    ftype = (file_type or "").lower()
    if "pdf" in ctype or ftype == "pdf":
        return ".pdf"
    if "jpeg" in ctype or "jpg" in ctype or ftype in ("jpeg", "jpg"):
        return ".jpg"
    if "png" in ctype or ftype == "png":
        return ".png"
    if "gif" in ctype or ftype == "gif":
        return ".gif"
    try:
        import imghdr

        fmt = imghdr.what(None, payload)
        return f".{fmt}" if fmt else ".pdf"
    except Exception:
        return ".pdf"


async def _get_inspection_id(session: AsyncSession, aid: str) -> Optional[str]:
    try:
        res = await session.execute(
            text(
                "SELECT inspection_id FROM sumsub_applicants "
                "WHERE applicant_id = :aid LIMIT 1"
            ),
            {"aid": aid},
        )
        row = res.first()
    except SQLAlchemyError:
        logger.exception("DB error fetching inspection_id for applicant_id=%s", aid)
        raise AppError("Database error.", 500)
    if not row or row[0] is None:
        return None
    return row[0]


async def download_applicant_documents(
    applicant_id: str, session: AsyncSession
) -> Dict[str, Any] | str | None:
    aid = (applicant_id or "").strip()

    inspection_id = await _get_inspection_id(session, aid)
    if not inspection_id:
        logger.info(
            "No inspection_id for applicant_id=%s; skipping document download.", aid
        )
        return None

    list_path = SUMSUB_APPLICANT_METADATA_RESOURCES_PATH.format(applicant_id=aid)
    list_url = f"{sumsub_base_url.get()}{list_path}"
    try:
        async with httpx.AsyncClient(timeout=SUMSUB_TIMEOUT) as client:
            resp = await client.get(
                list_url, headers=_sumsub_headers("GET", list_path)
            )
    except httpx.RequestError:
        logger.exception("HTTP error listing documents for applicant_id=%s", aid)
        raise AppError("Unable to reach Sumsub API.", 502)

    if resp.status_code != 200:
        logger.error(
            "Sumsub metadata/resources returned %s for applicant_id=%s: %s",
            resp.status_code,
            aid,
            resp.text,
        )
        raise AppError(
            f"Sumsub returned {resp.status_code}", resp.status_code, safe_to_show=True
        )

    items: List[Dict[str, Any]] = (resp.json() or {}).get("items", []) or []
    if not items:
        logger.info("No document items for applicant_id=%s.", aid)
        return None

    logger.info("Found %d document item(s) for applicant_id=%s", len(items), aid)

    now = datetime.now()
    user_id = get_current_user_id()

    downloaded: List[Dict[str, Any]] = []
    skipped = 0
    failed = 0

    for item in items:
        resource_id = str(item.get("id") or "").strip()
        if not resource_id:
            continue

        # Skip deactivated resources (replaced/superseded uploads).
        if item.get("deactivated") is True:
            skipped += 1
            logger.info(
                "Skipping deactivated resource_id=%s (applicant_id=%s)",
                resource_id,
                aid,
            )
            continue

        id_doc_def = item.get("idDocDef") or {}
        doc_type = id_doc_def.get("idDocType") or item.get("source") or "UNKNOWN"
        doc_subtype = id_doc_def.get("idDocSubType")  # FRONT_SIDE / BACK_SIDE / None
        review_answer = (item.get("reviewResult") or {}).get("reviewAnswer")
        file_meta = item.get("fileMetadata") or {}
        original_name = file_meta.get("fileName")
        file_type = file_meta.get("fileType")

        # Dedup on (applicant_id, sumsub_resource_id).
        try:
            exists = await session.execute(
                text(SQL_EXISTS),
                {"applicant_id": aid, "sumsub_resource_id": resource_id},
            )
            if exists.first():
                skipped += 1
                logger.info(
                    "Document already stored resource_id=%s (applicant_id=%s) — skip.",
                    resource_id,
                    aid,
                )
                continue
        except SQLAlchemyError:
            failed += 1
            logger.exception(
                "DB exists-check failed resource_id=%s (applicant_id=%s)",
                resource_id,
                aid,
            )
            continue

        # 2) Download the actual bytes via the inspection resources path.
        doc_path = SUMSUB_IMAGE_DOCUMENT_PATH.format(
            inspectionId=inspection_id, imageId=resource_id
        )
        doc_url = f"{sumsub_base_url.get()}{doc_path}"
        try:
            async with httpx.AsyncClient(timeout=SUMSUB_TIMEOUT) as client:
                doc_resp = await client.get(
                    doc_url, headers=_sumsub_headers("GET", doc_path)
                )
        except httpx.RequestError:
            failed += 1
            logger.exception(
                "HTTP error downloading resource_id=%s (applicant_id=%s)",
                resource_id,
                aid,
            )
            continue

        if doc_resp.status_code != 200:
            failed += 1
            logger.error(
                "Failed download resource_id=%s (applicant_id=%s): %s",
                resource_id,
                aid,
                doc_resp.status_code,
            )
            continue

        payload = doc_resp.content or b""
        if len(payload) > MAX_BYTES:
            failed += 1
            logger.warning(
                "Resource too large resource_id=%s (%d bytes > %d) — skip.",
                resource_id,
                len(payload),
                MAX_BYTES,
            )
            continue

        ext = _guess_extension(
            doc_resp.headers.get("Content-Type", ""), file_type, payload
        )
        file_name = f"{uuid.uuid4().hex}{ext}"
        file_path = os.path.join(_IMAGE_SAVE_DIR, file_name)
        try:
            with open(file_path, "wb") as f:
                f.write(payload)
        except OSError:
            failed += 1
            logger.exception(
                "Failed saving resource_id=%s (applicant_id=%s)", resource_id, aid
            )
            continue

        params = {
            "applicant_id": aid,
            "doc_type": doc_type,
            "doc_subtype": doc_subtype,
            "sumsub_resource_id": resource_id,
            "doc_name": original_name or file_name,
            "review_answer": review_answer,
            "path": file_path,
            "created_at": now,
            "created_by": user_id,
            "updated_at": now,
            "updated_by": user_id,
            "is_active": True,
            "crm_sync": 0,
        }
        try:
            await session.execute(text(SQL_INSERT), params)
            await session.commit()
        except SQLAlchemyError:
            await session.rollback()
            failed += 1
            logger.exception(
                "DB insert failed resource_id=%s (applicant_id=%s)", resource_id, aid
            )
            continue

        downloaded.append(
            {
                "resource_id": resource_id,
                "doc_type": doc_type,
                "doc_subtype": doc_subtype,
                "doc_name": original_name or file_name,
                "path": file_path,
            }
        )
        logger.info(
            "Downloaded resource_id=%s type=%s subtype=%s -> %s (applicant_id=%s)",
            resource_id,
            doc_type,
            doc_subtype,
            file_name,
            aid,
        )

    logger.info(
        "Document download summary applicant_id=%s: downloaded=%d skipped=%d failed=%d",
        aid,
        len(downloaded),
        skipped,
        failed,
    )
    return {
        "downloaded_count": len(downloaded),
        "skipped": skipped,
        "failed": failed,
        "files": downloaded,
    }

def _validate_file_for_upload(file_path: str) -> tuple[Path, int, str]:
    p = Path(file_path)
    if not p.is_file():
        raise AppError("Document not found on server storage.", 404)
    ext = p.suffix.lower()
    if ext not in ALLOWED_EXTS:
        raise AppError(
            f"Document must be one of: {', '.join(sorted(ALLOWED_EXTS))}.", 400
        )
    try:
        size = p.stat().st_size
    except OSError:
        raise AppError("Cannot read document size.", 500)
    if size > MAX_BYTES:
        raise AppError("Document exceeds 40MB limit.", 400)
    mime, _ = mimetypes.guess_type(str(p))
    return p, size, (mime or "application/octet-stream")


async def post_document_to_crm(
    *,
    user_id: int,
    config_id: int,
    file_path: str,
    doc_name: Optional[str] = None,
    doc_type: Optional[str] = None,
) -> None:
    p, _size, mime = _validate_file_for_upload(file_path)
    filename = (doc_name or p.name).strip() or p.name

    try:
        raw = p.read_bytes()
    except OSError as exc:
        logger.error("Failed reading document %s: %s", p, exc)
        raise AppError("Cannot read document bytes.", 500)

    b64 = base64.b64encode(raw).decode("ascii")
    description = f"{doc_type or 'DOCUMENT'}: {filename}"

    headers = {
        "Authorization": f"Bearer {CRM_TOKEN}",
        "Accept": "application/json",
        "Content-Type": "application/json",
    }
    params = {"version": FX_BACK_OFFICE_API_VERSION}
    body = {
        "user": int(user_id),
        "config": int(config_id),
        "status": "approved",
        "description": description,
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

    async with httpx.AsyncClient(timeout=CRM_HTTP_TIMEOUT) as client:
        try:
            resp = await client.post(
                CRM_URL_DOCS, params=params, headers=headers, json=body
            )
        except httpx.HTTPError as exc:
            logger.error("CRM document upload transport error: %s", exc)
            raise AppError("CRM sync error (transport).", 502, safe_to_show=True)

    if resp.status_code in (200, 201):
        logger.info("Document '%s' uploaded to CRM (config=%s)", filename, config_id)
        return

    logger.error("CRM responded %s for %s – body:\n%s", resp.status_code, CRM_URL_DOCS, resp.text)
    raise AppError(f"CRM sync rejected. Raw body: {resp.text}", 502, safe_to_show=True)


async def _resolve_crm_user_id(session: AsyncSession, aid: str) -> int:
    try:
        row = (
            (
                await session.execute(
                    text(
                        "SELECT external_user_id FROM sumsub_applicants "
                        "WHERE applicant_id = :aid AND is_active = 1 LIMIT 1"
                    ),
                    {"aid": aid},
                )
            )
            .mappings()
            .first()
        )
    except SQLAlchemyError:
        logger.exception("DB error fetching external_user_id for applicant_id=%s", aid)
        raise AppError("Database error.", 500)

    if not row:
        raise AppError("Applicant not found.", 404)

    ext_uid = (row.get("external_user_id") or "").strip()
    if not ext_uid or ":" not in ext_uid:
        raise AppError("Malformed external_user_id.", 500)
    try:
        return int(ext_uid.split(":")[-1])
    except Exception:
        raise AppError("Malformed external_user_id.", 500)


async def sync_applicant_documents(
    session: AsyncSession, applicant_id: str
) -> Dict[str, Any] | str:

    aid = (applicant_id or "").strip()

    crm_user_id = await _resolve_crm_user_id(session, aid)

    try:
        rows = (
            (await session.execute(text(SQL_FETCH_UNSYNCED), {"applicant_id": aid}))
            .mappings()
            .all()
        )
    except SQLAlchemyError:
        logger.exception("DB error fetching unsynced documents for applicant_id=%s", aid)
        raise AppError("Database error.", 500)

    if not rows:
        return "already"

    synced = 0
    for row in rows:
        path = (row.get("path") or "").strip()
        if not path:
            logger.warning("Empty path for document id=%s — skip.", row.get("id"))
            continue

        doc_type = row.get("doc_type") or "DOCUMENT"
        doc_subtype = row.get("doc_subtype")
        label = f"{doc_type}/{doc_subtype}" if doc_subtype else doc_type

        await post_document_to_crm(
            user_id=crm_user_id,
            config_id=CRM_APPLICANT_DOCUMENT_ID,
            file_path=path,
            doc_name=(row.get("doc_name") or "").strip() or None,
            doc_type=label,
        )

        try:
            await session.execute(text(SQL_MARK_SYNCED), {"id": row["id"]})
            await session.commit()
        except SQLAlchemyError:
            await session.rollback()
            logger.exception("DB update error marking document id=%s synced", row["id"])
            raise AppError("Database error.", 500)
        synced += 1

    logger.info("Document sync summary applicant_id=%s: synced=%d", aid, synced)
    return {"synced": synced}

async def download_and_sync_applicant_documents_safe(
    session: AsyncSession, applicant_id: str
) -> str:
    aid = (applicant_id or "").strip()
    if not aid:
        logger.warning("Applicant document sync: missing applicant_id — skip.")
        return "skip"

    try:
        await download_applicant_documents(aid, session)
    except Exception:
        logger.exception("Applicant document download failed for applicant_id=%s", aid)

    try:
        await sync_applicant_documents(session, aid)
    except Exception:
        logger.exception("Applicant document sync failed for applicant_id=%s", aid)

    return "ok"

