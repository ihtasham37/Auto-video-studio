"""SQLAlchemy 2.x engine, session management, PRAGMA setup, and schema migration helpers."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from datetime import datetime, timezone
from pathlib import Path

from fastapi import Depends
from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import REPO_ROOT, Settings, get_settings
from app.db.migrations import CURRENT_SCHEMA_VERSION, run_migrations


class Base(DeclarativeBase):
    """Canonical SQLAlchemy 2.x declarative base for DocuStudio_AI."""


_ENGINE_LOCK = threading.RLock()
_ENGINES: dict[str, Engine] = {}
_SESSION_FACTORIES: dict[str, sessionmaker[Session]] = {}


def resolve_database_url(raw_url: str) -> str:
    """Resolve relative SQLite paths against the monorepo root and ensure parent dirs exist."""
    cleaned = raw_url.strip()
    if cleaned.startswith("sqlite:///") and not cleaned.startswith("sqlite:///:memory:"):
        raw_path = cleaned.removeprefix("sqlite:///")
        path_obj = Path(raw_path)
        if not path_obj.is_absolute():
            path_obj = (REPO_ROOT / path_obj).resolve()
        path_obj.parent.mkdir(parents=True, exist_ok=True)
        return f"sqlite:///{path_obj}"
    return cleaned


def _attach_sqlite_pragmas(engine: Engine, is_memory: bool) -> None:
    @event.listens_for(engine, "connect")
    def _set_sqlite_pragma(dbapi_connection, _connection_record) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        if not is_memory:
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.close()


def get_engine(database_url: str) -> Engine:
    resolved_url = resolve_database_url(database_url)
    with _ENGINE_LOCK:
        engine = _ENGINES.get(resolved_url)
        if engine is None:
            is_sqlite = resolved_url.startswith("sqlite:")
            is_memory = ":memory:" in resolved_url
            connect_args = {"check_same_thread": False} if is_sqlite else {}
            engine = create_engine(
                resolved_url,
                connect_args=connect_args,
                pool_pre_ping=True,
                future=True,
            )
            if is_sqlite:
                _attach_sqlite_pragmas(engine, is_memory=is_memory)
            _ENGINES[resolved_url] = engine
        return engine


def get_session_factory(database_url: str) -> sessionmaker[Session]:
    resolved_url = resolve_database_url(database_url)
    with _ENGINE_LOCK:
        factory = _SESSION_FACTORIES.get(resolved_url)
        if factory is None:
            engine = get_engine(resolved_url)
            factory = sessionmaker(
                bind=engine,
                autoflush=False,
                autocommit=False,
                expire_on_commit=False,
                class_=Session,
            )
            _SESSION_FACTORIES[resolved_url] = factory
        return factory


def init_database(database_url: str) -> None:
    """Run ordered schema migrations idempotently and ensure SQLite tables exist."""
    import app.db.models  # noqa: F401  # Ensure all ORM models are registered on Base.metadata

    engine = get_engine(database_url)
    run_migrations(engine)


def dispose_database_engines() -> None:
    """Close cached SQLAlchemy engines (useful on shutdown and isolated test cleanup)."""
    with _ENGINE_LOCK:
        for engine in _ENGINES.values():
            engine.dispose()
        _ENGINES.clear()
        _SESSION_FACTORIES.clear()


def get_db(settings: Settings = Depends(get_settings)) -> Iterator[Session]:
    """FastAPI dependency yielding a SQLAlchemy session."""
    factory = get_session_factory(settings.database_url)
    session = factory()
    try:
        yield session
    finally:
        session.close()
