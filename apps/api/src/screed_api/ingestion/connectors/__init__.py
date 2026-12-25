"""Connector implementations and the default registry."""

from __future__ import annotations

from screed_api.config import Settings, get_settings
from screed_api.ingestion.connectors.adzuna import adzuna_connectors
from screed_api.ingestion.connectors.african_boards import african_board_connectors
from screed_api.ingestion.connectors.employer_boards import employer_board_connectors
from screed_api.ingestion.connectors.employer_feeds import employer_feed_connectors
from screed_api.ingestion.connectors.feed_boards import feed_board_connectors
from screed_api.ingestion.connectors.fixture import default_fixture_connectors
from screed_api.ingestion.connectors.greenhouse import greenhouse_connectors
from screed_api.ingestion.connectors.jobicy import jobicy_connectors
from screed_api.ingestion.connectors.lever import lever_connectors
from screed_api.ingestion.connectors.national_boards import national_board_connectors
from screed_api.ingestion.connectors.open_boards import open_board_connectors
from screed_api.ingestion.connectors.remote_boards import remote_board_connectors
from screed_api.ingestion.connectors.weworkremotely import weworkremotely_connectors
from screed_api.ingestion.registry import ConnectorRegistry


def build_default_registry(settings: Settings | None = None) -> ConnectorRegistry:
    """Registry of all connectors shipped with SCREED.

    Synthetic fixture connectors, plus live connectors (Batch 6) for the
    employer boards, countries and regions configured in settings. Every live
    source is registered pending review unless approved in
    ``ingestion/approvals.py``, and disabled until an operator enables it; see
    docs/SOURCES.md.
    """
    settings = settings or get_settings()
    registry = ConnectorRegistry()
    for descriptor, factory in (
        default_fixture_connectors()
        + greenhouse_connectors(settings)
        + lever_connectors(settings)
        + adzuna_connectors(settings)
        + jobicy_connectors(settings)
        + remote_board_connectors(settings)
        + weworkremotely_connectors(settings)
        + open_board_connectors(settings)
        + african_board_connectors(settings)
        + feed_board_connectors(settings)
        + national_board_connectors(settings)
        + employer_board_connectors(settings)
        + employer_feed_connectors(settings)
    ):
        registry.register(descriptor, factory)
    return registry
