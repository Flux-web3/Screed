"""Telegram bot conversation logic.

``handle_update`` runs inside the webhook's database transaction and returns
the replies to send *after* commit; it never calls Telegram itself and never
runs matching or ingestion. Identity comes only from the update's ``from.id``,
which is trusted because the webhook verified Telegram's secret token.

Discovery reuses stored matches (``current_match_condition``) and the matching
engine's own explanation; settings changes go through
``notifications.service`` with the same validation as the HTTP API.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from screed_api.api.search import SearchParams, build_search
from screed_api.applications import activity, calendar, follow_up, offers
from screed_api.applications import service as applications
from screed_api.applications.service import ApplicationError, NewApplication
from screed_api.auth.service import has_password
from screed_api.captures import checks
from screed_api.captures import service as captures
from screed_api.config import Settings
from screed_api.matching.engine import evaluate
from screed_api.matching.service import current_match_condition, facts_for_job
from screed_api.models import (
    Application,
    ApplicationEvent,
    ApplicationInterview,
    CapturedVacancy,
    Job,
    JobMatch,
    Notification,
    PreferenceProfile,
    SavedJob,
    SavedSearch,
    User,
    UserNotificationSettings,
)
from screed_api.models.application import (
    APPLICATION_STATUSES,
    CLOSED_STATUSES,
    OPEN_OFFER_STATUSES,
    UNSENT_STATUSES,
)
from screed_api.notifications import schedule, service
from screed_api.notifications.cards import load_cards
from screed_api.notifications.render import (
    credit_html,
    due_buttons,
    esc,
    explanation_text,
    job_detail,
    miniapp_button,
    salary_text,
)
from screed_api.preferences import AlertSettingsUpdate, load_criteria
from screed_api.telegram import identity
from screed_api.telegram.client import UNKNOWN_OUTCOME

LIST_LIMIT = 5
HIGH_MATCH_SCORE = 80
DEFAULT_PAUSE = timedelta(days=7)
_DURATION = re.compile(r"^(\d{1,3})([hd])$")
_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")

HELP = (
    "<b>SCREED bot</b>\n"
    "/menu — main menu\n"
    "/jobs [keywords] — search jobs\n"
    "/recommendations — latest matches\n"
    "/top — your highest matches\n"
    "/saved — saved jobs\n"
    "/searches — saved searches and their alerts\n"
    "/settings — account and alert settings\n"
    "/alerts — edit your job alerts (or /alerts on|off)\n"
    "/pause [12h|3d] · /resume\n"
    "/minscore 0-100\n"
    "/frequency immediate|daily|weekly\n"
    "/quiet 22:00-07:00 | off\n"
    "/timezone Europe/Berlin\n"
    "/history — recent alerts\n"
    "/applications — your application pipeline\n"
    "/interviews — upcoming interviews\n"
    "/followups — follow-ups due\n"
    "/calendar — the next two weeks\n"
    "/add — add a job you found elsewhere: send its link or text\n"
    "/workspace — open the application workspace\n"
    "/profile — profile completeness and resume import\n"
    "/prep — interview preparation plans\n"
    "/documents — resumes and cover letters (opens the app)\n"
    "/unlink — disconnect this Telegram account"
)


@dataclass
class Reply:
    chat_id: int
    text: str
    reply_markup: dict[str, Any] | None = None


@dataclass
class Edit:
    """Replaces a message the bot sent earlier (the alert settings panel)."""

    chat_id: int
    message_id: int
    text: str
    reply_markup: dict[str, Any] | None = None


@dataclass
class CallbackAnswer:
    callback_query_id: str
    text: str | None = None


@dataclass
class BotResult:
    kind: str
    telegram_user_id: int | None = None
    outcome: str = "ignored"
    actions: list[Reply | Edit | CallbackAnswer] = field(default_factory=list)


class _Ctx:
    def __init__(
        self, session: Session, settings: Settings, now: datetime, chat_id: int, user: User | None
    ) -> None:
        self.session, self.settings, self.now, self.chat_id, self.user = (
            session,
            settings,
            now,
            chat_id,
            user,
        )
        self.actions: list[Reply | Edit | CallbackAnswer] = []

    def say(self, text: str, markup: dict[str, Any] | None = None) -> None:
        self.actions.append(Reply(self.chat_id, text, markup))


def _link_hint(settings: Settings) -> str:
    where = (
        f' at <a href="{esc(settings.public_web_url)}">SCREED</a>'
        if settings.public_web_url
        else " in SCREED"
    )
    return (
        f"Open your account settings{where}, choose <b>Connect Telegram</b>, and follow the link. "
        "Links expire after a few minutes and work once."
    )


def handle_update(
    session: Session, settings: Settings, update: dict[str, Any], now: datetime
) -> BotResult:
    if isinstance(update.get("message"), dict):
        return _on_message(session, settings, update["message"], now)
    if isinstance(update.get("callback_query"), dict):
        return _on_callback(session, settings, update["callback_query"], now)
    return BotResult(kind="other")


def _sender(payload: dict[str, Any]) -> tuple[int | None, str | None, bool]:
    sender = payload.get("from") or {}
    user_id = sender.get("id")
    if not isinstance(user_id, int):
        return None, None, False
    username = sender.get("username")
    return user_id, username if isinstance(username, str) else None, bool(sender.get("is_bot"))


def _active_user(session: Session, telegram_user_id: int) -> User | None:
    user = service.user_for_telegram(session, telegram_user_id)
    return user if user is not None and user.status == "active" else None


# --- messages ---------------------------------------------------------------------------


def _on_message(
    session: Session, settings: Settings, message: dict[str, Any], now: datetime
) -> BotResult:
    tg_user, username, is_bot = _sender(message)
    chat = message.get("chat") or {}
    chat_id, chat_type = chat.get("id"), chat.get("type")
    text = message.get("text")
    result = BotResult(kind="message", telegram_user_id=tg_user)
    if (
        chat_type == "private"
        and text is None
        and (message.get("photo") or message.get("document"))
    ):
        text = "/add file"  # answered with where to upload it; the file is never downloaded
    if tg_user is None or is_bot or not isinstance(chat_id, int) or not isinstance(text, str):
        return result
    command, _, argument = text.strip().partition(" ")
    command = command.split("@", 1)[0].lower()
    argument = argument.strip()

    if chat_type != "private":
        if command == "/start" and argument:
            # Counted as a failed attempt: link codes must be used in a private chat.
            service.consume_link(
                session,
                settings,
                code=argument,
                telegram_user_id=tg_user,
                chat_id=chat_id,
                chat_type=str(chat_type),
                username=username,
                now=now,
            )
            result.actions.append(
                Reply(chat_id, "For your privacy, link SCREED in a private chat with this bot.")
            )
            result.outcome = "link_refused_not_private"
        return result

    if (
        command == "/start"
        and argument
        and not argument.startswith((identity.LOGIN_CODE_PREFIX, "open_"))
    ):
        # Linking an existing website account: never create a Telegram account first.
        ctx = _Ctx(session, settings, now, chat_id, _active_user(session, tg_user))
        result.outcome = _start(ctx, argument, tg_user, username)
        result.actions = ctx.actions
        return result

    account = identity.ensure_account(
        session,
        telegram_user_id=tg_user,
        now=now,
        via="bot",
        chat_id=chat_id,
        username=username,
    )
    user = account.user if account.user.status == "active" else None
    ctx = _Ctx(session, settings, now, chat_id, user)
    if user is None:
        ctx.say("This SCREED account is disabled.")
        result.outcome, result.actions = "account_disabled", ctx.actions
        return result
    if not account.created and service.reactivate_channel(
        session, user_id=user.id, chat_id=str(chat_id), now=now
    ):
        ctx.say("Welcome back — alert delivery to this chat is active again.")

    if command == "/start":
        result.outcome = _start(ctx, argument, tg_user, username, created=account.created)
    elif command == "/help":
        ctx.say(HELP, _menu_markup(settings))
        result.outcome = "help"
    elif command == "/menu":
        _cmd_menu(ctx, "")
        result.outcome = "menu"
    elif not text.startswith("/") and _is_vacancy(message, text):
        result.outcome = _capture(ctx, text, _hidden_link(message))
    elif not text.startswith("/"):
        # Plain text is a job search: the most natural thing to type to a job bot.
        _cmd_jobs(ctx, text.strip()[:120])
        result.outcome = "search"
    else:
        handler = COMMANDS.get(command)
        if handler is None:
            ctx.say("Unknown command. Send /help for the list.")
            result.outcome = "unknown_command"
        else:
            handler(ctx, argument)
            result.outcome = command.lstrip("/")
    result.actions = ctx.actions
    return result


LINK_MESSAGES = {
    "invalid": "This link is not valid. Create a new one from your SCREED account settings.",
    "used": "This link was already used or replaced. Create a new one from your SCREED account settings.",
    "expired": "This link has expired. Create a new one from your SCREED account settings.",
    "linked_elsewhere": "This Telegram account already has its own SCREED account. Sign in to the website with Telegram instead of creating a separate website account.",
    "account_has_other": "That SCREED account is already linked to a different Telegram account.",
    "account_inactive": "That SCREED account is not active.",
    "not_private": "For your privacy, link SCREED in a private chat with this bot.",
}


def _start(
    ctx: _Ctx, code: str, tg_user: int, username: str | None, *, created: bool = False
) -> str:
    if code.startswith(identity.LOGIN_CODE_PREFIX):
        return _start_web_login(ctx, code)
    if code and code.isalnum() is False and code.replace("_", "").replace("-", "").isalnum():
        pass
    if code.startswith("open_"):
        code = ""
    if code:
        outcome = service.consume_link(
            ctx.session,
            ctx.settings,
            code=code,
            telegram_user_id=tg_user,
            chat_id=ctx.chat_id,
            chat_type="private",
            username=username,
            now=ctx.now,
        )
        if not outcome.ok:
            ctx.say(LINK_MESSAGES.get(outcome.reason, LINK_MESSAGES["invalid"]))
            return f"link_{outcome.reason}"
        ctx.user = ctx.session.get(User, outcome.user_id)
        eff = schedule.effective(service.settings_row(ctx.session, outcome.user_id), ctx.settings)
        lines = ["✅ <b>Your SCREED account is linked.</b>"]
        if eff.enabled:
            lines.append("Job alerts will arrive here. Send /alerts to change or stop them.")
        else:
            lines.append("Job alerts are off. Send /alerts on to receive matching jobs here.")
        lines.append("Send /help for everything this bot can do.")
        ctx.say("\n".join(lines))
        return "linked" if outcome.reason == "linked" else "link_already_linked"
    if created:
        ctx.say(
            "👋 <b>Welcome to SCREED.</b>\n\n"
            "Your account is ready — your Telegram account is your SCREED login, "
            "no password needed.\n\n"
            "• Type what you are looking for (for example <i>python remote</i>) to search jobs.\n"
            "• Open the app for your profile, preferences, applications and documents.\n"
            "• Job alerts are off. Once you have set your preferences, send /alerts to turn "
            "them on.",
            _menu_markup(ctx.settings),
        )
        return "start_new_account"
    ctx.say("👋 Welcome back to SCREED.\n\n" + _settings_text(ctx), _menu_markup(ctx.settings))
    return "start_existing"


def _start_web_login(ctx: _Ctx, code: str) -> str:
    assert ctx.user is not None
    request = identity.pending_login(ctx.session, code=code, now=ctx.now)
    if request is None:
        ctx.say("This sign-in link has expired or was already used. Start again on the website.")
        return "web_login_invalid"
    ctx.say(
        "🔐 <b>Sign in to the SCREED website?</b>\n\n"
        f"Only approve if the website shows the word <b>{esc(request.confirm_word)}</b> "
        "and you started this sign-in yourself.",
        {
            "inline_keyboard": [
                [
                    {"text": "✅ Approve", "callback_data": f"weblogin:yes:{request.id}"},
                    {"text": "✖ Decline", "callback_data": f"weblogin:no:{request.id}"},
                ]
            ]
        },
    )
    return "web_login_prompt"


def _settings_text(ctx: _Ctx) -> str:
    assert ctx.user is not None
    eff = schedule.effective(service.settings_row(ctx.session, ctx.user.id), ctx.settings)
    profiles = ctx.session.scalars(
        select(PreferenceProfile.name).where(
            PreferenceProfile.user_id == ctx.user.id, PreferenceProfile.is_active.is_(True)
        )
    ).all()
    quiet = (
        f"{eff.quiet_start.strftime('%H:%M')}–{eff.quiet_end.strftime('%H:%M')}"
        if eff.quiet_start and eff.quiet_end
        else "off"
    )
    lines = [
        "<b>Account</b>: linked ✅",
        f"<b>Alerts</b>: {'on' if eff.enabled else 'off'}"
        + (
            f" (paused until {eff.paused_until.astimezone(eff.tz).strftime('%d %b %H:%M')})"
            if eff.is_paused(ctx.now) and eff.paused_until
            else ""
        ),
        f"<b>Frequency</b>: {eff.frequency}",
        f"<b>Minimum score</b>: {eff.min_score}",
        f"<b>Quiet hours</b>: {quiet}",
        f"<b>Time zone</b>: {esc(eff.timezone)}",
        f"<b>Active preference profiles</b>: {esc(', '.join(profiles)) if profiles else 'none — create one in SCREED'}",
    ]
    return "\n".join(lines)


#: Choices offered as buttons; any other value can be typed (/minscore 55).
SCORE_CHOICES = (50, 60, 70, 80)
FREQUENCY_CHOICES = (("immediate", "As found"), ("daily", "Daily"), ("weekly", "Weekly"))
QUIET_NIGHT = ("22:00", "07:00")


def _alerts_markup(ctx: _Ctx) -> dict[str, Any]:
    """Buttons that edit the alert settings; each press updates the message."""
    assert ctx.user is not None
    eff = schedule.effective(service.settings_row(ctx.session, ctx.user.id), ctx.settings)

    def button(label: str, data: str, chosen: bool = False) -> dict[str, Any]:
        return {"text": f"✓ {label}" if chosen else label, "callback_data": f"alerts:{data}"}

    rows: list[list[dict[str, Any]]] = [
        [button("🔕 Turn alerts off", "off") if eff.enabled else button("🔔 Turn alerts on", "on")]
    ]
    if eff.enabled:
        rows.append(
            [button(f"{n}%+", f"min:{n}", chosen=eff.min_score == n) for n in SCORE_CHOICES]
        )
        rows.append(
            [button(label, f"freq:{key}", eff.frequency == key) for key, label in FREQUENCY_CHOICES]
        )
        rows.append(
            [button("▶️ Resume now", "resume")]
            if eff.is_paused(ctx.now)
            else [button("⏸ Pause 1 day", "pause:1"), button("⏸ Pause 1 week", "pause:7")]
        )
        rows.append(
            [button("🌙 Turn quiet hours off", "quiet:off")]
            if eff.quiet_start
            else [button(f"🌙 Quiet {QUIET_NIGHT[0]}–{QUIET_NIGHT[1]}", "quiet:on")]
        )
    more = _miniapp_button(ctx.settings, "alerts", "All alert settings")
    if more:
        rows.append([more])
    return {"inline_keyboard": rows}


def _cmd_settings(ctx: _Ctx, _: str) -> None:
    ctx.say(_settings_text(ctx), _alerts_markup(ctx))


def _on_alerts(ctx: _Ctx, value: str, message_id: Any) -> tuple[str | None, str]:
    """A press on the settings panel. ``value`` comes from the client, so only
    the offered choices are accepted."""
    assert ctx.user is not None
    if value == "open":
        _cmd_settings(ctx, "")
        return None, "alerts_opened"
    name, _, choice = value.partition(":")
    answer: str
    if value in ("on", "off"):
        _apply(ctx, enabled=value == "on")
        answer = "Alerts are on, for new jobs from now" if value == "on" else "Alerts are off"
    elif name == "min" and choice in {str(n) for n in SCORE_CHOICES}:
        _apply(ctx, min_score=int(choice))
        answer = f"Matches of {choice}% and above"
    elif name == "freq" and choice in dict(FREQUENCY_CHOICES):
        _apply(ctx, frequency=choice)
        answer = f"How often: {dict(FREQUENCY_CHOICES)[choice].lower()}"
    elif name == "pause" and choice in ("1", "7"):
        until = ctx.now + timedelta(days=int(choice))
        service.pause(ctx.session, user_id=ctx.user.id, until=until, now=ctx.now)
        answer = "Alerts paused"
    elif value == "resume":
        service.resume(ctx.session, user_id=ctx.user.id, now=ctx.now)
        answer = "Alerts resumed"
    elif name == "quiet" and choice in ("on", "off"):
        start, end = QUIET_NIGHT if choice == "on" else (None, None)
        _apply(ctx, quiet_hours_start=start, quiet_hours_end=end)
        answer = f"Quiet hours {choice}"
    else:
        return None, "unknown_callback"
    text, markup = _settings_text(ctx), _alerts_markup(ctx)
    if isinstance(message_id, int):
        ctx.actions.append(Edit(ctx.chat_id, message_id, text, markup))
    else:  # too old for Telegram to say which message it was
        ctx.say(text, markup)
    return answer, f"alerts_{name}"


def _apply(ctx: _Ctx, **values: Any) -> bool:
    assert ctx.user is not None
    try:
        update_ = AlertSettingsUpdate(**values)
    except ValidationError as error:
        first = error.errors()[0]
        ctx.say(f"⚠️ {esc(first.get('msg', 'Invalid value'))}")
        return False
    service.update_alert_settings(
        ctx.session, ctx.settings, user_id=ctx.user.id, update_=update_, now=ctx.now
    )
    return True


def _alerts_scope(ctx: _Ctx) -> str:
    assert ctx.user is not None
    eff = schedule.effective(service.settings_row(ctx.session, ctx.user.id), ctx.settings)
    return (
        f"New jobs that match you {eff.min_score}% or better will arrive here. "
        "Jobs found before now stay in the app."
    )


def _cmd_alerts(ctx: _Ctx, argument: str) -> None:
    choice = argument.lower()
    if choice not in ("on", "off"):
        _cmd_settings(ctx, "")
        return
    if _apply(ctx, enabled=choice == "on"):
        if choice == "on":
            active = ctx.session.scalar(
                select(PreferenceProfile.id)
                .where(
                    PreferenceProfile.user_id == ctx.user.id,  # type: ignore[union-attr]
                    PreferenceProfile.is_active.is_(True),
                )
                .limit(1)
            )
            note = (
                ""
                if active
                else "\nYou have no active preference profile yet; create one in SCREED to get matches."
            )
            ctx.say(f"🔔 Alerts are on. {_alerts_scope(ctx)}" + note)
        else:
            ctx.say("🔕 Alerts are off. Queued alerts were cancelled.")


def _cmd_pause(ctx: _Ctx, argument: str) -> None:
    assert ctx.user is not None
    duration = DEFAULT_PAUSE
    if argument:
        match = _DURATION.match(argument.lower())
        if not match:
            ctx.say("Usage: /pause, /pause 12h or /pause 3d (at most 90 days)")
            return
        amount, unit = int(match.group(1)), match.group(2)
        duration = timedelta(hours=amount) if unit == "h" else timedelta(days=amount)
    try:
        row = service.pause(ctx.session, user_id=ctx.user.id, until=ctx.now + duration, now=ctx.now)
    except service.NotificationError as error:
        ctx.say(f"⚠️ {esc(error)}")
        return
    eff = schedule.effective(row, ctx.settings)
    assert row.paused_until is not None
    ctx.say(
        f"⏸ Alerts paused until {row.paused_until.astimezone(eff.tz).strftime('%d %b %Y %H:%M')} ({esc(eff.timezone)}). /resume to restart."
    )


def _cmd_resume(ctx: _Ctx, _: str) -> None:
    assert ctx.user is not None
    service.resume(ctx.session, user_id=ctx.user.id, now=ctx.now)
    ctx.say("▶️ Alerts resumed.")


def _cmd_minscore(ctx: _Ctx, argument: str) -> None:
    if not argument.isdigit():
        ctx.say("Usage: /minscore 75  (0–100)")
        return
    if _apply(ctx, min_score=int(argument)):
        ctx.say(f"Minimum match score set to {int(argument)}.")


def _cmd_frequency(ctx: _Ctx, argument: str) -> None:
    if argument.lower() not in ("immediate", "daily", "weekly"):
        ctx.say("Usage: /frequency immediate | daily | weekly")
        return
    if _apply(ctx, frequency=argument.lower()):
        ctx.say(f"Alert frequency set to {argument.lower()}.")


def _cmd_quiet(ctx: _Ctx, argument: str) -> None:
    if argument.lower() == "off":
        if _apply(ctx, quiet_hours_start=None, quiet_hours_end=None):
            ctx.say("Quiet hours turned off.")
        return
    start, sep, end = argument.partition("-")
    if not sep:
        ctx.say("Usage: /quiet 22:00-07:00  or  /quiet off")
        return
    if _apply(ctx, quiet_hours_start=start.strip(), quiet_hours_end=end.strip()):
        ctx.say(f"Quiet hours set to {esc(start.strip())}–{esc(end.strip())} (your time zone).")


def _cmd_timezone(ctx: _Ctx, argument: str) -> None:
    if not argument:
        ctx.say("Usage: /timezone Europe/Berlin  (an IANA time zone name)")
        return
    if _apply(ctx, timezone=argument):
        ctx.say(f"Time zone set to {esc(argument)}.")


def _cmd_unlink(ctx: _Ctx, _: str) -> None:
    if ctx.user is not None and not has_password(ctx.session, ctx.user.id):
        ctx.say(service.ONLY_SIGN_IN_METHOD)
        return
    ctx.say(
        "Disconnect this Telegram account from SCREED? Alerts stop; your SCREED account, "
        "preferences and saved jobs are kept.",
        {
            "inline_keyboard": [
                [
                    {"text": "Yes, unlink", "callback_data": "unlink:confirm"},
                    {"text": "Cancel", "callback_data": "unlink:cancel"},
                ]
            ]
        },
    )


def _job_list(ctx: _Ctx, rows: list[Any], title: str, empty: str) -> None:
    if not rows:
        ctx.say(empty)
        return
    cards = load_cards(ctx.session, [row.job_id for row in rows])
    lines = [f"<b>{title}</b>"]
    buttons = []
    for index, row in enumerate(rows, start=1):
        card = cards[row.job_id]
        details = [p for p in (card.company, card.location_text, salary_text(card)) if p]
        score = f" · {row.score}/100" if getattr(row, "score", None) is not None else ""
        lines.append(f"\n{index}. <b>{esc(card.title[:200])}</b>{score}")
        facts = [esc(p) for p in details] + [c for c in (credit_html(card),) if c]
        if facts:
            lines.append(" · ".join(facts))
        buttons.append({"text": str(index), "callback_data": f"job:{row.job_id}"})
    ctx.say("\n".join(lines), {"inline_keyboard": [buttons]})


def _default_profile(ctx: _Ctx) -> PreferenceProfile | None:
    assert ctx.user is not None
    return ctx.session.scalar(
        select(PreferenceProfile).where(
            PreferenceProfile.user_id == ctx.user.id, PreferenceProfile.is_default.is_(True)
        )
    )


def _matches(ctx: _Ctx, *, by_score: bool) -> list[Any]:
    profile = _default_profile(ctx)
    if profile is None or not profile.is_active:
        return []
    statement = (
        select(JobMatch.job_id, JobMatch.score)
        .join(Job, Job.id == JobMatch.job_id)
        .where(current_match_condition(profile), JobMatch.user_id == profile.user_id)
    )
    if not ctx.settings.fixture_sources_allowed:
        statement = statement.where(Job.is_synthetic.is_(False))
    if by_score:
        statement = statement.where(JobMatch.score >= HIGH_MATCH_SCORE).order_by(
            JobMatch.score.desc(), JobMatch.job_id
        )
    else:
        statement = statement.where(JobMatch.category.in_(("strong", "partial"))).order_by(
            JobMatch.first_matched_at.desc(), JobMatch.job_id
        )
    return list(ctx.session.execute(statement.limit(LIST_LIMIT)).all())


def _cmd_recommendations(ctx: _Ctx, _: str) -> None:
    _job_list(
        ctx,
        _matches(ctx, by_score=False),
        "Latest recommendations",
        "No current recommendations. Check your preferences in SCREED.",
    )


def _cmd_top(ctx: _Ctx, _: str) -> None:
    _job_list(
        ctx,
        _matches(ctx, by_score=True),
        f"Highest matches (≥ {HIGH_MATCH_SCORE})",
        f"No current matches scoring {HIGH_MATCH_SCORE} or more.",
    )


def _cmd_saved(ctx: _Ctx, _: str) -> None:
    assert ctx.user is not None
    statement = (
        select(SavedJob.job_id)
        .join(Job, Job.id == SavedJob.job_id)
        .where(SavedJob.user_id == ctx.user.id, SavedJob.unsaved_at.is_(None))
        .order_by(SavedJob.saved_at.desc(), SavedJob.id.desc())
        .limit(LIST_LIMIT)
    )
    if not ctx.settings.fixture_sources_allowed:
        statement = statement.where(Job.is_synthetic.is_(False))
    _job_list(
        ctx, list(ctx.session.execute(statement).all()), "Saved jobs", "You have no saved jobs."
    )


def _workspace_markup(
    settings: Settings,
    start: str = "applications",
    label: str = "Open workspace",
    *,
    first: list[list[dict[str, Any]]] | None = None,
    add: bool = False,
) -> dict[str, Any] | None:
    """Opens the page in the Mini App, where the user is already signed in.
    ``first`` rows come before it; ``add`` offers to add an application made
    elsewhere."""
    pages = [_miniapp_button(settings, start, label)]
    if add:
        pages.append(_miniapp_button(settings, "new_application", "Add application"))
    rows = [*(first or []), [b for b in pages if b]]
    rows = [row for row in rows if row]
    return {"inline_keyboard": rows} if rows else None


def _numbered(apps: list[Application]) -> list[list[dict[str, Any]]]:
    """One button per listed application, numbered like the list."""
    return [
        [
            {"text": str(number), "callback_data": f"app:{app.id}"}
            for number, app in enumerate(apps, start=1)
        ]
    ]


def _cmd_applications(ctx: _Ctx, _: str) -> None:
    assert ctx.user is not None
    counts = dict(
        ctx.session.execute(
            select(Application.status, func.count())
            .where(Application.user_id == ctx.user.id, Application.archived_at.is_(None))
            .group_by(Application.status)
        ).all()
    )
    if not counts:
        ctx.say(
            "You have no applications in progress. Find a job with /jobs and choose"
            " <b>I applied</b> or <b>Preparing to apply</b>, or add one you made elsewhere.",
            _workspace_markup(ctx.settings, add=True),
        )
        return
    lines = [f"<b>Applications</b> ({sum(counts.values())})"]
    for name in APPLICATION_STATUSES:
        if counts.get(name):
            lines.append(f"• {name.capitalize()}: {counts[name]}")
    recent = list(
        ctx.session.scalars(
            select(Application)
            .where(Application.user_id == ctx.user.id, Application.archived_at.is_(None))
            .order_by(Application.updated_at.desc(), Application.id.desc())
            .limit(LIST_LIMIT)
        )
    )
    lines.append("\n<b>Recently updated</b>")
    for number, app in enumerate(recent, start=1):
        lines.append(
            f"{number}. {esc(app.job_title[:80])} · {esc(app.company_name[:60])}"
            f" — {esc(app.status)}"
        )
    lines.append("\nChoose a number to open or update one.")
    ctx.say("\n".join(lines), _workspace_markup(ctx.settings, first=_numbered(recent), add=True))


def _cmd_interviews(ctx: _Ctx, _: str) -> None:
    assert ctx.user is not None
    eff = schedule.effective(ctx.session.get(UserNotificationSettings, ctx.user.id), ctx.settings)
    rows = ctx.session.execute(
        select(ApplicationInterview, Application)
        .join(Application, Application.id == ApplicationInterview.application_id)
        .where(
            ApplicationInterview.user_id == ctx.user.id,
            ApplicationInterview.status == "scheduled",
            ApplicationInterview.scheduled_at >= ctx.now,
            Application.archived_at.is_(None),
        )
        .order_by(ApplicationInterview.scheduled_at)
        .limit(LIST_LIMIT)
    ).all()
    if not rows:
        ctx.say("No upcoming interviews.", _workspace_markup(ctx.settings))
        return
    lines = ["<b>Upcoming interviews</b>"]
    for number, (interview, app) in enumerate(rows, start=1):
        when = interview.scheduled_at.astimezone(eff.tz).strftime("%a %d %b, %H:%M")
        lines.append(
            f"{number}. {esc(when)} — {esc(app.job_title[:80])} · {esc(app.company_name[:60])}"
            f" ({esc(interview.kind)})"
        )
    lines.append(f"Times in {esc(eff.timezone)}.")
    buttons = _numbered([app for _, app in rows])
    ctx.say("\n".join(lines), _workspace_markup(ctx.settings, first=buttons))


CALENDAR_DAYS = 14
CALENDAR_LABELS = {
    "interview": "Interview",
    "assessment": "Assessment",
    "follow_up": "Follow-up",
    "reminder": "Reminder",
    "deadline": "Last day to apply",
    "offer_deadline": "Last day to answer the offer",
    "saved_deadline": "Saved job closes",
}


def _cmd_calendar(ctx: _Ctx, _: str) -> None:
    assert ctx.user is not None
    eff = schedule.effective(ctx.session.get(UserNotificationSettings, ctx.user.id), ctx.settings)
    found = calendar.items(
        ctx.session, ctx.user.id, ctx.now, ctx.now + timedelta(days=CALENDAR_DAYS)
    )
    markup = _workspace_markup(ctx.settings, "calendar", "Open calendar", add=True)
    if not found:
        ctx.say(f"Nothing is planned in the next {CALENDAR_DAYS} days.", markup)
        return
    lines = [f"<b>The next {CALENDAR_DAYS} days</b>"]
    for item in found[:12]:
        when = (
            item["at"].astimezone(eff.tz).strftime("%a %d %b, %H:%M")
            if item.get("at")
            else item["on"].strftime("%a %d %b")
        )
        lines.append(
            f"• {esc(when)} — {CALENDAR_LABELS[item['kind']]}: {esc(item['job_title'][:80])}"
            f" · {esc(item['company_name'][:60])}"
        )
    if len(found) > 12:
        lines.append(f"and {len(found) - 12} more in the calendar.")
    lines.append(f"Times in {esc(eff.timezone)}.")
    ctx.say("\n".join(lines), markup)


# --- adding a job from elsewhere --------------------------------------------------------------

_LINK = re.compile(r"https?://\S+", re.I)
#: Shorter text without a link is a search.
VACANCY_LINES = 4
VACANCY_CHARS = 200


def _hidden_link(message: dict[str, Any]) -> str | None:
    """The address behind linked words, as in a post forwarded from a channel."""
    for entity in message.get("entities") or []:
        if isinstance(entity, dict) and entity.get("type") == "text_link":
            url = entity.get("url")
            if isinstance(url, str) and _LINK.match(url):
                return url[:2048]
    return None


def _is_vacancy(message: dict[str, Any], text: str) -> bool:
    return bool(
        _LINK.search(text)
        or _hidden_link(message)
        or len(text) > VACANCY_CHARS
        or len([line for line in text.splitlines() if line.strip()]) >= VACANCY_LINES
    )


def _cmd_add(ctx: _Ctx, argument: str) -> None:
    if argument and argument != "file":
        _capture(ctx, argument, None)
        return
    lead = (
        "This chat cannot read files. Open the form below to add a PDF, a Word file or a"
        " screenshot, or paste the text of the vacancy here."
        if argument
        else "Send me the link or the text of a job you found elsewhere. I read the details, and"
        " you check them before anything is saved."
    )
    ctx.say(lead, _workspace_markup(ctx.settings, "capture", "Add a job"))


def _capture(ctx: _Ctx, text: str, hidden: str | None) -> str:
    """Read a pasted or forwarded vacancy into a draft and show what was understood.
    No application exists until the user saves it."""
    assert ctx.user is not None
    found = _LINK.search(text)
    link = found[0].rstrip(".,;)") if found else hidden
    rest = _LINK.sub("", text).strip()
    # A few words beside a link are a remark, not a posting.
    body = text if not link or len(rest) >= 80 or len(rest.splitlines()) >= 3 else None
    try:
        capture = captures.draft(
            ctx.session,
            ctx.user.id,
            ctx.now,
            method="text" if body else "url",
            url=link,
            text=body,
            via="telegram",
        )
    except ValueError as error:
        ctx.say(esc(str(error)), _workspace_markup(ctx.settings, "capture", "Add a job"))
        return "capture_refused"
    _say_capture(ctx, capture)
    return "capture"


def _say_capture(ctx: _Ctx, capture: CapturedVacancy) -> None:
    def read(name: str) -> str | None:
        value = (capture.proposals.get(name) or {}).get("value")
        return str(value) if value else None

    title, company = read("job_title"), read("company_name")
    labels = {
        "job_title": "Job title",
        "company_name": "Company",
        "location": "Location",
        "salary_text": "Pay",
        "deadline_on": "Last day to apply",
        "source": "Found on",
    }
    lines = ["<b>This is what I could read</b>"]
    for name in CAPTURE_SHOWN:
        value = read(name)
        if value:
            unsure = capture.proposals[name]["confidence"] < UNSURE_BELOW
            lines.append(f"{labels[name]}: {esc(value[:200])}{' (not sure)' if unsure else ''}")
    if (apply_at := read("application_url")) and apply_at != capture.source_url:
        lines.append(f"Apply at: {esc(apply_at[:300])}")
    missing = [labels[n].lower() for n in ("job_title", "company_name") if not read(n)]
    if missing:
        lines.append(f"I could not read the {' or the '.join(missing)}. Add it in the form.")
    rows: list[list[dict[str, Any]]] = []
    tracked = captures.tracked(ctx.session, capture)
    job = captures.matching_job(ctx.session, ctx.settings, capture)
    if tracked:
        lines.append("\nYou already track an application like this.")
        rows.append([{"text": "Open that application", "callback_data": f"app:{tracked[0].id}"}])
    elif job is not None:
        lines.append("\nSCREED already lists this job, with its full details.")
        rows.append([{"text": "Open the job", "callback_data": f"job:{job.id}"}])
    elif title and company:
        rows.append([{"text": "Save these details", "callback_data": f"capsave:{capture.id}"}])
    # The bot's messages are short: the most serious points here, all of them in the form.
    found = checks.findings(capture.source_url, capture.description)
    for finding in found[:3]:
        mark = "🛑" if finding.level == checks.HIGH else "⚠️" if finding.level == "caution" else "ℹ️"
        lines.append(f"\n{mark} {esc(finding.message)}")
    origin = checks.origin(capture.source_url)
    if origin is not None and origin.note:
        lines.append(f"\nℹ️ {esc(origin.note)}")
    lines.append("\nNothing is saved as an application yet. I did not open the link.")
    ctx.say(
        "\n".join(lines),
        _workspace_markup(ctx.settings, f"capture_{capture.id}", "Check and complete", first=rows),
    )


#: Shown in chat, and so the only details a quick save there confirms.
CAPTURE_SHOWN = (
    "job_title",
    "company_name",
    "location",
    "salary_text",
    "deadline_on",
    "source",
)
UNSURE_BELOW = 0.6


def _save_capture(ctx: _Ctx, raw: str) -> tuple[str, str]:
    assert ctx.user is not None
    try:
        if not _UUID.match(raw):
            raise LookupError
        capture = captures.owned(ctx.session, ctx.user.id, UUID(raw), lock=True)
        again = capture.application_id is not None
        shown = {n: (capture.proposals.get(n) or {}).get("value") for n in CAPTURE_SHOWN}
        if shown["deadline_on"]:
            shown["deadline_on"] = date.fromisoformat(shown["deadline_on"])
        app = captures.confirm(
            ctx.session,
            ctx.settings,
            ctx.user.id,
            capture.id,
            {
                **shown,
                "application_url": (capture.proposals.get("application_url") or {}).get("value")
                or capture.source_url,
                "description": capture.description,
            },
            NewApplication(status="preparing"),
            ctx.now,
            via="telegram",
        )
    except LookupError:
        return "This draft is gone. Send the link or text again.", "capture_missing"
    except ApplicationError as error:
        if error.existing_id is not None:
            _say_application(
                ctx, applications.get_owned(ctx.session, ctx.user.id, error.existing_id)
            )
        return f"{error}."[:200], f"capture_{error.code}"
    except ValueError:
        return "Open the form to add the missing details.", "capture_incomplete"
    _say_application(ctx, app, None if again else "✅ Saved. You have not applied yet.")
    return "Already saved" if again else "Saved", "capture_saved"


def _cmd_followups(ctx: _Ctx, _: str) -> None:
    assert ctx.user is not None
    eff = schedule.effective(ctx.session.get(UserNotificationSettings, ctx.user.id), ctx.settings)
    rows = ctx.session.scalars(
        select(Application)
        .where(
            Application.user_id == ctx.user.id,
            Application.next_follow_up_at.is_not(None),
            Application.next_follow_up_at < ctx.now + timedelta(days=7),
            Application.status.not_in(CLOSED_STATUSES),
            Application.archived_at.is_(None),
        )
        .order_by(Application.next_follow_up_at)
        .limit(LIST_LIMIT)
    ).all()
    offered = follow_up.suggestions(
        ctx.session, ctx.settings, ctx.user.id, ctx.now, limit=LIST_LIMIT - len(rows)
    )
    if not rows and not offered:
        ctx.say("No follow-ups due in the next 7 days.", _workspace_markup(ctx.settings))
        return
    lines = ["<b>Follow-ups</b>"] if rows else []
    for number, app in enumerate(rows, start=1):
        assert app.next_follow_up_at is not None
        overdue = " ⚠️ overdue" if app.next_follow_up_at < ctx.now else ""
        when = app.next_follow_up_at.astimezone(eff.tz).strftime("%a %d %b, %H:%M")
        lines.append(
            f"{number}. {esc(when)}{overdue} — {esc(app.job_title[:80])}"
            f" · {esc(app.company_name[:60])}"
        )
    if offered:
        lines += ["", "<b>Suggested</b>"] if rows else ["<b>Suggested follow-ups</b>"]
    for number, (app, suggestion) in enumerate(offered, start=len(rows) + 1):
        when = "now" if suggestion.due else suggestion.on.strftime("%a %d %b")
        lines.append(
            f"{number}. {esc(when)} — {esc(app.job_title[:80])} · {esc(app.company_name[:60])}"
        )
    lines.append("\nChoose a number to see why, and to record or move a follow-up.")
    listed = [*rows, *(app for app, _ in offered)]
    ctx.say("\n".join(lines), _workspace_markup(ctx.settings, first=_numbered(listed)))


def _say_application(ctx: _Ctx, app: Application, heading: str | None = None) -> None:
    """One application: where it stands and what is due. Notes, contacts and
    documents stay in the signed-in app and are never sent in chat."""
    eff = schedule.effective(ctx.session.get(UserNotificationSettings, app.user_id), ctx.settings)
    archived, over = app.archived_at is not None, applications.is_over(app)
    unsent = app.status in UNSENT_STATUSES
    lines = [heading, ""] if heading else []
    lines += [
        f"<b>{esc(app.job_title[:200])}</b>",
        esc(app.company_name),
        f"Status: {esc(app.status.capitalize())}{' (archived)' if archived else ''}",
        f"Applied: {app.applied_on.strftime('%d %b %Y')}" if app.applied_on else "Not sent",
    ]
    attempts = applications.attempts(ctx.session, app.user_id, [app.job_id]) if app.job_id else {}
    others = [a for found in attempts.values() for a in found if a.id != app.id]
    if others:
        lines.append(f"Other attempts at this job: {len(others)}")
    interview_at = ctx.session.scalar(
        select(func.min(ApplicationInterview.scheduled_at)).where(
            ApplicationInterview.application_id == app.id,
            ApplicationInterview.status == "scheduled",
            ApplicationInterview.scheduled_at >= ctx.now,
        )
    )
    if interview_at is not None:
        lines.append(f"Interview: {esc(_when(interview_at, eff))}")
    offer = offers.get(ctx.session, app)  # its pay and terms stay in the signed-in app
    if offer is not None and not over and offer.status in OPEN_OFFER_STATUSES:
        by = f", answer by {offer.respond_by.strftime('%a %d %b')}" if offer.respond_by else ""
        lines.append(f"Offer: {offer.status}{by}")
    plan, _ = follow_up.for_application(ctx.session, ctx.settings, app, ctx.now)
    suggestion = plan.suggestion if plan.state == "suggested" else None
    rows: list[list[dict[str, Any]]] = []
    if not over and app.next_follow_up_at is not None:
        overdue = " ⚠️ overdue" if app.next_follow_up_at < ctx.now else ""
        label = "Planned for" if unsent else "Follow-up"
        lines.append(f"{label}: {esc(_when(app.next_follow_up_at, eff))}{overdue}")
        lines += [f"⚠️ {esc(warning)}" for warning in plan.warnings]
        rows.append(due_buttons(app.id, unsent=unsent))
    elif not over and unsent:
        rows.append(due_buttons(app.id, unsent=True))
    elif plan.state == "blocked":
        lines.append(esc(plan.message))
    elif suggestion is not None:
        when = suggestion.at.astimezone(eff.tz).strftime("%a %d %b")
        lines.append(f"Suggested follow-up: {esc(when)}. {esc(suggestion.reason)}")
        rows.append(
            [
                {
                    "text": f"{'Plan for' if _unreminded(ctx) else 'Remind me'} {when}",
                    "callback_data": f"furec:{app.id}",
                },
                {"text": "Not now", "callback_data": f"fudis:{app.id}"},
            ]
        )
    elif plan.state == "enough":
        lines.append(esc(plan.message))
    if not over and not unsent and app.next_follow_up_at is None and plan.state != "blocked":
        rows.append([{"text": "Follow up in a week", "callback_data": f"fuin7:{app.id}"}])
    if not over and not unsent:
        rows.append([{"text": "Something happened", "callback_data": f"applog:{app.id}"}])
    if archived:
        rows.append([{"text": "Restore", "callback_data": f"appback:{app.id}"}])
    else:
        manage = [{"text": "Update status", "callback_data": f"appmove:{app.id}"}]
        if over:
            manage.append({"text": "Archive", "callback_data": f"apparch:{app.id}"})
        rows.append(manage)
    if over and app.job_id and not any(not applications.is_over(a) for a in others):
        rows.append([{"text": "I applied again", "callback_data": f"again:{app.job_id}"}])
    ctx.say(
        "\n".join(lines),
        _workspace_markup(ctx.settings, f"app_{app.id}", "Open application", first=rows),
    )


def _when(moment: datetime, eff: schedule.EffectiveSettings) -> str:
    return moment.astimezone(eff.tz).strftime("%a %d %b, %H:%M ") + eff.timezone


def _track_job(ctx: _Ctx, job: Job, action: str) -> tuple[str, str]:
    """The user says they applied, or are about to. Returns the callback answer and
    outcome. Another attempt at a job is only made with its own button."""
    assert ctx.user is not None
    status = "preparing" if action == "plan" else "applied"
    try:
        app = applications.create(
            ctx.session,
            ctx.settings,
            ctx.user.id,
            NewApplication(status=status),
            ctx.now,
            job=job,
            allow_similar=action == "again",
            via="telegram",
        )
    except ApplicationError as error:
        assert error.existing_id is not None
        _say_application(ctx, applications.get_owned(ctx.session, ctx.user.id, error.existing_id))
        before = error.code == "previous_attempt"
        return "You applied before" if before else "You already track this one", (
            "application_exists"
        )
    _say_application(ctx, app, "✅ Added to your applications. SCREED does not apply for you.")
    return "Added to your applications", "application_tracked"


FOLLOW_UP_DAYS = {"fuin3": 3, "fuin7": 7}


#: What can be recorded from chat with one tap: label, activity, direction, new status.
QUICK_LOG = {
    "reply": ("They replied", "message", "received", None),
    "wrote": ("I wrote to them", "message", "sent", None),
    "call": ("We talked by phone", "call", None, None),
    "test": ("I got an assessment", "assessment_received", None, "assessment"),
    "testdone": ("Assessment finished", "assessment_completed", None, None),
    "offer": ("I got an offer", "offer_received", None, "offer"),
}
#: A second tap this soon is the same event.
SAME_TAP = timedelta(minutes=2)


def _log_activity(ctx: _Ctx, app: Application, code: str) -> tuple[str | None, str]:
    if code not in QUICK_LOG:
        options = [
            {"text": label, "callback_data": f"applog:{app.id}:{key}"}
            for key, (label, *_) in QUICK_LOG.items()
        ]
        ctx.say(
            f"<b>{esc(app.job_title[:200])}</b> · {esc(app.company_name)}\n"
            "What happened today? For another day, a note or a contact, open the application.",
            _workspace_markup(
                ctx.settings,
                f"app_{app.id}",
                "Open application",
                first=[options[i : i + 2] for i in range(0, len(options), 2)],
            ),
        )
        return None, "activity_menu"
    label, kind, direction, status = QUICK_LOG[code]
    repeated = ctx.session.scalar(
        select(func.count()).where(
            ApplicationEvent.application_id == app.id,
            ApplicationEvent.kind == kind,
            ApplicationEvent.via == "telegram",
            ApplicationEvent.created_at > ctx.now - SAME_TAP,
        )
    )
    if repeated:
        return "Already recorded", "activity_unchanged"
    # Only ever forward: an offer is not undone by recording an older assessment.
    stages = APPLICATION_STATUSES
    moves = status is not None and stages.index(app.status) < stages.index(status)
    activity.log_activity(
        ctx.session,
        ctx.settings,
        app,
        kind,
        ctx.now,
        via="telegram",
        direction=direction,
        status=status if moves else None,
    )
    _say_application(ctx, app, f"✅ Recorded: {esc(label)}")
    return "Recorded", "activity_logged"


def _on_application(ctx: _Ctx, action: str, value: str) -> tuple[str | None, str]:
    """Buttons about one application. The id is only ever looked up together
    with its owner, so another user's button finds nothing."""
    assert ctx.user is not None
    raw, _, status = value.partition(":")
    try:
        if not _UUID.match(raw):
            raise LookupError
        reading = action in ("app", "appmove")
        if reading:
            app = applications.get_owned(ctx.session, ctx.user.id, UUID(raw))
        else:
            app = applications.for_change(
                ctx.session,
                ctx.user.id,
                UUID(raw),
                archived_too=action in ("apparch", "appback"),
            )
        if action in ("apparch", "appback"):
            applications.set_archived(
                ctx.session,
                ctx.settings,
                app,
                action == "apparch",
                ctx.now,
                actor=ctx.user.id,
                via="telegram",
            )
    except LookupError:
        return "This application is no longer available.", "application_missing"
    except ApplicationError as error:
        return f"{error}.", f"application_{error.code}"
    if action in ("apparch", "appback"):
        _say_application(ctx, app)
        return "Archived" if action == "apparch" else "Restored", "application_archive"
    if action == "app":
        _say_application(ctx, app)
        return None, "application_detail"
    if action == "appmove":
        options = [
            {"text": s.capitalize(), "callback_data": f"appset:{app.id}:{s}"}
            for s in APPLICATION_STATUSES
            if s != app.status
        ]
        ctx.say(
            f"<b>{esc(app.job_title[:200])}</b> · {esc(app.company_name)}\n"
            f"Now: {esc(app.status.capitalize())}. Move it to:",
            {"inline_keyboard": [options[i : i + 3] for i in range(0, len(options), 3)]},
        )
        return None, "application_status_menu"
    if action == "appset":
        if status not in APPLICATION_STATUSES:
            return None, "unknown_callback"
        changed = status != app.status
        if changed:
            try:
                applications.update_application(
                    ctx.session,
                    ctx.settings,
                    app,
                    {"status": status},
                    ctx.now,
                    actor=ctx.user.id,
                    via="telegram",
                )
            except ApplicationError as error:  # another attempt at the job is open
                return f"{error}.", f"application_{error.code}"
        _say_application(ctx, app)
        label = status.capitalize()
        return (f"Moved to {label}" if changed else f"Already {label}"), "application_status"
    if app.status in CLOSED_STATUSES:
        return f"This application is {app.status}.", "application_closed"
    if action == "applog":
        return _log_activity(ctx, app, status)
    if action == "fudis":
        try:
            follow_up.dismiss(ctx.session, ctx.settings, app, ctx.now, via="telegram")
        except ApplicationError:
            return "There is no suggestion any more.", "follow_up_suggestion_missing"
        return "Dismissed until something new happens", "follow_up_suggestion_dismissed"
    if action == "fusent":
        try:
            applications.finish_follow_up(
                ctx.session,
                ctx.settings,
                app,
                "sent",
                ctx.now,
                actor=ctx.user.id,
                via="telegram",
            )
        except ApplicationError:
            return "No follow-up is due on this application.", "follow_up_missing"
        _say_application(ctx, app, "✅ Follow-up recorded.")
        return "Follow-up recorded", "follow_up_sent"
    if app.no_follow_up:
        return "You recorded that they asked not to be contacted.", "follow_up_blocked"
    if action == "furec":
        plan, _ = follow_up.for_application(ctx.session, ctx.settings, app, ctx.now)
        if plan.state == "planned":
            return "Already set", "follow_up_unchanged"
        if plan.suggestion is None:
            return "There is no suggestion any more.", "follow_up_suggestion_missing"
        due = plan.suggestion.at
    else:
        due = ctx.now + timedelta(days=FOLLOW_UP_DAYS[action])
    current = app.next_follow_up_at
    if current is not None and abs(due - current) < timedelta(minutes=5):
        return "Already set", "follow_up_unchanged"  # tapped twice
    applications.update_application(
        ctx.session,
        ctx.settings,
        app,
        {"next_follow_up_at": due},
        ctx.now,
        actor=ctx.user.id,
        via="telegram",
    )
    _say_application(ctx, app, _unreminded(ctx))
    return "Follow-up date set", "follow_up_set"


def _unreminded(ctx: _Ctx) -> str | None:
    """What to say about a new follow-up date when no reminder will come for it.
    Reminders are the user's own choice, apart from job alerts (D-097)."""
    assert ctx.user is not None
    if not ctx.settings.application_reminders_enabled:
        return "Follow-up date set. It is listed under /followups."
    if ctx.user.id not in service.wants_reminders(ctx.session, [ctx.user.id]):
        return (
            "Follow-up date set. It is listed under /followups. You get no reminder, "
            "because reminders are off in your alert settings in SCREED."
        )
    return None


APPLICATION_ACTIONS = (
    "app",
    "appmove",
    "appset",
    "apparch",
    "appback",
    "fusent",
    "applog",
    "furec",
    "fudis",
    *FOLLOW_UP_DAYS,
)
JOB_TRACK_ACTIONS = ("track", "plan", "again")


def _cmd_workspace(ctx: _Ctx, _: str) -> None:
    markup = _workspace_markup(ctx.settings)
    if markup is None:
        ctx.say("Open <b>Applications</b> in SCREED to manage your applications.")
        return
    ctx.say("Your application workspace:", markup)


STATUS_LABELS = {
    "pending": "queued",
    "scheduled": "scheduled",
    "processing": "sending",
    "sent": "sent",
    "retrying": "retrying",
    "failed": "failed",
    "cancelled": "cancelled",
    "expired": "expired",
}


def _delivery_label(status: str, reason: str | None) -> str:
    if status == "failed" and reason == UNKNOWN_OUTCOME:
        return "not confirmed"
    return STATUS_LABELS[status]


def _cmd_history(ctx: _Ctx, _: str) -> None:
    assert ctx.user is not None
    rows = ctx.session.execute(
        select(
            Notification.job_id,
            Notification.status,
            Notification.score,
            Notification.created_at,
            Notification.kind,
            Notification.status_reason,
        )
        .where(Notification.user_id == ctx.user.id)
        .order_by(Notification.created_at.desc(), Notification.id.desc())
        .limit(10)
    ).all()
    if not rows:
        ctx.say("No alerts yet.")
        return
    cards = load_cards(ctx.session, [row.job_id for row in rows])
    lines = ["<b>Recent alerts</b>"]
    for row in rows:
        card = cards.get(row.job_id)
        title = esc(card.title[:120]) if card else "(job removed)"
        lines.append(
            f"• {row.created_at.strftime('%d %b')} · {title}"
            + ("" if row.kind == "saved_search" else f" · {row.score}/100")
            + f" · {_delivery_label(row.status, row.status_reason)}"
            + (f" · {credit}" if card and (credit := credit_html(card)) else "")
        )
    ctx.say("\n".join(lines))


def _cmd_searches(ctx: _Ctx, _: str) -> None:
    assert ctx.user is not None
    rows = list(
        ctx.session.scalars(
            select(SavedSearch)
            .where(SavedSearch.user_id == ctx.user.id)
            .order_by(SavedSearch.created_at, SavedSearch.id)
        )
    )
    if not rows:
        ctx.say("You have no saved searches. Save one from a search on the website.")
        return
    lines = ["<b>Saved searches</b>"]
    for row in rows:
        lines.append(f"• {esc(row.name)} · alerts {'on' if row.alerts_enabled else 'off'}")
    lines.append("\nManage them under Saved searches on the website.")
    ctx.say("\n".join(lines))


def _cmd_profile(ctx: _Ctx, _: str) -> None:
    """Completeness only (counts and section names): no profile content is
    sent to the chat."""
    from screed_api.candidate import insights

    assert ctx.user is not None
    report = insights.completeness(ctx.session, ctx.user.id)
    lines = [f"<b>Profile completeness</b>: {report['score']}/100"]
    if report["pending_review_items"]:
        lines.append(f"• {report['pending_review_items']} resume item(s) waiting for your review")
    if report["unconfirmed_skills"]:
        lines.append(f"• {report['unconfirmed_skills']} skill(s) not confirmed yet")
    for step in report["improvements"][:3]:
        lines.append(f"• {esc(step['label'])}: {esc(step['detail'])}")
    lines.append("\n<i>This measures completeness, not suitability for a job.</i>")
    ctx.say("\n".join(lines), _workspace_markup(ctx.settings, "profile", "Open profile"))


def _miniapp_button(settings: Settings, start: str, label: str) -> dict[str, Any] | None:
    return miniapp_button(settings.public_web_url, start, label)


def _cmd_prep(ctx: _Ctx, _: str) -> None:
    """Plan titles, interview times and progress counts only: never answers,
    notes, questions or profile content."""
    from screed_api.prep import service as prep

    assert ctx.user is not None
    eff = schedule.effective(ctx.session.get(UserNotificationSettings, ctx.user.id), ctx.settings)
    plans = prep.list_plans(ctx.session, ctx.user.id)[:LIST_LIMIT]
    upcoming = prep.upcoming(ctx.session, ctx.user.id, ctx.now)[:LIST_LIMIT]
    if not plans and not upcoming:
        button = _miniapp_button(ctx.settings, "prep", "Open preparation")
        ctx.say(
            "No preparation plans yet. Open a job or an application in SCREED and choose"
            " <b>Prepare for interview</b>.",
            {"inline_keyboard": [[button]]} if button else None,
        )
        return
    lines: list[str] = []
    if upcoming:
        lines.append("<b>Upcoming interviews</b>")
        for item in upcoming:
            when = item["scheduled_at"].astimezone(eff.tz).strftime("%a %d %b, %H:%M")
            prog = item["progress"]
            status = (
                f"{prog['tasks_done']}/{prog['tasks_total']} tasks done"
                if prog
                else "no preparation plan yet"
            )
            lines.append(
                f"• {esc(when)} — {esc(item['job_title'][:80])} · {esc(item['company_name'][:60])}"
                f" · {status}"
            )
        lines.append(f"Times in {esc(eff.timezone)}.")
    counts = prep.progress(ctx.session, [p.id for p in plans])
    if plans:
        lines.append("\n<b>Preparation plans</b>")
        for plan in plans:
            c = counts[plan.id]
            lines.append(
                f"• {esc(plan.title[:100])} · {c['tasks_done']}/{c['tasks_total']} tasks"
                f" · {c['answered']}/{c['questions']} questions answered"
            )
    rows = []
    for plan in plans[:3]:
        button = _miniapp_button(ctx.settings, f"prep_{plan.id}", plan.title)
        if button:
            rows.append([button])
    overview = _miniapp_button(ctx.settings, "prep", "All preparation")
    if overview:
        rows.append([overview])
    ctx.say("\n".join(lines), {"inline_keyboard": rows} if rows else None)


def _cmd_documents(ctx: _Ctx, _: str) -> None:
    """Counts and a Mini App link only, never titles or text. A PDF reaches the
    chat only when the user asks for it on the document's own page."""
    from screed_api.documents import service as documents

    assert ctx.user is not None
    rows = documents.list_documents(ctx.session, ctx.user.id)
    resumes = sum(1 for d in rows if d.kind == "resume")
    letters = len(rows) - resumes
    button = _miniapp_button(ctx.settings, "documents", "Open documents")
    if not rows:
        text = (
            "No documents yet. Open an application in SCREED and create a tailored"
            " <b>resume</b> or <b>cover letter</b> from your profile."
        )
    else:
        text = (
            f"You have {resumes} resume(s) and {letters} cover letter(s) in SCREED."
            " Open the app to review or edit them, and to have a PDF sent here."
        )
    ctx.say(text, {"inline_keyboard": [[button]]} if button else None)


def _menu_markup(settings: Settings) -> dict[str, Any]:
    rows: list[list[dict[str, Any]]] = []
    app = _miniapp_button(settings, "home", "📱 Open SCREED")
    if app is not None:
        rows.append([app])
    rows += [
        [
            {"text": "✨ For you", "callback_data": "menu:recommendations"},
            {"text": "🔎 Search", "callback_data": "menu:jobs"},
        ],
        [
            {"text": "⭐ Saved", "callback_data": "menu:saved"},
            {"text": "📋 Applications", "callback_data": "menu:applications"},
        ],
        [
            {"text": "➕ Add a job", "callback_data": "menu:add"},
            {"text": "🗓 Calendar", "callback_data": "menu:calendar"},
        ],
        [
            {"text": "🎯 Interview prep", "callback_data": "menu:prep"},
            {"text": "📄 Documents", "callback_data": "menu:documents"},
        ],
        [
            {"text": "🔔 Alerts", "callback_data": "menu:settings"},
            {"text": "👤 Profile", "callback_data": "menu:profile"},
        ],
    ]
    return {"inline_keyboard": rows}


def _cmd_menu(ctx: _Ctx, _: str) -> None:
    ctx.say("<b>SCREED</b> — what would you like to do?", _menu_markup(ctx.settings))


def _cmd_jobs(ctx: _Ctx, argument: str) -> None:
    """Keyword search over open jobs (the same search as the app and website)."""
    query = argument.strip()
    if not query:
        ctx.say(
            "🔎 <b>Search jobs</b>\n\nType what you are looking for, for example:\n"
            "<i>python developer</i>, <i>remote designer</i>, <i>data analyst Berlin</i>."
        )
        return
    params = SearchParams(
        q=query, include_synthetic=ctx.settings.fixture_sources_allowed, limit=LIST_LIMIT
    )
    statement, _, _ = build_search(params, ctx.now)
    rows = [SimpleNamespace(job_id=row.id) for row in ctx.session.execute(statement).all()]
    _job_list(
        ctx,
        rows[:LIST_LIMIT],
        f"Jobs for “{esc(query[:60])}”",
        f"No open jobs match “{esc(query[:60])}” yet. Try fewer or broader words.",
    )


#: Shown in Telegram's command menu (``screed-telegram configure-menu``).
MENU_COMMANDS = (
    ("menu", "Main menu"),
    ("jobs", "Search jobs"),
    ("recommendations", "Latest job matches"),
    ("top", "Your highest matches"),
    ("saved", "Saved jobs"),
    ("searches", "Saved searches"),
    ("settings", "Account and alert settings"),
    ("alerts", "Edit your job alerts"),
    ("history", "Recent alerts"),
    ("applications", "Your applications"),
    ("interviews", "Upcoming interviews"),
    ("followups", "Follow-ups due"),
    ("calendar", "Interviews, follow-ups and deadlines"),
    ("add", "Add a job you found elsewhere"),
    ("workspace", "Open the application workspace"),
    ("profile", "Profile completeness and resume import"),
    ("prep", "Interview preparation"),
    ("documents", "Resumes and cover letters"),
    ("help", "All commands"),
)


COMMANDS = {
    "/menu": _cmd_menu,
    "/jobs": _cmd_jobs,
    "/search": _cmd_jobs,
    "/settings": _cmd_settings,
    "/status": _cmd_settings,
    "/alerts": _cmd_alerts,
    "/pause": _cmd_pause,
    "/resume": _cmd_resume,
    "/minscore": _cmd_minscore,
    "/frequency": _cmd_frequency,
    "/quiet": _cmd_quiet,
    "/timezone": _cmd_timezone,
    "/recommendations": _cmd_recommendations,
    "/top": _cmd_top,
    "/saved": _cmd_saved,
    "/searches": _cmd_searches,
    "/history": _cmd_history,
    "/applications": _cmd_applications,
    "/interviews": _cmd_interviews,
    "/followups": _cmd_followups,
    "/calendar": _cmd_calendar,
    "/add": _cmd_add,
    "/workspace": _cmd_workspace,
    "/profile": _cmd_profile,
    "/prep": _cmd_prep,
    "/documents": _cmd_documents,
    "/unlink": _cmd_unlink,
}


# --- callbacks ------------------------------------------------------------------------------


def _visible_job(ctx: _Ctx, raw: str) -> Job | None:
    if not _UUID.match(raw):
        return None
    job = ctx.session.get(Job, UUID(raw))
    if job is None or (job.is_synthetic and not ctx.settings.fixture_sources_allowed):
        return None
    return job


def _on_callback(
    session: Session, settings: Settings, query: dict[str, Any], now: datetime
) -> BotResult:
    tg_user, _, _ = _sender(query)
    query_id = query.get("id")
    message = query.get("message") or {}
    chat = message.get("chat") or {}
    chat_id = chat.get("id")
    data = query.get("data")
    result = BotResult(kind="callback_query", telegram_user_id=tg_user)
    if tg_user is None or not isinstance(query_id, str):
        return result
    if not isinstance(chat_id, int) or chat.get("type") != "private" or not isinstance(data, str):
        result.actions.append(CallbackAnswer(query_id))
        return result
    sender = query.get("from") or {}
    account = identity.ensure_account(
        session,
        telegram_user_id=tg_user,
        now=now,
        via="bot",
        chat_id=chat_id,
        username=sender.get("username") if isinstance(sender.get("username"), str) else None,
    )
    user = account.user if account.user.status == "active" else None
    ctx = _Ctx(session, settings, now, chat_id, user)
    action, _, value = data.partition(":")
    answer: str | None = None
    if user is None:
        answer = "This SCREED account is disabled."
        result.outcome = "account_disabled"
    elif action == "menu":
        handler = COMMANDS.get(f"/{value}") if value != "menu" else _cmd_menu
        if handler is None:
            result.outcome = "unknown_callback"
        else:
            handler(ctx, "")
            result.outcome = f"menu_{value}"
    elif action == "alerts":
        answer, result.outcome = _on_alerts(ctx, value, message.get("message_id"))
    elif action == "weblogin":
        decision, _, raw_id = value.partition(":")
        changed = _UUID.match(raw_id) is not None and identity.resolve_login(
            session, request_id=UUID(raw_id), user_id=user.id, approve=decision == "yes", now=now
        )
        if not changed:
            answer, result.outcome = "This sign-in request has expired.", "web_login_expired"
        elif decision == "yes":
            ctx.say("✅ Approved. Your browser is signing in to SCREED now.")
            answer, result.outcome = "Approved", "web_login_approved"
        else:
            ctx.say("Sign-in declined. Nothing was changed.")
            answer, result.outcome = "Declined", "web_login_declined"
    elif action == "unlink":
        if value == "confirm":
            try:
                service.unlink(session, user_id=user.id, now=now, via="telegram")
            except service.NotificationError as error:
                ctx.say(str(error))
                answer, result.outcome = "Not disconnected", "unlink_refused"
            else:
                ctx.say(
                    "Telegram is now disconnected from SCREED. Your account and data are unchanged."
                )
                answer, result.outcome = "Unlinked", "unlinked"
                result.telegram_user_id = None  # unlinking forgets it in webhook records
        else:
            answer, result.outcome = "Cancelled", "unlink_cancelled"
    elif action in APPLICATION_ACTIONS:
        answer, result.outcome = _on_application(ctx, action, value)
    elif action == "capsave":
        answer, result.outcome = _save_capture(ctx, value)
    elif action in ("job", "why", "save", *JOB_TRACK_ACTIONS):
        job = _visible_job(ctx, value)
        if job is None:
            answer, result.outcome = "This job is no longer available.", "job_missing"
        elif action == "job":
            card = load_cards(session, [job.id])[job.id]
            saved = (
                session.scalar(
                    select(SavedJob.id).where(
                        SavedJob.user_id == user.id,
                        SavedJob.job_id == job.id,
                        SavedJob.unsaved_at.is_(None),
                    )
                )
                is not None
            )
            score = session.scalar(
                select(JobMatch.score)
                .where(JobMatch.user_id == user.id, JobMatch.job_id == job.id)
                .order_by(JobMatch.score.desc())
                .limit(1)
            )
            tracked = applications.status_for_jobs(session, user.id, [job.id]).get(job.id)
            detail = job_detail(
                card,
                score=score,
                web_url=settings.public_web_url,
                saved=saved,
                application=(tracked["application_id"], tracked["status"]) if tracked else None,
            )
            ctx.say(detail.text, detail.reply_markup)
            result.outcome = "job_detail"
        elif action == "why":
            profile = _default_profile(ctx)
            if profile is None:
                answer, result.outcome = (
                    "Create a preference profile in SCREED first.",
                    "no_profile",
                )
            else:
                explanation = evaluate(
                    facts_for_job(job), load_criteria(profile.criteria), now
                ).explanation()
                card = load_cards(session, [job.id])[job.id]
                ctx.say(explanation_text(card, explanation))
                result.outcome = "explanation"
        elif action in JOB_TRACK_ACTIONS:
            answer, result.outcome = _track_job(ctx, job, action)
        else:
            session.execute(
                pg_insert(SavedJob)
                .values(user_id=user.id, job_id=job.id, saved_at=now, unsaved_at=None)
                .on_conflict_do_update(
                    constraint="uq_saved_jobs_user_job",
                    set_={"saved_at": now, "unsaved_at": None},
                    where=SavedJob.unsaved_at.is_not(None),
                )
            )
            answer, result.outcome = "Saved to your SCREED jobs", "saved"
    else:
        result.outcome = "unknown_callback"
    ctx.actions.insert(0, CallbackAnswer(query_id, answer))
    result.actions = ctx.actions
    return result
