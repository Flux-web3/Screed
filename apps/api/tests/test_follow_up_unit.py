"""When a follow-up is suggested: fixed rules over given facts, no database."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import pytest

from screed_api.applications import follow_up
from screed_api.applications.follow_up import Facts, Posting, Sent, plan, read_posting
from screed_api.config import Settings
from screed_api.models import Application, ApplicationInterview, ApplicationOffer
from screed_api.notifications import schedule

SETTINGS = Settings(_env_file=None, environment="test")
#: A Monday.
APPLIED = date(2026, 3, 2)
NOW = datetime(2026, 3, 3, 12, tzinfo=UTC)


def effective(zone: str = "Africa/Lagos") -> schedule.EffectiveSettings:
    class Row:
        timezone = zone

        def __getattr__(self, _: str) -> None:
            return None

    return schedule.effective(Row(), SETTINGS)  # type: ignore[arg-type]


def application(**values: Any) -> Application:
    base: dict[str, Any] = {
        "id": UUID(int=1),
        "status": "applied",
        "applied_on": APPLIED,
        "company_name": "Acme",
        "job_title": "Engineer",
    }
    return Application(**base | values)


def suggest(facts: Facts, now: datetime = NOW, zone: str = "Africa/Lagos") -> follow_up.Plan:
    return plan(facts, effective(zone), SETTINGS, now)


def interview(at: datetime, **values: Any) -> ApplicationInterview:
    return ApplicationInterview(
        **{"id": uuid4(), "scheduled_at": at, "kind": "video", "status": "scheduled"} | values
    )


def at(day: int, hour: int = 12) -> datetime:
    return datetime(2026, 3, day, hour, tzinfo=UTC)


# --- the posting ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "line",
    [
        "Please do not contact us about the status of your application.",
        "No phone calls please.",
        "Kindly refrain from contacting the hiring manager.",
        "Don't follow up; we read everything.",
        "<p>No follow-ups, please</p>",
    ],
)
def test_a_request_not_to_be_contacted_is_quoted(line: str) -> None:
    found = read_posting(f"We build bridges.\n{line}\nApply today.").no_contact
    assert found is not None and found in line


@pytest.mark.parametrize(
    "line",
    [
        "Recruitment agencies: please do not contact us.",
        "No calls from third-party recruiters.",
        "Do not hesitate to contact us with questions.",
        "You will contact customers and follow up on leads.",
        "",
    ],
)
def test_other_mentions_of_contact_are_not_requests(line: str) -> None:
    assert read_posting(line).no_contact is None


@pytest.mark.parametrize(
    ("line", "days", "working"),
    [
        ("We will get back to you within 5 business days.", 5, True),
        ("Shortlisted candidates will be contacted within two weeks.", 14, False),
        ("If you have not heard from us within 2-3 weeks, you were not selected.", 21, False),
        ("You can expect to hear from us within one month", 30, False),
    ],
)
def test_an_answer_time_is_read(line: str, days: int, working: bool) -> None:
    found = read_posting(line)
    assert (found.answer_days, found.working_days) == (days, working)
    assert found.answer_quote and found.answer_quote in line


def test_an_answer_date_is_read_and_other_times_are_not() -> None:
    assert read_posting("We will respond by 20 March 2026.").answer_by == date(2026, 3, 20)
    for line in (
        "Reports are due within 5 days.",
        "Respond to customer tickets quickly.",
        "You will report to the CTO.",
    ):
        assert read_posting(line) == Posting(), line


# --- the order of the rules ---------------------------------------------------------------------


def test_without_a_timeline_the_date_is_general_guidance() -> None:
    result = suggest(Facts(application()))
    assert result.state == "suggested" and result.suggestion is not None
    s = result.suggestion
    assert s.rule == "after_application" and s.general and not s.due
    assert s.on == date(2026, 3, 12)  # ten days later, a Thursday
    assert s.at == datetime(2026, 3, 12, 9, tzinfo=ZoneInfo("Africa/Lagos"))
    assert s.at.astimezone(UTC).hour == 8
    assert [e["source"] for e in s.evidence] == ["history", "guidance"]
    assert suggest(Facts(application())) == result  # the same facts, the same answer


def test_weekends_move_to_monday() -> None:
    # Ten days after Wednesday the 4th is a Saturday.
    s = suggest(Facts(application(applied_on=date(2026, 3, 4)))).suggestion
    assert s is not None and s.on == date(2026, 3, 16) and s.on.weekday() == 0


def test_a_past_date_is_due_and_planned_for_the_next_working_morning() -> None:
    friday_noon = at(20)
    s = suggest(Facts(application()), friday_noon).suggestion
    assert s is not None and s.due and s.on == date(2026, 3, 12)
    assert s.at == datetime(2026, 3, 23, 9, tzinfo=ZoneInfo("Africa/Lagos"))


@pytest.mark.parametrize("day", range(3, 28))
def test_never_before_the_day_the_employer_gave(day: int) -> None:
    reply_by = date(2026, 3, 27)
    facts = Facts(application(employer_reply_by=reply_by), heard_at=at(3))
    s = suggest(facts, at(day)).suggestion
    assert s is not None and s.rule == "employer_timeline" and not s.general
    assert s.on == date(2026, 3, 30)  # the 27th is a Friday
    assert s.at.date() > reply_by and not s.due


def test_the_postings_answer_time_counts_until_someone_writes() -> None:
    posting = read_posting("We will get back to you within 15 business days.")
    s = suggest(Facts(application(), posting=posting)).suggestion
    assert s is not None and s.rule == "posting_timeline"
    assert s.on == date(2026, 3, 24)
    assert s.evidence[0]["quote"] == "We will get back to you within 15 business days."
    later = suggest(Facts(application(), posting=posting, heard_at=at(6)), at(7)).suggestion
    assert later is not None and later.rule == "after_reply"


def test_the_users_date_goes_before_the_postings() -> None:
    posting = read_posting("We will respond by 20 March 2026.")
    facts = Facts(application(employer_reply_by=date(2026, 4, 1)), posting=posting)
    s = suggest(facts).suggestion
    assert s is not None and s.on == date(2026, 4, 2) and s.evidence[0]["source"] == "you"


def test_a_kept_date_stops_counting_once_there_was_contact_after_it() -> None:
    facts = Facts(application(employer_reply_by=date(2026, 3, 9)), heard_at=at(11))
    s = suggest(facts, at(12)).suggestion
    assert s is not None and s.rule == "after_reply" and s.on == date(2026, 3, 18)


def test_no_contact_blocks_and_the_user_decides() -> None:
    posting = read_posting("No phone calls please.")
    assert suggest(Facts(application(), posting=posting)).state == "blocked"
    assert suggest(Facts(application(no_follow_up=True))).state == "blocked"
    allowed = suggest(Facts(application(no_follow_up=False), posting=posting))
    assert allowed.state == "suggested"


def test_a_planned_date_is_kept_with_a_warning_when_it_is_early() -> None:
    early = application(next_follow_up_at=at(10), employer_reply_by=date(2026, 3, 20))
    result = suggest(Facts(early))
    assert result.state == "planned" and result.suggestion is None
    assert "20 March 2026" in result.warnings[0]
    late = application(next_follow_up_at=at(23), employer_reply_by=date(2026, 3, 20))
    assert suggest(Facts(late)).warnings == []


@pytest.mark.parametrize(
    ("values", "state"),
    [
        ({"status": "preparing", "applied_on": None}, "not_sent"),
        ({"status": "rejected"}, "over"),
        ({"archived_at": NOW}, "over"),
    ],
)
def test_nothing_is_suggested_before_or_after_an_application(
    values: dict[str, Any], state: str
) -> None:
    result = suggest(Facts(application(**values)))
    assert result.state == state and result.suggestion is None


def test_interviews_come_first_then_a_week_after_them() -> None:
    ahead = Facts(application(status="interview"), next_interview=interview(at(10)))
    assert suggest(ahead).state == "waiting"
    past = Facts(application(status="interview"), last_interview=interview(at(10)))
    s = suggest(past, at(11)).suggestion
    assert s is not None and s.rule == "after_interview" and s.on == date(2026, 3, 17)


def test_an_open_offer_waits_for_the_user() -> None:
    offer = ApplicationOffer(status="open", respond_by=date(2026, 3, 9))
    result = suggest(Facts(application(status="offer"), offer=offer))
    assert result.state == "answer_offer" and "9 March 2026" in result.message


def test_two_unanswered_follow_ups_are_enough() -> None:
    first = Sent(uuid4(), at(12), "email", None)
    second = Sent(uuid4(), at(19), "email", None)
    one = Facts(application(), sent=[first], wrote_at=at(12))
    s = suggest(one, at(13)).suggestion
    assert s is not None and s.rule == "after_message" and s.on == date(2026, 3, 19)
    both = Facts(application(), sent=[first, second], wrote_at=at(19))
    assert suggest(both, at(20)).state == "enough"


def test_a_dismissal_lasts_until_something_new_happens() -> None:
    basis = suggest(Facts(application())).suggestion.basis  # type: ignore[union-attr]
    gone = Facts(application(), dismissed=frozenset({basis}))
    assert suggest(gone).state == "dismissed"
    new = Facts(application(), dismissed=frozenset({basis}), heard_at=at(5))
    assert suggest(new, at(6)).state == "suggested"


def test_the_day_is_the_users() -> None:
    # 23:30 UTC on the 5th is already the 6th in Lagos, still the 5th in New York.
    facts = Facts(application(), heard_at=datetime(2026, 3, 5, 23, 30, tzinfo=UTC))
    lagos = suggest(facts, at(6), "Africa/Lagos").suggestion
    york = suggest(facts, at(6), "America/New_York").suggestion
    assert lagos is not None and york is not None
    assert (lagos.on, york.on) == (date(2026, 3, 13), date(2026, 3, 12))
    # New York is on summer time by then: 09:00 there is 13:00 UTC.
    assert york.at.astimezone(UTC) == datetime(2026, 3, 12, 13, tzinfo=UTC)


def test_the_intervals_are_settings() -> None:
    settings = Settings(_env_file=None, environment="test", follow_up_after_application_days=21)
    s = plan(Facts(application()), effective(), settings, NOW).suggestion
    assert s is not None and s.on == APPLIED + timedelta(days=21)
