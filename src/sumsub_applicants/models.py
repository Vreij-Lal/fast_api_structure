from datetime import datetime
from typing import Optional, Union, Dict, Any
from pydantic import field_validator
from pydantic import BaseModel


class ApplicantCreated(BaseModel):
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


class ApplicantReviewed(BaseModel):
    type: str
    applicantId: str
    inspectionId: str
    correlationId: str
    levelName: str
    externalUserId: str
    sandboxMode: bool = False
    clientId: Optional[str] = None
    reviewStatus: str
    reviewResult: Union[Dict[str, Any], str]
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


class SumsubStatusRequest(BaseModel):
    applicant_id: str


class SumsubApplicantInspectionIdUpdateRequest(BaseModel):
    applicant_id: str


class ApplicantTagsChanged(BaseModel):
    type: str
    applicantId: str
    inspectionId: str
    applicantType: str
    correlationId: str
    levelName: str
    externalUserId: str
    sandboxMode: bool = False
    clientId: Optional[str] = None
    reviewStatus: str
    reviewResult: Optional[Union[Dict[str, Any], str]] = None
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


class ApplicantLevelChanged(BaseModel):
    type: str
    applicantId: str
    inspectionId: str
    applicantType: str
    correlationId: str
    levelName: str
    previousLevelName: Optional[str] = None
    externalUserId: str
    sandboxMode: bool = False
    reviewStatus: str
    reviewResult: Dict[str, Any] = {}
    createdAt: Optional[Union[int, str]] = None
    createdAtMs: Optional[Union[int, str]] = None
    sourceKey: Optional[str] = None
    clientId: Optional[str] = None

    @field_validator("createdAtMs", mode="before")
    def normalize_createdAtMs(cls, v):
        if isinstance(v, str):
            dt = datetime.fromisoformat(v.replace(" ", "T"))
            return int(dt.timestamp() * 1000)
        return v

    @field_validator("createdAt", mode="before")
    def normalize_createdAt(cls, v):
        if isinstance(v, str):
            dt = datetime.fromisoformat(v.replace(" ", "T"))
            return int(dt.timestamp() * 1000)
        return v

    @property
    def created_at(self) -> Optional[datetime]:
        ts = self.createdAtMs or self.createdAt
        if ts:
            return datetime.fromtimestamp(int(ts) / 1000.0)
        return None


class ApplicantReset(BaseModel):
    type: str
    applicantId: str
    inspectionId: str
    applicantType: str
    correlationId: str
    levelName: str
    externalUserId: str
    sandboxMode: bool = False
    clientId: Optional[str] = None
    reviewStatus: str
    reviewResult: Optional[Union[Dict[str, Any], str]] = None
    createdAtMs: Union[int, str]

    @field_validator("createdAtMs", mode="before")
    def normalize_createdAtMs(cls, v):
        if isinstance(v, str):
            dt = datetime.fromisoformat(v.replace(" ", "T"))
            return int(dt.timestamp() * 1000)
        return v

    @property
    def created_at(self) -> datetime:
        return datetime.fromtimestamp(self.createdAtMs / 1000.0)
