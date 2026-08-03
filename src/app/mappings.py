from src.sql.constants.sumsub_applicants_constants import (
    COL_PHONE_VERIFICATION_STATUS,
    COL_QUESTIONNAIRE_STATUS,
    COL_IDENTITY_VERIFICATION_STATUS,
    COL_PROOF_OF_RESIDENCE_STATUS,
    COL_SELFIE_STATUS,
)

STEP_COLUMN_MAP: dict[str, str] = {
    "PHONE_VERIFICATION": COL_PHONE_VERIFICATION_STATUS,
    "QUESTIONNAIRE": COL_QUESTIONNAIRE_STATUS,
    "IDENTITY": COL_IDENTITY_VERIFICATION_STATUS,
    "PROOF_OF_RESIDENCE": COL_PROOF_OF_RESIDENCE_STATUS,
}

STEP_COLUMN_MAP_SELFIE_VERSION: dict[str, str] = {
    "PHONE_VERIFICATION": COL_PHONE_VERIFICATION_STATUS,
    "QUESTIONNAIRE": COL_QUESTIONNAIRE_STATUS,
    "IDENTITY": COL_IDENTITY_VERIFICATION_STATUS,
    "PROOF_OF_RESIDENCE": COL_PROOF_OF_RESIDENCE_STATUS,
    "SELFIE": COL_SELFIE_STATUS,
}

from src.users.models import UserResponse, UserCreateResponse
from sqlalchemy.engine import RowMapping
from src.sql.constants.users_constants import (
    COL_ID,
    COL_FIRST_NAME,
    COL_LAST_NAME,
    COL_EMAIL,
    COL_ROLE,
    COL_IS_ACTIVE,
    COL_CREATED_AT,
    COL_UPDATED_AT,
    COL_CREATED_BY,
    COL_UPDATED_BY,
)


def map_user_row_to_response(user_row: RowMapping) -> UserResponse:
    return UserResponse(
        id=user_row[COL_ID],
        first_name=user_row[COL_FIRST_NAME],
        last_name=user_row[COL_LAST_NAME],
        email=user_row[COL_EMAIL],
        role=user_row[COL_ROLE],
        is_active=bool(user_row[COL_IS_ACTIVE]),
        created_at=user_row[COL_CREATED_AT],
        updated_at=user_row.get(COL_UPDATED_AT),
        created_by=user_row.get(COL_CREATED_BY),
        updated_by=user_row.get(COL_UPDATED_BY),
    )


def map_db_user_to_create_response(user_row: RowMapping) -> UserCreateResponse:
    return UserCreateResponse(
        id=user_row[COL_ID],
        email=user_row[COL_EMAIL],
        created_at=user_row[COL_CREATED_AT],
    )


from typing import Any, Dict, List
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


def sumsub_value_to_label(field: str, value: Any) -> Any:
    if field == "individualpepstatus":
        return {"1": "Yes", "2": "No"}.get(str(value), value)
    if field == "individualemploymentstatus":
        return {
            "1": "Employed",
            "2": "Self-employed",
            "3": "Retired",
            "4": "Student",
            "5": "Unemployed",
            "6": "Housewife/Househusband",
        }.get(str(value), value)
    if field == "individualemploymentindustry":
        return {
            "1": "Art and Antiques",
            "2": "Real Estate",
            "3": "Casinos and Gambling",
            "4": "Jewelry, Precious metals and Stones",
            "5": "Defence and Arms",
            "6": "Accountants",
            "7": "Trusts and Company services",
            "8": "Lawyers and Legal Professionals",
            "9": "Money services businesses, Currency exchanges",
            "10": "Retail/Sales",
            "11": "Computer and Technology Services",
            "12": "Consulting and Management",
            "13": "Insurance",
            "14": "Environmental and Agriculture",
            "15": "Financial Services",
            "16": "Leisure, sport and tourism",
            "17": "Healthcare",
            "18": "Government or Public Sector",
            "19": "Education",
            "20": "Homemaker",
            "21": "Media",
            "22": "Oil & Gas Extraction/Trading Activities",
        }.get(str(value), value)
    if field in ("individualgrossannualincome", "netAssetValue", "expectedinveatment"):
        return {
            "1": "Less than $25,000",
            "2": "$25,000 to $49,999",
            "3": "$50,000 to $99,999",
            "4": "$100,000 to $249,999",
            "5": "More than $250,000",
        }.get(str(value), value)
    if field == "individualsourceofwealth":
        return {
            "1": "Salary/Income",
            "2": "Savings",
            "3": "Investments/Dividends",
            "4": "Inheritance",
            "5": "Pension",
            "6": "Others",
        }.get(str(value), value)
    if field == "sufficientkonwledge":
        return {"1": "Yes", "2": "No"}.get(str(value), value)
    if field == "individualtotalassests":
        return {"1": "Yes", "2": "No"}.get(str(value), value)
    if field == "individualcreditedapproved":
        return {"1": "Yes", "2": "No"}.get(str(value), value)
    if field == "employeeoflicensedbody":
        return {"1": "Yes", "2": "No"}.get(str(value), value)
    if field == "individualtradingaccountcurrency":
        return {"1": "USD", "2": "AED"}.get(str(value), value)
    if field == "individualustaxpayer":
        return {"1": "Yes", "2": "No"}.get(str(value), value)
    if field == "othercountrytax":
        return {"1": "Yes", "2": "No"}.get(str(value), value)
    if field in (
        "doYouHoldAnyOtherNat",
        "doYouHoldAnyOtherAdd",
        "doYouHaveTin",
        "doYouHaveAnyOtherCou",
        "doYouHaveTinForOther",
        "areYouAUsCitizenOrRe",
        "doYouHoldTaxResidenc",
    ):
        return {"1": "Yes", "2": "No"}.get(str(value), value)
    if field in ("specifyReasonOfNotHa", "specifyReasonO_v3tp6"):
        return {
            "1": (
                "The country/jurisdiction where Account Holder is tax "
                "resident does not issue a TIN or TIN equivalent to its "
                "residents."
            ),
            "2": "The Account Holder is otherwise unable to obtain a TIN or TIN equivalent",
            "3": "No TIN is required",
        }.get(str(value), value)

    if field == "individualsufficentfxknowloedge":
        return {
            "1": "I have extensive experience with CFDs and understand the risks.",
            "2": "I have some experience with CFDs but am not fully comfortable with the risks.",
            "3": "I have no experience with CFDs and don't understand the risks.",
        }.get(str(value), value)
    if field == "individualnumberoftrade":
        return {
            "1": "I trade CFDs regularly and use significant leverage.",
            "2": "I trade CFDs occasionally with moderate leverage.",
            "3": "I have never traded CFDs or leveraged products.",
        }.get(str(value), value)
    if field == "individualrelevantqualifications":
        return {
            "1": "I work in finance and understand complex financial products.",
            "2": "I work in a non-financial field but have some financial knowledge.",
            "3": "I have no financial background and little understanding of complex products.",
        }.get(str(value), value)
    return value


def to_bool(val: Any) -> bool:
    if isinstance(val, bool):
        return val
    if isinstance(val, str):
        return val.lower() == "true"
    return bool(val)


def map_sumsub_to_questionnaire(data: dict) -> Dict[str, Any]:
    """
    qdata = data.get("questionnaires", [{}])[0]
    sections = qdata.get("sections", {})

    get = (
        lambda sec, key: sections.get(sec, {})
        .get("items", {})
        .get(key, {})
        .get("value")
    )
    """
    questionnaires = data.get("questionnaires", [])

    def get(sec, key):
        """Get value from any questionnaire that has it"""
        for questionnaire in reversed(questionnaires):
            sections = questionnaire.get("sections", {})
            value = sections.get(sec, {}).get("items", {}).get(key, {}).get("value")
            if value is not None:
                return value
        return None

    return {
        COL_APPLICANT_ID: data.get("id"),
        COL_RESIDENTIAL_ADDRESS: get(
            "personalinformation", "individualresidentialaddress"
        ),
        COL_PEP_STATUS: sumsub_value_to_label(
            "individualpepstatus", get("personalinformation", "individualpepstatus")
        ),
        COL_EMPLOYMENT_STATUS: sumsub_value_to_label(
            "individualemploymentstatus",
            get("employmentandfinancialbackground", "individualemploymentstatus"),
        ),
        COL_INDUSTRY: sumsub_value_to_label(
            "individualemploymentindustry",
            get("employmentandfinancialbackground", "individualemploymentindustry"),
        ),
        COL_GROSS_ANNUAL_INCOME: sumsub_value_to_label(
            "individualgrossannualincome",
            get("employmentandfinancialbackground", "individualgrossannualincome"),
        ),
        COL_NET_ASSET_VALUE: sumsub_value_to_label(
            "netAssetValue", get("employmentandfinancialbackground", "netAssetValue")
        ),
        COL_EXPECTED_INVESTMENT: sumsub_value_to_label(
            "expectedinveatment",
            get("employmentandfinancialbackground", "expectedinveatment"),
        ),
        COL_SOURCE_OF_WEALTH: sumsub_value_to_label(
            "individualsourceofwealth",
            get("employmentandfinancialbackground", "individualsourceofwealth"),
        ),
        COL_PROOF_SOW_URL: get("employmentandfinancialbackground", "proofsow"),
        COL_FX_KNOWLEDGE: sumsub_value_to_label(
            "individualsufficentfxknowloedge",
            get("individualappropriatenesstest", "individualsufficentfxknowloedge"),
        ),
        COL_NET_ASSETS_OVER_1_1M: sumsub_value_to_label(
            "individualtotalassests",
            get("individualclassification", "individualtotalassests"),
        ),
        COL_ACCREDITED: sumsub_value_to_label(
            "individualcreditedapproved",
            get("individualclassification", "individualcreditedapproved"),
        ),
        COL_EMPLOYEE_OF_LICENSED_BODY: sumsub_value_to_label(
            "employeeoflicensedbody",
            get("individualclassification", "employeeoflicensedbody"),
        ),
        COL_CLASSIFIED_PROFESSIONAL: to_bool(
            get("section4", "individualclassifiedasprofessional")
        ),
        COL_CLASSIFIED_ORDINARY: to_bool(
            get("section4", "individualclassifiedasordinary")
        ),
        COL_FX_CFD_KNOWLEDGE_LEVEL: sumsub_value_to_label(
            "individualsufficentfxknowloedge",
            get("individualappropriatenesstest", "individualsufficentfxknowloedge"),
        ),
        COL_CFD_TRADE_FREQUENCY: sumsub_value_to_label(
            "individualnumberoftrade",
            get("individualappropriatenesstest", "individualnumberoftrade"),
        ),
        COL_OCCUPATION_FINANCE_BACKGROUND: sumsub_value_to_label(
            "individualrelevantqualifications",
            get("individualappropriatenesstest", "individualrelevantqualifications"),
        ),
        COL_CFD_APPROPRIATE: to_bool(
            get("individualappropriatenesstest", "cfdappropriate")
        ),
        COL_CFD_INAPPROPRIATE: to_bool(
            get("individualappropriatenesstest", "cdfinappropriate")
        ),
        COL_US_TAXPAYER: sumsub_value_to_label(
            "areYouAUsCitizenOrRe",
            get("individualtaxinfo", "areYouAUsCitizenOrRe")
            or get("individualtaxinfo", "individualustaxpayer"),
        ),
        COL_US_TIN: get("individualtaxinfo", "individualustin"),
        COL_OTHER_COUNTRY_TAX: sumsub_value_to_label(
            "othercountrytax", get("individualtaxinfo", "othercountrytax")
        ),
        COL_COUNTRY_OF_TAX_RESIDENCY: get(
            "individualtaxinfo", "individualtaxnonuaecountry"
        ),
        COL_OTHER_COUNTRY_TAX_NUMBER: get("individualtaxinfo", "othercountrytaxnumber"),
        COL_ACCOUNT_CURRENCY: sumsub_value_to_label(
            "individualtradingaccountcurrency",
            get("individualtradingaccount", "individualtradingaccountcurrency"),
        ),
        COL_CLIENT_DECLARATION_AGREE: to_bool(
            get("individualdeclaration", "clientdecalrationagree")
        ),
        COL_PLACE_OF_BIRTH: get("personalinformation", "place_of_birth"),
        COL_HOLD_OTHER_NATIONALITIES: sumsub_value_to_label(
            "doYouHoldAnyOtherNat",
            get("personalinformation", "doYouHoldAnyOtherNat"),
        ),
        COL_OTHER_NATIONALITY: get("personalinformation", "question5"),
        COL_HOLD_ADDITIONAL_NATIONALITIES: sumsub_value_to_label(
            "doYouHoldAnyOtherAdd",
            get("personalinformation", "doYouHoldAnyOtherAdd"),
        ),
        COL_ADDITIONAL_NATIONALITY: get("personalinformation", "question7"),
        COL_COUNTRY_OF_TAX_RESIDENCY_PRIMARY: get(
            "individualtaxinfo", "whatIsYourCountryOfT"
        ),
        COL_HAS_TIN: sumsub_value_to_label(
            "doYouHaveTin", get("individualtaxinfo", "doYouHaveTin")
        ),
        COL_NO_TIN_REASON: sumsub_value_to_label(
            "specifyReasonOfNotHa",
            get("individualtaxinfo", "specifyReasonOfNotHa"),
        ),
        COL_NO_TIN_EXPLANATION: get("individualtaxinfo", "pleaseExplain"),
        COL_HAS_OTHER_TAX_COUNTRY: sumsub_value_to_label(
            "doYouHaveAnyOtherCou",
            get("individualtaxinfo", "doYouHaveAnyOtherCou"),
        ),
        COL_HAS_TIN_OTHER_COUNTRY: sumsub_value_to_label(
            "doYouHaveTinForOther",
            get("individualtaxinfo", "doYouHaveTinForOther"),
        ),
        COL_OTHER_COUNTRY_TIN: get("individualtaxinfo", "tinOfOtherCountryOfT"),
        COL_NO_TIN_OTHER_REASON: sumsub_value_to_label(
            "specifyReasonO_v3tp6",
            get("individualtaxinfo", "specifyReasonO_v3tp6"),
        ),
        COL_NO_TIN_OTHER_EXPLANATION: get("individualtaxinfo", "pleaseExplain_427w9"),
        COL_TAX_RESIDENCY_DECLARATION_AGREE: to_bool(
            get("individualtaxinfo", "question12")
        ),
        COL_HOLDS_TAX_RESIDENCY: sumsub_value_to_label(
            "doYouHoldTaxResidenc",
            get("individualtaxinfo", "doYouHoldTaxResidenc"),
        ),
        COL_US_TIN_FATCA: get("individualtaxinfo", "enterUsTaxIdentifica"),
        COL_TAX_STATEMENT_URL: get("individualtaxinfo", "pleaseAttachAStateme"),
    }
