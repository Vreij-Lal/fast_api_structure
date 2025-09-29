from pydantic import BaseModel


class SumsubApplicantSowLevelDocumentsRequest(BaseModel):
    applicant_id: str
