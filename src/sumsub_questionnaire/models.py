from pydantic import BaseModel, Field
from typing import Optional


class QuestionnaireCreate(BaseModel):
    applicant_id: str = Field(..., min_length=24, max_length=24)
    residential_address: Optional[str] = None
    pep_status: Optional[str] = None
    employment_status: Optional[str] = None
    industry: Optional[str] = None
    gross_annual_income: Optional[str] = None
    net_asset_value: Optional[str] = None
    expected_investment: Optional[str] = None
    source_of_wealth: Optional[str] = None
    proof_sow_url: Optional[str] = None
    fx_knowledge: Optional[str] = None
    net_assets_over_1_1m: Optional[str] = None
    accredited: Optional[str] = None
    employee_of_licensed_body: Optional[str] = None
    classified_professional: Optional[bool] = None
    classified_ordinary: Optional[bool] = None
    fx_cfd_knowledge_level: Optional[str] = None
    cfd_trade_frequency: Optional[str] = None
    occupation_finance_background: Optional[str] = None
    cfd_appropriate: Optional[bool] = None
    cfd_inappropriate: Optional[bool] = None
    us_taxpayer: Optional[str] = None
    us_tin: Optional[str] = None
    other_country_tax: Optional[str] = None
    country_of_tax_residency: Optional[str] = None
    other_country_tax_number: Optional[str] = None
    account_currency: Optional[str] = None
    client_declaration_agree: bool
    place_of_birth: Optional[str] = None
    hold_other_nationalities: Optional[str] = None
    other_nationality: Optional[str] = None
    hold_additional_nationalities: Optional[str] = None
    additional_nationality: Optional[str] = None
    country_of_tax_residency_primary: Optional[str] = None
    has_tin: Optional[str] = None
    no_tin_reason: Optional[str] = None
    no_tin_explanation: Optional[str] = None
    has_other_tax_country: Optional[str] = None
    has_tin_other_country: Optional[str] = None
    other_country_tin: Optional[str] = None
    no_tin_other_reason: Optional[str] = None
    no_tin_other_explanation: Optional[str] = None
    tax_residency_declaration_agree: Optional[bool] = None
    holds_tax_residency: Optional[str] = None
    us_tin_fatca: Optional[str] = None
    tax_statement_url: Optional[str] = None


class QuestionnaireFetchRequest(BaseModel):
    applicant_id: str


class SowLevelQuestionnaireCreate(BaseModel):
    applicant_id: str

    # Section A
    source_of_funds: Optional[str] = None

    # Section B
    sow_details: Optional[str] = None
    sectionb_preferred_currency: Optional[str] = None
    total_net_worth_usd: Optional[str] = None

    # Breakdown of wealth
    breakdown_employment_earnings: Optional[str] = None
    breakdown_preferred_currency: Optional[str] = None
    breakdown_employment_earn_t7li2: Optional[str] = None
    breakdown_investment_portfolio: Optional[str] = None
    breakdown_business_ventures: Optional[str] = None
    breakdown_real_estate_holdings: Optional[str] = None
    breakdown_other: Optional[str] = None

    # Source of wealth doc
    occupation_profession: Optional[str] = None
    salary_per_annum: Optional[str] = None
    employer_name: Optional[str] = None
    attached_document: Optional[str] = None

    # Section C
    declaration: Optional[int] = None  # 1 or 0
