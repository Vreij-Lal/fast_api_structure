from pydantic import BaseModel


class SumsubApplicantImagesRequest(BaseModel):
    applicant_id: str
    doc_id: int
