import os

from dotenv import load_dotenv
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL")
if not DATABASE_URL:
    raise ValueError("DATABASE_URL environment variable is not set")

DB_POOL_SIZE = int(os.getenv("DB_POOL_SIZE", 10))
DB_MAX_OVERFLOW = int(os.getenv("DB_MAX_OVERFLOW", 20))
DB_POOL_RECYCLE = int(os.getenv("DB_POOL_RECYCLE", 3600))
DB_POOL_TIMEOUT = int(os.getenv("DB_POOL_TIMEOUT", 30))

async_engine = create_async_engine(
    DATABASE_URL,
    echo=False,
    future=True,
    pool_size=DB_POOL_SIZE,
    max_overflow=DB_MAX_OVERFLOW,
    pool_pre_ping=True,
    pool_recycle=DB_POOL_RECYCLE,
    pool_timeout=DB_POOL_TIMEOUT,
)
SessionLocal = sessionmaker(
    class_=AsyncSession,
    autoflush=False,
    expire_on_commit=False,
    bind=async_engine,
    future=True,
)
_SQL_CACHE = {}

AsyncSessionLocal = SessionLocal


def load_sql(path: str) -> str:
    if path in _SQL_CACHE:
        return _SQL_CACHE[path]

    base = os.path.join(os.path.dirname(__file__), "..", "sql")
    full_path = os.path.join(base, path)

    with open(full_path, encoding="utf-8") as f:
        sql = f.read()

    _SQL_CACHE[path] = sql
    return sql
