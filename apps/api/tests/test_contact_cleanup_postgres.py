"""Cleaning jobs stored before imports removed contact details, and undoing it exactly."""

from __future__ import annotations

import json
from typing import Any

import pytest
from sqlalchemy import text, update
from sqlalchemy.orm import Session, sessionmaker
from test_source_network_postgres import NOW, write

from screed_api.ingestion import contact_cleanup as cleanup
from screed_api.ingestion.persistence import SourceContext
from screed_api.models import Job, Source

pytestmark = pytest.mark.postgres

OLD = {
    "email": "Write to jane.zqleak@example.com or careers@example.com.",
    "phone": "Ring 212-555-0101 today.",
    "spelled": "Ask jane at example dot com.",
}


@pytest.fixture
def stored(pg_session_factory: sessionmaker[Session]) -> sessionmaker[Session]:
    """Three Jobicy jobs with a contact, a clean one, and another source's job with one."""
    with pg_session_factory() as session, session.begin():
        contexts = {}
        for key in ("jobicy", "other"):
            source = Source(source_key=key, display_name=key, source_kind="live", policy={})
            session.add(source)
            session.flush()
            contexts[key] = SourceContext(
                source.id, urls_identify_jobs=True, store_raw_payload=False
            )
        texts = {**OLD, "clean": "Nothing here. Job ID 0123456789.", "theirs": OLD["email"]}
        for name, description in texts.items():
            context = contexts["other" if name == "theirs" else "jobicy"]
            url = f"https://example.com/jobs/{name}"
            write(session, context, NOW, external_id=name, original_url=url, title=f"Role {name}")
            session.execute(
                update(Job).where(Job.title == f"Role {name}").values(description=description)
            )
        session.execute(
            update(Job)
            .where(Job.title == "Role email")
            .values(required_qualifications=["Mail jane.zqleak@example.com"])
        )
    return pg_session_factory


def run(factory: sessionmaker[Session], action: Any, *args: Any) -> dict[str, Any]:
    with factory() as session, session.begin():
        return action(session, "jobicy", *args)


def described(factory: sessionmaker[Session]) -> dict[str, tuple[str, str | None]]:
    with factory() as session:
        rows = session.execute(text("SELECT title, description, classifier_version FROM jobs"))
        return {title.removeprefix("Role "): (words, version) for title, words, version in rows}


def test_a_clean_up_changes_only_what_it_should_and_can_be_undone_exactly(
    stored: sessionmaker[Session],
) -> None:
    old = described(stored)
    before = run(stored, cleanup.check)
    assert before["affected"] == 3
    report = run(stored, cleanup.apply, 3)
    assert report["changed"] == 3 and report["other_jobs_unchanged"]
    assert report["checksum_before"] == before["checksum"] != report["checksum_after"]
    new = described(stored)
    assert "zqleak" not in new["email"][0] and "careers@example.com" in new["email"][0]
    assert "555" not in new["phone"][0] and "example dot com" not in new["spelled"][0]
    assert new["email"][1] is None  # its qualifications are worked out again
    assert {k: new[k] for k in ("clean", "theirs")} == {k: old[k] for k in ("clean", "theirs")}
    assert run(stored, cleanup.check)["affected"] == 0

    undone = run(stored, cleanup.undo)
    assert undone == {
        "restored": 3, "imported_again_or_gone": 0, "checksum": before["checksum"],
    }  # fmt: skip
    assert described(stored) == old


def test_a_job_imported_again_since_is_not_put_back(stored: sessionmaker[Session]) -> None:
    run(stored, cleanup.apply, 3)
    with stored() as session, session.begin():
        session.execute(update(Job).where(Job.title == "Role phone").values(description="New"))
    undone = run(stored, cleanup.undo)
    assert (undone["restored"], undone["imported_again_or_gone"]) == (2, 1)
    assert described(stored)["phone"][0] == "New"


def test_it_refuses_a_wrong_number_a_second_run_and_an_unprepared_undo(
    stored: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    old = run(stored, cleanup.check)
    monkeypatch.setattr(cleanup, "get_session_factory", lambda: stored)
    with pytest.raises(SystemExit):
        cleanup.main(["apply", "jobicy"])
    assert cleanup.main(["undo", "jobicy"]) == cleanup.main(["forget", "jobicy"]) == 1
    assert cleanup.main(["apply", "jobicy", "--expect", "2"]) == 1
    assert run(stored, cleanup.check) == old
    capsys.readouterr()
    assert cleanup.main(["apply", "jobicy", "--expect", "3"]) == 0
    printed = capsys.readouterr().out
    assert json.loads(printed)["changed"] == 3 and "zqleak" not in printed
    assert cleanup.main(["apply", "jobicy", "--expect", "0"]) == 1  # the old values are kept
    assert cleanup.main(["undo", "other"]) == 1
    assert cleanup.main(["forget", "jobicy"]) == 0
    with stored() as session:
        assert not cleanup._has_undo(session)


def test_nothing_is_changed_when_a_check_at_the_end_fails(
    stored: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    old = run(stored, cleanup.check)
    sums = iter(["all", "others", "different"])
    with monkeypatch.context() as patch:
        patch.setattr(cleanup, "_checksum", lambda *a, **k: next(sums))
        with pytest.raises(cleanup.CleanupRefused, match="another job changed"):
            run(stored, cleanup.apply, 3)
    assert run(stored, cleanup.check) == old
