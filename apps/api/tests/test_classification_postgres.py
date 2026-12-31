"""Classification as stored: imports, reruns and what matching reads back (D-176)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import event, select, update
from sqlalchemy.orm import Session, sessionmaker
from test_search_api_postgres import ingest

from screed_api.catalogue.reclassify import reclassify_batch
from screed_api.config import Settings
from screed_api.ingestion.connectors.fixture import load_dataset
from screed_api.intelligence import CLASSIFIER_VERSION
from screed_api.matching.service import candidate_query, facts_for_job, facts_from_row
from screed_api.models import Job
from screed_api.preferences import Criteria

pytestmark = pytest.mark.postgres

BOARD = "fixture_board_a"
NOW = datetime(2026, 12, 2, 12, tzinfo=UTC)
LONG_AGO = datetime(2026, 11, 1, tzinfo=UTC)


def store(factory: sessionmaker[Session], jobs: dict[str, str | None]) -> None:
    """Import one job per title, each with the seniority label its board gives."""
    pattern = next(r for r in load_dataset(BOARD) if r.get("title") == "Senior Backend Engineer")
    records: list[dict[str, Any]] = [
        pattern
        | {"id": f"t{n}", "title": title, "seniority": label}
        | {"url": f"https://board-a.example/jobs/t{n}"}
        for n, (title, label) in enumerate(jobs.items())
    ]
    ingest(factory, BOARD, records, at=NOW)


def by_title(session: Session) -> dict[str, Job]:
    return {job.title: job for job in session.scalars(select(Job))}


def rerun(factory: sessionmaker[Session], **values: Any) -> list[str]:
    """Classify everything again as after an upgrade; returns the UPDATE statements."""
    with factory() as session, session.begin():
        session.execute(
            update(Job).values(classifier_version="rules-0", content_changed_at=LONG_AGO, **values)
        )
    statements: list[str] = []
    with factory() as session, session.begin():
        engine = session.get_bind()

        def note(_c: Any, _cur: Any, statement: str, *_: Any) -> None:
            if statement.startswith("UPDATE jobs"):
                statements.append(statement)

        event.listen(engine, "before_cursor_execute", note)
        try:
            assert reclassify_batch(session) > 0
        finally:
            event.remove(engine, "before_cursor_execute", note)
    return statements


def test_import_keeps_the_title_and_records_both_opinions(pg_session_factory) -> None:
    title = "Lead   Recruiter – Lagos, Nigeria (m/w/d)"
    store(pg_session_factory, {title: "mid"})
    with pg_session_factory() as session:
        job = session.scalars(select(Job)).one()
        # As the source wrote it (the importer only folds spaces, as before).
        assert job.title in (title, "Lead Recruiter – Lagos, Nigeria (m/w/d)")
        assert (job.seniority, job.job_function) == ("lead", "people")
        assert job.field_provenance["seniority"]["source_value"] == "mid"


def test_reruns_never_lose_what_the_source_said(pg_session_factory) -> None:
    store(
        pg_session_factory,
        {
            "Lead Recruiter": "mid",
            "Flutter Developer": "mid",
            "Credentialing Officer": "Level 7 band C",
            "Client Success Executive": "executive",
        },
    )
    with pg_session_factory() as session:
        before = {t: (j.seniority, j.field_provenance) for t, j in by_title(session).items()}
    for _ in range(2):
        rerun(pg_session_factory)
        with pg_session_factory() as session:
            now = {t: (j.seniority, j.field_provenance) for t, j in by_title(session).items()}
            assert now == before
    assert before["Credentialing Officer"][1]["seniority"]["raw"] == "Level 7 band C"
    assert before["Client Success Executive"][1]["seniority"]["source_value"] == "executive"


def test_a_row_of_the_version_before_is_corrected(pg_session_factory) -> None:
    store(pg_session_factory, {"Staff Data Scientist": "senior"})
    old = {"seniority": {"origin": "source", "confidence": 1.0}}
    rerun(pg_session_factory, seniority="senior", field_provenance=old)
    with pg_session_factory() as session:
        job = session.scalars(select(Job)).one()
        assert (job.seniority, job.title) == ("principal", "Staff Data Scientist")
        assert job.field_provenance["seniority"]["source_value"] == "senior"
        assert job.classifier_version == CLASSIFIER_VERSION


def test_only_jobs_that_change_for_matching_are_matched_again(pg_session_factory) -> None:
    titles = {f"Accountant {n}": None for n in range(6)} | {"Lead Recruiter": "mid"}
    store(pg_session_factory, titles)
    with pg_session_factory() as session, session.begin():
        by_title(session)["Lead Recruiter"].seniority = "mid"  # As the version before had it.
    statements = rerun(pg_session_factory)
    assert len(statements) == 1  # One for the whole batch.
    with pg_session_factory() as session:
        jobs = by_title(session)
        assert jobs.pop("Lead Recruiter").content_changed_at > LONG_AGO
        assert {job.content_changed_at for job in jobs.values()} == {LONG_AGO}
        assert all(job.classifier_version == CLASSIFIER_VERSION for job in jobs.values())


def test_the_query_reads_the_same_facts_as_the_job(pg_session_factory) -> None:
    store(
        pg_session_factory,
        {
            "Senior/ Principal Product Manager": None,
            "Sales & Marketing Officer": None,
            "Pidgin English Presenter": None,
            "Flutter Developer": "mid",
            "Consultant": None,
        },
    )
    settings = Settings(_env_file=None, environment="test")
    query = candidate_query(settings, Criteria(), NOW + timedelta(hours=1), changed_since=None)
    with pg_session_factory() as session:
        read = {row.title: facts_from_row(row) for row in session.execute(query)}
        whole = {title: facts_for_job(job) for title, job in by_title(session).items()}
    assert len(read) == 5
    for title, facts in read.items():
        for name in ("also_functions", "function_outside", "also_seniorities"):
            assert getattr(facts, name) == getattr(whole[title], name), (title, name)
        assert facts.seniority_from_source == whole[title].seniority_from_source
    assert read["Senior/ Principal Product Manager"].also_seniorities == ("principal",)
    assert read["Sales & Marketing Officer"].also_functions == ("sales",)
    assert (
        read["Pidgin English Presenter"].function_outside
        and not read["Consultant"].function_outside
    )
    assert read["Flutter Developer"].seniority_from_source
