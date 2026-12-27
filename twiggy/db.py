"""Database connection and base class for tables."""

from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import DeclarativeBase, Session

from twiggy.config import settings


class Base(DeclarativeBase):
    pass


@lru_cache
def engine() -> Engine:
    url = settings().database_url
    if not url:
        raise RuntimeError("DATABASE_URL is not set. For local work, run: python dev.py")
    # Neon and most hosts give postgres:// or postgresql:// URLs; SQLAlchemy needs the driver name.
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            url = "postgresql+psycopg://" + url[len(prefix):]
    # prepare_threshold=None: prepared statements break behind Neon's connection pooler.
    return create_engine(url, pool_pre_ping=True, pool_size=5, max_overflow=5,
                         connect_args={"prepare_threshold": None})


@contextmanager
def transaction() -> Iterator[Session]:
    """One unit of work: everything inside is saved together, or not at all."""
    with Session(engine(), expire_on_commit=False) as session, session.begin():
        yield session
