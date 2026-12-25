"""The further job boards and employer feeds in the real pipeline: off until an operator
switches them on, never without permission or key, no contact details stored, one
failure never stops another. No network."""

from __future__ import annotations

import random
import re
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session, sessionmaker
from support import FakeClock
from test_employer_feeds_unit import PINPOINT
from test_job_boards_unit import KEYS, hnj, myjobmag, rfj, rfj_job
from test_search_api_postgres import make_client
from test_source_network_postgres import (
    HEADERS,
    NOW,
    add_source,
    settings,
    shipped,  # noqa: F401 - fixture
    sources,
    write,
)

from screed_api.config import EmployerBoard
from screed_api.ingestion import approvals
from screed_api.ingestion.approvals import EmployerAuthorization
from screed_api.ingestion.connectors.african_boards import african_board_connectors
from screed_api.ingestion.connectors.employer_feeds import employer_feed_connectors
from screed_api.ingestion.connectors.open_boards import open_board_connectors
from screed_api.ingestion.connectors.remote_boards import remote_board_connectors
from screed_api.ingestion.persistence import SourceContext
from screed_api.ingestion.pipeline import IngestionPipeline
from screed_api.ingestion.registry import ConnectorRegistry
from screed_api.ingestion.resilience import Clock
from screed_api.models import Job, JobSource, ScheduledTask, Source
from screed_api.worker.runner import Worker

pytestmark = pytest.mark.postgres

LEAK = "Mail jane.zqleak@example.com or ring +234 803 555 0199."
RWFA_FEED = f"""<rss><channel><item><title>Writer at Example Corp</title>
<author>Example Corp</author><description>Write. {LEAK}</description><guid>w1</guid>
<link>https://www.realworkfromanywhere.com/jobs/w1</link>
<pubDate>Wed, 23 Dec 2026 10:00:00 GMT</pubDate></item></channel></rss>"""
PINPOINT_BOARD = EmployerBoard(token="examplecorp", company="Example Corp")


class Network:
    """All boards behind one fake network; ``broken`` hosts answer 500."""

    def __init__(self, factory: sessionmaker[Session], **values: Any) -> None:
        self.factory, self.now = factory, NOW
        self.asked: set[str] = set()
        self.broken: set[str] = set()
        self.jobs = [rfj_job(description=f"Help. {LEAK}", locations=["Nigeria"])]
        self.postings = [{**PINPOINT, "description": LEAK}]
        config = settings(**values)
        transport = httpx.MockTransport(self.answer)
        registry = ConnectorRegistry()
        for descriptor, make in (
            remote_board_connectors(config, transport=transport)
            + open_board_connectors(config, transport=transport)
            + african_board_connectors(config, transport=transport)
            + employer_feed_connectors(config, transport=transport)
        ):
            registry.register(descriptor, make)
        clock = FakeClock()
        self.worker = Worker(
            factory,
            config,
            registry,
            now=lambda: self.now,
            pipeline_factory=lambda: IngestionPipeline(
                factory,
                config,
                clock=Clock(clock.monotonic, clock.sleep),
                rng=random.Random(1),
                now=lambda: self.now,
            ),
        )
        self.worker.start()

    def answer(self, request: httpx.Request) -> httpx.Response:
        host = request.url.host
        self.asked.add(host)
        if host in self.broken:
            return httpx.Response(500)
        if host == "remotefirstjobs.com":
            first = request.url.params.get("query") == ""
            return httpx.Response(200, json=rfj(*(self.jobs if first else [])))
        if host == "www.realworkfromanywhere.com":
            return httpx.Response(200, text=RWFA_FEED)
        if host.endswith("pinpointhq.com"):
            return httpx.Response(200, json={"data": self.postings})
        if "myjobmag" in host:
            return httpx.Response(200, text=myjobmag())
        return httpx.Response(200, text=hnj("Clerk at Example Bank"))

    def switch(self, key: str, enabled: bool) -> int:
        body = {"enabled": enabled} | ({} if enabled else {"reason": "test"})
        client = make_client(self.factory)
        return client.post(
            f"/v1/admin/sources/{key}/status", headers=HEADERS, json=body
        ).status_code

    def run(self) -> dict[str, str]:
        return {
            r["task_key"].removeprefix("ingest:"): r["status"]
            for r in self.worker.run_due().ran
            if r["task_key"].startswith("ingest:") and r["status"] != "skipped"
        }


@pytest.fixture
def network(shipped: None, pg_session_factory: sessionmaker[Session]) -> Network:  # noqa: F811
    return Network(pg_session_factory)


def test_a_source_switched_on_is_due_at_once(network: Network) -> None:
    """At the moment of the press, whatever its task was waiting for."""
    key = "remotefirstjobs"
    network.now = datetime.now(UTC)

    def due() -> datetime:
        with network.factory() as session:
            return session.scalar(
                select(ScheduledTask.next_run_at).where(ScheduledTask.task_key == f"ingest:{key}")
            )

    def wait(**limits: Any) -> datetime:
        later = datetime.now(UTC) + timedelta(hours=20)
        with network.factory() as session, session.begin():
            session.execute(
                update(ScheduledTask)
                .where(ScheduledTask.task_key == f"ingest:{key}")
                .values(next_run_at=later)
            )
            session.execute(update(Source).where(Source.source_key == key).values(**limits))
        return later

    assert network.switch(key, True) == 200  # no task yet: the worker's next start adds it
    network.worker.start()
    assert due() <= datetime.now(UTC)
    later = wait(is_enabled=True)
    assert network.switch(key, True) == 200 and due() == later  # it was on already
    assert network.switch(key, False) == 200 and due() == later
    assert network.switch(key, True) == 200 and due() <= datetime.now(UTC)
    # A wait the provider asked for still counts.
    not_before = datetime.now(UTC) + timedelta(hours=3)
    wait(is_enabled=False, sync_state={"not_before": not_before.isoformat()})
    assert network.switch(key, True) == 200 and due() == not_before


def test_a_release_starts_none_of_them(
    shipped: None,  # noqa: F811
    pg_session_factory: sessionmaker[Session],
) -> None:
    """Not even with the free keys configured, in production."""
    network = Network(pg_session_factory, **KEYS)
    assert network.run() == {}
    network.worker.start()
    network.now += timedelta(days=1)
    assert network.run() == {} and network.asked == set()
    assert not any(s.is_enabled for s in sources(network.factory).values())


def test_a_source_without_permission_never_reaches_its_publisher(network: Network) -> None:
    for key in ("myjobmag-ke", "djangojobs"):
        network.switch(key, True)
    with network.factory() as session, session.begin():  # even if the switch were forced
        session.execute(update(Source).values(is_enabled=True))
    network.run()
    asked = network.asked & {"www.myjobmag.co.ke", "www.myjobmagghana.com", "djangojobs.net"}
    assert asked == set()
    with network.factory() as session:
        pending = select(func.count()).select_from(JobSource).join(Source)
        assert session.scalar(pending.where(Source.authorization_status != "approved")) == 0


def test_a_source_without_its_key_is_not_asked(network: Network) -> None:
    for key in ("web3career", "usajobs"):
        network.switch(key, True)
    assert network.run() == {}
    assert network.asked == set()


def test_one_failure_never_stops_another_and_nothing_is_imported_twice(network: Network) -> None:
    for key in ("remotefirstjobs", "realworkfromanywhere"):
        assert network.switch(key, True) == 200
    network.broken = {"remotefirstjobs.com"}
    assert network.run() == {"remotefirstjobs": "failed", "realworkfromanywhere": "succeeded"}
    network.broken = set()
    for _ in range(2):
        network.now += timedelta(hours=7)
        assert set(network.run().values()) == {"succeeded"}
    with network.factory() as session:
        assert session.scalar(select(func.count()).select_from(JobSource)) == 2
        assert session.scalar(select(func.count()).select_from(Job)) == 2


def test_contact_details_are_never_stored(network: Network) -> None:
    for key in ("remotefirstjobs", "realworkfromanywhere"):
        network.switch(key, True)
    network.run()
    with network.factory() as session:
        for table in ("jobs", "job_sources", "source_runs"):
            rows = session.scalars(text(f"SELECT t::text FROM {table} t")).all()
            assert rows, table
            assert not [r for r in rows if re.search(r"zqleak|803 555", r)], table


def test_a_job_that_leaves_a_partial_feed_is_not_declared_closed(network: Network) -> None:
    network.switch("remotefirstjobs", True)
    network.run()
    network.jobs = []
    for _ in range(5):
        network.now += timedelta(days=7)
        network.run()
        network.worker.run_due()
    with network.factory() as session:
        assert session.scalar(select(Job.status)) == "possibly_stale"  # out of the search


def test_an_employers_feed_runs_only_with_its_agreement_and_closes_what_it_drops(
    shipped: None,  # noqa: F811
    pg_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    network = Network(pg_session_factory, ingestion_pinpoint_boards=[PINPOINT_BOARD])
    network.switch("pinpoint-examplecorp", True)
    assert network.run() == {} and network.asked == set()

    agreement = EmployerAuthorization(
        family="pinpoint", board=PINPOINT_BOARD, given_on=NOW.date(), evidence="Test"
    )
    monkeypatch.setattr(approvals, "EMPLOYER_AUTHORIZATIONS", (agreement,))
    monkeypatch.setattr(
        "screed_api.ingestion.approvals.datetime",
        type("Today", (), {"now": staticmethod(lambda tz=None: NOW)}),
    )
    network = Network(pg_session_factory)
    assert network.run() == {}  # an agreement alone starts nothing
    assert network.switch("pinpoint-examplecorp", True) == 200
    network.now += timedelta(hours=7)
    assert network.run() == {"pinpoint-examplecorp": "succeeded"}
    network.postings = []
    for _ in range(5):
        network.now += timedelta(days=7)
        network.run()
        network.worker.run_due()
    with network.factory() as session:
        assert session.scalar(select(Job.status)) == "closed"  # its feed is the whole list


# --- the operator's catalogue and postings that come back -----------------------------------


def test_catalogue_joins_research_with_what_was_imported(
    shipped: None,  # noqa: F811
    pg_session_factory: sessionmaker[Session],
) -> None:
    client = make_client(pg_session_factory)
    url = "/v1/admin/sources/catalogue"
    assert client.get(url).status_code == 401
    network = Network(pg_session_factory)
    with pg_session_factory() as session, session.begin():
        source = session.scalar(select(Source).where(Source.source_key == "himalayas"))
        write(
            session,
            SourceContext(source.id, True, False),
            NOW,
            original_url="https://himalayas.app/companies/example/jobs/1",
        )
    before = {row["key"]: row for row in client.get(url, headers=HEADERS).json()["items"]}
    assert before["himalayas"]["approved"] and before["himalayas"]["stage"] == 6  # still off
    assert network.switch("himalayas", True) == 200

    items = {row["key"]: row for row in client.get(url, headers=HEADERS).json()["items"]}
    [himalayas] = items["himalayas"]["sources"]
    assert himalayas["is_enabled"] and himalayas["last_success_at"]
    assert {"fetched", "inserted", "updated", "rejected", "expired"} <= himalayas.keys()
    # A test database proves nothing about production, so this is "enabled", not "verified".
    assert items["himalayas"]["stage"] == 7
    # Built, but the publisher has not answered: never shown as approved.
    assert items["remoteok"]["stage"] == 6 and not items["remoteok"]["approved"]
    assert items["moledao"]["sources"] == [] and not items["moledao"]["approved"]

    only = client.get(url, params={"permission": "prohibited"}, headers=HEADERS).json()
    assert only["total"] == len(only["items"]) > 5
    assert {row["permission"] for row in only["items"]} == {"prohibited"}
    assert client.get(url, params={"stage": 9}, headers=HEADERS).status_code == 422


def test_a_vacancy_posted_again_is_mentioned_and_never_merged(
    pg_session_factory: sessionmaker[Session],
) -> None:
    client = make_client(pg_session_factory)
    names = {
        "again": {"title": "Data Engineer (m/f/d)"},
        "elsewhere": {"title": "Data Engineer", "country_code": "KE"},
        "other_title": {"title": "Senior Data Engineer"},
        "other_company": {"company_name": "Another Corp"},
    }
    with pg_session_factory() as session, session.begin():
        board = add_source(session, "first")
        write(session, board, NOW - timedelta(days=40), external_id="old",
              original_url="https://first.example/old")  # fmt: skip
        old = session.scalar(select(Job.id))
        ended = NOW - timedelta(days=5)
        session.execute(
            update(Job).values(status="closed", closed_reason="delisted", closed_at=ended)
        )
        for name, values in names.items():
            write(session, board, NOW, external_id=name,
                  original_url=f"https://first.example/{name}", **values)  # fmt: skip
        ids = dict(session.execute(select(JobSource.external_job_id, JobSource.job_id)).all())

    def earlier(name: str) -> str | None:
        return client.get(f"/v1/jobs/{ids[name]}").json()["earlier_posting_closed_at"]

    assert len(set(ids.values())) == 5  # five vacancies stay five
    assert datetime.fromisoformat(earlier("again")) == ended
    assert [earlier(n) for n in ("old", "elsewhere", "other_title", "other_company")] == [None] * 4
    with pg_session_factory() as session, session.begin():
        assert session.get(Job, old).status == "closed"
        # Too long ago to mean anything; and a merged duplicate was never a posting of its own.
        session.execute(
            update(Job).where(Job.id == old).values(closed_at=NOW - timedelta(days=200))
        )
    assert earlier("again") is None
    with pg_session_factory() as session, session.begin():
        session.execute(
            update(Job).where(Job.id == old).values(closed_at=ended, closed_reason="duplicate")
        )
    assert earlier("again") is None
