"""Taking a publisher's listings down at once, and what an import may keep (D-140)."""

from __future__ import annotations

from datetime import datetime, timedelta
from uuid import UUID

import httpx
import pytest
from conftest import SHIPPED_APPROVALS
from feed_board_answers import rss
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker
from support import FakeClock
from test_search_api_postgres import make_client
from test_source_network_postgres import HEADERS, NOW, add_source, shown, two_boards, write

from screed_api.catalogue.retention import Periods, remove_batch
from screed_api.config import Settings
from screed_api.ingestion import approvals
from screed_api.ingestion.connectors.feed_boards import feed_board_connectors
from screed_api.ingestion.pipeline import IngestionPipeline
from screed_api.ingestion.registry import sync_source
from screed_api.ingestion.resilience import Clock
from screed_api.models import Job, JobSource, Source

pytestmark = pytest.mark.postgres
OFF = {"enabled": False, "reason": "The publisher asked", "take_down": True}


def status(factory: sessionmaker[Session], key: str, body: dict[str, object]) -> httpx.Response:
    return make_client(factory, now=NOW).post(
        f"/v1/admin/sources/{key}/status", headers=HEADERS, json=body
    )


def one(session: Session, key: str) -> tuple[Job, JobSource]:
    session.expire_all()
    row = session.execute(
        select(Job, JobSource)
        .join(JobSource, JobSource.job_id == Job.id)
        .join(Source, Source.id == JobSource.source_id)
        .where(Source.source_key == key)
    ).one()
    return row[0], row[1]


def test_a_source_is_switched_off_and_its_listings_go_with_it(
    pg_session_factory: sessionmaker[Session],
) -> None:
    with pg_session_factory() as session, session.begin():
        gone, stays = add_source(session, "gone"), add_source(session, "stays")
        write(session, gone, NOW, original_url="https://gone.example/1", description="Its text")
        write(session, stays, NOW, original_url="https://stays.example/1", description="Other",
              published_at=NOW)  # fmt: skip
    client = make_client(pg_session_factory, now=NOW)
    assert (
        status(pg_session_factory, "gone", {"enabled": True, "take_down": True}).status_code == 422
    )
    answer = status(pg_session_factory, "gone", OFF)
    assert answer.status_code == 200
    assert (answer.json()["listings_taken_down"], answer.json()["jobs_closed"]) == (1, 1)
    with pg_session_factory() as session:
        job, listing = one(session, "gone")
        assert (job.status, job.closed_reason, job.description) == ("closed", "delisted", None)
        assert listing.missing_since is not None
        job_id = job.id
        other, _ = one(session, "stays")
        assert (other.status, other.description) == ("open", "Other")
    page = client.get(f"/v1/jobs/{job_id}").json()  # people who saved it still see its title
    assert page["title"] == "Data Engineer"
    assert (page["apply_url"], page["description"]) == (None, None)
    assert [j["id"] for j in client.get("/v1/jobs").json()["items"]] == [str(other.id)]

    # Agreed after all: switched on again, the next import restores the job in full.
    with pg_session_factory() as session, session.begin():
        write(
            session, gone, NOW + timedelta(hours=1), original_url="https://gone.example/1",
            description="Its text",
        )  # fmt: skip
    with pg_session_factory() as session:
        job, listing = one(session, "gone")
        assert (job.status, job.description, listing.missing_since) == ("open", "Its text", None)


def test_a_job_another_board_lists_stays_with_that_boards_link(
    pg_session_factory: sessionmaker[Session],
) -> None:
    with pg_session_factory() as session, session.begin():
        first, second, job_id = two_boards(session)
        names = [session.get(Source, s.source_id).source_key for s in (first, second)]
    answer = status(pg_session_factory, names[0], OFF).json()
    assert (answer["listings_taken_down"], answer["jobs_closed"]) == (1, 0)
    with pg_session_factory() as session:
        assert shown(session, job_id) == ("https://second.example/1", "Second board", None)
    page = make_client(pg_session_factory, now=NOW).get(f"/v1/jobs/{job_id}")
    assert [item["source_key"] for item in page.json()["listings"]] == [names[1]]
    assert "https://first.example" not in page.text
    with pg_session_factory() as session, session.begin():
        write(
            session, second, NOW + timedelta(hours=1), original_url="https://second.example/1",
            description="Second text",
        )  # fmt: skip
    with pg_session_factory() as session:
        assert shown(session, job_id)[2] == "Second text"


def test_one_listing_stays_down_whatever_the_source_sends(
    pg_session_factory: sessionmaker[Session],
) -> None:
    link = "https://board.example/1"
    with pg_session_factory() as session, session.begin():
        source = add_source(session, "board")
        write(session, source, NOW, original_url=link, description="Text")
    with pg_session_factory() as session:
        job_id: UUID = one(session, "board")[0].id
    client = make_client(pg_session_factory, now=NOW)
    url = f"/v1/admin/jobs/{job_id}/withdraw"
    assert client.post(url, json={"operator": "Ola"}).status_code == 401
    assert client.post(url, headers=HEADERS, json={"operator": "Ola"}).status_code == 200
    assert client.post(url, headers=HEADERS, json={"operator": "Ola"}).status_code == 409
    for day in (1, 200):
        with pg_session_factory() as session, session.begin():
            at = NOW + timedelta(days=day)
            write(session, source, at, original_url=link, description=f"New text {day}")
            keep = Periods(dated=timedelta(days=30), undated=timedelta(days=7))
            assert remove_batch(session, now=at, keep=keep) == 0
    with pg_session_factory() as session:
        job, listing = one(session, "board")
        assert (job.id, job.status, job.description) == (job_id, "closed", None)
        assert listing.missing_since is not None
    assert client.get("/v1/jobs").json()["items"] == []
    page = client.get(f"/v1/jobs/{job_id}")
    assert page.status_code == 200 and page.json()["listings"] == []
    assert link not in page.text


@pytest.mark.parametrize(("key", "kept"), [("myjobnigeria", False), ("jobzilla", True)])
def test_an_import_keeps_only_a_search_result(
    pg_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    key: str,
    kept: bool,
) -> None:
    monkeypatch.setattr(approvals, "APPROVED_SOURCES", SHIPPED_APPROVALS | {"myjobnigeria"})
    secret = "SENTENCE-NOBODY-MAY-COPY"
    text = "Candidates count stock every day. " * 20 + secret
    answer = (
        rss("Clerk at Example – Lagos", "https://www.myjobnigeria.com/jobs/clerk/", text)
        if key == "myjobnigeria"
        else rss(
            "Clerk at Example", "https://www.jobzilla.ng/jobs/clerk-1", text,
            pubDate="2026-12-23 11:00:43",
        )
    )  # fmt: skip
    config = Settings(_env_file=None, environment="test")
    transport = httpx.MockTransport(lambda _: httpx.Response(200, text=answer))
    [(descriptor, make)] = [
        pair
        for pair in feed_board_connectors(config, transport=transport)
        if pair[0].source_key == key
    ]
    with pg_session_factory() as session, session.begin():
        sync_source(session, descriptor).is_enabled = True
    clock = FakeClock()
    pipeline = IngestionPipeline(
        pg_session_factory, config, clock=Clock(clock.monotonic, clock.sleep), now=lambda: NOW
    )
    assert pipeline.run(make(), trigger="test").inserted == 1
    with pg_session_factory() as session:
        job, listing = one(session, key)
        assert (job.title, job.country_code) == ("Clerk", "NG")
        assert bool(job.description) is kept and len(job.description or "") <= 200
        stored = repr(job.__dict__) + repr(listing.__dict__)
        assert secret not in stored and listing.raw_payload is None
        job_id = job.id
    page = make_client(pg_session_factory, now=NOW).get(f"/v1/jobs/{job_id}").json()
    assert page["description_is_extract"] is True
    assert page["apply_url"] == listing.original_url
    assert page["source_credit"]["name"] == descriptor.policy.attribution_text


def test_a_later_import_never_moves_the_publication_date(
    pg_session_factory: sessionmaker[Session],
) -> None:
    link = "https://board.example/1"
    first, older = NOW - timedelta(days=5), NOW - timedelta(days=9)
    with pg_session_factory() as session, session.begin():
        source = add_source(session, "board")
        write(session, source, NOW, original_url=link, published_at=first)

    def after(day: int, stated: datetime | None) -> tuple[datetime | None, ...]:
        with pg_session_factory() as session, session.begin():
            at = NOW + timedelta(days=day)
            write(session, source, at, original_url=link, published_at=stated, title=f"Job {day}")
        with pg_session_factory() as session:
            job, listing = one(session, "board")
            assert job.title == f"Job {day}"  # everything else still follows the source
            return job.published_at, job.listed_at, listing.source_published_at

    refreshed = NOW + timedelta(hours=12)
    assert after(1, refreshed) == (first, first, refreshed)
    assert after(2, None) == (first, first, None)  # no date is not a new date
    assert after(3, older) == (older, older, older)  # a source may correct it backwards


def test_a_job_without_a_date_takes_the_first_one_it_is_given(
    pg_session_factory: sessionmaker[Session],
) -> None:
    link = "https://board.example/1"
    with pg_session_factory() as session, session.begin():
        source = add_source(session, "board")
        write(session, source, NOW, original_url=link)
        at = NOW + timedelta(days=1)
        write(session, source, at, original_url=link, published_at=NOW)
    with pg_session_factory() as session:
        job, _ = one(session, "board")
        assert (job.published_at, job.listed_at) == (NOW, NOW)
