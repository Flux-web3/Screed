"""Lazy and bounded SQLAlchemy engine/session management."""

from collections.abc import Generator
from threading import Lock
from typing import Any

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import Session, sessionmaker

from screed_api.config import get_settings

_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None
_engine_lock = Lock()


def normalize_postgres_url(url: str) -> str:
    """Normalize common PostgreSQL URLs to the psycopg 3 SQLAlchemy dialect."""
    if url.startswith("postgres://"):
        return url.replace("postgres://", "postgresql+psycopg://", 1)
    if url.startswith("postgresql://"):
        return url.replace("postgresql://", "postgresql+psycopg://", 1)
    return url


def build_engine(url: str, **overrides: Any) -> Engine:
    """Build an engine without connecting; PostgreSQL pool defaults are conservative.

    SQLite is supported for isolated unit tests only. Runtime configuration should
    use PostgreSQL. No pre-ping or application keepalive is configured because
    either would create avoidable database activity.
    """
    normalized_url = normalize_postgres_url(url)
    parsed_url = make_url(normalized_url)
    options: dict[str, Any] = {"pool_pre_ping": False, "future": True}

    if parsed_url.get_backend_name() == "postgresql":
        options.update(
            pool_size=2,
            max_overflow=0,
            pool_timeout=10,
            pool_recycle=300,
            connect_args={"prepare_threshold": None},
        )

    options.update(overrides)
    return create_engine(normalized_url, **options)


def get_engine() -> Engine:
    """Create the runtime engine only when a database-dependent operation occurs."""
    global _engine, _session_factory

    if _engine is None:
        with _engine_lock:
            if _engine is None:
                settings = get_settings()
                _engine = build_engine(settings.runtime_database_url)
                _session_factory = sessionmaker(
                    bind=_engine,
                    class_=Session,
                    autoflush=False,
                    expire_on_commit=False,
                )
    return _engine


def get_session_factory() -> sessionmaker[Session]:
    """Return the lazily initialized session factory."""
    get_engine()
    assert _session_factory is not None
    return _session_factory


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency that scopes a synchronous session to one request."""
    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()


def dispose_engine() -> None:
    """Dispose pooled connections and reset globals (used by tests/shutdown tools)."""
    global _engine, _session_factory
    with _engine_lock:
        if _engine is not None:
            _engine.dispose()
        _engine = None
        _session_factory = None
