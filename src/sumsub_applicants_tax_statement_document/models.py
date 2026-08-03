from pydantic import BaseModel


class SumsubApplicantTaxStatementRequest(BaseModel):
    applicant_id: str