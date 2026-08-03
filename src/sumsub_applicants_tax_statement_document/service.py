from __future__ import annotations
import os
import uuid
import time
import hmac
import base64
import hashlib
import mimetypes
from pathlib import Path
from datetime import datetime
from typing import Optional, Dict, Any, List

import httpx
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from src.app.config import settings
from src.app.constants import (
    X_APP_TOKEN_HDR,
    X_APP_ACCESS_TS_HDR,
    X_APP_ACCESS_SIG_HDR,
    SUMSUB_TIMEOUT,
    SUMSUB_IMAGE_DOCUMENT_PATH,
    CRM_TAX_STATEMENT_ID,
    FX_BACK_OFFICE_API_VERSION,
    FX_BACK_OFFICE_REST_API_BASE_URL,
    FX_BACK_OFFICE_SUBMIT_DOCUMENT_ENDPOINT,
)
from src.logger import logger
from src.utils.exceptions import AppError
from src.app.context import get_current_user_id
from src.database.core import load_sql, SessionLocal
from src.app.sumsub_context import sumsub_token, sumsub_secret, sumsub_base_url

_IMAGE_SAVE_DIR = os.path.join("/app", "tax_statement_document_downloads")
os.makedirs(_IMAGE_SAVE_DIR, exist_ok=True)

ALLOWED_EXTS = {".jpg", ".jpeg", ".png", ".pdf", ".gif"}
MAX_BYTES = 40 * 1024 * 1024
SYSTEM_USER_ID = 1

CRM_URL_DOCS = (
    f"{FX_BACK_OFFICE_REST_API_BASE_URL}{FX_BACK_OFFICE_SUBMIT_DOCUMENT_ENDPOINT}"
)
CRM_TOKEN = settings.fx_back_office_token
CRM_HTTP_TIMEOUT = 10.0


def guess_extension(content_type: str, payload: bytes) -> str:
    ctype = (content_type or "").lower()
    if "pdf" in ctype:
        return ".pdf"
    if "jpeg" in ctype or "jpg" in ctype:
        return ".jpg"
    if "png" in ctype:
        return ".png"
    try:
        import imghdr

        fmt = imghdr.what(None, payload)
        return f".{fmt}" if fmt else ""
    except Exception:
        return ""


async def get_tax_statement_row(
    session: AsyncSession, applicant_id: str
) -> Optional[Dict[str, Any]]:
    try:
        sql = load_sql(
            "sumsub_applicants_tax_statement_document/"
            "select_tax_statement_url_by_applicant_id.sql"
        )
        result = await session.execute(text(sql), {"applicant_id": applicant_id})
        row = result.mappings().first()
        return dict(row) if row else None
    except SQLAlchemyError:
        logger.exception(
            "Database error fetching tax statement url for applicant_id=%s",
            applicant_id,
        )
        raise AppError("Database error.", 500)


async def download_sumsub_applicant_tax_statement_document(
    applicant_id: str, session: AsyncSession
) -> Optional[Dict[str, Any]]:
    aid = (applicant_id or "").strip()

    q_row = await get_tax_statement_row(session, aid)
    if not q_row:
        logger.info(
            "No questionnaire entry found for applicant_id=%s; skipping download.", aid
        )
        return None

    tax_statement_url: Optional[str] = q_row.get("tax_statement_url") if q_row else None
    if not tax_statement_url:
        logger.info(
            "Tax statement document doesn't exist for applicant_id=%s; nothing to download.",
            aid,
        )
        return None

    # Dedupe on the SumSub imageId, not just doc_id: a re-uploaded statement has a
    # new imageId and must be downloaded + synced again (old row kept for audit).
    try:
        exists_result = await session.execute(
            text(
                """
                SELECT id
                FROM sumsub_applicants_tax_statement_document
                WHERE applicant_id = :aid
                  AND doc_id = :doc_id
                  AND source_image_id = :img
                LIMIT 1
                """
            ),
            {"aid": aid, "doc_id": CRM_TAX_STATEMENT_ID, "img": tax_statement_url},
        )
        already_row = exists_result.first()
    except SQLAlchemyError:
        logger.exception(
            "DB error while checking existing tax statement row (applicant_id=%s)", aid
        )
        raise AppError("Database error.", 500)

    if already_row:
        logger.info(
            "Tax statement (imageId=%s) already present for applicant_id=%s — skipping download.",
            tax_statement_url,
            aid,
        )
        return "already"

    try:
        res = await session.execute(
            text(
                """
                SELECT inspection_id
                FROM sumsub_applicants
                WHERE applicant_id = :aid
                LIMIT 1
                """
            ),
            {"aid": aid},
        )
        applicant_row = res.first()
    except SQLAlchemyError:
        logger.exception("DB error while fetching inspection_id (applicant_id=%s)", aid)
        raise AppError("Database error.", 500)

    if not applicant_row or not applicant_row[0]:
        logger.info(
            "No inspection_id found for applicant_id=%s; skipping download.", aid
        )
        return None

    inspection_id = applicant_row[0]

    path = SUMSUB_IMAGE_DOCUMENT_PATH.format(
        inspectionId=inspection_id, imageId=tax_statement_url
    )
    url = f"{sumsub_base_url.get()}{path}"

    token = sumsub_token.get()
    secret = sumsub_secret.get()
    ts = str(int(time.time()))
    signature_base = ts + "GET" + path
    sig = hmac.new(secret.encode(), signature_base.encode(), hashlib.sha256).hexdigest()
    headers = {
        X_APP_TOKEN_HDR: token,
        X_APP_ACCESS_TS_HDR: ts,
        X_APP_ACCESS_SIG_HDR: sig,
    }

    try:
        async with httpx.AsyncClient(timeout=SUMSUB_TIMEOUT) as client:
            resp = await client.get(url, headers=headers)
    except httpx.RequestError:
        logger.exception("HTTP error calling Sumsub for applicant_id=%s", aid)
        raise AppError("Unable to reach Sumsub API.", 502)

    if resp.status_code != 200:
        logger.error(
            "Sumsub returned %s for applicant_id=%s: %s",
            resp.status_code,
            aid,
            resp.text,
        )
        raise AppError(
            f"Sumsub returned {resp.status_code}", resp.status_code, safe_to_show=True
        )

    payload: bytes = resp.content or b""
    if len(payload) > MAX_BYTES:
        logger.warning(
            "Tax statement too large for applicant_id=%s: %d bytes (max %d)",
            aid,
            len(payload),
            MAX_BYTES,
        )
        raise AppError("Tax statement document exceeds 40MB limit.", 400)

    content_type: str = resp.headers.get("Content-Type", "")
    ext = guess_extension(content_type, payload)
    file_name = f"{uuid.uuid4().hex}{ext}"
    os.makedirs(_IMAGE_SAVE_DIR, exist_ok=True)
    file_path = os.path.join(_IMAGE_SAVE_DIR, file_name)

    with open(file_path, "wb") as f:
        f.write(payload)

    now = datetime.now()
    user_id = get_current_user_id()
    insert_sql = load_sql(
        "sumsub_applicants_tax_statement_document/"
        "insert_sumsub_applicants_tax_statement_document.sql"
    )
    params = {
        "applicant_id": aid,
        "doc_name": file_name,
        "doc_id": CRM_TAX_STATEMENT_ID,
        "source_image_id": tax_statement_url,
        "path": file_path,
        "created_at": now,
        "created_by": user_id,
        "updated_at": now,
        "updated_by": user_id,
        "is_active": True,
        "crm_sync": 0,
    }

    try:
        await session.execute(text(insert_sql), params)
        await session.commit()
    except SQLAlchemyError:
        await session.rollback()
        logger.exception(
            "Failed to insert tax statement record for applicant_id=%s", aid
        )
        raise

    logger.info(
        "Successfully downloaded and saved tax statement for applicant_id=%s as %s",
        aid,
        file_name,
    )
    return {"file_name": file_name, "path": file_path}


def _validate_local_file_for_upload(p: Path) -> tuple[str, int, str]:
    if not p.is_file():
        raise AppError("Tax statement document not found on server storage.", 404)

    ext = p.suffix.lower()
    if ext not in ALLOWED_EXTS:
        raise AppError(
            f"Tax statement document must be one of: {', '.join(sorted(ALLOWED_EXTS))}.",
            400,
        )

    try:
        size = p.stat().st_size
    except OSError:
        raise AppError("Cannot read tax statement document size.", 500)

    if size > MAX_BYTES:
        raise AppError("Tax statement document exceeds 40MB limit.", 400)

    mime, _ = mimetypes.guess_type(str(p))
    return ext, size, (mime or "application/octet-stream")


def _derive_crm_user_id(external_user_id: str) -> int:
    ext_uid = (external_user_id or "").strip()
    if not ext_uid or ":" not in ext_uid:
        raise AppError("Malformed external_user_id.", 500)
    try:
        return int(ext_uid.split(":")[-1])
    except Exception:
        raise AppError("Malformed external_user_id.", 500)


async def _get_applicants_needing_tax_statement_download(
    session: AsyncSession,
) -> List[str]:
    sql = text(
        """
        SELECT DISTINCT q.applicant_id
          FROM sumsub_questionnaire q
         WHERE q.tax_statement_url IS NOT NULL
           AND q.tax_statement_url <> ''
           AND NOT EXISTS (
                 SELECT 1
                   FROM sumsub_applicants_tax_statement_document d
                  WHERE d.applicant_id    = q.applicant_id
                    AND d.doc_id          = :doc_id
                    AND d.source_image_id = q.tax_statement_url
               )
        """
    )
    try:
        rows = (await session.execute(sql, {"doc_id": CRM_TAX_STATEMENT_ID})).all()
        return [r[0] for r in rows]
    except SQLAlchemyError:
        logger.exception(
            "DB error while fetching applicants needing tax statement download"
        )
        raise AppError("Database error.", 500)


async def _get_candidates_ready_for_tax_statement_sync(
    session: AsyncSession,
) -> List[Dict[str, Any]]:
    sql = text(
        """
        SELECT
            d.applicant_id,
            a.external_user_id,
            d.id AS doc_row_id,
            d.path AS path,
            d.doc_name AS doc_name,
            d.crm_sync AS crm_sync
        FROM sumsub_applicants_tax_statement_document d
        JOIN sumsub_applicants a
            ON a.applicant_id = d.applicant_id
        WHERE d.doc_id = :doc_id
            AND d.is_active = 1
            AND COALESCE(d.crm_sync, 0) = 0
            AND LOWER(COALESCE(a.review_result, '')) = 'green'
            AND LOWER(COALESCE(a.questionnaire_status, '')) = 'green'
        """
    )
    try:
        res = await session.execute(sql, {"doc_id": CRM_TAX_STATEMENT_ID})
        return [dict(r._mapping) for r in res]
    except SQLAlchemyError:
        logger.exception(
            "DB error while fetching applicants ready for tax statement sync"
        )
        raise AppError("Database error.", 500)


async def run_sumsub_tax_statement_download_batch(
    session: AsyncSession,
) -> Dict[str, int]:
    applicants = await _get_applicants_needing_tax_statement_download(session)

    total = len(applicants)
    downloaded = 0
    skipped = 0
    failed = 0

    os.makedirs(_IMAGE_SAVE_DIR, exist_ok=True)
    logger.info("Tax statement download batch: %d applicants to process.", total)

    for aid in applicants:
        try:
            result = await download_sumsub_applicant_tax_statement_document(
                aid, session
            )
        except AppError:
            failed += 1
            logger.exception("Tax statement download failed for applicant_id=%s", aid)
            continue

        if result == "already" or result is None:
            skipped += 1
        else:
            downloaded += 1

    logger.info(
        "Tax statement download batch finished: total=%d, downloaded=%d, skipped=%d, failed=%d",
        total,
        downloaded,
        skipped,
        failed,
    )
    return {
        "total": total,
        "downloaded": downloaded,
        "skipped": skipped,
        "failed": failed,
    }


async def run_sumsub_tax_statement_sync_batch(
    session: AsyncSession, *, config_id: int = CRM_TAX_STATEMENT_ID
) -> Dict[str, int]:
    if not config_id:
        logger.warning(
            "CRM_TAX_STATEMENT_ID is not configured; skipping tax statement CRM sync."
        )
        return {"total": 0, "synced": 0, "skipped": 0, "failed": 0}

    rows = await _get_candidates_ready_for_tax_statement_sync(session)

    total = len(rows)
    synced = 0
    skipped = 0
    failed = 0

    logger.info("Tax statement sync batch: %d applicants to process.", total)

    for r in rows:
        applicant_id = r["applicant_id"]
        ext_uid = r["external_user_id"]
        doc_row_id = r["doc_row_id"]
        file_path = (r["path"] or "").strip()
        doc_name = (r["doc_name"] or "").strip() or Path(file_path).name

        p = Path(file_path)
        try:
            _ext, _size, _mime = _validate_local_file_for_upload(p)
        except AppError as e:
            failed += 1
            logger.error("Local file invalid for applicant_id=%s: %s", applicant_id, e)
            continue

        try:
            crm_user_id = _derive_crm_user_id(ext_uid)
        except AppError as e:
            failed += 1
            logger.error("Bad external_user_id for applicant_id=%s: %s", applicant_id, e)
            continue

        try:
            raw = p.read_bytes()
        except OSError:
            failed += 1
            logger.exception(
                "Failed reading local tax statement for applicant_id=%s", applicant_id
            )
            continue

        b64 = base64.b64encode(raw).decode("ascii")

        payload = {
            "user": int(crm_user_id),
            "config": int(config_id),
            "status": "approved",
            "description": f"Tax residency statement: {doc_name}",
            "isUploadedByClient": True,
            "data": {
                "file": {"value": {"name": doc_name, "file": b64}},
                "upload": {"value": True},
            },
        }

        headers = {
            "Authorization": f"Bearer {CRM_TOKEN}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        }
        req_params = {"version": FX_BACK_OFFICE_API_VERSION}

        try:
            async with httpx.AsyncClient(timeout=CRM_HTTP_TIMEOUT) as client:
                resp = await client.post(
                    CRM_URL_DOCS, params=req_params, headers=headers, json=payload
                )
        except httpx.HTTPError:
            failed += 1
            logger.exception("CRM transport error for applicant_id=%s", applicant_id)
            continue

        if resp.status_code not in (200, 201):
            failed += 1
            logger.error(
                "CRM responded %s for applicant_id=%s - body: %s",
                resp.status_code,
                applicant_id,
                resp.text,
            )
            continue

        try:
            now = datetime.now()
            await session.execute(
                text(
                    """
                    UPDATE sumsub_applicants_tax_statement_document
                       SET crm_sync = 1,
                           updated_at = :updated_at,
                           updated_by = :updated_by
                     WHERE id = :id
                    """
                ),
                {"updated_at": now, "updated_by": SYSTEM_USER_ID, "id": doc_row_id},
            )
            await session.commit()
            synced += 1
            logger.info(
                "CRM sync OK for applicant_id=%s (row_id=%s)", applicant_id, doc_row_id
            )
        except SQLAlchemyError:
            await session.rollback()
            failed += 1
            logger.exception("DB update failed (crm_sync=1) for row_id=%s", doc_row_id)

    logger.info(
        "Tax statement sync batch finished: total=%d, synced=%d, skipped=%d, failed=%d",
        total,
        synced,
        skipped,
        failed,
    )
    return {"total": total, "synced": synced, "skipped": skipped, "failed": failed}


async def run_sumsub_tax_statement_download_then_sync() -> Dict[str, Dict[str, int] | None]:
    logger.info("Starting tax statement pipeline (download -> sync)")

    download_stats: Dict[str, int] = {}
    sync_stats: Dict[str, int] = {}

    async with SessionLocal() as session:
        try:
            download_stats = await run_sumsub_tax_statement_download_batch(session)
            logger.info("Tax statement download batch finished %s", download_stats)
        except Exception as exc:
            logger.exception("Tax statement download batch failed: %s", exc)
            download_stats = {"total": 0, "downloaded": 0, "skipped": 0, "failed": 0}

        try:
            sync_stats = await run_sumsub_tax_statement_sync_batch(session)
            logger.info("Tax statement sync batch finished %s", sync_stats)
        except Exception as exc:
            logger.exception("Tax statement sync batch failed: %s", exc)
            sync_stats = {"total": 0, "synced": 0, "skipped": 0, "failed": 0}

    logger.info(
        "Tax statement pipeline completed. download=%s | sync=%s",
        download_stats,
        sync_stats,
    )
    return {"download": download_stats, "sync": sync_stats}
async def _sync_one_tax_statement(
    session: AsyncSession, applicant_id: str, *, config_id: int = CRM_TAX_STATEMENT_ID
) -> bool:
    """Push THIS applicant's unsynced tax statement to FXBO. Returns True if synced."""
    if not config_id:
        return False

    sql = text(
        """
        SELECT
            d.applicant_id,
            a.external_user_id,
            d.id AS doc_row_id,
            d.path AS path,
            d.doc_name AS doc_name
        FROM sumsub_applicants_tax_statement_document d
        JOIN sumsub_applicants a
            ON a.applicant_id = d.applicant_id
        WHERE d.applicant_id = :aid
            AND d.doc_id = :doc_id
            AND d.is_active = 1
            AND COALESCE(d.crm_sync, 0) = 0
            AND LOWER(COALESCE(a.review_result, '')) = 'green'
            AND LOWER(COALESCE(a.questionnaire_status, '')) = 'green'
        ORDER BY d.id DESC
        LIMIT 1
        """
    )
    try:
        row = (
            await session.execute(sql, {"aid": applicant_id, "doc_id": config_id})
        ).mappings().first()
    except SQLAlchemyError:
        logger.exception(
            "DB error selecting tax statement for applicant_id=%s", applicant_id
        )
        return False

    if not row:
        return False

    p = Path((row["path"] or "").strip())
    doc_name = (row["doc_name"] or "").strip() or p.name
    try:
        _validate_local_file_for_upload(p)
        crm_user_id = _derive_crm_user_id(row["external_user_id"])
        raw = p.read_bytes()
    except (AppError, OSError):
        logger.exception(
            "Tax statement not uploadable for applicant_id=%s", applicant_id
        )
        return False

    payload = {
        "user": int(crm_user_id),
        "config": int(config_id),
        "status": "approved",
        "description": f"Tax residency statement: {doc_name}",
        "isUploadedByClient": True,
        "data": {
            "file": {
                "value": {
                    "name": doc_name,
                    "file": base64.b64encode(raw).decode("ascii"),
                }
            },
            "upload": {"value": True},
        },
    }
    headers = {
        "Authorization": f"Bearer {CRM_TOKEN}",
        "Accept": "application/json",
        "Content-Type": "application/json",
    }
    try:
        async with httpx.AsyncClient(timeout=CRM_HTTP_TIMEOUT) as client:
            resp = await client.post(
                CRM_URL_DOCS,
                params={"version": FX_BACK_OFFICE_API_VERSION},
                headers=headers,
                json=payload,
            )
    except httpx.HTTPError:
        logger.exception("CRM transport error for applicant_id=%s", applicant_id)
        return False

    if resp.status_code not in (200, 201):
        logger.error(
            "CRM responded %s for applicant_id=%s - %s",
            resp.status_code,
            applicant_id,
            resp.text,
        )
        return False

    try:
        await session.execute(
            text(
                "UPDATE sumsub_applicants_tax_statement_document "
                "SET crm_sync = 1, updated_at = :ua, updated_by = :ub WHERE id = :id"
            ),
            {"ua": datetime.now(), "ub": SYSTEM_USER_ID, "id": row["doc_row_id"]},
        )
        await session.commit()
        logger.info("Tax statement CRM sync OK for applicant_id=%s", applicant_id)
        return True
    except SQLAlchemyError:
        await session.rollback()
        logger.exception(
            "DB update failed (crm_sync=1) for applicant_id=%s", applicant_id
        )
        return False
    
async def download_and_sync_tax_statement_safe(
    session: AsyncSession, applicant_id: str
) -> None:
    """Per-applicant download + CRM push for the CRS/tax statement.
    Never raises — mirrors the other *_safe webhook helpers."""
    try:
        await download_sumsub_applicant_tax_statement_document(applicant_id, session)
    except Exception:
        logger.exception(
            "Tax statement download failed for applicant_id=%s", applicant_id
        )

    if not CRM_TAX_STATEMENT_ID:
        return

    try:
        await _sync_one_tax_statement(session, applicant_id)
    except Exception:
        logger.exception(
            "Tax statement CRM sync failed for applicant_id=%s", applicant_id
        )