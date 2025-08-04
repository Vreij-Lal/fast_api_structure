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


class QuestionnaireFetchRequest(BaseModel):
    applicant_id: str
