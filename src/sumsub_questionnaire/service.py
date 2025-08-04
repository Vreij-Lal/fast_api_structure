import httpx
import hmac
import hashlib
import time
from sqlalchemy.orm import Session
from sqlalchemy import text
from datetime import datetime
from src.app.context import get_current_user_id
from src.app.config import settings
from src.utils.exceptions import AppError
from src.database.core import load_sql
import src.sql.constants.sumsub_questionnaire_constants as questionnaire
from src.sumsub_questionnaire.models import QuestionnaireCreate
from src.app.mappings import map_sumsub_to_questionnaire
from pydantic import ValidationError
import logging


from src.app.constants import (
    SUMSUB_BASE_URL,
    X_APP_TOKEN_HDR,
    X_APP_ACCESS_TS_HDR,
    X_APP_ACCESS_SIG_HDR,
    SUMSUB_TIMEOUT,
    SUMSUB_QUESTIONNAIRE_PATH,
)


def create_questionnaire(session, data):
    now = datetime.now()
    user_id = get_current_user_id()
    params = {
        questionnaire.COL_APPLICANT_ID: data.applicant_id,
        questionnaire.COL_RESIDENTIAL_ADDRESS: data.residential_address,
        questionnaire.COL_PEP_STATUS: data.pep_status,
        questionnaire.COL_EMPLOYMENT_STATUS: data.employment_status,
        questionnaire.COL_INDUSTRY: data.industry,
        questionnaire.COL_GROSS_ANNUAL_INCOME: data.gross_annual_income,
        questionnaire.COL_NET_ASSET_VALUE: data.net_asset_value,
        questionnaire.COL_EXPECTED_INVESTMENT: data.expected_investment,
        questionnaire.COL_SOURCE_OF_WEALTH: data.source_of_wealth,
        questionnaire.COL_PROOF_SOW_URL: data.proof_sow_url,
        questionnaire.COL_FX_KNOWLEDGE: data.fx_knowledge,
        questionnaire.COL_NET_ASSETS_OVER_1_1M: data.net_assets_over_1_1m,
        questionnaire.COL_ACCREDITED: data.accredited,
        questionnaire.COL_EMPLOYEE_OF_LICENSED_BODY: data.employee_of_licensed_body,
        questionnaire.COL_CLASSIFIED_PROFESSIONAL: data.classified_professional,
        questionnaire.COL_CLASSIFIED_ORDINARY: data.classified_ordinary,
        questionnaire.COL_FX_CFD_KNOWLEDGE_LEVEL: data.fx_cfd_knowledge_level,
        questionnaire.COL_CFD_TRADE_FREQUENCY: data.cfd_trade_frequency,
        questionnaire.COL_OCCUPATION_FINANCE_BACKGROUND: data.occupation_finance_background,
        questionnaire.COL_CFD_APPROPRIATE: data.cfd_appropriate,
        questionnaire.COL_CFD_INAPPROPRIATE: data.cfd_inappropriate,
        questionnaire.COL_US_TAXPAYER: data.us_taxpayer,
        questionnaire.COL_US_TIN: data.us_tin,
        questionnaire.COL_OTHER_COUNTRY_TAX: data.other_country_tax,
        questionnaire.COL_COUNTRY_OF_TAX_RESIDENCY: data.country_of_tax_residency,
        questionnaire.COL_OTHER_COUNTRY_TAX_NUMBER: data.other_country_tax_number,
        questionnaire.COL_ACCOUNT_CURRENCY: data.account_currency,
        questionnaire.COL_CLIENT_DECLARATION_AGREE: int(data.client_declaration_agree),
        questionnaire.COL_CREATED_AT: now,
        questionnaire.COL_CREATED_BY: user_id,
        questionnaire.COL_IS_ACTIVE: 1,
        questionnaire.COL_UPDATED_AT: datetime.now(),
        questionnaire.COL_UPDATED_BY: user_id,
    }

    logging.error(f"Inserting Questionnaire with params: {params}")
    for key, val in params.items():
        if val is None:
            logging.warning(f"Parameter {key} is None!")

    try:
        stmt = text(load_sql("sumsub_questionnaire/insert_sumsub_questionnaire.sql"))
        session.execute(stmt, params)
        session.commit()
        return True
    except Exception as e:
        session.rollback()
        import traceback

        logging.error(
            f"DB error in create_questionnaire: {e}\nParams: {params}\n{traceback.format_exc()}"
        )
        raise AppError(500, f"DB error: {str(e)}")


def fetch_sumsub_applicant(applicant_id: str) -> dict:
    path = SUMSUB_QUESTIONNAIRE_PATH.format(applicant_id=applicant_id)
    url = f"{SUMSUB_BASE_URL}{path}"

    token = settings.sumsub_app_token
    secret = settings.sumsub_secret
    ts = str(int(time.time()))
    sig = hmac.new(
        secret.encode(), (ts + "GET" + path).encode(), hashlib.sha256
    ).hexdigest()

    headers = {
        X_APP_TOKEN_HDR: token,
        X_APP_ACCESS_TS_HDR: ts,
        X_APP_ACCESS_SIG_HDR: sig,
    }
    resp = httpx.get(url, headers=headers, timeout=SUMSUB_TIMEOUT)
    if resp.status_code != 200:
        raise AppError(
            f"Sumsub returned {resp.status_code}: {resp.text}", resp.status_code
        )
    return resp.json()


def fetch_and_save_sumsub_questionnaire(applicant_id: str, session: Session):
    sumsub_data = fetch_sumsub_applicant(applicant_id)
    if not sumsub_data:
        raise AppError("SumSub returned empty data", 400)
    mapped = map_sumsub_to_questionnaire(sumsub_data)
    try:
        model = QuestionnaireCreate(**mapped)
    except ValidationError as ve:
        # Log validation error and show field issues
        raise ve  # Bubble up to router for 422 response
    create_questionnaire(session, model)
    return mapped


# BULK
def create_questionnaire_bulk(session, data):
    now = datetime.now()
    user_id = 1
    params = {
        questionnaire.COL_APPLICANT_ID: data.applicant_id,
        questionnaire.COL_RESIDENTIAL_ADDRESS: data.residential_address,
        questionnaire.COL_PEP_STATUS: data.pep_status,
        questionnaire.COL_EMPLOYMENT_STATUS: data.employment_status,
        questionnaire.COL_INDUSTRY: data.industry,
        questionnaire.COL_GROSS_ANNUAL_INCOME: data.gross_annual_income,
        questionnaire.COL_NET_ASSET_VALUE: data.net_asset_value,
        questionnaire.COL_EXPECTED_INVESTMENT: data.expected_investment,
        questionnaire.COL_SOURCE_OF_WEALTH: data.source_of_wealth,
        questionnaire.COL_PROOF_SOW_URL: data.proof_sow_url,
        questionnaire.COL_FX_KNOWLEDGE: data.fx_knowledge,
        questionnaire.COL_NET_ASSETS_OVER_1_1M: data.net_assets_over_1_1m,
        questionnaire.COL_ACCREDITED: data.accredited,
        questionnaire.COL_EMPLOYEE_OF_LICENSED_BODY: data.employee_of_licensed_body,
        questionnaire.COL_CLASSIFIED_PROFESSIONAL: data.classified_professional,
        questionnaire.COL_CLASSIFIED_ORDINARY: data.classified_ordinary,
        questionnaire.COL_FX_CFD_KNOWLEDGE_LEVEL: data.fx_cfd_knowledge_level,
        questionnaire.COL_CFD_TRADE_FREQUENCY: data.cfd_trade_frequency,
        questionnaire.COL_OCCUPATION_FINANCE_BACKGROUND: data.occupation_finance_background,
        questionnaire.COL_CFD_APPROPRIATE: data.cfd_appropriate,
        questionnaire.COL_CFD_INAPPROPRIATE: data.cfd_inappropriate,
        questionnaire.COL_US_TAXPAYER: data.us_taxpayer,
        questionnaire.COL_US_TIN: data.us_tin,
        questionnaire.COL_OTHER_COUNTRY_TAX: data.other_country_tax,
        questionnaire.COL_COUNTRY_OF_TAX_RESIDENCY: data.country_of_tax_residency,
        questionnaire.COL_OTHER_COUNTRY_TAX_NUMBER: data.other_country_tax_number,
        questionnaire.COL_ACCOUNT_CURRENCY: data.account_currency,
        questionnaire.COL_CLIENT_DECLARATION_AGREE: int(data.client_declaration_agree),
        questionnaire.COL_CREATED_AT: now,
        questionnaire.COL_CREATED_BY: user_id,
        questionnaire.COL_IS_ACTIVE: 1,
        questionnaire.COL_UPDATED_AT: datetime.now(),
        questionnaire.COL_UPDATED_BY: user_id,
    }

    logging.error(f"Inserting Questionnaire with params: {params}")
    for key, val in params.items():
        if val is None:
            logging.warning(f"Parameter {key} is None!")

    try:
        stmt = text(load_sql("sumsub_questionnaire/insert_sumsub_questionnaire.sql"))
        session.execute(stmt, params)
        session.commit()
        return True
    except Exception as e:
        session.rollback()
        import traceback

        logging.error(
            f"DB error in create_questionnaire: {e}\nParams: {params}\n{traceback.format_exc()}"
        )
        raise AppError(500, f"DB error: {str(e)}")


"""def fetch_and_save_sumsub_questionnaire_bulk(applicant_id: str, session: Session):
    sumsub_data = fetch_sumsub_applicant(applicant_id)
    if not sumsub_data:
        raise AppError("SumSub returned empty data", 400)
    mapped = map_sumsub_to_questionnaire(sumsub_data)
    try:
        model = QuestionnaireCreate(**mapped)
    except ValidationError as ve:
        # Log validation error and show field issues
        raise ve  # Bubble up to router for 422 response
    create_questionnaire_bulk(session, model)
    return mapped"""


def fetch_and_save_sumsub_questionnaire_bulk(applicant_id: str, session: Session):
    try:
        # 1. Fetch from SumSub
        sumsub_data = fetch_sumsub_applicant(applicant_id)
        if not sumsub_data:
            raise AppError("Empty SumSub data", 400)

        # 2. Map and validate
        mapped = map_sumsub_to_questionnaire(sumsub_data)
        model = QuestionnaireCreate(**mapped)  # Validates here

        # 3. Save with transaction control
        with session.begin_nested():  # Nested transaction
            create_questionnaire_bulk(session, model)

        logging.info("DONE")
        return mapped

    except ValidationError as ve:
        logging.error(f"Validation failed for {applicant_id}: {ve.errors()}")
        session.rollback()
        raise  # Re-raise for upstream handling

    except Exception as e:
        logging.error(f"❌ Failed to save questionnaire for {applicant_id}: {str(e)}")
        session.rollback()
        raise AppError(500, f"Questionnaire save failed: {str(e)}")
