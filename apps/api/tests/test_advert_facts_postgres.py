"""Facts from the whole advert of a source that may only be kept as an extract (D-177):
imports read it once, never store it, and a new rule set does not lose what it said.

The adverts are made up; the source is one the owner lists as a search result.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy import cast, func, literal_column, select, update
from sqlalchemy.dialects.postgresql import TEXT
from sqlalchemy.orm import Session, sessionmaker
from test_search_api_postgres import make_client

from screed_api.catalogue import reclassify, takedown
from screed_api.ingestion import persistence
from screed_api.ingestion.approvals import OWNER_DECISIONS, as_search_result
from screed_api.ingestion.contracts import JobCandidate, WorkMode
from screed_api.ingestion.persistence import PreparedCandidate, SourceContext, write_batch
from screed_api.intelligence import enrichment
from screed_api.models import Job, JobSource, Source, SourceRun

pytestmark = pytest.mark.postgres

NOW = datetime(2026, 12, 30, 9, tzinfo=UTC)
FILLER = "We are a company in Lagos with a long history of doing good work for people. " * 4
SECRET_ENDING = "Zebra umbrella xylophone."
ADVERT = f"""{FILLER}
Requirements
- Good knowledge of Python and PostgreSQL
- Degree in computer science
What you will do
- Keep the product roadmap, write user stories and plan product discovery
Benefits
- Visa sponsorship
- Relocation package
{SECRET_ENDING}"""


class Board:
    """One source, importing whatever page it is given."""

    def __init__(self, factory: sessionmaker[Session], key: str = "myjobmag-ng") -> None:
        assert key in OWNER_DECISIONS
        self.factory, self.key, self.now = factory, key, NOW
        with factory() as session, session.begin():
            source = Source(source_key=key, display_name="Board", policy={})
            session.add(source)
            session.flush()
            self.source_id = source.id

    def bring(self, **values: Any) -> Any:
        given = {
            "external_id": "1",
            "original_url": "https://board.example/jobs/1",
            "title": "Operations Lead",
            "company_name": "Acme",
            "description": ADVERT,
            "location_text": "Lagos",
            "country_code": "NG",
            "work_mode": WorkMode.ON_SITE,
            "published_at": NOW - timedelta(days=1),
        }
        whole = JobCandidate(**(given | values))
        item = PreparedCandidate(as_search_result(self.key, whole), None, whole.description)
        self.now += timedelta(hours=1)
        with self.factory() as session, session.begin():
            run = SourceRun(
                id=uuid4(), source_id=self.source_id, status="succeeded", started_at=self.now
            )
            session.add(run)
            session.flush()
            result = write_batch(
                session,
                source=SourceContext(self.source_id, True, False),
                run_id=run.id,
                observed_at=self.now,
                prepared=[item],
            )
        return result

    def job(self) -> Job:
        with self.factory() as session:
            return session.scalars(select(Job)).one()


@pytest.fixture()
def board(pg_session_factory: sessionmaker[Session]) -> Board:
    return Board(pg_session_factory)


def test_facts_come_from_the_whole_text_and_the_text_is_not_kept(board: Board) -> None:
    board.bring()
    job = board.job()
    assert len(job.description) <= 201 and "Requirements" not in job.description
    assert {"python", "postgresql"} <= set(job.skills)
    assert "Degree in computer science" in job.required_qualifications
    assert (job.visa_sponsorship, job.relocation_support) == ("offered", "offered")
    assert job.described_roles == ["product manager"]
    with board.factory() as session:
        for table in (Job, JobSource):
            row = func.lower(cast(func.to_jsonb(literal_column(table.__tablename__)), TEXT))
            assert session.scalars(select(row).select_from(table)).one().count("zebra") == 0


def test_a_job_stored_before_is_read_once(board: Board, monkeypatch: pytest.MonkeyPatch) -> None:
    board.bring()
    with board.factory() as session, session.begin():  # As the release before left it.
        session.execute(
            update(Job).values(
                skills=[], required_qualifications=[], responsibilities=[], field_provenance={},
                visa_sponsorship=None, relocation_support=None, described_roles=[],
            )
        )  # fmt: skip
    assert board.bring().unchanged == 1
    read = board.job()
    assert {"python", "postgresql"} <= set(read.skills) and read.visa_sponsorship == "offered"
    assert read.content_changed_at == board.now  # Matching has something new to work with.

    calls = []
    real = persistence.enrich
    monkeypatch.setattr(persistence, "enrich", lambda data: calls.append(1) or real(data))
    board.bring()
    assert not calls and board.job().content_changed_at == read.content_changed_at


def test_other_words_with_the_same_facts_change_nothing(board: Board) -> None:
    board.bring()
    before = board.job()
    board.bring(description=ADVERT.replace(SECRET_ENDING, "Posted three days ago."))
    after = board.job()
    assert after.content_changed_at == before.content_changed_at
    assert after.field_provenance == before.field_provenance
    # The start is the same, so the listing looks unchanged, but the advert is not.
    board.bring(description=ADVERT.replace("- Visa sponsorship", "- No visa sponsorship"))
    assert board.job().visa_sponsorship == "not_offered"


def test_new_rules_do_not_lose_what_the_whole_text_said(
    board: Board, monkeypatch: pytest.MonkeyPatch
) -> None:
    board.bring()
    before = board.job()
    for module in (reclassify, persistence, enrichment):
        monkeypatch.setattr(module, "CLASSIFIER_VERSION", "rules-next")
    with board.factory() as session, session.begin():
        assert reclassify.reclassify_batch(session) == 1
    after = board.job()
    assert after.classifier_version == "rules-next"
    for name in (
        "skills", "required_qualifications", "responsibilities", "visa_sponsorship",
        "relocation_support", "described_roles", "quality_score", "content_changed_at",
    ):  # fmt: skip
        assert getattr(after, name) == getattr(before, name), name
    # The next import reads the text by the new rules.
    board.bring()
    assert board.job().field_provenance["advert"]["by"] == "rules-next"


def test_a_removed_advert_leaves_no_quotation(board: Board) -> None:
    board.bring()
    with board.factory() as session, session.begin():
        listing = session.scalars(select(JobSource.id)).one()
        takedown._take_down(session, [listing], keep=True, now=NOW)
    job = board.job()
    assert (job.visa_sponsorship, job.relocation_support, job.described_roles) == (None, None, [])
    assert not {"visa_sponsorship", "relocation_support", "advert"} & set(job.field_provenance)


def test_filter_by_what_the_employer_offers(
    board: Board, pg_session_factory: sessionmaker[Session]
) -> None:
    board.bring()
    board.bring(
        external_id="2", original_url="https://board.example/jobs/2", title="Clerk",
        description="Visa sponsorship available.",
    )  # fmt: skip
    board.bring(
        external_id="3", original_url="https://board.example/jobs/3", title="Driver",
        description="We cannot offer visa sponsorship.",
    )  # fmt: skip
    client = make_client(pg_session_factory, now=board.now)

    def titles(*support: str) -> set[str]:
        page = client.get("/v1/jobs", params={"support": list(support)})
        assert page.status_code == 200, page.text
        return {job["title"] for job in page.json()["items"]}

    assert titles() == {"Operations Lead", "Clerk", "Driver"}
    assert titles("visa_sponsorship") == {"Operations Lead", "Clerk"}
    assert titles("visa_sponsorship", "relocation") == {"Operations Lead"}
    assert client.get("/v1/jobs", params={"support": "car"}).status_code == 422
    # The role is found by its work although the kept extract does not mention it.
    found = client.get("/v1/jobs", params={"q": "product manager"}).json()["items"]
    assert [job["title"] for job in found] == ["Operations Lead"]
