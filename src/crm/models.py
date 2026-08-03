from pydantic import BaseModel


class CrmUserSync(BaseModel):
    id: int

class CrmApplicantSync(BaseModel):
    applicant_id: str