"""SQLAlchemy engine + session factory driven by ``DATABASE_URL``."""

from __future__ import annotations

import os
from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker


@lru_cache(maxsize=1)
def get_engine(url: str | None = None) -> Engine:
    db_url = url or os.environ["DATABASE_URL"]
    return create_engine(db_url, pool_pre_ping=True, future=True)


def get_session(url: str | None = None) -> Session:
    return sessionmaker(bind=get_engine(url), expire_on_commit=False)()
