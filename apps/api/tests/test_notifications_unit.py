"""Unit tests for alert scheduling, message rendering and the Telegram client.

No network and no real token: the client is exercised through
``httpx.MockTransport``.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, time, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from support import FakeClock

from screed_api import geo
from screed_api.config import Settings
from screed_api.notifications import facts, schedule
from screed_api.notifications.render import (
    MAX_ENTITIES,
    AlertItem,
    JobCard,
    chunk,
    digest_parts,
    explanation_text,
    job_keyboard,
    render_alert,
    render_digest,
    safe_url,
    salary_text,
)
from screed_api.telegram.client import (
    BAD_REQUEST,
    BLOCKED,
    CONFIGURATION,
    INVALID_CHAT,
    INVALID_FORMAT,
    MAX_MESSAGE_LENGTH,
    RATE_LIMITED,
    RETRYABLE,
    UNKNOWN_OUTCOME,
    SendThrottle,
    TelegramClient,
    TelegramError,
    classify,
    text_length,
)

TOKEN = "123456:TEST-token-value-never-real"


def settings(**overrides: object) -> Settings:
    return Settings(_env_file=None, database_url=None, **overrides)  # type: ignore[call-arg]


def eff(**overrides: object) -> schedule.EffectiveSettings:
    values: dict[str, object] = {
        "enabled": True,
        "paused_until": None,
        "frequency": "immediate",
        "min_score": 75,
        "quiet_start": None,
        "quiet_end": None,
        "timezone": "UTC",
        "digest_time": time(9, 0),
    }
    values.update(overrides)
    return schedule.EffectiveSettings(**values)  # type: ignore[arg-type]


# --- configuration ----------------------------------------------------------------------


def test_telegram_is_disabled_without_a_token_and_blank_values_are_unset() -> None:
    s = settings(telegram_bot_token="", telegram_webhook_secret="  ", public_web_url="")
    assert not s.telegram_enabled
    assert s.telegram_webhook_secret is None and s.public_web_url is None
    assert settings(telegram_bot_token=TOKEN).telegram_enabled
    assert TOKEN not in repr(settings(telegram_bot_token=TOKEN))


@pytest.mark.parametrize(
    "overrides",
    [
        {"notify_default_timezone": "Mars/Olympus"},
        {"notify_default_frequency": "hourly"},
        {"notify_digest_local_time": "25:00"},
        {"telegram_bot_username": "bad name"},
        {"public_web_url": "http://insecure.example"},
        {"telegram_global_messages_per_second": 100},
    ],
)
def test_invalid_notification_settings_are_rejected(overrides: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        settings(**overrides)


# --- scheduling -------------------------------------------------------------------------------


def test_effective_settings_fall_back_to_configured_defaults() -> None:
    s = settings(notify_default_min_score=60, notify_default_timezone="Africa/Lagos")
    e = schedule.effective(None, s)
    assert (e.enabled, e.frequency, e.min_score, e.timezone) == (
        False,
        "immediate",
        60,
        "Africa/Lagos",
    )
    row = SimpleNamespace(
        enabled=True,
        paused_until=None,
        frequency="daily",
        min_score=None,
        quiet_hours_start="22:00",
        quiet_hours_end="07:00",
        timezone=None,
    )
    e = schedule.effective(row, s)
    assert (e.enabled, e.frequency, e.min_score, e.timezone) == (
        True,
        "daily",
        60,
        "Africa/Lagos",
    )
    assert (e.quiet_start, e.quiet_end) == (time(22), time(7))


def test_quiet_hours_crossing_midnight_in_a_local_time_zone() -> None:
    e = eff(quiet_start=time(22), quiet_end=time(7), timezone="Africa/Lagos")  # UTC+1
    late = datetime(2026, 12, 18, 21, 30, tzinfo=UTC)  # 22:30 local
    early = datetime(2026, 12, 19, 5, 0, tzinfo=UTC)  # 06:00 local
    day = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)
    assert schedule.in_quiet_hours(late, e) and schedule.in_quiet_hours(early, e)
    assert not schedule.in_quiet_hours(day, e)
    assert schedule.quiet_hours_end(late, e) == datetime(2026, 12, 19, 6, 0, tzinfo=UTC)
    assert schedule.quiet_hours_end(day, e) == day
    assert schedule.delivery_time(late, e) == datetime(2026, 12, 19, 6, 0, tzinfo=UTC)


def test_same_day_quiet_window() -> None:
    e = eff(quiet_start=time(12), quiet_end=time(14))
    assert schedule.in_quiet_hours(datetime(2026, 12, 19, 13, tzinfo=UTC), e)
    assert not schedule.in_quiet_hours(datetime(2026, 12, 19, 14, tzinfo=UTC), e)


def test_daily_and_weekly_digests_respect_time_zone_and_weekday() -> None:
    e = eff(frequency="daily", timezone="America/New_York")
    before = datetime(2026, 12, 19, 13, 0, tzinfo=UTC)  # 08:00 EST
    after = datetime(2026, 12, 19, 15, 0, tzinfo=UTC)  # 10:00 EST
    assert schedule.delivery_time(before, e) == datetime(2026, 12, 19, 14, 0, tzinfo=UTC)
    assert schedule.delivery_time(after, e) == datetime(2026, 12, 20, 14, 0, tzinfo=UTC)
    weekly = eff(frequency="weekly", timezone="America/New_York")
    monday = schedule.delivery_time(after, weekly)  # 2026-12-19 is a Saturday
    assert monday == datetime(2026, 12, 21, 14, 0, tzinfo=UTC) and monday.weekday() == 0


def test_digest_inside_quiet_hours_moves_to_their_end() -> None:
    e = eff(frequency="daily", quiet_start=time(8), quiet_end=time(10))
    assert schedule.delivery_time(datetime(2026, 12, 19, 7, tzinfo=UTC), e) == datetime(
        2026, 12, 19, 10, tzinfo=UTC
    )


def test_daylight_saving_transitions_keep_local_wall_time() -> None:
    e = eff(frequency="daily", timezone="Europe/Berlin")
    # Before the spring-forward (29 March 2026), 09:00 CET = 08:00 UTC; after, CEST = 07:00 UTC.
    assert schedule.delivery_time(datetime(2026, 3, 28, 12, tzinfo=UTC), e) == datetime(
        2026, 3, 29, 7, 0, tzinfo=UTC
    )
    assert schedule.delivery_time(datetime(2026, 3, 27, 12, tzinfo=UTC), e) == datetime(
        2026, 3, 28, 8, 0, tzinfo=UTC
    )
    # A wall time inside the spring-forward gap resolves to just after the gap,
    # never before the requested local time.
    gap = schedule.at_local(datetime(2026, 3, 29).date(), time(2, 30), e.tz)
    assert gap == datetime(2026, 3, 29, 1, 30, tzinfo=UTC)
    # Quiet hours ending during the fall-back hour (25 October 2026).
    quiet = eff(quiet_start=time(1), quiet_end=time(2, 30), timezone="Europe/Berlin")
    inside = datetime(2026, 10, 24, 23, 30, tzinfo=UTC)  # 01:30 CEST
    assert schedule.in_quiet_hours(inside, quiet)
    assert schedule.quiet_hours_end(inside, quiet) == datetime(2026, 10, 25, 0, 30, tzinfo=UTC)


def test_expiry_and_retry_backoff() -> None:
    s = settings(
        notify_expiry_hours=72, notify_retry_base_seconds=60, notify_retry_max_seconds=3600
    )
    now = datetime(2026, 12, 19, tzinfo=UTC)
    assert schedule.expiry_time(now, now, eff(), s) == now + timedelta(hours=72)
    digest_at = now + timedelta(hours=9)
    assert schedule.expiry_time(digest_at, now, eff(frequency="daily"), s) == digest_at + timedelta(
        hours=72
    )
    assert [schedule.retry_delay(a, s).total_seconds() for a in (1, 2, 3, 7, 20)] == [
        60,
        120,
        240,
        3600,
        3600,
    ]
    assert schedule.retry_delay(1, s, retry_after=90).total_seconds() == 90
    assert schedule.retry_delay(3, s, retry_after=5).total_seconds() == 240


def test_pause_state() -> None:
    now = datetime(2026, 12, 19, tzinfo=UTC)
    assert eff(paused_until=now + timedelta(hours=1)).is_paused(now)
    assert not eff(paused_until=now).is_paused(now)


# --- rendering ----------------------------------------------------------------------------------


def card(**overrides: object) -> JobCard:
    values: dict[str, object] = {"id": uuid4(), "title": "Backend Engineer"}
    values.update(overrides)
    return JobCard(**values)  # type: ignore[arg-type]


def test_alert_escapes_html_and_omits_missing_fields() -> None:
    job = card(
        title="<script>alert(1)</script> & Co",
        company="Acme <b>",
        work_mode="remote",
        apply_url="javascript:alert(1)",
    )
    message = render_alert(AlertItem(job, 88, "strong", ("Title <matches>",)), web_url=None)
    assert "<script>" not in message.text and "&lt;script&gt;" in message.text
    assert "Acme &lt;b&gt;" in message.text and "Title &lt;matches&gt;" in message.text
    assert "💰" not in message.text  # no salary → no salary line
    assert "🗓" not in message.text  # no publication date
    assert "88/100" in message.text
    buttons = [b for row in message.reply_markup["inline_keyboard"] for b in row]
    assert not any(b.get("text") == "Apply" for b in buttons)  # unsafe URL dropped
    assert not any("SCREED" in b["text"] for b in buttons)  # no web URL configured


def test_alert_shows_full_facts_and_buttons() -> None:
    job = card(
        company="Acme",
        city="Lagos",
        country_code="NG",
        work_mode="hybrid",
        employment_type="full_time",
        salary_min=Decimal("100000"),
        salary_max=Decimal("150000"),
        salary_currency="usd",
        salary_period="year",
        published_at=datetime(2026, 12, 1, tzinfo=UTC),
        apply_url="https://jobs.example/apply?id=1&x=2",
    )
    message = render_alert(
        AlertItem(job, 91, "strong", ("a", "b", "c"), kind="job_reopened"),
        web_url="https://screed.example",
    )
    text = message.text
    assert "Reopened job" in text and "Lagos, NG · Hybrid" in text and "Full-time" in text
    assert "USD 100,000–150,000 / year" in text and "Published 01 Dec 2026" in text
    assert "a; b" in text and "c" not in text.split("Why:")[1]  # at most two reasons
    buttons = [b for row in message.reply_markup["inline_keyboard"] for b in row]
    assert {"text": "Apply", "url": "https://jobs.example/apply?id=1&x=2"} in buttons
    assert {"text": "View on SCREED", "url": f"https://screed.example/jobs/{job.id}"} in buttons
    assert all(len(b.get("callback_data", "")) <= 64 for b in buttons)


def test_salary_variants() -> None:
    assert (
        salary_text(card(salary_min=Decimal(5000), salary_currency="EUR", salary_period="month"))
        == "EUR from 5,000 / month"
    )
    assert (
        salary_text(card(salary_max=Decimal(90), salary_currency="GBP", salary_period="hour"))
        == "GBP up to 90 / hour"
    )
    assert salary_text(card(salary_min=Decimal(10))) is None  # no currency → not shown


def test_digest_shows_everything_escaped() -> None:
    items = [AlertItem(card(title=f"Job {i} <x>"), 80, "strong") for i in range(30)]
    message = render_digest(items, frequency="weekly")
    assert message.text.startswith("<b>📬 Weekly job digest · 30 new matches</b>")
    assert message.text.count("&lt;x&gt;") == 30 and "<x>" not in message.text


def test_long_content_is_truncated_and_chunked_within_limits() -> None:
    explanation = {"score": 70, "category": "partial", "matched": ["m" * 900] * 8}
    text = explanation_text(card(title="T" * 500), explanation)
    assert len(text) <= MAX_MESSAGE_LENGTH and text.endswith("…")
    parts = chunk("line\n" * 2000 + "x" * 5000)
    assert all(len(p) <= MAX_MESSAGE_LENGTH for p in parts)
    assert "".join(p.replace("\n", "") for p in parts) == "line" * 2000 + "x" * 5000


def test_safe_url_allows_only_http_schemes() -> None:
    assert safe_url("https://a.example") == "https://a.example"
    assert safe_url("HTTP://a.example") == "HTTP://a.example"
    for bad in (
        "javascript:x",
        "data:text/html,x",
        "tg://resolve",
        "",
        None,
        "https://" + "a" * 3000,
    ):
        assert safe_url(bad) is None
    assert job_keyboard(card(), web_url=None)["inline_keyboard"][0][0]["callback_data"].startswith(
        "why:"
    )


# --- Telegram client ---------------------------------------------------------------------------


def client_with(handler) -> TelegramClient:  # noqa: ANN001
    return TelegramClient(TOKEN, transport=httpx.MockTransport(handler))


def reply(status: int, body: object) -> httpx.Response:
    return httpx.Response(status, json=body)


def test_send_message_posts_html_with_disabled_previews() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        seen["body"] = json.loads(request.content)
        return reply(200, {"ok": True, "result": {"message_id": 42, "chat": {"id": 7}}})

    sent = client_with(handler).send_message(7, "<b>hi</b>", reply_markup={"inline_keyboard": []})
    assert sent.message_id == 42
    assert seen["path"] == f"/bot{TOKEN}/sendMessage"
    assert seen["body"] == {
        "chat_id": 7,
        "text": "<b>hi</b>",
        "parse_mode": "HTML",
        "link_preview_options": {"is_disabled": True},
        "reply_markup": {"inline_keyboard": []},
    }


@pytest.mark.parametrize(
    ("status", "description", "kind", "permanent"),
    [
        (429, "Too Many Requests: retry after 5", RATE_LIMITED, False),
        (403, "Forbidden: bot was blocked by the user", BLOCKED, True),
        (400, "Bad Request: chat not found", INVALID_CHAT, True),
        (400, "Bad Request: can't parse entities: unexpected end tag", INVALID_FORMAT, True),
        (400, "Bad Request: message is too long", INVALID_FORMAT, True),
        (400, "Bad Request: wrong file id", BAD_REQUEST, True),
        (401, "Unauthorized", CONFIGURATION, False),
        (404, "Not Found", CONFIGURATION, False),
        (409, "Conflict", RETRYABLE, False),
        # Telegram's gateway answers 5xx for requests that it may have passed on.
        (500, "Internal Server Error", UNKNOWN_OUTCOME, False),
        (502, "Bad Gateway", UNKNOWN_OUTCOME, False),
    ],
)
def test_error_classification(status: int, description: str, kind: str, permanent: bool) -> None:
    assert classify(status, description) == kind
    body = {"ok": False, "error_code": status, "description": description}
    if status == 429:
        body["parameters"] = {"retry_after": 5}
    with pytest.raises(TelegramError) as caught:
        client_with(lambda request: reply(status, body)).send_message(1, "x")
    assert caught.value.kind == kind and caught.value.permanent is permanent
    assert caught.value.retry_after == (5 if status == 429 else None)
    assert TOKEN not in str(caught.value)


@pytest.mark.parametrize(
    ("failure", "kind"),
    [
        (httpx.ConnectTimeout, RETRYABLE),
        (httpx.ConnectError, RETRYABLE),
        (httpx.PoolTimeout, RETRYABLE),
        (httpx.ProxyError, RETRYABLE),
        # The request left, or part of it did: Telegram may have accepted it.
        (httpx.ReadTimeout, UNKNOWN_OUTCOME),
        (httpx.WriteTimeout, UNKNOWN_OUTCOME),
        (httpx.ReadError, UNKNOWN_OUTCOME),
        (httpx.WriteError, UNKNOWN_OUTCOME),
        (httpx.RemoteProtocolError, UNKNOWN_OUTCOME),
        (httpx.DecodingError, UNKNOWN_OUTCOME),
    ],
)
def test_only_errors_before_sending_are_retryable_and_none_leaks_the_url(
    failure: type[Exception], kind: str
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise failure(f"failed for {request.url}")  # the URL contains the token

    with pytest.raises(TelegramError) as caught:
        client_with(handler).send_message(1, "x")
    assert caught.value.kind == kind and not caught.value.permanent
    assert TOKEN not in str(caught.value) and caught.value.__cause__ is None
    assert TOKEN not in repr(client_with(handler))


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, content=b"<html>proxy error</html>"),
        httpx.Response(200, json={"ok": True}),
        httpx.Response(200, json={"ok": True, "result": {"no": "message_id"}}),
        httpx.Response(200, json=["not", "an", "object"]),
        httpx.Response(504, content=b"<html>gateway timeout</html>"),
    ],
)
def test_an_unreadable_answer_is_an_unknown_outcome(response: httpx.Response) -> None:
    with pytest.raises(TelegramError) as caught:
        client_with(lambda request: response).send_message(1, "x")
    assert caught.value.kind == UNKNOWN_OUTCOME


def test_oversized_or_empty_text_is_rejected_before_sending() -> None:
    calls: list[object] = []
    client = client_with(lambda request: calls.append(request) or reply(200, {}))
    for text in ("", "x" * (MAX_MESSAGE_LENGTH + 1), "<b>" + "&amp;" * 4097 + "</b>"):
        with pytest.raises(TelegramError) as caught:
            client.send_message(1, text)
        assert caught.value.kind == INVALID_FORMAT
    assert calls == []


def test_from_settings_requires_a_token() -> None:
    assert TelegramClient.from_settings(settings()) is None
    assert TelegramClient.from_settings(settings(telegram_bot_token=TOKEN)) is not None


# --- throttle -----------------------------------------------------------------------------------


def test_throttle_paces_globally_per_chat_and_after_rate_limits() -> None:
    clock = FakeClock()
    throttle = SendThrottle(10, 1.0, monotonic=clock.monotonic, sleep=clock.sleep)
    start = clock.now
    for chat in ("a", "b", "c"):
        throttle.wait(chat)
    assert clock.now - start == pytest.approx(0.2)  # 10/s globally
    throttle.wait("a")  # same chat: at least 1 s after its previous message
    assert clock.now - start == pytest.approx(1.0)
    throttle.pause(30)
    assert throttle.paused_for() == pytest.approx(30)
    throttle.wait("d")
    assert clock.now - start == pytest.approx(31.0)
    assert throttle.paused_for() == 0


def test_throttle_memory_is_bounded() -> None:
    clock = FakeClock()
    throttle = SendThrottle(1000, 1.0, monotonic=clock.monotonic, sleep=clock.sleep, max_chats=5)
    for chat in range(20):
        throttle.wait(chat)
    assert len(throttle._next_chat) == 5


# --- logging -------------------------------------------------------------------------------------


def test_bot_tokens_never_reach_log_output(capsys: pytest.CaptureFixture[str]) -> None:
    import logging

    from screed_api.logging_config import configure_logging, redact

    long_token = "123456789:AAH" + "x" * 32
    assert redact(f"POST https://api.telegram.org/bot{long_token}/sendMessage") == (
        "POST https://api.telegram.org/bot<redacted>/sendMessage"
    )
    root = logging.getLogger()
    saved = (root.handlers[:], root.level)
    try:
        configure_logging(settings(log_format="json"))
        assert logging.getLogger("httpx").getEffectiveLevel() == logging.WARNING
        logging.getLogger("screed.test").warning("calling %s", f"/bot{long_token}/getMe")
        output = capsys.readouterr().err
        assert "bot<redacted>" in output and long_token not in output
    finally:
        root.handlers[:], _ = saved
        root.setLevel(saved[1])


# --- material facts and update alerts (D-033) ---------------------------------------------------


def fact_job(**overrides: object) -> SimpleNamespace:
    values: dict[str, object] = {
        "salary_min": Decimal("50000.00"),
        "salary_max": Decimal("70000"),
        "salary_currency": "usd",
        "salary_period": "year",
        "country_code": "ng",
        "city": "Lagos",
        "location_text": "Lagos,  Nigeria",
        "work_mode": "hybrid",
        "employment_type": "full_time",
        "closes_at": datetime(2027, 1, 31, 12, 0, 0, 123456, tzinfo=UTC),
        "skills": ["Python", "PostgreSQL"],
        "required_qualifications": ["3+ years of Python.", "BSc in CS"],
        "preferred_qualifications": [],
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_material_facts_are_normalized_and_serializable() -> None:
    snapshot = facts.material_facts(fact_job())  # type: ignore[arg-type]
    assert json.loads(json.dumps(snapshot)) == snapshot
    assert snapshot["salary"] == {
        "min": "50000",
        "max": "70000",
        "currency": "USD",
        "period": "year",
    }
    assert snapshot["location"] == {"country": "NG", "city": "lagos", "text": "lagos, nigeria"}
    assert snapshot["closes_at"] == "2027-01-31T12:00:00+00:00"
    assert snapshot["skills"] == ["postgresql", "python"]
    assert snapshot["required_qualifications"] == ["3+ years of python", "bsc in cs"]


@pytest.mark.parametrize(
    "overrides",
    [
        {"location_text": "  lagos, NIGERIA "},
        {"skills": ["postgresql", " PYTHON ", "Python"]},
        {"required_qualifications": ["BSc in CS;", "• 3+ years of  Python"]},
        {"salary_min": Decimal("50000"), "salary_currency": "USD"},
        {"closes_at": datetime(2027, 1, 31, 13, 0, tzinfo=timezone(timedelta(hours=1)))},
        {"city": "LAGOS"},
    ],
)
def test_cosmetic_differences_are_not_changes(overrides: dict[str, object]) -> None:
    old = facts.material_facts(fact_job())  # type: ignore[arg-type]
    new = facts.material_facts(fact_job(**overrides))  # type: ignore[arg-type]
    assert facts.changes(old, new) == []


@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        ({"salary_max": Decimal("80000")}, ["salary"]),
        ({"salary_currency": "EUR"}, ["salary"]),
        ({"salary_period": "month"}, ["salary"]),
        ({"country_code": "KE"}, ["location"]),
        ({"city": "Abuja", "location_text": "Abuja"}, ["location"]),
        ({"work_mode": "remote"}, ["work arrangement"]),
        ({"employment_type": "contract"}, ["employment type"]),
        ({"closes_at": None}, ["closing date"]),
        ({"skills": ["Python", "Go"]}, ["skills"]),
        ({"required_qualifications": ["BSc in CS"]}, ["required qualifications"]),
        ({"preferred_qualifications": ["AWS certification"]}, ["preferred qualifications"]),
        (
            {"salary_min": None, "work_mode": "on_site", "skills": []},
            ["salary", "work arrangement", "skills"],
        ),
    ],
)
def test_material_changes_are_detected(overrides: dict[str, object], expected: list[str]) -> None:
    old = facts.material_facts(fact_job())  # type: ignore[arg-type]
    new = facts.material_facts(fact_job(**overrides))  # type: ignore[arg-type]
    assert facts.changes(old, new) == expected


def test_no_baseline_or_another_facts_version_is_never_a_change() -> None:
    new = facts.material_facts(fact_job())  # type: ignore[arg-type]
    assert facts.changes(None, new) == []
    assert facts.changes({}, new) == []
    assert facts.changes({**new, "v": 0, "work_mode": "remote"}, new) == []


def test_update_alert_and_digest_show_what_changed() -> None:
    job = card(title="Backend <Engineer>")
    alert = render_alert(
        AlertItem(job, 82, "strong", kind="job_updated", changes=("salary", "closing date")),
        web_url=None,
    )
    assert alert.text.startswith("<b>✏️ Updated job · 82/100</b>")
    assert "<b>Changed:</b> salary, closing date" in alert.text
    digest = render_digest(
        [
            AlertItem(job, 82, "strong", kind="job_updated", changes=("location",)),
            AlertItem(job, 80, "strong"),
        ],
        frequency="daily",
    )
    assert "2 job alerts" in digest.text and "✏️ updated: location" in digest.text


def test_consolidated_messages_never_cut_a_job_off() -> None:
    web = "https://screed.example"
    items = [
        AlertItem(
            card(
                title=f"Job {i} " + "é&😀" * 70 + f" end{i}.",
                company="C" * 80,
                apply_url="https://jobicy.com/jobs/" + "x" * 150,
                source_credit="Jobicy",
                source_credit_url="https://jobicy.com",
            ),
            80,
            "strong",
        )
        for i in range(55)
    ]
    sizes = digest_parts(items, web_url=web)
    assert sum(sizes) == 55 and len(sizes) > 3
    start = 0
    for size in sizes:
        part = items[start : start + size]
        message = render_digest(part, frequency="daily", web_url=web, first=start + 1, total=55)
        assert f"55 new matches · {start + 1}–{start + size}</b>" in message.text
        assert text_length(message.text) <= MAX_MESSAGE_LENGTH
        for i in range(start, start + size):  # in order, whole title, link and credit
            assert f"\n{i + 1}. <b>Job {i} " in message.text and f" end{i}.</b>" in message.text
        assert message.text.count("https://jobicy.com/jobs/") == size
        assert message.text.count("via <a") == size
        start += size
        if start < 55:  # split only because the next job does not fit
            more = render_digest(items[: size + 1], frequency="daily", web_url=web, total=55)
            assert text_length(more.text) > MAX_MESSAGE_LENGTH - 60


def test_link_addresses_do_not_count_but_the_number_of_links_does() -> None:
    long_link = card(
        title="Dev",
        company="Acme",
        apply_url="https://jobicy.com/jobs/" + "x" * 900,
        source_credit="Jobicy",
        source_credit_url="https://jobicy.com",
    )
    items = [AlertItem(long_link, 80, "strong")] * 60
    sizes = digest_parts(items, web_url="https://screed.example")
    assert sizes == [24, 24, 12]  # four links or bold parts per job
    text = render_digest(items[:24], frequency="daily", web_url="https://screed.example").text
    assert len(text) > MAX_MESSAGE_LENGTH > text_length(text)
    assert text.count("<b>") + text.count("<a ") <= MAX_ENTITIES
    assert digest_parts([], web_url=None) == []


def test_text_length_is_what_telegram_counts() -> None:
    assert text_length('<b>A&amp;B</b> <a href="https://example.com/long">x</a> 😀') == 8


def test_why_this_match_credits_the_source_and_shows_notes() -> None:
    job = card(source_credit="Jobicy", source_credit_url="https://jobicy.com")
    text = explanation_text(
        job, {"score": 74, "category": "partial", "notes": ["Only for candidates in <USA>"]}
    )
    assert 'via <a href="https://jobicy.com">Jobicy</a>' in text
    assert "ℹ️ Only for candidates in &lt;USA&gt;" in text
    assert "via" not in explanation_text(card(), {"score": 1})


def test_consolidated_alert_says_where_a_job_is_and_who_can_apply() -> None:
    def text(**job: object) -> str:
        values = {"city": None, "country_code": None, "location_text": "EMEA", **job}
        item = AlertItem(card(**values), 80, "strong")
        return render_digest([item, item], frequency="immediate").text

    # The stated eligibility already names the place.
    stated = text(eligibility="Only for candidates in EMEA")
    assert "Only for candidates in EMEA" in stated and "EMEA · Only" not in stated
    # Nothing else names it when eligibility is unclear or was never assessed.
    unclear = text(eligibility=geo.UNSPECIFIED_SUMMARY)
    assert f"EMEA · {geo.UNSPECIFIED_SUMMARY}" in unclear
    assert "EMEA" in text(eligibility=None)


def test_a_document_is_uploaded_as_a_file() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 1}})

    client = TelegramClient(TOKEN, transport=httpx.MockTransport(handler))
    client.send_document("42", "Ada - Resume.pdf", b"%PDF-1.4 test")
    [request] = seen
    assert request.url.path.endswith("/sendDocument")
    assert request.headers["content-type"].startswith("multipart/form-data")
    body = request.content
    assert b'name="chat_id"' in body and b"42" in body
    assert b'filename="Ada - Resume.pdf"' in body and b"%PDF-1.4 test" in body


def test_editing_a_message_to_the_same_text_is_not_an_error() -> None:
    def answer(description: str) -> TelegramClient:
        body = {"ok": False, "error_code": 400, "description": description}
        return TelegramClient(
            TOKEN, transport=httpx.MockTransport(lambda _: httpx.Response(400, json=body))
        )

    answer("Bad Request: message is not modified: same").edit_message_text(1, 5, "x")
    with pytest.raises(TelegramError):
        answer("Bad Request: message to edit not found").edit_message_text(1, 5, "x")
