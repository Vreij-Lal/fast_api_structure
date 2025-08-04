from datetime import datetime
from typing import Optional, Literal
from pydantic import BaseModel, EmailStr, Field, SecretStr, field_validator
from src.app.constants import CLIENT, ADMIN, SUPERADMIN, SUMSUB

VALID_ROLES = {CLIENT, ADMIN, SUPERADMIN, SUMSUB}


class UserBase(BaseModel):
    first_name: str = Field(..., min_length=1, max_length=100)
    last_name: str = Field(..., min_length=1, max_length=100)
    email: EmailStr = Field(..., max_length=255)


class UserCreate(UserBase):
    password: str = Field(..., min_length=8)
    role: str

    @field_validator("password")
    def validate_password(cls, v):
        if len(v) < 8:
            raise ValueError("Password must be at least 8 characters")
        return v

    @field_validator("role")
    def validate_role(cls, v):
        if v not in VALID_ROLES:
            raise ValueError(f"role must be one of {', '.join(VALID_ROLES)}")
        return v


class UserLogin(BaseModel):
    email: EmailStr
    password: str


class UserResponse(UserBase):
    id: int
    is_active: bool
    role: str
    created_at: datetime
    updated_at: Optional[datetime]
    created_by: Optional[int]
    updated_by: Optional[int]


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class UserCreateResponse(BaseModel):
    id: int
    email: EmailStr
    created_at: datetime
