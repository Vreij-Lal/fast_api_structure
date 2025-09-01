from typing import AsyncGenerator
from sqlalchemy.ext.asyncio import AsyncSession
from src.database.core import SessionLocal


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    db = SessionLocal()
    try:
        yield db
    except Exception:
        await db.rollback()
        raise
    finally:
        await db.close()
