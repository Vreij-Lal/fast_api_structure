from dotenv import load_dotenv

load_dotenv()
import os
import time
import hmac
import hashlib
import httpx

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from src.database.core import load_sql
from src.applicants.models import ApplicantCreated, ApplicantReviewed
from src.logger import logger
from src.utils.db_error_parser import handle_sql_error
from src.utils.exceptions import AppError

import json
from typing import Any, Dict, Union


def create_applicant(session: Session, data: ApplicantCreated) -> None:
    logger.debug(f"Creating applicant with data: {data}")
    try:
        stmt = text(load_sql("applicants/create_applicant.sql"))
        session.execute(
            stmt,
            {
                "applicant_id": data.applicantId,
                "external_user_id": data.externalUserId,
                "client_id": data.clientId,
                "sandbox_mode": data.sandboxMode,
                "inspection_id": data.inspectionId,
                "correlation_id": data.correlationId,
                "level_name": data.levelName,
                "event_type": data.type,
                "created_at": data.created_at,
                "review_status": data.reviewStatus,
                "review_result": None,
            },
        )
        session.commit()
        logger.info(f"Applicant created successfully: {data.applicantId}")
    except SQLAlchemyError as e:
        session.rollback()
        logger.exception("Database error during applicant creation")
        handle_sql_error(e, entity="Applicant")


def review_applicant(session: Session, data: ApplicantReviewed) -> None:
    logger.debug(f"Reviewing applicant with data: {data}")

    try:

        if is_review_answer_green(data.reviewResult):
            logger.debug("Review answer is GREEN, proceeding with special handling")
            stmt = text(load_sql("applicants/update_applicant.sql"))
            session.execute(
                stmt,
                {
                    "applicant_id": data.applicantId,
                    "event_type": data.type,
                    "review_status": data.reviewStatus,
                    "review_result": "GREEN",
                    "created_at": data.created_at,
                    "phone_verification_status": "GREEN",
                    "questionnaire_status": "GREEN",
                    "identity_verification_status": "GREEN",
                    "proof_of_residence_status": "GREEN",
                },
            )
            session.commit()
            logger.info(f"Applicant reviewed successfully: {data.applicantId}")
        else:
            logger.debug("Review answer is RED, proceeding with special handling")
            stmt = text(load_sql("applicants/update_applicant.sql"))
            session.execute(
                stmt,
                {
                    "applicant_id": data.applicantId,
                    "event_type": data.type,
                    "review_status": data.reviewStatus,
                    "review_result": "RED",
                    "created_at": data.created_at,
                    "phone_verification_status": None,
                    "questionnaire_status": None,
                    "identity_verification_status": None,
                    "proof_of_residence_status": None,
                },
            )
            session.commit()
            logger.info(f"Applicant reviewed successfully: {data.applicantId}")
    except SQLAlchemyError as e:
        session.rollback()
        logger.exception("Database error during applicant review")
        handle_sql_error(e, entity="Applicant")


SUMSUB_SECRET = os.getenv("SUMSUB_SECRET")
SUMSUB_APP_TOKEN = os.getenv("SUMSUB_APP_TOKEN")


def check_sumsub_steps(session: Session, applicant_id: str) -> dict:
    logger.info(f"Fetching Sumsub statuses for applicant {applicant_id}")

    try:
        path = f"/resources/applicants/{applicant_id}/requiredIdDocsStatus"

        url = f"https://api.sumsub.com{path}"

        ts = str(int(time.time()))
        sig_payload = ts + "GET" + path
        sig = hmac.new(
            SUMSUB_SECRET.encode(), sig_payload.encode(), hashlib.sha256
        ).hexdigest()

        headers = {
            "X-App-Token": SUMSUB_APP_TOKEN,
            "X-App-Access-Ts": ts,
            "X-App-Access-Sig": sig,
        }

        resp = httpx.get(url, headers=headers, timeout=10.0)
        if resp.status_code != 200:
            logger.error(f"Sumsub API error {resp.status_code}: {resp.text}")
            raise AppError(f"Sumsub returned {resp.status_code}", resp.status_code)

        data = resp.json()
        keys = [
            "PHONE_VERIFICATION",
            "QUESTIONNAIRE",
            "IDENTITY",
            "PROOF_OF_RESIDENCE",
        ]
        mapping = {key: None for key in keys}

        for key in keys:
            step = data.get(key)
            if step and step.get("reviewResult"):
                answer = step["reviewResult"].get("reviewAnswer")
                mapping[key] = answer if answer is not None else None

        stmt = text(load_sql("applicants/update_applicant_steps.sql"))
        session.execute(
            stmt,
            {
                "applicant_id": applicant_id,
                "phone_verification_status": mapping["PHONE_VERIFICATION"],
                "questionnaire_status": mapping["QUESTIONNAIRE"],
                "identity_verification_status": mapping["IDENTITY"],
                "proof_of_residence_status": mapping["PROOF_OF_RESIDENCE"],
            },
        )
        session.commit()

        return {
            "phone_verification": mapping["PHONE_VERIFICATION"],
            "questionnaire": mapping["QUESTIONNAIRE"],
            "identity_verification": mapping["IDENTITY"],
            "proof_of_residence": mapping["PROOF_OF_RESIDENCE"],
        }

    except httpx.RequestError:
        logger.exception("HTTP error calling Sumsub")
        raise AppError("Unable to reach Sumsub API", 502)

    except SQLAlchemyError as e:
        session.rollback()
        logger.exception("DB error saving Sumsub statuses")
        handle_sql_error(e, entity="Applicant")


def is_review_answer_green(review_result: Union[str, Dict[str, Any]]) -> bool:
    if isinstance(review_result, str):
        try:
            review_result = json.loads(review_result)
        except json.JSONDecodeError:
            return False

    if not isinstance(review_result, dict):
        return False

    return review_result.get("reviewAnswer") == "GREEN"
