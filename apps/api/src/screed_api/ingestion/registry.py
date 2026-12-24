"""Connector registration and the source authorization gate.

Authorization status is declared in code (so every approval is a reviewed
change with documentation in ``docs/SOURCES.md``) and mirrored to the
``sources`` row. ``sources.is_enabled`` is the operator's kill switch. A live
source is runnable only when it is approved *and* enabled. ``sync_source``
registers live sources disabled; the worker then switches on, once, those that
``readiness.may_enable`` accepts. After that the switch belongs to the operator.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from screed_api.config import Settings
from screed_api.ingestion.contracts import (
    AuthorizationStatus,
    ConnectorDescriptor,
    SourceConnector,
    SourceKind,
)
from screed_api.models import Source

logger = logging.getLogger("screed.ingestion")

ConnectorFactory = Callable[[], SourceConnector]


class SourceNotRunnable(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class ConnectorRegistry:
    def __init__(self) -> None:
        self._factories: dict[str, ConnectorFactory] = {}
        self._descriptors: dict[str, ConnectorDescriptor] = {}

    def register(self, descriptor: ConnectorDescriptor, factory: ConnectorFactory) -> None:
        if descriptor.source_key in self._factories:
            raise ValueError(f"connector {descriptor.source_key!r} already registered")
        self._factories[descriptor.source_key] = factory
        self._descriptors[descriptor.source_key] = descriptor

    def keys(self) -> list[str]:
        return sorted(self._factories)

    def descriptor(self, source_key: str) -> ConnectorDescriptor:
        try:
            return self._descriptors[source_key]
        except KeyError:
            raise SourceNotRunnable(
                "unknown_source", f"no connector named {source_key!r}"
            ) from None

    def create(self, source_key: str) -> SourceConnector:
        self.descriptor(source_key)
        connector = self._factories[source_key]()
        if connector.descriptor != self._descriptors[source_key]:
            raise ValueError(f"connector {source_key!r} factory returned a different descriptor")
        return connector


def sync_source(session: Session, descriptor: ConnectorDescriptor) -> Source:
    """Insert or refresh the ``sources`` row for a connector (inside caller's tx).

    Identity, kind, authorization and policy follow the code. ``is_enabled`` and
    ``rate_limit_per_minute`` are set only on first registration so operator
    changes (disable, tighter limit) are preserved.
    """
    values = {
        "source_key": descriptor.source_key,
        "display_name": descriptor.display_name,
        "base_url": descriptor.base_url,
        "source_kind": descriptor.kind.value,
        "authorization_status": descriptor.authorization_status.value,
        "policy": descriptor.policy.as_json(),
        "rate_limit_per_minute": descriptor.rate_limit_per_minute,
        "is_enabled": descriptor.kind is SourceKind.FIXTURE,
    }
    statement = pg_insert(Source).values(values)
    statement = statement.on_conflict_do_update(
        index_elements=[Source.source_key],
        set_={
            "display_name": statement.excluded.display_name,
            "base_url": statement.excluded.base_url,
            "source_kind": statement.excluded.source_kind,
            "authorization_status": statement.excluded.authorization_status,
            "policy": statement.excluded.policy,
        },
    )
    session.execute(statement)
    return session.execute(
        select(Source).where(Source.source_key == descriptor.source_key).with_for_update()
    ).scalar_one()


def ensure_runnable(source: Source, descriptor: ConnectorDescriptor, settings: Settings) -> None:
    """Authorization first (the most fundamental gate), then environment, then kill switch."""
    if descriptor.kind is SourceKind.FIXTURE:
        if not settings.fixture_sources_allowed:
            raise SourceNotRunnable(
                "fixture_not_allowed",
                "fixture sources are synthetic and are not allowed in this environment",
            )
    elif descriptor.authorization_status is not AuthorizationStatus.APPROVED:
        raise SourceNotRunnable(
            "source_not_approved",
            f"source {source.source_key!r} is {descriptor.authorization_status.value}; "
            "live ingestion requires an approved source review",
        )
    if not descriptor.credentials_configured:
        raise SourceNotRunnable(
            "credentials_missing",
            f"source {source.source_key!r} needs credentials that are not configured",
        )
    if not source.is_enabled:
        raise SourceNotRunnable("source_disabled", f"source {source.source_key!r} is disabled")


def not_runnable_reason(
    source: Source, descriptor: ConnectorDescriptor | None, settings: Settings
) -> str | None:
    """Why a registered source would not run now (``None`` when it would)."""
    if descriptor is None:
        return "not_registered"
    try:
        ensure_runnable(source, descriptor, settings)
    except SourceNotRunnable as error:
        return error.code
    return None


def enable_once(source: Source, now: datetime) -> bool:
    """Switch on a source nobody has decided about yet; returns whether it did.

    A recorded change or reason means an operator, or a database restore, has
    already decided, and that decision stands."""
    if source.is_enabled or source.enabled_changed_at or source.disabled_reason:
        return False
    source.is_enabled = True
    source.enabled_changed_at = source.updated_at = now
    logger.info("source enabled automatically", extra={"source_key": source.source_key})
    return True


def sync_registered_sources(
    session: Session,
    registry: ConnectorRegistry,
    *,
    may_enable: Callable[[ConnectorDescriptor], bool] = lambda descriptor: False,
    now: datetime | None = None,
) -> int:
    """Register every connector's ``sources`` row so operators see sources (and
    their authorization state) before they ever run, and switch on, once, those
    that ``may_enable`` accepts."""
    for key in registry.keys():
        descriptor = registry.descriptor(key)
        source = sync_source(session, descriptor)
        if may_enable(descriptor):
            enable_once(source, now or datetime.now(UTC))
    return len(registry.keys())
