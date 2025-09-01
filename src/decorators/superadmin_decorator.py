from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import jwt, JWTError
from sqlalchemy.ext.asyncio import AsyncSession
import logging

from src.app.config import settings
from src.app.constants import SUPERADMIN
from src.users.service import get_user_by_token
from src.app.dependencies import get_db
from src.sql.constants.users_constants import COL_ID, COL_TOKEN, COL_ROLE
from src.app.context import t_current_user_id

logger = logging.getLogger(__name__)
bearer = HTTPBearer(auto_error=False)


async def require_superadmin(
    creds: HTTPAuthorizationCredentials = Depends(bearer),
    db: AsyncSession = Depends(get_db),
) -> dict:

    if not creds or creds.scheme.lower() != "bearer":
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, "Missing or invalid Authorization header"
        )

    token = creds.credentials.strip()
    if token.lower().startswith("bearer "):
        token = token[7:].lstrip()

    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret_key,
            algorithms=[settings.algorithm],
            options={
                "verify_exp": False,
                "verify_iss": False,
                "verify_aud": False,
            },
        )
    except JWTError as e:
        logger.error(f"JWT validation failed: {e}")
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, f"Invalid token: {e}")
    logger.info(payload.get("role"))
    if payload.get("role") != SUPERADMIN:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Insufficient privileges")

    try:
        row = await get_user_by_token(db, token)
    except Exception:
        row = None

    if not row:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Token not found")

    db_role = row[COL_ROLE]
    if db_role != SUPERADMIN:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Insufficient privileges")

    t_current_user_id.set(row[COL_ID])
    return {
        "id": row[COL_ID],
        "token": row[COL_TOKEN],
        "role": db_role,
        **payload,
    }
