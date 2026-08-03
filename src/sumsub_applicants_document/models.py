from typing import Optional

from pydantic import BaseModel


class SumsubApplicantDocumentsRequest(BaseModel):
    applicant_id: str
    clientId: Optional[str] = None


class SyncApplicantDocumentsRequest(BaseModel):
    applicant_id: str
    clientId: Optional[str] = None