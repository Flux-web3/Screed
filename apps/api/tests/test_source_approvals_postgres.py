"""The live sources this code really approves, and that approval alone runs nothing."""

from __future__ import annotations

import httpx
import pytest
from conftest import SHIPPED_APPROVALS, SHIPPED_OPEN_PERMISSIONS, SHIPPED_OWNER_BOARDS
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from screed_api.config import EmployerBoard, Settings
from screed_api.ingestion import approvals
from screed_api.ingestion.approvals import authorization_for, may_run
from screed_api.ingestion.connectors import build_default_registry
from screed_api.ingestion.connectors.jobicy import jobicy_connectors
from screed_api.ingestion.contracts import AuthorizationStatus
from screed_api.ingestion.pipeline import IngestionPipeline
from screed_api.ingestion.registry import SourceNotRunnable, sync_registered_sources
from screed_api.models import Job, Source


@pytest.fixture
def shipped(monkeypatch: pytest.MonkeyPatch, no_source_approvals: None) -> Settings:
    monkeypatch.setattr(approvals, "APPROVED_SOURCES", SHIPPED_APPROVALS)
    for family, boards in SHIPPED_OWNER_BOARDS.items():
        monkeypatch.setitem(approvals.OWNER_BOARDS, family, boards)
    return Settings(
        _env_file=None,
        environment="test",
        ingestion_greenhouse_boards=[EmployerBoard(token="examplecorp", company="Example Corp")],
        ingestion_lever_sites=[EmployerBoard(token="acme", company="Acme")],
        adzuna_countries=["za"],
        adzuna_app_id="id",
        adzuna_app_key="key",
    )


def test_only_reviewed_sources_are_approved(shipped: Settings) -> None:
    reviewed = [
        "himalayas",
        "jobicy",
        "jobsly",
        "nycjobs",
        "platsbanken",
        "pythonorg",
        "realworkfromanywhere",
        "remotefirstjobs",
        "teachingvacancies",
        "usajobs",
        "web3career",
    ]
    # Search results only, on the owner's decision of 2026-12-25 (D-140).
    decided = [
        "ashby-idinsight",
        "ashby-lemfi",
        "ashby-livekit",
        "ashby-m-kopa",
        "ashby-oyster",
        "ashby-ozow",
        "ashby-supabase",
        "ashby-taptapsend",
        "authenticjobs",
        "bamboohr-africapractice",
        "bamboohr-busara",
        "bamboohr-cellulant",
        "bamboohr-chowdeck",
        "bamboohr-duplo",
        "bamboohr-flutterwavego",
        "bamboohr-raenest",
        "bamboohr-yellowcard",
        "breezy-busha",
        "breezy-cowrywise",
        "cryptojobslist",
        "greenhouse-beaconpowerservices",
        "greenhouse-binance",
        "greenhouse-canonical",
        "greenhouse-cloudflare",
        "greenhouse-consensys",
        "greenhouse-datadog",
        "greenhouse-educate",
        "greenhouse-elastic",
        "greenhouse-flyzipline",
        "greenhouse-gitlab",
        "greenhouse-givedirectly",
        "greenhouse-grafanalabs",
        "greenhouse-jumia",
        "greenhouse-luno",
        "greenhouse-mongodb",
        "greenhouse-moniepoint",
        "greenhouse-monzo",
        "greenhouse-mozilla",
        "greenhouse-okx",
        "greenhouse-oneacrefund",
        "greenhouse-payoneer",
        "greenhouse-ripple",
        "greenhouse-stripe",
        "greenhouse-teachforall",
        "greenhouse-thunes",
        "greenhouse-wikimedia",
        "hotnigerianjobs",
        "jobzilla",
        "myjobmag-ng",
        "myjobnigeria",
        "nelex",
        "pinpoint-sunking",
        "remoteok",
        "smartrecruiters-huskpowersystems",
        "weworkremotely",
        "workable-kuda",
    ]
    assert sorted(approvals.OWNER_DECISIONS) == decided
    assert set(SHIPPED_OPEN_PERMISSIONS) == {
        "devitjobs-ch",
        "devitjobs-de",
        "devitjobs-uk",
        "devitjobs-us",
        "djangojobs",
        "elixirjobs",
        "euraxess",
        "getonboard",
        "golangprojects",
        "jobweb-gh",
        "jobweb-ke",
        "mycareersfuture",
        "myjobmag-gh",
        "myjobmag-ke",
        "myjobmag-za",
        "naturecareers",
        "nhsjobs",
        "sciencecareers",
        "ugandanjobline",
        "vacancymail",
        "vuejobs",
        "wordpressjobs",
        "workingnomads",
    }
    assert approvals.WITHHELD_SOURCES.keys() == {"myjobnigeria"}
    assert not may_run("myjobnigeria", authorization_for("myjobnigeria"))
    assert may_run("remoteok", authorization_for("remoteok"))
    assert SHIPPED_APPROVALS == frozenset(reviewed + decided) - {"myjobnigeria"}
    registry = build_default_registry(shipped)
    approved = [
        key
        for key in registry.keys()
        if registry.descriptor(key).authorization_status is AuthorizationStatus.APPROVED
    ]
    assert approved == sorted({*reviewed, *decided} - {"myjobnigeria"})


@pytest.mark.postgres
def test_an_approved_source_stays_off_and_sends_nothing_until_enabled(
    shipped: Settings, pg_session_factory: sessionmaker[Session]
) -> None:
    def no_network(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"unexpected request to {request.url}")

    with pg_session_factory() as session, session.begin():
        sync_registered_sources(session, build_default_registry(shipped))
    with pg_session_factory() as session:
        source = session.scalar(select(Source).where(Source.source_key == "jobicy"))
        assert (source.authorization_status, source.is_enabled) == ("approved", False)

    [(_, make)] = jobicy_connectors(shipped, transport=httpx.MockTransport(no_network))
    with pytest.raises(SourceNotRunnable):
        IngestionPipeline(pg_session_factory, shipped).run(make(), trigger="test")
    with pg_session_factory() as session:
        assert session.scalar(select(Job.id).limit(1)) is None
