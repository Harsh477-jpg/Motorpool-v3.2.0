from datetime import datetime, timezone

from sqlalchemy import create_engine
from sqlalchemy.dialects.mysql import DATETIME
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from sqlalchemy.types import TypeDecorator

from .config import get_settings

# READ COMMITTED: once a reading holds the row lock, it must see what the previous one saved.
engine = create_engine(get_settings().database_url, isolation_level="READ COMMITTED", pool_pre_ping=True, pool_recycle=1800, pool_size=10, max_overflow=20)
SessionLocal = sessionmaker(engine, expire_on_commit=False)


class Base(DeclarativeBase):
    __table_args__ = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}


class UTCDateTime(TypeDecorator):
    """MySQL DATETIME has no time zone, so store UTC and hand back aware values."""

    impl = DATETIME(fsp=3)
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("naive datetime passed to the database")
        value = value.astimezone(timezone.utc).replace(tzinfo=None)
        # Match the column's millisecond precision so stored and in-memory values compare equal.
        return value.replace(microsecond=value.microsecond // 1000 * 1000)

    def process_result_value(self, value, dialect):
        return None if value is None else value.replace(tzinfo=timezone.utc)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def get_db():
    with SessionLocal() as session:
        yield session
