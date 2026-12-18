"""Server-side application settings.

Settings permit a missing database URL so the API and its stateless liveness
endpoint can start without waking or requiring Neon.
"""

from functools import lru_cache

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Environment-backed settings for the SCREED API."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "SCREED API"
    environment: str = "local"
    log_level: str = "INFO"
    database_url: SecretStr | None = None
    database_direct_url: SecretStr | None = None

    # Ingestion (Build 2). Fixture sources are synthetic test data: they are
    # allowed by default outside production and refused in production unless
    # explicitly enabled (for example, for a production smoke test).
    ingestion_allow_fixture_sources: bool | None = None
    ingestion_max_pages_per_run: int = 50
    ingestion_max_items_per_page: int = 500
    ingestion_stale_run_after_seconds: int = 1800
    ingestion_http_timeout_seconds: float = 20.0
    ingestion_http_max_response_bytes: int = 10_000_000
    ingestion_max_rejections_recorded: int = 200
    ingestion_retry_max_attempts: int = 4
    ingestion_retry_base_delay_seconds: float = 1.0
    ingestion_retry_max_delay_seconds: float = 30.0

    log_format: str = "text"  # "text" or "json"

    # Job lifecycle (Batch 2).
    lifecycle_stale_after_hours: int = Field(default=72, ge=1)
    lifecycle_close_after_days: int = Field(default=21, ge=1)

    # Background worker (Batch 2).
    worker_ingestion_interval_minutes: int = Field(default=60, ge=1)
    worker_lifecycle_interval_minutes: int = Field(default=60, ge=1)
    worker_reclassify_interval_minutes: int = Field(default=360, ge=1)
    worker_schedule_fixture_sources: bool = True
    worker_lease_seconds: int = Field(default=7200, ge=60)
    worker_max_sleep_seconds: int = Field(default=3600, ge=10)
    worker_retry_base_seconds: int = Field(default=60, ge=1)
    worker_retry_max_seconds: int = Field(default=3600, ge=1)
    worker_history_retention_days: int = Field(default=30, ge=1)

    # Public API (Batch 2).
    api_rate_limit_per_minute: int = Field(default=120, ge=0)  # 0 disables
    api_trust_proxy_headers: bool = False
    api_statement_timeout_ms: int = Field(default=5000, ge=100)
    #: Bearer token for /v1/admin endpoints. Admin endpoints are disabled when unset.
    admin_api_token: SecretStr | None = None
    cors_allowed_origins: list[str] = []

    @field_validator("admin_api_token", mode="before")
    @classmethod
    def _blank_token_is_unset(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("database_url", "database_direct_url", mode="before")
    @classmethod
    def _blank_url_is_unset(cls, value: object) -> object:
        """Treat empty or whitespace-only URLs (common in hosting dashboards) as unset."""
        if isinstance(value, str) and not value.strip():
            return None
        if isinstance(value, SecretStr) and not value.get_secret_value().strip():
            return None
        return value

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


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached settings; clear the cache in tests after environment changes."""
    return Settings()
