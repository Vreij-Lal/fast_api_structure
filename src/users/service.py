from datetime import datetime
import hashlib

from typing import Optional
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from src.logger import logger
from src.utils.db_error_parser import handle_sql_error
from src.utils.exceptions import AppError
from src.utils.jwt_handler import create_access_token
from sqlalchemy.engine import RowMapping
import src.sql.constants.users_constants as user

from src.app.constants import SUPERADMIN, SUMSUB
from jose import jwt, JWTError
import os
import hashlib
import binascii
from src.app.config import settings
from src.database.core import load_sql
from src.users.models import UserCreate
import hmac

PEPPER = settings.password_pepper.encode("utf-8")


def hash_password(password: str, salt: bytes | None = None) -> tuple[str, str]:
    if salt is None:
        salt = os.urandom(16)

    dk = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8") + PEPPER,
        salt,
        iterations=100_000,
    )
    return binascii.hexlify(salt).decode("utf-8"), binascii.hexlify(dk).decode("utf-8")


def verify_password(password: str, salt_hex: str, hash_hex: str) -> bool:
    salt = binascii.unhexlify(salt_hex.encode("utf-8"))
    _, new_hash = hash_password(password, salt)
    return hmac.compare_digest(new_hash, hash_hex)


def get_user_by_email(session: Session, email: str):
    stmt = text(load_sql("users/get_user_by_email.sql"))
    return session.execute(stmt, {"email": email}).mappings().first()


def create_user(
    session: Session, data: UserCreate, created_by: Optional[int] = None
) -> str:
    logger.debug(f"Creating user: {data.email}")
    from src.app.context import get_current_user_id

    created_by = get_current_user_id()
    if get_user_by_email(session, data.email):
        raise AppError(400, "Email already registered.")

    salt_hex, pwd_hash = hash_password(data.password)
    now = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]

    try:
        stmt = text(load_sql("users/create_user.sql"))
        session.execute(
            stmt,
            {
                "first_name": data.first_name,
                "last_name": data.last_name,
                "email": data.email,
                "salt": salt_hex,
                "password": pwd_hash,
                "created_at": now,
                "created_by": created_by,
                "is_active": True,
                "role": data.role,
            },
        )
        session.commit()
        logger.info(f"User created: {data.email}")

        row = (
            session.execute(
                text("SELECT id FROM users WHERE email = :email"),
                {"email": data.email},
            )
            .mappings()
            .first()
        )
        if not row:
            raise AppError(500, "User created but not found")
        user_id = row["id"]

        token = create_access_token(
            {"sub": data.email, "role": data.role}, expires_delta=None
        )

        stmt2 = text(load_sql("users/update_user_token.sql"))
        session.execute(stmt2, {"token": token, "id": user_id})
        session.commit()

        return authenticate_user(session, data.email, data.password)

    except SQLAlchemyError as e:
        session.rollback()
        logger.exception("Error creating user")
        handle_sql_error(e, entity="User")


def authenticate_user(session: Session, email: str, raw_password: str) -> str:
    logger.debug(f"Authenticating user: {email}")
    row = get_user_by_email(session, email)
    if not row or not verify_password(
        raw_password, row[user.COL_SALT], row[user.COL_PASSWORD]
    ):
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

        if row and row[user.COL_TOKEN]:
            logger.debug("Re‑using existing superadmin token")
            return row[user.COL_TOKEN]

        if row:
            super_id = row[user.COL_ID]
        else:
            logger.info("Bootstrapping superadmin")
            salt_hex, pwd_hash = hash_password(settings.superadmin_password)
            now = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
            stmt = text(load_sql("users/create_user.sql"))
            session.execute(
                stmt,
                {
                    "first_name": "Super",
                    "last_name": "Admin",
                    "email": settings.superadmin_email,
                    "salt": salt_hex,
                    "password": pwd_hash,
                    "created_at": now,
                    "created_by": None,
                    "is_active": True,
                    "role": SUPERADMIN,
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
                    {"email": settings.superadmin_email},
                )
                .mappings()
                .first()
            )
            if not new_row:
                raise AppError(500, "Superadmin created but not found")
            super_id = new_row[user.COL_ID]

        token = create_access_token(
            {"sub": settings.superadmin_email, "role": SUPERADMIN}, expires_delta=None
        )
        stmt2 = text(load_sql("users/update_user_token.sql"))
        session.execute(stmt2, {"token": token, "id": super_id})
        session.commit()
        logger.info("token generated & stored")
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
                    f"FROM {user.TABLE_USERS} WHERE {user.COL_ROLE} = :role"
                ),
                {"role": SUMSUB},
            )
            .mappings()
            .first()
        )

        if row and row[user.COL_TOKEN]:
            try:
                jwt.decode(
                    row[user.COL_TOKEN],
                    settings.jwt_secret_key,
                    algorithms=[settings.algorithm],
                    options={"verify_exp": False},
                )
                logger.debug("Reusing valid existing SUMSUB token")
                return row[user.COL_TOKEN]
            except JWTError:
                logger.warning("Existing token invalid, generating new one")

        if not row:
            logger.info("Creating new SUMSUB service user")
            salt_hex, pwd_hash = hash_password(settings.sumsub_secret)
            now = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]

            session.execute(
                text(load_sql("users/create_user.sql")),
                {
                    "first_name": SUMSUB,
                    "last_name": "Service",
                    "email": settings.sumsub_user_email,
                    "salt": salt_hex,
                    "password": pwd_hash,
                    "created_at": now,
                    "created_by": None,
                    "is_active": True,
                    "role": SUMSUB,
                },
            )
            session.commit()

            row = (
                session.execute(
                    text(
                        f"SELECT {user.COL_ID}, {user.COL_TOKEN} "
                        f"FROM {user.TABLE_USERS} WHERE email = :email"
                    ),
                    {"email": settings.sumsub_user_email},
                )
                .mappings()
                .first()
            )
            if not row:
                raise AppError(500, "SUMSUB user created but not found")

        token = create_access_token(
            {"role": SUMSUB, "sub": "sumsub_service"},
            expires_delta=None,
        )

        session.execute(
            text(load_sql("users/update_user_token.sql")),
            {"token": token, "id": row[user.COL_ID]},
        )
        session.commit()
        logger.info("SUMSUB token generated and stored")
        return token

    except SQLAlchemyError as e:
        session.rollback()
        logger.exception("Database error in create_sumsub_user")
        handle_sql_error(e, entity="SUMSUB USER")
    except JWTError as e:
        session.rollback()
        logger.error(f"JWT generation failed: {e}")
        raise AppError(500, "Token generation failed")


def get_user_by_token(session: Session, token: str) -> Optional[RowMapping]:

    stmt = text(load_sql("users/get_user_by_token.sql"))
    try:
        result = session.execute(stmt, {"token": token})
        return result.mappings().first()
    except SQLAlchemyError as e:
        session.rollback()
        handle_sql_error(e, entity="USER")
        return None
