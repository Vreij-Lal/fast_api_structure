from datetime import datetime
from typing import Optional, Union
from pydantic import field_validator

from src.utils.strict_json_model import StrictBaseModel


class ApplicantCreated(StrictBaseModel):
    type: str
    applicantId: str
    inspectionId: str
    correlationId: str
    levelName: str
    externalUserId: str
    sandboxMode: bool
    clientId: Optional[str] = None
    reviewStatus: str
    createdAtMs: Union[int, str]

    @field_validator("createdAtMs", mode="before")
    def normalize_createdAtMs(cls, v):
        if isinstance(v, str):
            dt = datetime.fromisoformat(v)
            return int(dt.timestamp() * 1000)
        return v

    @property
    def created_at(self) -> datetime:
        return datetime.fromtimestamp(self.createdAtMs / 1000.0)


class ApplicantReviewed(StrictBaseModel):
    type: str
    applicantId: str
    inspectionId: str
    correlationId: str
    levelName: str
    externalUserId: str
    sandboxMode: bool = False
    clientId: Optional[str] = None
    reviewStatus: str
    reviewResult: dict
    createdAtMs: Union[int, str]

    @field_validator("createdAtMs", mode="before")
    def normalize_createdAtMs(cls, v):
        if isinstance(v, str):
            dt = datetime.fromisoformat(v)
            return int(dt.timestamp() * 1000)
        return v

    @property
    def created_at(self) -> datetime:
        return datetime.fromtimestamp(self.createdAtMs / 1000.0)
