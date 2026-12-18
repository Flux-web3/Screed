"""Connector implementations and the default registry."""

from screed_api.ingestion.connectors.fixture import default_fixture_connectors
from screed_api.ingestion.registry import ConnectorRegistry


def build_default_registry() -> ConnectorRegistry:
    """Registry of all connectors shipped with SCREED.

    Only synthetic fixture connectors exist today. No live source has been
    approved; see docs/SOURCES.md for the review process.
    """
    registry = ConnectorRegistry()
    for descriptor, factory in default_fixture_connectors():
        registry.register(descriptor, factory)
    return registry
