from typing import Generator, Tuple

from sqlalchemy.orm import Session
from src.database.core import SessionLocal
from src.app.config import settings


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_sumsub_creds() -> Tuple[str, str]:
    token = settings.sumsub_app_token
    secret = settings.sumsub_secret
    if not token or not secret:
        raise RuntimeError("SUMSUB_APP_TOKEN and SUMSUB_SECRET must be set in .env")
    return token, secret
