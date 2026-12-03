"""
Database connection.

Usage:
    with get_db() as db:
        db.add(...)
    # committed on success, rolled back on error, always closed
"""

from contextlib import contextmanager
from datetime import datetime, timezone

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, sessionmaker, Session

from config.settings import DATABASE_URL


class Base(DeclarativeBase):
    """Base class for all database tables."""


def create_db_engine(database_url: str = DATABASE_URL):
    """
    Create a database engine. pool_pre_ping replaces connections
    that the database closed (e.g. after a restart), and a connect
    timeout makes an unreachable database fail fast instead of hanging.
    """

    connect_args = {}

    if database_url.startswith("postgresql"):
        connect_args["connect_timeout"] = 10

    engine = create_engine(database_url, pool_pre_ping=True, connect_args=connect_args)

    # SQLite (used by the tests) ignores foreign keys unless asked, so
    # enforce them to behave like PostgreSQL.
    if database_url.startswith("sqlite"):
        @event.listens_for(engine, "connect")
        def enable_foreign_keys(connection, _record):
            connection.execute("PRAGMA foreign_keys=ON")

    return engine


engine = create_db_engine()

SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def configure_database(database_url: str):
    """Point the application at another database (used by tests)."""

    global engine

    engine = create_db_engine(database_url)
    SessionLocal.configure(bind=engine)

    return engine


@contextmanager
def get_db() -> Session:
    """Provide a database session that commits on success."""

    db = SessionLocal()

    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def utc_now() -> datetime:
    """Current time in UTC (all stored times are UTC)."""

    return datetime.now(timezone.utc)


def as_utc(value: datetime | None) -> datetime | None:
    """
    Return a timezone-aware UTC datetime. Some databases return
    naive datetimes, which cannot be compared with utc_now().
    """

    if value is None or value.tzinfo is not None:
        return value

    return value.replace(tzinfo=timezone.utc)
