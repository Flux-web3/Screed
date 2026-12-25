"""Server-side application settings.

Settings permit a missing database URL so the API and its stateless liveness
endpoint can start without waking or requiring Neon.
"""

from functools import lru_cache
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class EmployerBoard(BaseModel):
    """One employer's public job board on an applicant-tracking system.

    Registering a board does not make it runnable: its source must also be
    approved in ``ingestion/approvals.py`` and enabled by an operator.
    ``company`` is the employer's name as the board owner publishes it.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    token: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,59}$")
    company: str = Field(min_length=1, max_length=200)
    #: Lever only: "global" (api.lever.co) or "eu" (api.eu.lever.co).
    region: Literal["global", "eu"] = "global"
    #: Breezy, Personio, Pinpoint and Teamtailor: the careers site's own domain, when the
    #: employer does not use the usual address, e.g. "careers.example.com".
    host: str | None = Field(
        default=None,
        max_length=253,
        pattern=r"^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$",
    )


class Settings(BaseSettings):
    """Environment-backed settings for the SCREED API."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "SCREED API"
    #: Public website origin, used to build links in account emails.
    app_base_url: str = "http://localhost:3000"
    environment: str = "local"
    log_level: str = "INFO"
    database_url: SecretStr | None = None
    database_direct_url: SecretStr | None = None

    # Ingestion (Build 2). Fixture sources are synthetic test data: they are
    # allowed by default outside production and refused in production unless
    # explicitly enabled (for example, for a production smoke test).
    ingestion_allow_fixture_sources: bool | None = None
    ingestion_max_pages_per_run: int = 50
    #: HTTP attempts (including retries) one run may make; providers' own
    #: descriptors may set a lower budget.
    ingestion_max_requests_per_run: int = Field(default=120, ge=1)
    ingestion_max_items_per_page: int = 500
    ingestion_stale_run_after_seconds: int = 1800
    ingestion_http_timeout_seconds: float = 20.0
    ingestion_http_max_response_bytes: int = 10_000_000
    ingestion_max_rejections_recorded: int = 200
    ingestion_retry_max_attempts: int = 4
    ingestion_retry_base_delay_seconds: float = 1.0
    ingestion_retry_max_delay_seconds: float = 30.0
    #: No import starts while the databases hold this much. It leaves room under the
    #: plan's limit (``ops_database_limit_mb``) for users' own records.
    ingestion_storage_stop_mb: int = Field(default=900, ge=1)

    # Live sources (Batch 6). Every live source is registered pending review
    # and disabled; see docs/SOURCES.md for each source's activation procedure.
    #: JSON list, e.g. [{"token": "examplecorp", "company": "Example Corp"}].
    ingestion_greenhouse_boards: list[EmployerBoard] = Field(default_factory=list)
    #: JSON list, e.g. [{"token": "examplecorp", "company": "Example Corp", "region": "eu"}].
    ingestion_lever_sites: list[EmployerBoard] = Field(default_factory=list)
    #: JSON lists of employer boards, as for Greenhouse; each needs that employer's permission.
    ingestion_ashby_boards: list[EmployerBoard] = Field(default_factory=list)
    ingestion_recruitee_boards: list[EmployerBoard] = Field(default_factory=list)
    ingestion_bamboohr_boards: list[EmployerBoard] = Field(default_factory=list)
    ingestion_breezy_boards: list[EmployerBoard] = Field(default_factory=list)
    ingestion_personio_boards: list[EmployerBoard] = Field(default_factory=list)
    ingestion_pinpoint_boards: list[EmployerBoard] = Field(default_factory=list)
    ingestion_smartrecruiters_boards: list[EmployerBoard] = Field(default_factory=list)
    ingestion_teamtailor_boards: list[EmployerBoard] = Field(default_factory=list)
    ingestion_workable_boards: list[EmployerBoard] = Field(default_factory=list)
    #: Himalayas holds 100,000+ jobs, far more than the free database can store, so
    #: SCREED reads worldwide jobs plus jobs open to these countries.
    himalayas_countries: list[str] = Field(default_factory=lambda: ["ng", "gh", "ke", "za"])
    #: Free keys. A source that needs one cannot run without it.
    web3career_api_token: SecretStr | None = None
    usajobs_api_key: SecretStr | None = None
    #: The address the key was registered with; USAJOBS requires it with every request.
    usajobs_email: SecretStr | None = None
    #: Adzuna requires a licence agreement for commercial use (docs/SOURCES.md).
    adzuna_app_id: SecretStr | None = None
    adzuna_app_key: SecretStr | None = None
    #: Lower-case Adzuna country codes to register, e.g. ["za", "gb"].
    adzuna_countries: list[str] = Field(default_factory=list)
    adzuna_results_per_page: int = Field(default=50, ge=1, le=50)
    adzuna_max_pages: int = Field(default=20, ge=1, le=200)
    adzuna_initial_max_days_old: int = Field(default=7, ge=1, le=90)
    #: Jobicy remote-jobs API (public, no key). Region filter, e.g. "emea" or "anywhere".
    jobicy_geo: list[str] = Field(default_factory=list)

    log_format: str = "text"  # "text" or "json"

    # Job lifecycle (Batch 2).
    lifecycle_stale_after_hours: int = Field(default=72, ge=1)
    lifecycle_close_after_days: int = Field(default=21, ge=1)

    # Closed-job retention (``catalogue.retention``). Off: the daily prune task only
    # counts what it would remove. Jobs any user touched are never removed.
    job_retention_enabled: bool = False
    job_retention_days: int = Field(default=30, ge=7)

    # Background worker (Batch 2).
    worker_ingestion_interval_minutes: int = Field(default=60, ge=1)
    worker_lifecycle_interval_minutes: int = Field(default=60, ge=1)
    worker_reclassify_interval_minutes: int = Field(default=360, ge=1)
    worker_duplicates_interval_minutes: int = Field(default=180, ge=5)
    worker_schedule_fixture_sources: bool = True
    worker_lease_seconds: int = Field(default=7200, ge=60)
    worker_max_sleep_seconds: int = Field(default=3600, ge=10)
    worker_retry_base_seconds: int = Field(default=60, ge=1)
    worker_retry_max_seconds: int = Field(default=3600, ge=1)
    worker_history_retention_days: int = Field(default=30, ge=1)
    #: Admin health turns "degraded" above this database size (Neon's free plan
    #: allows 1 GB per project) and at this many API 5xx responses in 15 min.
    ops_database_size_warn_mb: int = Field(default=750, ge=1)
    #: The plan's storage limit, for the storage forecast.
    ops_database_limit_mb: int = Field(default=1024, ge=1)
    ops_api_error_threshold: int = Field(default=10, ge=1)
    #: How the worker runs: "continuous" (a long-running process), "scheduled"
    #: (short ``screed-worker batch`` runs from GitHub Actions) or "auto" (as its
    #: latest heartbeat says). In scheduled mode admin health expects a completed
    #: run within ``ops_worker_max_gap_minutes`` instead of a live heartbeat.
    ops_worker_mode: Literal["auto", "continuous", "scheduled"] = "auto"
    ops_worker_max_gap_minutes: int = Field(default=720, ge=5)
    #: An enabled source with no successful ingestion for this long is stale.
    ops_ingestion_stale_hours: int = Field(default=36, ge=1)

    # Public API (Batch 2).
    api_rate_limit_per_minute: int = Field(default=120, ge=0)  # 0 disables
    api_trust_proxy_headers: bool = False
    #: Shared with the web server (SCREED_CLIENT_IP_RELAY_SECRET) so it can name the
    #: visitor's address when it calls the API through another proxy (Batch 7).
    api_client_ip_relay_secret: SecretStr | None = None
    api_statement_timeout_ms: int = Field(default=5000, ge=100)
    #: Bearer token for /v1/admin endpoints. Admin endpoints are disabled when unset.
    admin_api_token: SecretStr | None = None
    cors_allowed_origins: list[str] = []
    #: Batch 7: "postgres" shares limits across API instances (rate_limit_counters);
    #: "memory" is per-process and only for local single-instance development.
    rate_limit_backend: Literal["postgres", "memory"] = "postgres"
    #: HMAC key for rate-limit row keys (no raw IPs stored). Required in production.
    rate_limit_hash_secret: SecretStr | None = None
    #: Per-client budget for Telegram Mini App sign-in and link-code creation.
    telegram_rate_limit_per_hour: int = Field(default=30, ge=0)

    # Account email (Batch 7). "none": delivery unavailable (reported as such);
    # "memory": tests; "file": local development only (writes .eml files);
    # "smtp": any SMTP provider (production contract, no provider chosen).
    email_backend: Literal["none", "memory", "file", "smtp"] = "none"
    email_from: str | None = None
    email_file_dir: str = ".screed-mail"
    email_smtp_host: str | None = None
    email_smtp_port: int = Field(default=587, ge=1, le=65535)
    email_smtp_username: str | None = None
    email_smtp_password: SecretStr | None = None
    #: "starttls" (port 587) or "tls" (implicit TLS, port 465). Plain text is not supported.
    email_smtp_security: Literal["starttls", "tls"] = "starttls"
    email_smtp_timeout_seconds: float = Field(default=10.0, gt=0, le=60)

    # Accounts and authentication (Batch 3). Sessions are opaque bearer tokens;
    # only their SHA-256 digests are stored.
    auth_session_ttl_hours: int = Field(default=720, ge=1)  # absolute lifetime
    auth_session_idle_timeout_hours: int = Field(default=168, ge=1)
    auth_password_min_length: int = Field(default=12, ge=8, le=128)
    auth_password_reset_ttl_minutes: int = Field(default=30, ge=5, le=1440)
    auth_email_verification_ttl_hours: int = Field(default=48, ge=1, le=720)
    #: Block login until the email identity is verified. Off by default because
    #: no email delivery provider has been chosen yet (owner decision).
    auth_require_verified_email: bool = False
    auth_max_failed_logins: int = Field(default=10, ge=3)
    auth_lockout_minutes: int = Field(default=15, ge=1)
    #: Per-client budget for register/login/reset/verification endpoints.
    auth_rate_limit_per_minute: int = Field(default=10, ge=0)  # 0 disables
    # Registration attempts per client IP per rolling hour (A-1); 0 disables (not in production).
    auth_register_limit_per_hour: int = Field(default=5, ge=0)
    auth_max_sessions_per_user: int = Field(default=20, ge=1)
    security_audit_retention_days: int = Field(default=365, ge=30)

    # Matching (Batch 3).
    match_max_preference_profiles: int = Field(default=5, ge=1, le=20)
    match_candidate_window_days: int = Field(default=60, ge=1, le=365)
    match_max_candidates: int = Field(default=5000, ge=100)
    match_min_stored_score: int = Field(default=30, ge=0, le=100)
    match_refresh_interval_minutes: int = Field(default=60, ge=1)
    match_max_profiles_per_run: int = Field(default=200, ge=1)
    match_recalculations_per_hour: int = Field(default=6, ge=1)

    # Telegram (Batch 4). The token and webhook secret are server-side secrets;
    # with no token the bot and Telegram delivery are disabled.
    telegram_bot_token: SecretStr | None = None
    telegram_webhook_secret: SecretStr | None = None
    #: Worker only: whether the owner wants alerts sent. It says so apart from the
    #: token, so "switched off" and "the token is missing" can be told apart (D-106).
    #: Unset, the token alone decides.
    screed_alerts_enabled: bool | None = None
    #: Bot username without "@", used to build t.me deep links.
    telegram_bot_username: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_]{5,32}$")
    telegram_api_base_url: str = "https://api.telegram.org"
    telegram_timeout_seconds: float = Field(default=10.0, gt=0, le=60)
    #: Per-process sending budget. Telegram allows about 30 messages/second per
    #: bot overall: keep (this × number of delivering workers) below that.
    telegram_global_messages_per_second: float = Field(default=20.0, gt=0, le=30)
    #: Telegram allows about one message per second to the same chat.
    telegram_per_chat_interval_seconds: float = Field(default=1.0, ge=0)
    telegram_link_ttl_minutes: int = Field(default=10, ge=1, le=60)
    telegram_link_max_failed_attempts: int = Field(default=3, ge=1, le=20)
    telegram_webhook_max_body_bytes: int = Field(default=65_536, ge=1024)
    #: Mini App sign-in: signed init data older than this is rejected.
    telegram_init_data_max_age_seconds: int = Field(default=3600, ge=60, le=86_400)
    #: Public website origin for "View on SCREED" buttons; unset hides them
    #: (no public website exists yet).
    public_web_url: str | None = Field(default=None, pattern=r"^https://[^\s]+$")

    # Notifications (Batch 4). Provisional, configurable defaults used when a
    # user has not chosen a value; none is a commercial policy.
    notify_default_frequency: str = Field(default="immediate", pattern="^(immediate|daily|weekly)$")
    notify_default_min_score: int = Field(default=50, ge=0, le=100)
    notify_default_timezone: str = "UTC"
    notify_digest_local_time: str = Field(default="09:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    #: Jobs listed longer ago than this are never alerted (no backlog floods).
    notify_max_job_age_days: int = Field(default=7, ge=1, le=60)
    #: Only jobs SCREED found (or saw reopen) this recently are alerted, so no
    #: change of settings, pause or outage releases a backlog (D-089). Longer than
    #: the gaps between worker runs, or late runs would lose alerts.
    notify_new_job_hours: int = Field(default=24, ge=1, le=24 * 7)
    notify_expiry_hours: int = Field(default=72, ge=1)
    notify_max_attempts: int = Field(default=6, ge=1, le=20)
    notify_retry_base_seconds: int = Field(default=60, ge=1)
    notify_retry_max_seconds: int = Field(default=3600, ge=1)
    notify_lease_seconds: int = Field(default=300, ge=30)
    notify_claim_batch_size: int = Field(default=50, ge=1, le=500)
    notify_delivery_max_per_run: int = Field(default=500, ge=1)
    notify_delivery_time_budget_seconds: int = Field(default=240, ge=10)
    notify_generate_max_per_run: int = Field(default=5000, ge=1)
    notify_generate_user_batch: int = Field(default=200, ge=1, le=5000)
    notify_delivery_interval_minutes: int = Field(default=5, ge=1)
    # Application reminders are delivered only when this is on AND Telegram is
    # configured. Keep off until production delivery is verified.
    application_reminders_enabled: bool = False
    #: Resume import: largest accepted upload, and uploads per user per hour.
    #: Files are parsed in-process and discarded; nothing is sent elsewhere.
    resume_max_bytes: int = Field(default=2 * 1024 * 1024, ge=64 * 1024, le=10 * 1024 * 1024)
    resume_uploads_per_hour: int = Field(default=20, ge=0)
    notify_generate_interval_minutes: int = Field(default=15, ge=1)
    #: Update alerts (D-033): at most one per user and job per cooldown; only
    #: for jobs alerted within the lookback window.
    notify_update_cooldown_hours: int = Field(default=24, ge=1, le=24 * 30)
    notify_update_lookback_days: int = Field(default=30, ge=1, le=180)
    #: A queued update whose match is not yet recalculated waits this long.
    notify_update_rescore_wait_minutes: int = Field(default=15, ge=1, le=24 * 60)
    notify_history_retention_days: int = Field(default=180, ge=7)

    @field_validator(
        "admin_api_token",
        "telegram_bot_token",
        "telegram_webhook_secret",
        "screed_alerts_enabled",
        "adzuna_app_id",
        "adzuna_app_key",
        "web3career_api_token",
        "usajobs_api_key",
        "usajobs_email",
        "rate_limit_hash_secret",
        "api_client_ip_relay_secret",
        "email_smtp_password",
        mode="before",
    )
    @classmethod
    def _blank_token_is_unset(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("adzuna_countries", "jobicy_geo", "himalayas_countries")
    @classmethod
    def _lowercase_codes(cls, value: list[str]) -> list[str]:
        cleaned = []
        for item in value:
            code = item.strip().lower()
            if not code.replace("-", "").isalpha() or not code.isascii() or len(code) > 40:
                raise ValueError(f"invalid code {item!r}")
            if code not in cleaned:
                cleaned.append(code)
        return cleaned

    @field_validator("database_url", "database_direct_url", mode="before")
    @classmethod
    def _blank_url_is_unset(cls, value: object) -> object:
        """Treat empty or whitespace-only URLs (common in hosting dashboards) as unset."""
        if isinstance(value, str) and not value.strip():
            return None
        if isinstance(value, SecretStr) and not value.get_secret_value().strip():
            return None
        return value

    @field_validator("notify_default_timezone")
    @classmethod
    def _valid_timezone(cls, value: str) -> str:
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError("NOTIFY_DEFAULT_TIMEZONE must be an IANA time zone") from None
        return value

    @field_validator(
        "telegram_bot_username",
        "public_web_url",
        "email_from",
        "email_smtp_host",
        "email_smtp_username",
        mode="before",
    )
    @classmethod
    def _blank_is_unset(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @property
    def is_production(self) -> bool:
        return self.environment.strip().lower() == "production"

    @property
    def email_delivery_available(self) -> bool:
        """Whether account email can actually reach a user's inbox."""
        return self.email_backend == "smtp" and not self.email_problems()

    def email_problems(self) -> list[str]:
        problems = []
        if self.email_backend == "smtp":
            if not self.email_smtp_host:
                problems.append("EMAIL_SMTP_HOST is required for EMAIL_BACKEND=smtp")
            if not self.email_from:
                problems.append("EMAIL_FROM is required for EMAIL_BACKEND=smtp")
            if (self.email_smtp_username is None) != (self.email_smtp_password is None):
                problems.append("EMAIL_SMTP_USERNAME and EMAIL_SMTP_PASSWORD go together")
        return problems

    def production_problems(self, *, serves_webhook: bool = True) -> list[str]:
        """Configuration that is unsafe for production. Names settings, never values.

        ``serves_webhook=False`` is for processes that only *send* through
        Telegram (the worker) or never use it (ingestion). They cannot receive
        webhook calls, so they are not given, and do not need, its secret.

        Empty outside production. The deployed entry points (``screed_api.main:app``,
        ``screed-worker``, ``screed-ingest``, ``screed-telegram``) refuse to start
        in production while this list is non-empty, so no unsafe default can be
        used silently.
        """
        if not self.is_production:
            return []
        problems = []
        if self.database_url is None:
            problems.append("DATABASE_URL is required")
        if not self.app_base_url.startswith("https://"):
            problems.append("APP_BASE_URL must be an https:// URL")
        if any(o == "*" or not o.startswith("https://") for o in self.cors_allowed_origins):
            problems.append("CORS_ALLOWED_ORIGINS must list https:// origins only (no '*')")
        if self.admin_api_token is not None and len(self.admin_api_token.get_secret_value()) < 32:
            problems.append("ADMIN_API_TOKEN must be at least 32 characters")
        if self.telegram_bot_token is not None and serves_webhook:
            secret = self.telegram_webhook_secret
            if secret is None or len(secret.get_secret_value()) < 32:
                problems.append(
                    "TELEGRAM_WEBHOOK_SECRET (at least 32 characters) is required with a bot token"
                )
        if self.ingestion_allow_fixture_sources:
            problems.append("INGESTION_ALLOW_FIXTURE_SOURCES must not be true")
        if self.rate_limit_backend != "postgres":
            problems.append("RATE_LIMIT_BACKEND must be postgres (shared across instances)")
        secret = self.rate_limit_hash_secret
        if secret is None or len(secret.get_secret_value()) < 32:
            problems.append("RATE_LIMIT_HASH_SECRET (at least 32 characters) is required")
        relay = self.api_client_ip_relay_secret
        if relay is not None and len(relay.get_secret_value()) < 32:
            problems.append("API_CLIENT_IP_RELAY_SECRET must be at least 32 characters when set")
        if self.api_rate_limit_per_minute == 0 or self.auth_rate_limit_per_minute == 0:
            problems.append("API_RATE_LIMIT_PER_MINUTE and AUTH_RATE_LIMIT_PER_MINUTE must be > 0")
        if self.auth_register_limit_per_hour == 0:
            problems.append("AUTH_REGISTER_LIMIT_PER_HOUR must be > 0")
        if self.email_backend in ("memory", "file"):
            problems.append("EMAIL_BACKEND must be smtp or none in production")
        problems.extend(self.email_problems())
        if self.auth_require_verified_email and not self.email_delivery_available:
            problems.append("AUTH_REQUIRE_VERIFIED_EMAIL needs a working EMAIL_BACKEND=smtp")
        if self.log_format != "json":
            problems.append("LOG_FORMAT must be json")
        return problems

    def relay_secret(self) -> str | None:
        secret = self.api_client_ip_relay_secret
        return secret.get_secret_value() if secret is not None else None

    def rate_limit_secret(self) -> bytes:
        if self.rate_limit_hash_secret is not None:
            return self.rate_limit_hash_secret.get_secret_value().encode()
        from screed_api.ratelimit import DEVELOPMENT_SECRET

        return DEVELOPMENT_SECRET

    @property
    def telegram_enabled(self) -> bool:
        return self.telegram_bot_token is not None

    @property
    def alerts_scheduled(self) -> bool:
        """Whether the worker runs the alert tasks."""
        if self.screed_alerts_enabled is None:
            return self.telegram_enabled
        return self.screed_alerts_enabled

    @property
    def alerts_token_missing(self) -> bool:
        """Alerts are switched on, but the worker has no bot token to send them with."""
        return self.screed_alerts_enabled is True and not self.telegram_enabled

    @property
    def fixture_sources_allowed(self) -> bool:
        """Whether synthetic fixture sources may be ingested in this environment."""
        if self.ingestion_allow_fixture_sources is not None:
            return self.ingestion_allow_fixture_sources
        return self.environment.strip().lower() != "production"

    @property
    def runtime_database_url(self) -> str:
        """Return the runtime URL or fail only when a DB operation is requested."""
        if self.database_url is None:
            raise RuntimeError(
                "DATABASE_URL is not configured. Set it to the Neon pooled PostgreSQL URL."
            )
        return self.database_url.get_secret_value()

    @property
    def migration_database_url(self) -> str:
        """Prefer the direct URL for migrations; allow local fallback to runtime URL."""
        if self.database_direct_url is not None:
            return self.database_direct_url.get_secret_value()
        if self.database_url is not None:
            return self.database_url.get_secret_value()
        raise RuntimeError(
            "Database URL is not configured. Set DATABASE_DIRECT_URL for migrations "
            "or DATABASE_URL for local PostgreSQL development."
        )


class UnsafeProductionConfig(RuntimeError):
    """Raised at start-up when production configuration is unsafe."""


def require_safe_production(settings: Settings, *, serves_webhook: bool = True) -> None:
    problems = settings.production_problems(serves_webhook=serves_webhook)
    if problems:
        raise UnsafeProductionConfig(
            "refusing to start: unsafe production configuration: " + "; ".join(problems)
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached settings; clear the cache in tests after environment changes."""
    return Settings()
