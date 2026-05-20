from datetime import datetime
import os, uuid, time, hmac, hashlib, base64
import httpx
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from src.app.constants import (
    SUMSUB_BASE_URL,
    X_APP_TOKEN_HDR,
    X_APP_ACCESS_TS_HDR,
    X_APP_ACCESS_SIG_HDR,
    SUMSUB_TIMEOUT,
)
from src.sql.constants.sumsub_applicants_sow_level_document_constants import (
    TABLE_SUMSUB_APPLICANTS_SOW_LEVEL_DOCUMENT,
)
from src.sql.constants.sumsub_applicants_constants import TABLE_SUMSUB_APPLICANTS
from src.utils.exceptions import AppError
from src.logger import logger
from src.app.context import get_current_user_id
from src.database.core import load_sql
from src.app.config import settings
import json
from src.app.sumsub_context import sumsub_token, sumsub_secret, sumsub_base_url
_IMAGE_SAVE_DIR = os.path.join("/app", "sow_level_document_downloads")
os.makedirs(_IMAGE_SAVE_DIR, exist_ok=True)


async def download_sow_level_documents(
    applicant_id: str, session: AsyncSession
) -> dict | str | None:
    aid = (applicant_id or "").strip()

    try:
        exists_sql = text(
            f"""
            SELECT id FROM {TABLE_SUMSUB_APPLICANTS_SOW_LEVEL_DOCUMENT}
            WHERE applicant_id = :aid LIMIT 1
        """
        )
        exists_res = await session.execute(exists_sql, {"aid": aid})
        if exists_res.first():
            logger.info("Documents already exist for applicant_id=%s", aid)
            return "already"
    except SQLAlchemyError:
        logger.exception(
            "DB error checking existing SOW-level docs for applicant_id=%s", aid
        )
        raise AppError("Database error.", 500)

    try:
        res = await session.execute(
            text(
                f"""
                SELECT inspection_id FROM {TABLE_SUMSUB_APPLICANTS}
                WHERE applicant_id = :aid LIMIT 1
            """
            ),
            {"aid": aid},
        )
        applicant_row = res.first()
    except SQLAlchemyError:
        logger.exception("DB error fetching inspection_id for applicant_id=%s", aid)
        raise AppError("Database error.", 500)

    if not applicant_row or applicant_row[0] is None:
        logger.info(
            "No inspection_id for applicant_id=%s; skipping SOW-level docs download.",
            aid,
        )
        return None
    inspection_id = applicant_row[0]
    logger.info("Found inspection_id=%s for applicant_id=%s", inspection_id, aid)

    try:
        questionnaire_sql = text(
            """
            SELECT attached_document 
            FROM sumsub_sow_level_questionnaire
            WHERE applicant_id = :aid AND attached_document IS NOT NULL
        """
        )
        questionnaire_res = await session.execute(questionnaire_sql, {"aid": aid})
        questionnaire_rows = questionnaire_res.fetchall()
    except SQLAlchemyError:
        logger.exception(
            "DB error fetching questionnaire data for applicant_id=%s", aid
        )
        raise AppError("Database error.", 500)

    if not questionnaire_rows:
        logger.info(
            "No questionnaire records with attached_document for applicant_id=%s",
            aid,
        )
        return None

    attach_vals = []
    for row in questionnaire_rows:
        attached_doc = row[0]
        if not attached_doc:
            continue

        try:
            if isinstance(attached_doc, str):
                doc_ids = [d.strip() for d in attached_doc.split(",") if d.strip()]
            else:
                doc_ids = [str(attached_doc)] if attached_doc else []

            attach_vals.extend(doc_ids)

        except Exception as e:
            logger.warning(
                "Failed to parse attached_document='%s' for applicant_id=%s: %s",
                attached_doc,
                aid,
                e,
            )
            if attached_doc:
                attach_vals.append(str(attached_doc))

    attach_vals = list(dict.fromkeys(attach_vals))

    if not attach_vals:
        logger.info(
            "No document IDs found in attached_document fields for applicant_id=%s",
            aid,
        )
        return None

    logger.info(
        "Found %d unique document ID(s) to download for applicant_id=%s: %s",
        len(attach_vals),
        aid,
        attach_vals,
    )

    downloaded_files = []
    downloaded_paths = []
    now = datetime.now()
    user_id = get_current_user_id()
    token = sumsub_token.get()
    secret = sumsub_secret.get()
    for idx, doc_id in enumerate(attach_vals, 1):
        if not doc_id:
            logger.warning("Skipping empty doc_id for applicant_id=%s", aid)
            continue

        doc_path = f"/resources/inspections/{inspection_id}/resources/{doc_id}"
        url_doc = f"{sumsub_base_url.get()}{doc_path}"
        ts = str(int(time.time()))
        sig_base = ts + "GET" + doc_path
        sig = hmac.new(secret.encode(), sig_base.encode(), hashlib.sha256).hexdigest()
        headers = {
            X_APP_TOKEN_HDR: token,
            X_APP_ACCESS_TS_HDR: ts,
            X_APP_ACCESS_SIG_HDR: sig,
        }

        logger.info(
            "Downloading document %d/%d: doc_id=%s for applicant_id=%s",
            idx,
            len(attach_vals),
            doc_id,
            aid,
        )

        try:
            async with httpx.AsyncClient(timeout=SUMSUB_TIMEOUT) as client:
                resp = await client.get(url_doc, headers=headers)
        except httpx.RequestError:
            logger.exception(
                "HTTP error downloading document %s for applicant_id=%s", doc_id, aid
            )
            continue

        if resp.status_code != 200:
            logger.error(
                "Failed to download doc %s for applicant_id=%s: %s",
                doc_id,
                aid,
                resp.status_code,
            )
            continue

        payload = resp.content
        content_type = resp.headers.get("Content-Type", "")

        logger.info(
            "Downloaded doc_id=%s, content_type=%s, size=%d bytes",
            doc_id,
            content_type,
            len(payload),
        )

        ext = ""
        if "image/jpeg" in content_type or "image/jpg" in content_type:
            ext = ".jpg"
        elif "image/png" in content_type:
            ext = ".png"
        elif "application/pdf" in content_type:
            ext = ".pdf"
        else:
            logger.warning(
                "Unknown content type %s for doc_id=%s, defaulting to .pdf",
                content_type,
                doc_id,
            )
            ext = ".pdf"

        file_name = f"{uuid.uuid4().hex}{ext}"
        file_path = os.path.join(_IMAGE_SAVE_DIR, file_name)

        try:
            with open(file_path, "wb") as f:
                f.write(payload)
            logger.info("Saved document to %s", file_path)
            downloaded_paths.append(file_path)
        except Exception:
            logger.exception(
                "Failed to save document %s for applicant_id=%s", file_name, aid
            )
            continue

        downloaded_files.append(
            {"file_name": file_name, "path": file_path, "doc_id": doc_id}
        )

    if downloaded_paths:
        try:
            insert_sql = load_sql(
                "sumsub_applicants_sow_level_document/insert_sumsub_applicants_sow_level_document.sql"
            )
            stmt = text(insert_sql)

            all_paths_string = ", ".join(downloaded_paths)

            params = {
                "applicant_id": aid,
                "doc_name": f"downloaded_{len(downloaded_files)}_files",
                "doc_id": 54,
                "path": all_paths_string,
                "created_at": now,
                "created_by": user_id,
                "updated_at": now,
                "updated_by": user_id,
                "is_active": True,
                "crm_sync": False,
            }
            await session.execute(stmt, params)
            await session.commit()
            logger.info(
                "Inserted ALL documents with comma-separated paths for applicant_id=%s: %s",
                aid,
                all_paths_string,
            )
        except SQLAlchemyError:
            await session.rollback()
            logger.exception(
                "DB error inserting SOW-level docs with comma-separated paths for applicant_id=%s",
                aid,
            )

    logger.info(
        "Successfully downloaded %d/%d document(s) for applicant_id=%s",
        len(downloaded_files),
        len(attach_vals),
        aid,
    )

    return {"downloaded_count": len(downloaded_files), "files": downloaded_files}
