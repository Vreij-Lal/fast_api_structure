"""from __future__ import annotations
import csv
from pathlib import Path
from datetime import datetime
from typing import Union

from sqlalchemy.orm import Session
from src.logger import logger
from src.sumsub_applicants.models import ApplicantCreated
from src.sumsub_applicants.service import (
    create_sumsub_applicant_bulk,
    check_sumsub_applicant_steps_bulk,
)
from src.sumsub_questionnaire.service import fetch_and_save_sumsub_questionnaire_bulk


def process_csv_applicants(
    csv_file: Union[str, Path],
    session: Session,
) -> None:
    path = Path(csv_file)
    if not path.exists():
        raise FileNotFoundError(f"CSV not found: {path}")

    with path.open(newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh, delimiter=";")

        for row in reader:
            aid = row.get("applicantId", "").strip()
            if not aid:
                continue

            applicant_level = row.get("applicantLevel", "").strip()

            if applicant_level not in ("Daman2025", "Daman2025 - No OTP"):
                continue

            external_id = row.get("externalId", "").strip()
            creation_date = row.get("creationDate", "").strip()
            review_status = row.get("status", "").strip() or "init"
            review_result = row.get("result", "").strip() or "init"

            reject_label = row.get("rejectLabels", "").strip() or None

            reject_label_raw = row.get("rejectLabels", "").strip() or None
            if (
                reject_label_raw
                and reject_label_raw.startswith("[")
                and reject_label_raw.endswith("]")
            ):
                content = reject_label_raw[1:-1].strip()
                if content:
                    labels = [
                        label.strip().strip('"').strip("'")
                        for label in content.split(",")
                    ]
                    reject_label = ", ".join(labels)
                else:
                    reject_label = None
            else:
                reject_label = reject_label_raw

            try:
                created = ApplicantCreated(
                    type="applicantCreated",
                    applicantId=aid,
                    inspectionId=aid,
                    correlationId=external_id,
                    levelName=applicant_level,
                    externalUserId=external_id,
                    sandboxMode=False,
                    clientId=extract_after_colon(external_id),
                    reviewStatus=review_status,
                    createdAtMs=creation_date,
                )

                ext_id: str = create_sumsub_applicant_bulk(
                    session, created, review_result, reject_label
                )

                statuses = check_sumsub_applicant_steps_bulk(session, ext_id)

                if (
                    str(statuses.get("questionnaire", "")).upper() == "GREEN"
                    and review_result.upper() == "GREEN"
                ):
                    fetch_and_save_sumsub_questionnaire_bulk(ext_id, session)
                    logger.info("BOTH GREEN")

            except Exception as e:
                logger.exception("Error processing applicant %s: %s", aid, str(e))
                continue


def extract_after_colon(s):
    if ":" in s:
        return s.split(":", 1)[1]
    return s
"""
