from __future__ import annotations
import os
import uuid
import time
import hmac
import hashlib
from datetime import datetime
from typing import Optional, Dict, Any, List
import httpx
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from src.app.config import settings
from src.app.constants import (
    SUMSUB_BASE_URL,
    X_APP_TOKEN_HDR,
    X_APP_ACCESS_TS_HDR,
    X_APP_ACCESS_SIG_HDR,
    SUMSUB_TIMEOUT,
    SUMSUB_IMAGE_DOCUMENT_PATH,
    CRM_SOURCE_OF_WEALTH_ID,
    FX_BACK_OFFICE_API_VERSION,
    FX_BACK_OFFICE_REST_API_BASE_URL,
    FX_BACK_OFFICE_SUBMIT_DOCUMENT_ENDPOINT,
)
from src.logger import logger
from src.utils.exceptions import AppError
from src.app.context import get_current_user_id
from src.database.core import load_sql, SessionLocal
from src.app.sumsub_context import sumsub_token, sumsub_secret, sumsub_base_url

_IMAGE_SAVE_DIR = os.path.join("/app", "sumsub_SOW_document_downloads")
os.makedirs(_IMAGE_SAVE_DIR, exist_ok=True)


async def get_questionnaire_row(
    session: AsyncSession, applicant_id: str
) -> Optional[Dict[str, Any]]:

    try:
        sql = load_sql(
            "sumsub_applicants_sow_document/select_proof_sow_url_by_applicant_id.sql"
        )
        stmt = text(sql)
        result = await session.execute(stmt, {"applicant_id": applicant_id})
        row = result.mappings().first()
        return dict(row) if row else None
    except SQLAlchemyError:
        logger.exception(
            "Database error fetching questionnaire for applicant_id=%s", applicant_id
        )
        raise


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


async def download_sumsub_applicant_sow_document(
    applicant_id: str, session: AsyncSession
) -> Optional[Dict[str, Any]]:

    aid = (applicant_id or "").strip()
    try:
        exists_result = await session.execute(
            text(
                """
                SELECT id
                FROM sumsub_applicants_sow_document
                WHERE applicant_id = :aid AND doc_id = :doc_id
                LIMIT 1
                """
            ),
            {"aid": aid, "doc_id": CRM_SOURCE_OF_WEALTH_ID},
        )
        already_row = exists_result.first()
    except SQLAlchemyError:
        logger.exception(
            "DB error while checking existing SOW row (applicant_id=%s, doc_id=%s)",
            aid,
            CRM_SOURCE_OF_WEALTH_ID,
        )
        raise AppError("Database error.", 500)

    if already_row:
        logger.info(
            "SOW already present for applicant_id=%s (doc_id=%s) — skipping download.",
            aid,
            CRM_SOURCE_OF_WEALTH_ID,
        )
        return "already"

    q_row = await get_questionnaire_row(session, applicant_id)
    if not q_row:
        logger.info(
            "No questionnaire entry found for applicant_id=%s; skipping download.",
            applicant_id,
        )
        return None

    proof_sow_url: Optional[str] = q_row.get("proof_sow_url") if q_row else None
    if not proof_sow_url:
        logger.info(
            "Proof of source of wealth document dosen't exist for applicant_id=%s; nothing to download.",
            applicant_id,
        )
        return None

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
        applicant_row = res.first()  # Row or None
    except SQLAlchemyError:
        logger.exception("DB error while fetching inspection_id (applicant_id=%s)", aid)
        raise AppError("Database error.", 500)

    if not applicant_row or applicant_row[0] is None:
        logger.info(
            "No inspection_id found for applicant_id=%s; skipping SOW download.", aid
        )
        return None

    inspection_id = applicant_row[0]

    path = SUMSUB_IMAGE_DOCUMENT_PATH.format(
        inspectionId=inspection_id, imageId=proof_sow_url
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
        logger.exception("HTTP error calling Sumsub for applicant_id=%s", applicant_id)
        raise AppError("Unable to reach Sumsub API.", 502)

    if resp.status_code != 200:
        logger.error(
            "Sumsub returned %s for applicant_id=%s: %s",
            resp.status_code,
            applicant_id,
            resp.text,
        )
        raise AppError(
            f"Sumsub returned {resp.status_code}", resp.status_code, safe_to_show=True
        )

    content_len_hdr = resp.headers.get("Content-Length")
    try:
        if content_len_hdr is not None and int(content_len_hdr) > MAX_BYTES:
            logger.warning(
                "SOW too large per Content-Length for applicant_id=%s: %s bytes (max %d)",
                applicant_id,
                content_len_hdr,
                MAX_BYTES,
            )
            raise AppError("SOW document exceeds 40MB limit.", 400)
    except ValueError:
        pass

    payload: bytes = resp.content or b""
    if len(payload) > MAX_BYTES:
        logger.warning(
            "SOW too large by payload size for applicant_id=%s: %d bytes (max %d)",
            applicant_id,
            len(payload),
            MAX_BYTES,
        )
        raise AppError("SOW document exceeds 40MB limit.", 400)

    payload: bytes = resp.content or b""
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
        "sumsub_applicants_sow_document/insert_sumsub_applicants_sow_document.sql"
    )
    insert_stmt = text(insert_sql)
    params = {
        "applicant_id": applicant_id,
        "doc_name": file_name,
        "doc_id": CRM_SOURCE_OF_WEALTH_ID,
        "path": file_path,
        "created_at": now,
        "created_by": user_id,
        "updated_at": now,
        "updated_by": user_id,
        "is_active": True,
        "crm_sync": 0,
    }

    try:
        await session.execute(insert_stmt, params)
        await session.commit()
    except SQLAlchemyError:
        await session.rollback()
        logger.exception(
            "Failed to insert record into sumsub_applicant_images for applicant_id=%s",
            applicant_id,
        )
        raise

    logger.info(
        "Successfully downloaded and saved SOW document for applicant_id=%s as %s",
        applicant_id,
        file_name,
    )
    return {"file_name": file_name, "path": file_path}


from pathlib import Path
import base64
from typing import List

from src.app.constants import (
    FX_BACK_OFFICE_REST_API_BASE_URL,
    FX_BACK_OFFICE_SUBMIT_DOCUMENT_ENDPOINT,
    FX_BACK_OFFICE_API_VERSION,
)


ALLOWED_EXTS = {".jpg", ".jpeg", ".png", ".pdf", ".gif"}
MAX_BYTES = 40 * 1024 * 1024

SYSTEM_USER_ID = 1

CRM_URL_DOCS = (
    f"{FX_BACK_OFFICE_REST_API_BASE_URL}{FX_BACK_OFFICE_SUBMIT_DOCUMENT_ENDPOINT}"
)
CRM_TOKEN = settings.fx_back_office_token
CRM_HTTP_TIMEOUT = 10.0


def _validate_local_file_for_upload(p: Path) -> tuple[str, int, str]:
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

    import mimetypes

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


async def _get_questionnaire_row(
    session: AsyncSession, applicant_id: str
) -> Optional[Dict[str, Any]]:
    try:
        sql = load_sql(
            "sumsub_applicants_sow_document/select_proof_sow_url_by_applicant_id.sql"
        )
        stmt = text(sql)
        result = await session.execute(stmt, {"applicant_id": applicant_id})
        row = result.mappings().first()
        return dict(row) if row else None
    except SQLAlchemyError:
        logger.exception(
            "Database error fetching questionnaire for applicant_id=%s", applicant_id
        )
        raise AppError("Database error.", 500)


async def _get_applicants_needing_sow_download(session: AsyncSession) -> List[str]:
    sql = text(
        """
        SELECT DISTINCT q.applicant_id
          FROM sumsub_questionnaire q
         WHERE q.proof_sow_url IS NOT NULL
           AND q.proof_sow_url <> ''
           AND NOT EXISTS (
                 SELECT 1
                   FROM sumsub_applicants_sow_document d
                  WHERE d.applicant_id = q.applicant_id
                    AND d.doc_id       = :doc_id
               )
        """
    )
    try:
        rows = (await session.execute(sql, {"doc_id": CRM_SOURCE_OF_WEALTH_ID})).all()
        return [r[0] for r in rows]
    except SQLAlchemyError:
        logger.exception("DB error while fetching applicants needing SOW download")
        raise AppError("Database error.", 500)


async def _get_candidates_ready_for_sow_sync(
    session: AsyncSession,
) -> List[Dict[str, Any]]:
    sql = text(
        """
        SELECT
            q.applicant_id,
            a.external_user_id,
            d.id AS doc_row_id,
            d.path AS path,
            d.doc_name AS doc_name,
            d.crm_sync AS crm_sync
        FROM sumsub_questionnaire q
        JOIN sumsub_applicants_sow_document d
            ON d.applicant_id = q.applicant_id
            AND d.doc_id = :doc_id
            AND d.is_active = 1
            AND COALESCE(d.crm_sync, 0) = 0
        JOIN sumsub_applicants a
            ON a.applicant_id = q.applicant_id
        WHERE LOWER(COALESCE(a.review_result, '')) = 'green'
            AND LOWER(COALESCE(a.questionnaire_status, '')) = 'green'
        """
    )
    try:
        res = await session.execute(sql, {"doc_id": CRM_SOURCE_OF_WEALTH_ID})
        return [dict(r._mapping) for r in res]
    except SQLAlchemyError:
        logger.exception("DB error while fetching applicants ready for SOW sync")
        raise AppError("Database error.", 500)


async def run_sumsub_sow_download_batch(session: AsyncSession) -> Dict[str, int]:
    applicants = await _get_applicants_needing_sow_download(session)

    total = len(applicants)
    downloaded = 0
    skipped = 0
    failed = 0

    os.makedirs(_IMAGE_SAVE_DIR, exist_ok=True)
    logger.info("SOW download batch: %d applicants to process.", total)

    for aid in applicants:
        try:
            exists = await session.execute(
                text(
                    "SELECT id FROM sumsub_applicants_sow_document "
                    "WHERE applicant_id = :aid AND doc_id = :doc_id LIMIT 1"
                ),
                {"aid": aid, "doc_id": CRM_SOURCE_OF_WEALTH_ID},
            )
            if exists.first():
                skipped += 1
                logger.info("SOW already present for applicant_id=%s — skipping.", aid)
                continue
        except SQLAlchemyError:
            failed += 1
            logger.exception("DB exists-check failed for applicant_id=%s", aid)
            continue

        q_row = await _get_questionnaire_row(session, aid)
        proof_sow_url = q_row.get("proof_sow_url") if q_row else None
        if not proof_sow_url:
            skipped += 1
            logger.info("No proof_sow_url for applicant_id=%s — skipping.", aid)
            continue


async def run_sumsub_sow_download_batch(session: AsyncSession) -> Dict[str, int]:
    applicants = await _get_applicants_needing_sow_download(session)

    total = len(applicants)
    downloaded = 0
    skipped = 0
    failed = 0

    os.makedirs(_IMAGE_SAVE_DIR, exist_ok=True)
    logger.info("SOW download batch: %d applicants to process.", total)

    for aid in applicants:
        try:
            exists = await session.execute(
                text(
                    "SELECT id FROM sumsub_applicants_sow_document "
                    "WHERE applicant_id = :aid AND doc_id = :doc_id LIMIT 1"
                ),
                {"aid": aid, "doc_id": CRM_SOURCE_OF_WEALTH_ID},
            )
            if exists.first():
                skipped += 1
                logger.info("SOW already present for applicant_id=%s — skipping.", aid)
                continue
        except SQLAlchemyError:
            failed += 1
            logger.exception("DB exists-check failed for applicant_id=%s", aid)
            continue

        q_row = await _get_questionnaire_row(session, aid)
        proof_sow_url = q_row.get("proof_sow_url") if q_row else None
        if not proof_sow_url:
            skipped += 1
            logger.info("No proof_sow_url for applicant_id=%s — skipping.", aid)
            continue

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
            row = res.first()
        except SQLAlchemyError:
            failed += 1
            logger.exception(
                "DB error while fetching inspection_id (applicant_id=%s)", aid
            )
            continue

        if not row or row[0] is None:
            skipped += 1
            logger.info("No inspection_id for applicant_id=%s — skipping.", aid)
            continue

        inspection_id = row[0]

        path = SUMSUB_IMAGE_DOCUMENT_PATH.format(
            inspectionId=inspection_id, imageId=proof_sow_url
        )
        url = f"{sumsub_base_url.get()}{path}"
        
        ts = str(int(time.time()))
        signature_base = ts + "GET" + path
        sig = hmac.new(
            sumsub_secret.get().encode(), signature_base.encode(), hashlib.sha256
        ).hexdigest()
        headers = {
            X_APP_TOKEN_HDR: sumsub_token.get(),
            X_APP_ACCESS_TS_HDR: ts,
            X_APP_ACCESS_SIG_HDR: sig,
        }

        try:
            async with httpx.AsyncClient(timeout=SUMSUB_TIMEOUT) as client:
                resp = await client.get(url, headers=headers)
        except httpx.RequestError:
            failed += 1
            logger.exception("HTTP error calling Sumsub for applicant_id=%s", aid)
            continue

        if resp.status_code != 200:
            failed += 1
            logger.error(
                "Sumsub returned %s for applicant_id=%s: %s",
                resp.status_code,
                aid,
                resp.text,
            )
            continue

        content_len_hdr = resp.headers.get("Content-Length")
        try:
            if content_len_hdr is not None and int(content_len_hdr) > MAX_BYTES:
                skipped += 1
                logger.warning(
                    "SOW too large per Content-Length for applicant_id=%s: %s bytes (max %d) — skipping.",
                    aid,
                    content_len_hdr,
                    MAX_BYTES,
                )
                continue
        except ValueError:
            pass

        payload: bytes = resp.content or b""
        if len(payload) > MAX_BYTES:
            skipped += 1
            logger.warning(
                "SOW too large by payload size for applicant_id=%s: %d bytes (max %d) — skipping.",
                aid,
                len(payload),
                MAX_BYTES,
            )
            continue

        payload: bytes = resp.content or b""
        ext = guess_extension(resp.headers.get("Content-Type", ""), payload) or ".pdf"
        file_name = f"{uuid.uuid4().hex}{ext}"
        file_path = os.path.join(_IMAGE_SAVE_DIR, file_name)

        try:
            with open(file_path, "wb") as f:
                f.write(payload)
        except OSError:
            failed += 1
            logger.exception("Failed to persist SOW file for applicant_id=%s", aid)
            continue

        now = datetime.now()
        try:
            await session.execute(
                text(
                    """
                    INSERT INTO sumsub_applicants_sow_document
                    (applicant_id, doc_name, doc_id, path,
                     created_at, created_by, updated_at, updated_by,
                     is_active, crm_sync)
                    VALUES
                    (:applicant_id, :doc_name, :doc_id, :path,
                     :created_at, :created_by, :updated_at, :updated_by,
                     :is_active, :crm_sync)
                    """
                ),
                {
                    "applicant_id": aid,
                    "doc_name": file_name,
                    "doc_id": CRM_SOURCE_OF_WEALTH_ID,
                    "path": file_path,
                    "created_at": now,
                    "created_by": SYSTEM_USER_ID,
                    "updated_at": now,
                    "updated_by": SYSTEM_USER_ID,
                    "is_active": 1,
                    "crm_sync": 0,
                },
            )
            await session.commit()
            downloaded += 1
            logger.info("Downloaded SOW for applicant_id=%s -> %s", aid, file_name)
        except SQLAlchemyError:
            await session.rollback()
            failed += 1
            logger.exception("Insert failed for applicant_id=%s", aid)

    logger.info(
        "SOW download batch finished: total=%d, downloaded=%d, skipped=%d, failed=%d",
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


async def run_sumsub_sow_sync_batch(
    session: AsyncSession, *, config_id: int = 52
) -> Dict[str, int]:

    rows = await _get_candidates_ready_for_sow_sync(session)

    total = len(rows)
    synced = 0
    skipped = 0
    failed = 0

    logger.info("SOW sync batch: %d applicants to process.", total)

    for r in rows:
        if _to_bool_for_checkbox(r.get("crm_sync")):
            skipped += 1
            logger.info(
                "Row %s already synced (crm_sync=1) — skipping.", r.get("doc_row_id")
            )
            continue

        applicant_id = r["applicant_id"]
        ext_uid = r["external_user_id"]
        doc_row_id = r["doc_row_id"]
        file_path = (r["path"] or "").strip()
        doc_name = (r["doc_name"] or "").strip() or Path(file_path).name

        p = Path(file_path)
        try:
            _ext, _size, mime = _validate_local_file_for_upload(p)
        except AppError as e:
            failed += 1
            logger.error("Local file invalid for applicant_id=%s: %s", applicant_id, e)
            continue

        try:
            crm_user_id = _derive_crm_user_id(ext_uid)
        except AppError as e:
            failed += 1
            logger.error(
                "Bad external_user_id for applicant_id=%s: %s", applicant_id, e
            )
            continue

        try:
            raw = p.read_bytes()
        except OSError:
            failed += 1
            logger.exception(
                "Failed reading local SOW for applicant_id=%s", applicant_id
            )
            continue

        b64 = base64.b64encode(raw).decode("ascii")
        logger.debug(
            "SOW sync: user=%s file=%s mime=%s size=%d b64_len=%d",
            crm_user_id,
            doc_name,
            mime,
            len(raw),
            len(b64),
        )

        payload = {
            "user": int(crm_user_id),
            "config": int(config_id),
            "status": "approved",
            "description": f"SOW: {doc_name}",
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
        params = {"version": FX_BACK_OFFICE_API_VERSION}

        try:
            async with httpx.AsyncClient(timeout=CRM_HTTP_TIMEOUT) as client:
                resp = await client.post(
                    CRM_URL_DOCS, params=params, headers=headers, json=payload
                )
        except httpx.HTTPError:
            failed += 1
            logger.exception("CRM transport error for applicant_id=%s", applicant_id)
            continue

        if resp.status_code not in (200, 201):
            failed += 1
            logger.error(
                "CRM responded %s for applicant_id=%s — body: %s",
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
                    UPDATE sumsub_applicants_sow_document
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
        "SOW sync batch finished: total=%d, synced=%d, skipped=%d, failed=%d",
        total,
        synced,
        skipped,
        failed,
    )
    return {"total": total, "synced": synced, "skipped": skipped, "failed": failed}


async def run_sumsub_sow_download_then_sync() -> Dict[str, Dict[str, int] | None]:
    logger.info("Starting SOW pipeline (download → sync)")

    download_stats: Dict[str, int] = {}
    sync_stats: Dict[str, int] = {}

    try:
        async with SessionLocal() as session:
            try:
                download_stats = await run_sumsub_sow_download_batch(session)
                logger.info("SOW download batch finished ✔ %s", download_stats)
            except Exception as exc:
                logger.exception("SOW download batch failed: %s", exc)
                download_stats = {
                    "total": 0,
                    "downloaded": 0,
                    "skipped": 0,
                    "failed": 0,
                    "error": str(exc),
                }
            try:
                sync_stats = await run_sumsub_sow_sync_batch(session, config_id=52)
                logger.info("SOW sync batch finished ✔ %s", sync_stats)
            except Exception as exc:
                logger.exception("SOW sync batch failed: %s", exc)
                sync_stats = {
                    "total": 0,
                    "synced": 0,
                    "skipped": 0,
                    "failed": 0,
                    "error": str(exc),
                }

    except Exception as exc:
        logger.exception("SOW pipeline fatal error: %s", exc)
        return {
            "download": download_stats or None,
            "sync": sync_stats or None,
            "error": str(exc),
        }

    logger.info(
        "SOW pipeline completed. download=%s | sync=%s", download_stats, sync_stats
    )
    return {"download": download_stats, "sync": sync_stats}
