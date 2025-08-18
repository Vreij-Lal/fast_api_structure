from datetime import datetime
import hashlib

from typing import Optional, Tuple
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from src.logger import logger
from src.utils.exceptions import AppError
from src.utils.jwt_handler import create_access_token
from sqlalchemy.engine import RowMapping
import src.sql.constants.users_constants as user

from src.app.constants import SUMSUB, SUPERADMIN
from jose import jwt, JWTError
import os
import hashlib
import binascii
from src.app.config import settings
from src.database.core import load_sql
from src.users.models import UserCreate
import hmac

from src.users.models import (
    UserCreate,
    UserResponse,
    TokenResponse,
    UserCreateResponse,
)
from src.app.mappings import map_user_row_to_response
import src.sql.constants.users_constants as user_constants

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
) -> Tuple[UserCreateResponse, TokenResponse]:
    logger.debug(f"Creating user: {data.email}")
    from src.app.context import get_current_user_id

    created_by = get_current_user_id()
    if get_user_by_email(session, data.email):
        raise AppError(400, "Email already registered.")

    salt_hex, pwd_hash = hash_password(data.password)
    now = datetime.now()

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

        user_row = (
            session.execute(
                text(
                    f"""
                SELECT {user_constants.COL_ID}, 
                       {user_constants.COL_EMAIL}, 
                       {user_constants.COL_CREATED_AT}
                FROM {user_constants.TABLE_USERS} 
                WHERE {user_constants.COL_EMAIL} = :email
            """
                ),
                {"email": data.email},
            )
            .mappings()
            .first()
        )

        if not user_row:
            raise AppError(500, "User created but not found")

        token = create_access_token(
            {"sub": data.email, "role": data.role}, expires_delta=None
        )

        stmt2 = text(load_sql("users/update_user_token.sql"))
        session.execute(stmt2, {"token": token, "id": user_row[user_constants.COL_ID]})
        session.commit()

        return (
            UserCreateResponse(
                id=user_row[user_constants.COL_ID],
                email=user_row[user_constants.COL_EMAIL],
                created_at=user_row[user_constants.COL_CREATED_AT],
            ),
            TokenResponse(access_token=token),
        )

    except SQLAlchemyError as e:
        session.rollback()
        logger.exception("Database error during applicant creation")
        raise


def authenticate_user(session: Session, email: str, raw_password: str) -> TokenResponse:
    logger.debug(f"Authenticating user: {email}")
    user_row = get_user_by_email(session, email)

    if not user_row or not verify_password(
        raw_password,
        user_row[user_constants.COL_SALT],
        user_row[user_constants.COL_PASSWORD],
    ):
        raise AppError(401, "Invalid credentials.")
    if user_row[user_constants.COL_TOKEN]:
        try:
            jwt.decode(
                user_row[user_constants.COL_TOKEN],
                settings.jwt_secret_key,
                algorithms=[settings.algorithm],
                options={"verify_exp": False},
            )
            logger.debug(f"Reusing existing token for {email}")
            return TokenResponse(access_token=user_row[user_constants.COL_TOKEN])
        except JWTError:
            logger.debug("Existing token invalid, generating new one")

    token = create_access_token({"sub": email}, expires_delta=None)

    stmt = text(load_sql("users/update_user_token.sql"))
    session.execute(stmt, {"token": token, "id": user_row[user_constants.COL_ID]})
    session.commit()

    logger.info(f"Stored new token for {email}")
    return TokenResponse(access_token=token)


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
            """logger.info("Creating new SUMSUB service user")
            salt_hex, pwd_hash = hash_password(settings.sumsub_secret)
            now = datetime.now()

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
            session.commit()"""
            logger.info("Creating new SUMSUB service user")
            salt_hex, pwd_hash = hash_password(settings.sumsub_secret)
            now = datetime.now()

            id2_row = (
                session.execute(
                    text(load_sql("users/get_user_by_id.sql")),
                    {"id": 2},
                )
                .mappings()
                .first()
            )

        if id2_row:
            logger.info(
                "users.id=2 already exists (role=%s) — skipping sumsub bootstrap",
                id2_row.get(user_constants.COL_ROLE),
            )
        else:
            session.execute(
                text(load_sql("users/insert_user_with_id.sql")),
                {
                    "id": 2,
                    "first_name": SUMSUB,
                    "last_name": "Service",
                    "email": settings.sumsub_user_email,
                    "salt": salt_hex,
                    "password": pwd_hash,
                    "created_at": now,
                    "created_by": 1,  # seeded by app/system
                    "updated_at": now,
                    "updated_by": 1,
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
        raise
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
        raise


def create_superadmin(session: Session) -> TokenResponse:
    logger.debug("Checking for existing superadmin")
    try:
        id1_row = (
            session.execute(
                text(load_sql("users/get_user_by_id.sql")),
                {"id": 1},
            )
            .mappings()
            .first()
        )

        if id1_row:
            logger.info(
                "users.id=1 already exists (role=%s) — skipping superadmin bootstrap",
                id1_row.get(user_constants.COL_ROLE),
            )
            tok = id1_row.get(user_constants.COL_TOKEN)
            if id1_row.get(user_constants.COL_ROLE) == SUPERADMIN and tok:
                try:
                    jwt.decode(
                        tok,
                        settings.jwt_secret_key,
                        algorithms=[settings.algorithm],
                        options={"verify_exp": False},
                    )
                    return TokenResponse(access_token=tok)
                except JWTError:
                    pass
            return TokenResponse(access_token="")

        row = (
            session.execute(
                text(
                    f"SELECT {user_constants.COL_ID}, {user_constants.COL_TOKEN} "
                    f"FROM {user_constants.TABLE_USERS} "
                    f"WHERE {user_constants.COL_ROLE} = :role"
                ),
                {"role": SUPERADMIN},
            )
            .mappings()
            .first()
        )
        if row and row[user_constants.COL_TOKEN]:
            try:
                jwt.decode(
                    row[user_constants.COL_TOKEN],
                    settings.jwt_secret_key,
                    algorithms=[settings.algorithm],
                    options={"verify_exp": False},
                )
                logger.debug("Reusing existing valid superadmin token")
                return TokenResponse(access_token=row[user_constants.COL_TOKEN])
            except JWTError:
                logger.debug("Existing token invalid, generating new one")

        if row:
            super_id = row[user_constants.COL_ID]
        else:
            logger.info("Bootstrapping superadmin")
            salt_hex, pwd_hash = hash_password(settings.superadmin_password)
            now = datetime.now()

            # stmt = text(load_sql("users/create_user.sql"))
            # session.execute(
            #    stmt,
            #    {
            #        "first_name": "Super",
            #        "last_name": "Admin",
            #        "email": settings.superadmin_email,
            #        "salt": salt_hex,
            #        "password": pwd_hash,
            #        "created_at": now,
            #        "created_by": None,
            #        "is_active": True,
            #        "role": SUPERADMIN,
            #    },
            # )
            # session.commit()

            stmt = text(load_sql("users/insert_user_with_id.sql"))
            session.execute(
                stmt,
                {
                    "id": 1,
                    "first_name": "Super",
                    "last_name": "Admin",
                    "email": settings.superadmin_email,
                    "salt": salt_hex,
                    "password": pwd_hash,
                    "created_at": now,
                    "created_by": 1,
                    "updated_at": now,
                    "updated_by": 1,
                    "role": SUPERADMIN,
                },
            )
            session.commit()
            new_row = (
                session.execute(
                    text(
                        f"SELECT {user_constants.COL_ID} "
                        f"FROM {user_constants.TABLE_USERS} "
                        f"WHERE {user_constants.COL_EMAIL} = :email"
                    ),
                    {"email": settings.superadmin_email},
                )
                .mappings()
                .first()
            )
            if not new_row:
                raise AppError(500, "Superadmin created but not found")
            super_id = new_row[user_constants.COL_ID]

        token = create_access_token(
            {"sub": settings.superadmin_email, "role": SUPERADMIN}, expires_delta=None
        )

        stmt2 = text(load_sql("users/update_user_token.sql"))
        session.execute(stmt2, {"token": token, "id": super_id})
        session.commit()

        logger.info("Superadmin token generated & stored")
        return TokenResponse(access_token=token)

    except SQLAlchemyError as e:
        session.rollback()
        logger.exception("Error in create_superadmin")
        raise
    except JWTError as e:
        session.rollback()
        logger.error(f"JWT generation failed: {e}")
        raise AppError(500, "Token generation failed")
