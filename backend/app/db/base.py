"""Engine and session factory — the only place DATABASE_URL is used.

Neon/Postgres in production, SQLite for local dev and tests; models
stay Postgres-compatible either way (architecture doc decision #16).
"""

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import StaticPool


class Base(DeclarativeBase):
    """Declarative base for every ORM model."""


def normalize_database_url(url: str) -> str:
    """Accept Neon-style URLs; pin the psycopg driver explicitly."""
    if url.startswith("postgres://"):
        return "postgresql+psycopg://" + url.removeprefix("postgres://")
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url.removeprefix("postgresql://")
    return url


def make_engine(database_url: str) -> Engine:
    """Create an engine; in-memory SQLite shares one connection."""
    url = normalize_database_url(database_url)
    if url in ("sqlite://", "sqlite:///:memory:"):
        return create_engine(
            url,
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
    connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
    return create_engine(url, pool_pre_ping=True, connect_args=connect_args)


def make_session_factory(database_url: str) -> sessionmaker[Session]:
    """Session factory bound to a fresh engine for ``database_url``."""
    return sessionmaker(bind=make_engine(database_url), expire_on_commit=False)


@contextmanager
def session_scope(factory: sessionmaker[Session]) -> Iterator[Session]:
    """One transaction: commit on success, roll back on failure."""
    session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
