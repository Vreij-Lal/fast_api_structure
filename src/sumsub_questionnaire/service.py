import httpx
import hmac
import hashlib
import time
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy import text
from datetime import datetime
from src.app.context import get_current_user_id
from src.app.config import settings
from src.utils.exceptions import AppError
from src.database.core import load_sql
import src.sql.constants.sumsub_questionnaire_constants as questionnaire
from src.sumsub_questionnaire.models import (
    QuestionnaireCreate,
    SowLevelQuestionnaireCreate,
)
from src.app.mappings import map_sumsub_to_questionnaire
from pydantic import ValidationError
import logging
from src.logger import logger

from src.app.constants import (
    SUMSUB_BASE_URL,
    X_APP_TOKEN_HDR,
    X_APP_ACCESS_TS_HDR,
    X_APP_ACCESS_SIG_HDR,
    SUMSUB_TIMEOUT,
    SUMSUB_APPLICANT_RESOURCES_PATH,
)

import src.sql.constants.sumsub_sow_level_questionnaire_constants as sowq
from typing import Dict, Any, Optional
import json
from src.app.sumsub_context import sumsub_token, sumsub_secret, sumsub_base_url
from src.sql.constants.sumsub_questionnaire_constants import (
    COL_APPLICANT_ID,
    COL_RESIDENTIAL_ADDRESS,
    COL_PEP_STATUS,
    COL_EMPLOYMENT_STATUS,
    COL_INDUSTRY,
    COL_GROSS_ANNUAL_INCOME,
    COL_NET_ASSET_VALUE,
    COL_EXPECTED_INVESTMENT,
    COL_SOURCE_OF_WEALTH,
    COL_PROOF_SOW_URL,
    COL_FX_KNOWLEDGE,
    COL_NET_ASSETS_OVER_1_1M,
    COL_ACCREDITED,
    COL_EMPLOYEE_OF_LICENSED_BODY,
    COL_CLASSIFIED_PROFESSIONAL,
    COL_CLASSIFIED_ORDINARY,
    COL_FX_CFD_KNOWLEDGE_LEVEL,
    COL_CFD_TRADE_FREQUENCY,
    COL_OCCUPATION_FINANCE_BACKGROUND,
    COL_CFD_APPROPRIATE,
    COL_CFD_INAPPROPRIATE,
    COL_US_TAXPAYER,
    COL_US_TIN,
    COL_OTHER_COUNTRY_TAX,
    COL_COUNTRY_OF_TAX_RESIDENCY,
    COL_OTHER_COUNTRY_TAX_NUMBER,
    COL_ACCOUNT_CURRENCY,
    COL_CLIENT_DECLARATION_AGREE,
    COL_PLACE_OF_BIRTH,
    COL_HOLD_OTHER_NATIONALITIES,
    COL_OTHER_NATIONALITY,
    COL_HOLD_ADDITIONAL_NATIONALITIES,
    COL_ADDITIONAL_NATIONALITY,
    COL_COUNTRY_OF_TAX_RESIDENCY_PRIMARY,
    COL_HAS_TIN,
    COL_NO_TIN_REASON,
    COL_NO_TIN_EXPLANATION,
    COL_HAS_OTHER_TAX_COUNTRY,
    COL_HAS_TIN_OTHER_COUNTRY,
    COL_OTHER_COUNTRY_TIN,
    COL_NO_TIN_OTHER_REASON,
    COL_NO_TIN_OTHER_EXPLANATION,
    COL_TAX_RESIDENCY_DECLARATION_AGREE,
    COL_HOLDS_TAX_RESIDENCY,
    COL_US_TIN_FATCA,
    COL_TAX_STATEMENT_URL,
)


async def create_questionnaire(session: AsyncSession, data):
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
        questionnaire.COL_PLACE_OF_BIRTH: data.place_of_birth,
        questionnaire.COL_HOLD_OTHER_NATIONALITIES: data.hold_other_nationalities,
        questionnaire.COL_OTHER_NATIONALITY: data.other_nationality,
        questionnaire.COL_HOLD_ADDITIONAL_NATIONALITIES: data.hold_additional_nationalities,
        questionnaire.COL_ADDITIONAL_NATIONALITY: data.additional_nationality,
        questionnaire.COL_COUNTRY_OF_TAX_RESIDENCY_PRIMARY: data.country_of_tax_residency_primary,
        questionnaire.COL_HAS_TIN: data.has_tin,
        questionnaire.COL_NO_TIN_REASON: data.no_tin_reason,
        questionnaire.COL_NO_TIN_EXPLANATION: data.no_tin_explanation,
        questionnaire.COL_HAS_OTHER_TAX_COUNTRY: data.has_other_tax_country,
        questionnaire.COL_HAS_TIN_OTHER_COUNTRY: data.has_tin_other_country,
        questionnaire.COL_OTHER_COUNTRY_TIN: data.other_country_tin,
        questionnaire.COL_NO_TIN_OTHER_REASON: data.no_tin_other_reason,
        questionnaire.COL_NO_TIN_OTHER_EXPLANATION: data.no_tin_other_explanation,
        questionnaire.COL_TAX_RESIDENCY_DECLARATION_AGREE: data.tax_residency_declaration_agree,
        questionnaire.COL_HOLDS_TAX_RESIDENCY: data.holds_tax_residency,
        questionnaire.COL_US_TIN_FATCA: data.us_tin_fatca,
        questionnaire.COL_TAX_STATEMENT_URL: data.tax_statement_url,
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
        await session.execute(stmt, params)
        await session.commit()
        return True
    except Exception as e:
        await session.rollback()
        import traceback

        logging.error(
            f"DB error in create_questionnaire: {e}\nParams: {params}\n{traceback.format_exc()}"
        )
        raise AppError(500, f"DB error: {str(e)}")


async def fetch_sumsub_applicant(applicant_id: str) -> dict:
    path = SUMSUB_APPLICANT_RESOURCES_PATH.format(applicant_id=applicant_id)
    url = f"{sumsub_base_url.get()}{path}"


    token = sumsub_token.get()
    secret = sumsub_secret.get()
    ts = str(int(time.time()))
    sig = hmac.new(
        secret.encode(), (ts + "GET" + path).encode(), hashlib.sha256
    ).hexdigest()

    headers = {
        X_APP_TOKEN_HDR: token,
        X_APP_ACCESS_TS_HDR: ts,
        X_APP_ACCESS_SIG_HDR: sig,
    }
    async with httpx.AsyncClient() as client:
        resp = await client.get(url, headers=headers, timeout=SUMSUB_TIMEOUT)
    if resp.status_code != 200:
        raise AppError(
            f"Sumsub returned {resp.status_code}: {resp.text}", resp.status_code
        )
    return resp.json()


async def fetch_and_save_sumsub_questionnaire_for_reseted_applicant(
    applicant_id: str, session: AsyncSession
):

    sumsub_data = await fetch_sumsub_applicant(applicant_id)
    if not sumsub_data:
        raise AppError("SumSub returned empty data", 400)
    mapped = map_sumsub_to_questionnaire(sumsub_data)
    try:
        model = QuestionnaireCreate(**mapped)
    except ValidationError as ve:
        raise ve
    await create_questionnaire(session, model)
    return mapped


'''
async def fetch_and_save_sumsub_questionnaire(applicant_id: str, session: AsyncSession):
    try:
        check_stmt = text(
            """
            SELECT id
            FROM sumsub_questionnaire
            WHERE applicant_id = :applicant_id
            LIMIT 1
            """
        )
        result = await session.execute(check_stmt, {"applicant_id": applicant_id})
        existing = result.fetchone()
        if existing:
            logger.info(f"Questionnaire already exists for applicant {applicant_id}")
            return None
    except SQLAlchemyError:
        logger.exception(f"Error checking existing questionnaire for {applicant_id}")
        raise

    sumsub_data = await fetch_sumsub_applicant(applicant_id)
    if not sumsub_data:
        raise AppError("SumSub returned empty data", 400)

    mapped = map_sumsub_to_questionnaire(sumsub_data)
    try:
        model = QuestionnaireCreate(**mapped)
    except ValidationError as ve:
        raise ve

    await create_questionnaire(session, model)
    return mapped
'''


async def fetch_and_save_sumsub_questionnaire(applicant_id: str, session: AsyncSession):

    sumsub_data = await fetch_sumsub_applicant(applicant_id)
    if not sumsub_data:
        raise AppError("SumSub returned empty data", 400)

    mapped = map_sumsub_to_questionnaire(sumsub_data)

    try:
        check_stmt = text(
            """
            SELECT *
            FROM sumsub_questionnaire
            WHERE applicant_id = :applicant_id
            ORDER BY created_at DESC
            LIMIT 1
            """
        )
        result = await session.execute(check_stmt, {"applicant_id": applicant_id})
        existing = result.mappings().first()

        if existing:

            if questionnaire_data_matches(existing, mapped):
                logger.info(
                    f"Questionnaire data unchanged for applicant {applicant_id}, skipping insert"
                )
                return None
            else:
                logger.info(
                    f"Questionnaire data changed for applicant {applicant_id}, inserting new version"
                )

    except SQLAlchemyError:
        logger.exception(f"Error checking existing questionnaire for {applicant_id}")
        raise

    try:
        model = QuestionnaireCreate(**mapped)
    except ValidationError as ve:
        raise ve

    await create_questionnaire(session, model)
    return mapped


def questionnaire_data_matches(existing: dict, new_data: dict) -> bool:
    fields_to_compare = [
        COL_RESIDENTIAL_ADDRESS,
        COL_PEP_STATUS,
        COL_EMPLOYMENT_STATUS,
        COL_INDUSTRY,
        COL_GROSS_ANNUAL_INCOME,
        COL_NET_ASSET_VALUE,
        COL_EXPECTED_INVESTMENT,
        COL_SOURCE_OF_WEALTH,
        COL_PROOF_SOW_URL,
        COL_FX_KNOWLEDGE,
        COL_NET_ASSETS_OVER_1_1M,
        COL_ACCREDITED,
        COL_EMPLOYEE_OF_LICENSED_BODY,
        COL_CLASSIFIED_PROFESSIONAL,
        COL_CLASSIFIED_ORDINARY,
        COL_FX_CFD_KNOWLEDGE_LEVEL,
        COL_CFD_TRADE_FREQUENCY,
        COL_OCCUPATION_FINANCE_BACKGROUND,
        COL_CFD_APPROPRIATE,
        COL_CFD_INAPPROPRIATE,
        COL_US_TAXPAYER,
        COL_US_TIN,
        COL_OTHER_COUNTRY_TAX,
        COL_COUNTRY_OF_TAX_RESIDENCY,
        COL_OTHER_COUNTRY_TAX_NUMBER,
        COL_ACCOUNT_CURRENCY,
        COL_CLIENT_DECLARATION_AGREE,
        COL_PLACE_OF_BIRTH,
        COL_HOLD_OTHER_NATIONALITIES,
        COL_OTHER_NATIONALITY,
        COL_HOLD_ADDITIONAL_NATIONALITIES,
        COL_ADDITIONAL_NATIONALITY,
        COL_COUNTRY_OF_TAX_RESIDENCY_PRIMARY,
        COL_HAS_TIN,
        COL_NO_TIN_REASON,
        COL_NO_TIN_EXPLANATION,
        COL_HAS_OTHER_TAX_COUNTRY,
        COL_HAS_TIN_OTHER_COUNTRY,
        COL_OTHER_COUNTRY_TIN,
        COL_NO_TIN_OTHER_REASON,
        COL_NO_TIN_OTHER_EXPLANATION,
        COL_TAX_RESIDENCY_DECLARATION_AGREE,
        COL_HOLDS_TAX_RESIDENCY,
        COL_US_TIN_FATCA,
        COL_TAX_STATEMENT_URL,
    ]

    for field in fields_to_compare:
        existing_value = existing.get(field)
        new_value = new_data.get(field)
        existing_normalized = normalize_value(existing_value)
        new_normalized = normalize_value(new_value)

        if existing_normalized != new_normalized:
            logger.debug(
                f"Field {field} changed: '{existing_normalized}' -> '{new_normalized}'"
            )
            return False

    return True


def normalize_value(value):
    if value is None or value == "":
        return None

    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in (0, 1):
        return bool(value)

    if isinstance(value, str):
        value = value.strip()
        if value == "":
            return None

    return value


# BULK
async def create_questionnaire_bulk(session: AsyncSession, data):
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
        await session.execute(stmt, params)
        await session.commit()
        return True
    except Exception as e:
        await session.rollback()
        import traceback

        logging.error(
            f"DB error in create_questionnaire: {e}\nParams: {params}\n{traceback.format_exc()}"
        )
        raise AppError(500, f"DB error: {str(e)}")


async def fetch_and_save_sumsub_questionnaire_bulk(
    applicant_id: str, session: AsyncSession
) -> dict:
    try:
        sumsub_data = await fetch_sumsub_applicant(applicant_id)
        if not sumsub_data:
            raise AppError("Empty SumSub data", 400)

        mapped = map_sumsub_to_questionnaire(sumsub_data)
        model = QuestionnaireCreate(**mapped)

        await create_questionnaire_bulk(session, model)
        return mapped

    except ValidationError as ve:
        logger.error(f"Validation failed for {applicant_id}: {ve.errors()}")
        raise
    except Exception as e:
        logger.error(f"Failed to save questionnaire for {applicant_id}: {str(e)}")
        raise


async def fetch_and_save_sumsub_sow_level_questionnaire(
    applicant_id: str, session: AsyncSession
):
    sumsub_data = await _fetch_sumsub_applicant(applicant_id)
    if not sumsub_data:
        raise AppError("SumSub returned empty data", 400)

    mapped = map_sumsub_to_sow_level_questionnaire(sumsub_data)

    try:
        model = SowLevelQuestionnaireCreate(**mapped)
    except ValidationError as ve:
        raise AppError(f"Validation failed: {ve}", 400)

    await create_sow_level_questionnaire(session, model)
    return mapped


async def _fetch_sumsub_applicant(applicant_id: str) -> dict:
    path = SUMSUB_APPLICANT_RESOURCES_PATH.format(applicant_id=applicant_id)
    url = f"{sumsub_base_url.get()}{path}"

    token = sumsub_token.get()
    secret = sumsub_secret.get()
    ts = str(int(time.time()))
    sig = hmac.new(
        secret.encode(), (ts + "GET" + path).encode(), hashlib.sha256
    ).hexdigest()

    headers = {
        X_APP_TOKEN_HDR: token,
        X_APP_ACCESS_TS_HDR: ts,
        X_APP_ACCESS_SIG_HDR: sig,
    }

    async with httpx.AsyncClient() as client:
        resp = await client.get(url, headers=headers, timeout=SUMSUB_TIMEOUT)

    if resp.status_code != 200:
        raise AppError(
            f"Sumsub returned {resp.status_code}: {resp.text}", resp.status_code
        )
    return resp.json()


def map_sumsub_to_sow_level_questionnaire(data: dict) -> Dict[str, Any]:
    q = None
    for item in data.get("questionnaires") or []:
        if (item.get("id") or "").strip() == "sourceOfFundWealthDe":
            q = item
            break
    sections = (q or {}).get("sections", {}) or {}

    def obj(sec: str, key: str) -> dict:
        return ((sections.get(sec) or {}).get("items") or {}).get(key) or {}

    def val(sec: str, key: str, default=None):
        return obj(sec, key).get("value", default)

    def join_values(sec: str, key: str) -> Optional[str]:
        vs = obj(sec, key).get("values")
        if isinstance(vs, list) and vs:
            return ", ".join(map(str, vs))
        return None

    source_of_funds = join_values("sectionASourceOfFund", "pleaseDescribeFullyB")
    sow_details = val("sectionBSourceOfWealth", "pleaseProvideDetails")
    sectionb_preferred_currency = val("sectionBSourceOfWealth", "selectPreferredCurre")
    total_net_worth_usd = val("sectionBSourceOfWealth", "totalNetWorthInUsd")
    breakdown_employment_earnings = join_values(
        "breakdownOfWealth", "employmentEarnings"
    )
    breakdown_preferred_currency = val("breakdownOfWealth", "selectPreferredCurrency")
    breakdown_employment_earn_t7li2 = val("breakdownOfWealth", "employmentEarn_t7li2")
    breakdown_investment_portfolio = val("breakdownOfWealth", "investmentPortfolioV")
    breakdown_business_ventures = val("breakdownOfWealth", "businessVentures")
    breakdown_real_estate_holdings = val("breakdownOfWealth", "realEstateHoldings")
    breakdown_other = val("breakdownOfWealth", "otherPleaseSpecify")

    occupation = val(
        "sectionForIncomeSavingsProfessionalActivity", "occupationprofession"
    )
    salary = val("sectionForIncomeSavingsProfessionalActivity", "salaryPerAnnum")
    employer = val("sectionForIncomeSavingsProfessionalActivity", "nameOfTheEmployer")

    attached_document = None
    vs = obj("sectionForIncomeSavingsProfessionalActivity", "attachDocument").get(
        "values"
    )
    if isinstance(vs, list) and vs:
        attached_document = ", ".join(map(str, vs))

    decl_raw = val("sectionDocumentaryEvidenceDeclaration", "declaration")
    declaration: Optional[int]
    if decl_raw is not None:
        s = str(decl_raw).lower()
        declaration = 1 if s == "true" else 0 if s == "false" else None
    else:
        declaration = None

    return {
        sowq.COL_APPLICANT_ID: data.get("id"),
        sowq.COL_SOURCE_OF_FUNDS: source_of_funds,
        sowq.COL_SOW_DETAILS: sow_details,
        sowq.COL_SECTIONB_PREFERRED_CURRENCY: sectionb_preferred_currency,
        sowq.COL_TOTAL_NET_WORTH_USD: total_net_worth_usd,
        sowq.COL_BREAKDOWN_EMPLOYMENT_EARNINGS: breakdown_employment_earnings,
        sowq.COL_BREAKDOWN_PREFERRED_CURRENCY: breakdown_preferred_currency,
        sowq.COL_BREAKDOWN_EMPLOYMENT_EARN_T7LI2: breakdown_employment_earn_t7li2,
        sowq.COL_BREAKDOWN_INVESTMENT_PORTFOLIO: breakdown_investment_portfolio,
        sowq.COL_BREAKDOWN_BUSINESS_VENTURES: breakdown_business_ventures,
        sowq.COL_BREAKDOWN_REAL_ESTATE_HOLDINGS: breakdown_real_estate_holdings,
        sowq.COL_BREAKDOWN_OTHER: breakdown_other,
        sowq.COL_OCCUPATION_PROFESSION: occupation,
        sowq.COL_SALARY_PER_ANNUM: salary,
        sowq.COL_EMPLOYER_NAME: employer,
        sowq.COL_ATTACHED_DOCUMENT: attached_document,
        sowq.COL_DECLARATION: declaration,
    }


async def create_sow_level_questionnaire(
    session: AsyncSession, data: SowLevelQuestionnaireCreate
):
    now = datetime.now()
    user_id = get_current_user_id()

    params = {
        sowq.COL_APPLICANT_ID: data.applicant_id,
        sowq.COL_SOURCE_OF_FUNDS: data.source_of_funds,
        sowq.COL_SOW_DETAILS: data.sow_details,
        sowq.COL_SECTIONB_PREFERRED_CURRENCY: data.sectionb_preferred_currency,
        sowq.COL_TOTAL_NET_WORTH_USD: data.total_net_worth_usd,
        sowq.COL_BREAKDOWN_EMPLOYMENT_EARNINGS: data.breakdown_employment_earnings,
        sowq.COL_BREAKDOWN_PREFERRED_CURRENCY: data.breakdown_preferred_currency,
        sowq.COL_BREAKDOWN_EMPLOYMENT_EARN_T7LI2: data.breakdown_employment_earn_t7li2,
        sowq.COL_BREAKDOWN_INVESTMENT_PORTFOLIO: data.breakdown_investment_portfolio,
        sowq.COL_BREAKDOWN_BUSINESS_VENTURES: data.breakdown_business_ventures,
        sowq.COL_BREAKDOWN_REAL_ESTATE_HOLDINGS: data.breakdown_real_estate_holdings,
        sowq.COL_BREAKDOWN_OTHER: data.breakdown_other,
        sowq.COL_OCCUPATION_PROFESSION: data.occupation_profession,
        sowq.COL_SALARY_PER_ANNUM: data.salary_per_annum,
        sowq.COL_EMPLOYER_NAME: data.employer_name,
        sowq.COL_ATTACHED_DOCUMENT: data.attached_document,
        sowq.COL_DECLARATION: data.declaration,
        sowq.COL_CREATED_AT: now,
        sowq.COL_CREATED_BY: user_id,
        sowq.COL_IS_ACTIVE: 1,
        sowq.COL_UPDATED_AT: datetime.now(),
        sowq.COL_UPDATED_BY: user_id,
    }

    try:
        stmt = text(
            load_sql(
                "sumsub_sow_level_questionnaire/insert_sumsub_sow_level_questionnaire.sql"
            )
        )
        await session.execute(stmt, params)
        await session.commit()
        return True
    except Exception as e:
        await session.rollback()
        raise AppError(f"DB error: {str(e)}", 500)
