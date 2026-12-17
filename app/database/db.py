from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker, scoped_session

Base = declarative_base()


def make_session_factory(database_url: str):
    """
    SQLite needs check_same_thread=False because Flask's dev server can
    reuse connections across the request thread pool. This is safe for a
    single-user local companion; revisit if/when multi-user or Postgres
    is introduced.
    """
    connect_args = {"check_same_thread": False} if database_url.startswith("sqlite") else {}
    engine = create_engine(database_url, connect_args=connect_args)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    return engine, scoped_session(session_factory)


def init_db(engine) -> None:
    # Import models so they register on Base.metadata before create_all.
    from app.models import db_models  # noqa: F401

    Base.metadata.create_all(bind=engine)
