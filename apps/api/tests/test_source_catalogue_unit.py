"""The source catalogue is honest about the code, and its document is current."""

from __future__ import annotations

from pathlib import Path

import pytest
from conftest import SHIPPED_APPROVALS, SHIPPED_OPEN_PERMISSIONS

from screed_api.config import EmployerBoard, Settings
from screed_api.ingestion import approvals, source_catalogue
from screed_api.ingestion.connectors import build_default_registry
from screed_api.ingestion.connectors.feed_boards import BOARDS
from screed_api.ingestion.contracts import SourceKind
from screed_api.ingestion.readiness import PROVIDERS
from screed_api.ingestion.source_catalogue import (
    CATALOGUE,
    Group,
    Permission,
    Stage,
    approved_in_code,
    current_stage,
    group,
    markdown,
)

DOCUMENT = Path(__file__).parents[3] / "docs" / "SOURCE_INVENTORY.md"
FAMILIES = {entry.family: entry for entry in CATALOGUE if entry.family}


@pytest.fixture
def shipped(monkeypatch: pytest.MonkeyPatch, no_source_approvals: None) -> None:
    monkeypatch.setattr(approvals, "APPROVED_SOURCES", SHIPPED_APPROVALS)
    monkeypatch.setattr(source_catalogue, "APPROVED_SOURCES", SHIPPED_APPROVALS)
    monkeypatch.setattr(source_catalogue, "OPEN_PERMISSIONS", SHIPPED_OPEN_PERMISSIONS)


def test_every_source_is_listed_once_with_the_facts_the_owner_asked_for() -> None:
    assert len({entry.key for entry in CATALOGUE}) == len(CATALOGUE)
    for entry in CATALOGUE:
        assert entry.url.startswith("https://"), entry.key
        for value in (entry.coverage, entry.access, entry.finding, entry.cost, entry.alternative):
            assert value.strip(), entry.key


def test_every_connector_is_in_the_catalogue() -> None:
    assert set(FAMILIES) == set(PROVIDERS) - {"fixture"}


def test_only_permitted_sources_are_approved(shipped: None) -> None:
    permitted = {Permission.PERMITTED, Permission.PERMITTED_WITH_KEY}
    approved = [entry for entry in CATALOGUE if approved_in_code(entry)]
    assert approved
    assert all(e.permission in permitted and e.stage is Stage.TESTED for e in approved)
    # And the other way round: a finished, permitted connector is not left switched off.
    held_back = {board.key for board in BOARDS if board.held_back}
    finished = {e.key for e in CATALOGUE if e.permission in permitted and e.family} - held_back
    assert finished == {e.key for e in approved}


def test_employer_boards_need_a_reviewed_approval_each(shipped: None) -> None:
    boards = [EmployerBoard(token="examplecorp", company="Example Corp")]
    lists = {
        name: boards
        for name in Settings.model_fields
        if name.startswith("ingestion_") and name.endswith(("_boards", "_sites"))
    }
    registry = build_default_registry(Settings(_env_file=None, environment="test", **lists))
    employers = [k for k in registry.keys() if k.endswith("-examplecorp")]
    assert len(employers) == len(lists)
    for key in employers:
        descriptor = registry.descriptor(key)
        assert descriptor.kind is SourceKind.LIVE
        assert descriptor.authorization_status.value == "pending_review"


def test_stages_seven_and_eight_need_a_deployment() -> None:
    jobicy, moledao = FAMILIES["jobicy"], next(e for e in CATALOGUE if e.key == "moledao")
    assert current_stage(jobicy, enabled=False, verified=True) is Stage.TESTED
    assert current_stage(jobicy, enabled=True, verified=False) is Stage.ENABLED
    assert current_stage(jobicy, enabled=True, verified=True) is Stage.PRODUCTION_VERIFIED
    assert current_stage(moledao, enabled=True, verified=True) is moledao.stage


def test_the_inventory_document_matches_the_code(shipped: None) -> None:
    assert DOCUMENT.read_text(encoding="utf-8") == markdown(), (
        "run: python -m screed_api.ingestion.source_catalogue > ../../docs/SOURCE_INVENTORY.md"
    )


def test_the_roadmap_never_calls_an_open_question_ready(shipped: None) -> None:
    ready = {e.key for e in CATALOGUE if group(e) is Group.READY}
    assert ready == {e.key for e in CATALOGUE if approved_in_code(e)}
    for entry in CATALOGUE:
        if entry.permission in (Permission.PAID, Permission.PROHIBITED):
            assert group(entry) in (Group.PAID, Group.UNSUITABLE), entry.key
    # No connector exists for a publisher that forbids the use.
    assert not [e.key for e in CATALOGUE if e.permission is Permission.PROHIBITED and e.family]
