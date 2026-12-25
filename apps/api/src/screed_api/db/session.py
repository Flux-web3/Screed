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
    use PostgreSQL.

    Connection recovery (G-6): ``pool_pre_ping`` tests a pooled connection only
    when it is checked out for a request, never on a timer, so it adds no
    activity while idle and does not keep a scale-to-zero database (Neon) awake.
    It replaces a connection that the server closed (compute suspended, PgBouncer
    restart, network reset) before the request uses it. ``pool_recycle`` (300 s,
    Neon's suspend delay) retires idle connections, and ``connect_timeout``
    bounds a cold start or an unreachable host instead of hanging the request.
    No application keepalive is configured.
    """
    normalized_url = normalize_postgres_url(url)
    parsed_url = make_url(normalized_url)
    # hide_parameters: a database error must not copy stored text (adverts, users'
    # data) into the logs; the worker's logs are public.
    options: dict[str, Any] = {"pool_pre_ping": True, "future": True, "hide_parameters": True}

    if parsed_url.get_backend_name() == "postgresql":
        options.update(
            pool_size=2,
            max_overflow=0,
            pool_timeout=10,
            pool_recycle=300,
            connect_args={"prepare_threshold": None, "connect_timeout": 15},
        )

    options.update(overrides)
    return create_engine(normalized_url, **options)


def get_engine(*, connections: int | None = None) -> Engine:
    """Create the runtime engine only when a database-dependent operation occurs.

    ``connections`` sets the pool size when this call creates the engine."""
    global _engine, _session_factory

    if _engine is None:
        with _engine_lock:
            if _engine is None:
                settings = get_settings()
                pool = {"pool_size": connections} if connections else {}
                _engine = build_engine(settings.runtime_database_url, **pool)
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
