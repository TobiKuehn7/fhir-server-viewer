from __future__ import annotations

import time
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from typing import Iterator

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

from .settings import get_settings


@lru_cache(maxsize=4)
def _engine_for(path: str) -> Engine:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(f"sqlite:///{p}", connect_args={"timeout": 15}, future=True)

    @event.listens_for(engine, "connect")
    def _set_pragmas(dbapi_connection, _record):  # type: ignore[no-untyped-def]
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA busy_timeout=15000")
        cursor.close()

    return engine


def get_engine() -> Engine:
    return _engine_for(get_settings().db_path)


@lru_cache(maxsize=4)
def _session_factory(path: str) -> sessionmaker[Session]:
    return sessionmaker(bind=_engine_for(path), expire_on_commit=False, autoflush=False)


def SessionLocal() -> Session:
    return _session_factory(get_settings().db_path)()


@contextmanager
def session_scope() -> Iterator[Session]:
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


def commit_with_retry(session: Session, attempts: int = 5) -> None:
    for attempt in range(attempts):
        try:
            session.commit()
            return
        except OperationalError as exc:
            session.rollback()
            if "locked" not in str(exc).lower() or attempt == attempts - 1:
                raise
            time.sleep(0.2 * (2**attempt))
