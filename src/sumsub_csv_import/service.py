from __future__ import annotations

import csv
import io
from pathlib import Path
from typing import Union, IO, Iterable

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.logger import logger
from src.database.core import load_sql, SessionLocal
from src.sumsub_applicants.models import ApplicantCreated
from src.sumsub_applicants.service import (
    create_sumsub_applicant_bulk,
    check_sumsub_applicant_steps_bulk,
)
from src.sumsub_questionnaire.service import (
    fetch_and_save_sumsub_questionnaire_bulk,
)
from src.utils.exceptions import AppError
from .models import CSVImportSummary
from src.app.constants import NOT_APPLICABLE

from src.crm.service import (
    sync_sumsub_user_reject_labels_by_applicant_id_bulk,
    sync_sumsub_user_step_statuses_by_applicant_id_bulk,
    sync_user_sumsub_questionnaire_by_applicant_id_bulk,
)
from src.app.sumsub_context import sumsub_token, sumsub_secret, sumsub_base_url

def _ensure_no_applicants_stats_csv(root: Path | None = None) -> None:

    base = root or Path.cwd()
    stats_path = base / "applicants-stats.csv"
    if stats_path.exists():
        logger.warning("Found %s, aborting CSV import.", stats_path)
        raise AppError(
            "CSV import aborted: 'applicants-stats.csv' already exists in the project root.",
            status_code=400,
            code="CSV_IMPORT_ABORTED",
            safe_to_show=True,
        )


def _assert_valid_csv_stream(fh_text: IO[str]) -> None:

    pos0 = fh_text.tell()
    try:
        first_char = fh_text.read(1)
    except Exception as e:
        logger.warning("Uploaded file not readable as text/CSV: %s", e)
        raise AppError(
            "CSV import aborted: uploaded file is not a valid CSV or is unreadable.",
            status_code=400,
            code="INVALID_CSV",
            safe_to_show=True,
        )
    if not first_char:
        logger.warning("Uploaded CSV file is empty.")
        raise AppError(
            "CSV import aborted: the uploaded CSV file is empty.",
            status_code=400,
            code="EMPTY_CSV",
            safe_to_show=True,
        )
    fh_text.seek(pos0)

    reader = csv.DictReader(fh_text, delimiter=";")
    try:
        _ = next(reader)
    except StopIteration:
        logger.warning("CSV has header but no data rows.")
        raise AppError(
            "CSV import aborted: CSV contains no data rows.",
            status_code=400,
            code="CSV_NO_ROWS",
            safe_to_show=True,
        )
    except Exception as e:
        logger.warning("CSV parsing failed: %s", e)
        raise AppError(
            "CSV import aborted: uploaded file could not be parsed as CSV.",
            status_code=400,
            code="CSV_PARSE_ERROR",
            safe_to_show=True,
        )
    finally:
        fh_text.seek(pos0)


async def _read_existing_applicant_ids(session: AsyncSession) -> set[str]:
    stmt = text(load_sql("sumsub_applicants/select_all_sumsub_applicant_ids.sql"))
    result = await session.execute(stmt)
    return {row[0] for row in result}


def _parse_reject_labels(raw: str | None) -> str:
    if not raw:
        return NOT_APPLICABLE
    value = raw.strip()
    if not value:
        return NOT_APPLICABLE
    if value.startswith("[") and value.endswith("]"):
        content = value[1:-1].strip()
        if not content:
            return NOT_APPLICABLE
        labels = [label.strip().strip('"').strip("'") for label in content.split(",")]
        labels = [l for l in labels if l]
        return ", ".join(labels) if labels else NOT_APPLICABLE
    return value


def _extract_after_colon(s: str) -> str | None:
    return s.split(":", 1)[1] if s and ":" in s else None


def _open_as_text(
    csv_file: Union[str, Path, IO[str], IO[bytes]],
) -> tuple[IO[str], bool]:

    if isinstance(csv_file, (str, Path)):
        path = Path(csv_file)
        fh_text: IO[str] = path.open(newline="", encoding="utf-8")
        return fh_text, True

    fh = csv_file
    if isinstance(fh, io.TextIOBase):
        return fh, False

    fh_text = io.TextIOWrapper(fh, encoding="utf-8")
    return fh_text, False


async def import_applicants_from_csv(
    session: AsyncSession,
    csv_file: Union[str, Path, IO[str], IO[bytes]],
) -> CSVImportSummary:

    _ensure_no_applicants_stats_csv()

    fh, should_close = _open_as_text(csv_file)

    _assert_valid_csv_stream(fh)

    reader = csv.DictReader(fh, delimiter=";")
    existing_ids = await _read_existing_applicant_ids(session)
    stats = CSVImportSummary(inserted=0, skipped=0, questionnaires=0, errors=0)

    to_sync_reject_labels: list[str] = []

    for row in reader:
        if not row:
            continue

        aid = (row.get("applicantId") or "").strip()
        if not aid:
            continue

        if aid in existing_ids:
            stats.skipped += 1
            continue

        applicant_level = (row.get("applicantLevel") or "").strip()
        if applicant_level not in ("Daman2025", "Daman2025 - No OTP"):
            continue

        try:
            async with session.begin_nested():
                external_id = (row.get("externalId") or "").strip()
                review_result = (row.get("result") or "").strip() or "init"
                reject_label = _parse_reject_labels(row.get("rejectLabels"))
                created_at_ms = (row.get("creationDate") or "").strip()

                created = ApplicantCreated(
                    type="applicantCreated",
                    applicantId=aid,
                    inspectionId=aid,
                    correlationId=external_id,
                    levelName=applicant_level,
                    externalUserId=external_id,
                    sandboxMode=False,
                    clientId=_extract_after_colon(external_id),
                    reviewStatus=(row.get("status") or "").strip() or "init",
                    createdAtMs=created_at_ms,
                )

                ext_id = await create_sumsub_applicant_bulk(
                    session, created, review_result, reject_label, commit=False
                )

            stats.inserted += 1
            existing_ids.add(aid)

            to_sync_reject_labels.append(aid)

            statuses = await check_sumsub_applicant_steps_bulk(
                session, ext_id, commit=False
            )

            if (
                str(statuses.get("questionnaire", "")).upper() == "GREEN"
                and review_result.upper() == "GREEN"
            ):
                await fetch_and_save_sumsub_questionnaire_bulk(ext_id, session)
                stats.questionnaires += 1

        except Exception as exc:
            stats.errors += 1
            logger.exception(f"Error processing applicant %s: %s", aid, exc)
            continue

    try:
        await session.commit()
    except Exception as exc:
        await session.rollback()
        logger.exception("Final commit failed: %s", exc)
        raise
    finally:
        if should_close:
            try:
                fh.close()
            except Exception:
                pass

    try:
        if to_sync_reject_labels:
            await sync_sumsub_user_reject_labels_by_applicant_id_bulk(
                session, to_sync_reject_labels, commit=True
            )
    except AppError as e:
        logger.error("Bulk CRM reject-labels sync had application errors: %s", e)
    except Exception:
        logger.exception("Unexpected error during bulk CRM reject-labels sync")

    try:
        if to_sync_reject_labels:
            await sync_sumsub_user_step_statuses_by_applicant_id_bulk(
                session, to_sync_reject_labels, commit=True
            )
    except AppError as e:
        logger.error("Bulk CRM steps sync had application errors: %s", e)
    except Exception:
        logger.exception("Unexpected error during bulk CRM steps sync")

    try:
        if to_sync_reject_labels:
            await sync_user_sumsub_questionnaire_by_applicant_id_bulk(
                session, to_sync_reject_labels, commit=True
            )
    except AppError as e:
        logger.error("Bulk CRM questionnaire sync had application errors: %s", e)
    except Exception:
        logger.exception("Unexpected error during bulk CRM questionnaire sync")

    return stats


async def import_applicants_from_csv_no_dir_check(
    session: AsyncSession,
    csv_file: Union[str, Path, IO[str], IO[bytes]],
) -> CSVImportSummary:
    fh, should_close = _open_as_text(csv_file)

    _assert_valid_csv_stream(fh)

    reader = csv.DictReader(fh, delimiter=";")
    existing_ids = await _read_existing_applicant_ids(session)
    stats = CSVImportSummary(inserted=0, skipped=0, questionnaires=0, errors=0)

    to_sync_reject_labels: list[str] = []
    for row in reader:
        if not row:
            continue

        aid = (row.get("applicantId") or "").strip()
        if not aid:
            continue

        if aid in existing_ids:
            stats.skipped += 1
            continue

        applicant_level = (row.get("applicantLevel") or "").strip()
        if applicant_level not in ("Daman2025", "Daman2025 - No OTP"):
            continue

        try:
            async with session.begin_nested():
                external_id = (row.get("externalId") or "").strip()
                review_result = (row.get("result") or "").strip() or "init"
                reject_label = _parse_reject_labels(row.get("rejectLabels"))
                created_at_ms = (row.get("creationDate") or "").strip()

                created = ApplicantCreated(
                    type="applicantCreated",
                    applicantId=aid,
                    inspectionId=aid,
                    correlationId=external_id,
                    levelName=applicant_level,
                    externalUserId=external_id,
                    sandboxMode=False,
                    clientId=_extract_after_colon(external_id),
                    reviewStatus=(row.get("status") or "").strip() or "init",
                    createdAtMs=created_at_ms,
                )

                ext_id = await create_sumsub_applicant_bulk(
                    session, created, review_result, reject_label, commit=False
                )

            stats.inserted += 1
            existing_ids.add(aid)

            to_sync_reject_labels.append(aid)

            statuses = await check_sumsub_applicant_steps_bulk(
                session, ext_id, commit=False
            )

            if (
                str(statuses.get("questionnaire", "")).upper() == "GREEN"
                and review_result.upper() == "GREEN"
            ):
                await fetch_and_save_sumsub_questionnaire_bulk(ext_id, session)
                stats.questionnaires += 1

        except Exception as exc:
            stats.errors += 1
            logger.exception(f"Error processing applicant %s: %s", aid, exc)
            continue

    try:
        await session.commit()
    except Exception as exc:
        await session.rollback()
        logger.exception("Final commit failed: %s", exc)
        raise
    finally:
        if should_close:
            try:
                fh.close()
            except Exception:
                pass

    try:
        if to_sync_reject_labels:
            await sync_sumsub_user_reject_labels_by_applicant_id_bulk(
                session, to_sync_reject_labels, commit=True
            )
    except AppError as e:
        logger.error("Bulk CRM reject-labels sync had application errors: %s", e)
    except Exception:
        logger.exception("Unexpected error during bulk CRM reject-labels sync")

    try:
        if to_sync_reject_labels:
            await sync_sumsub_user_step_statuses_by_applicant_id_bulk(
                session, to_sync_reject_labels, commit=True
            )
    except AppError as e:
        logger.error("Bulk CRM steps sync had application errors: %s", e)
    except Exception:
        logger.exception("Unexpected error during bulk CRM steps sync")

    try:
        if to_sync_reject_labels:
            await sync_user_sumsub_questionnaire_by_applicant_id_bulk(
                session, to_sync_reject_labels, commit=True
            )
    except AppError as e:
        logger.error("Bulk CRM questionnaire sync had application errors: %s", e)
    except Exception:
        logger.exception("Unexpected error during bulk CRM questionnaire sync")

    return stats


async def run_sumsub_csv_import() -> None:
    csv_path = Path(__file__).resolve().parent.parent / "applicants-stats.csv"
    if not csv_path.exists():
        logger.warning("CSV file %s not found – skipping import", csv_path)
        return

    logger.info("Starting Sumsub CSV import from %s", csv_path)
    async with SessionLocal() as session:
        try:
            summary = await import_applicants_from_csv_no_dir_check(session, csv_path)
            logger.info(
                "Sumsub CSV import finished ✔ Inserted %s, skipped %s",
                summary.inserted,
                summary.skipped,
            )
        except Exception as exc:
            logger.exception("Sumsub CSV import failed: %s", exc)

    try:
        csv_path.unlink()
        logger.info("Deleted CSV file %s after import", csv_path)
    except FileNotFoundError:
        logger.warning("CSV file %s was already deleted", csv_path)
    except Exception as exc:
        logger.exception("Failed to delete CSV file %s: %s", csv_path, exc)
