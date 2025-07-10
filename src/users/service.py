from datetime import datetime
import hashlib

from typing import Optional
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from src.app.config import settings
from src.database.core import load_sql
from src.users.models import UserCreate
from src.logger import logger
from src.utils.db_error_parser import handle_sql_error
from src.utils.exceptions import AppError
from src.utils.jwt_handler import create_access_token

import src.sql.constants.user_constants as user

from src.app.constants import CLIENT, SUPERADMIN, SUMSUB


def _hash_password(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def get_user_by_email(session: Session, email: str):
    stmt = text(load_sql("users/get_user_by_email.sql"))
    return session.execute(stmt, {"email": email}).mappings().first()


def create_user(
    session: Session, data: UserCreate, created_by: Optional[int] = None
) -> str:
    logger.debug(f"Creating user: {data.email}")
    if get_user_by_email(session, data.email):
        raise AppError(400, "Email already registered.")

    pwd_hash = _hash_password(data.password)
    now = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]

    try:
        stmt = text(load_sql("users/create_user.sql"))
        session.execute(
            stmt,
            {
                "first_name": data.first_name,
                "last_name": data.last_name,
                "email": data.email,
                "password": pwd_hash,
                "created_at": now,
                "created_by": created_by,
                "is_active": True,
                "role": CLIENT,
            },
        )
        session.commit()
        logger.info(f"User created: {data.email}")
        return authenticate_user(session, data.email, data.password)

    except SQLAlchemyError as e:
        session.rollback()
        logger.exception("Error creating user")
        handle_sql_error(e, entity="User")


def authenticate_user(session: Session, email: str, raw_password: str) -> str:
    logger.debug(f"Authenticating user: {email}")
    row = get_user_by_email(session, email)
    if not row or row[user.COL_PASSWORD] != _hash_password(raw_password):
        raise AppError(401, "Invalid credentials.")

    existing = row[user.COL_TOKEN]
    if existing:
        logger.debug(f"Re‑using existing token for {email}")
        return existing

    token = create_access_token({"sub": email}, expires_delta=None)
    stmt = text(load_sql("users/update_user_token.sql"))
    session.execute(stmt, {"token": token, "id": row[user.COL_ID]})
    session.commit()
    logger.info(f"Stored new permanent token for {email}")
    return token


def create_superadmin(session: Session) -> str:
    logger.debug("Checking for existing superadmin")
    try:
        # 1) fetch any existing superadmin (id + token)
        row = (
            session.execute(
                text(
                    f"SELECT {user.COL_ID}, {user.COL_TOKEN} "
                    f"FROM {user.TABLE_USERS} "
                    f"WHERE {user.COL_ROLE} = :role"
                ),
                {"role": SUPERADMIN},
            )
            .mappings()
            .first()
        )

        # 2) if token already present, reuse it
        if row and row[user.COL_TOKEN]:
            logger.debug("Re‑using existing superadmin token")
            return row[user.COL_TOKEN]

        # determine super_id: existing row without token, or newly inserted
        if row:
            super_id = row[user.COL_ID]
        else:
            # insert the superadmin row
            logger.info("Bootstrapping superadmin")
            pwd_hash = _hash_password(settings.superadmin_password)
            now = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
            stmt = text(load_sql("users/create_user.sql"))
            session.execute(
                stmt,
                {
                    "first_name": "Super",
                    "last_name": "Admin",
                    "email": settings.superadmin_email,
                    "password": pwd_hash,
                    "created_at": now,
                    "created_by": None,
                    "is_active": True,
                    "role": SUPERADMIN,
                },
            )
            session.commit()

            # fetch the new ID
            new_row = (
                session.execute(
                    text(
                        f"SELECT {user.COL_ID} "
                        f"FROM {user.TABLE_USERS} "
                        f"WHERE {user.COL_EMAIL} = :email"
                    ),
                    {"email": settings.superadmin_email},
                )
                .mappings()
                .first()
            )
            if not new_row:
                raise AppError(500, "Superadmin created but not found")
            super_id = new_row[user.COL_ID]

        # 3) mint & store a SUMSUB‐valid token
        token = create_access_token(
            {"sub": settings.superadmin_email, "role": SUMSUB}, expires_delta=None
        )
        stmt2 = text(load_sql("users/update_user_token.sql"))
        session.execute(stmt2, {"token": token, "id": super_id})
        session.commit()
        logger.info("Superadmin token generated & stored")
        return token

    except SQLAlchemyError as e:
        session.rollback()
        logger.exception("Error in create_superadmin")
        handle_sql_error(e, entity="Superadmin")


def create_sumsub_user(session: Session) -> str:
    logger.debug("Checking for existing SUMSUB user")
    try:
        row = (
            session.execute(
                text(
                    f"SELECT {user.COL_ID}, {user.COL_TOKEN} "
                    f"FROM {user.TABLE_USERS} "
                    f"WHERE {user.COL_ROLE} = :role"
                ),
                {"role": SUMSUB},
            )
            .mappings()
            .first()
        )

        if row and row[user.COL_TOKEN]:
            logger.debug("Re‑using existing SUMSUB token")
            return row[user.COL_TOKEN]

        if row:
            sumsub_id = row[user.COL_ID]
        else:
            logger.info("Bootstrapping SUMSUB user")
            pwd_hash = _hash_password(settings.sumsub_secret)
            now = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
            stmt = text(load_sql("users/create_user.sql"))
            session.execute(
                stmt,
                {
                    "first_name": "SUMSUB",
                    "last_name": "Service",
                    "email": settings.sumsub_app_token,
                    "password": pwd_hash,
                    "created_at": now,
                    "created_by": None,
                    "is_active": True,
                    "role": SUMSUB,
                },
            )
            session.commit()

            new_row = (
                session.execute(
                    text(
                        f"SELECT {user.COL_ID} "
                        f"FROM {user.TABLE_USERS} "
                        f"WHERE {user.COL_EMAIL} = :email"
                    ),
                    {"email": settings.sumsub_app_token},
                )
                .mappings()
                .first()
            )
            if not new_row:
                raise AppError(500, "SUMSUB user created but not found")
            sumsub_id = new_row[user.COL_ID]

        token = create_access_token(
            {"sub": settings.sumsub_app_token, "role": SUMSUB}, expires_delta=None
        )
        stmt2 = text(load_sql("users/update_user_token.sql"))
        session.execute(stmt2, {"token": token, "id": sumsub_id})
        session.commit()
        logger.info("SUMSUB token generated & stored")
        return token

    except SQLAlchemyError as e:
        session.rollback()
        logger.exception("Error in create_sumsub_user")
        handle_sql_error(e, entity="SUMSUB USER")
