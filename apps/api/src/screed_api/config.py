"""Server-side application settings.

Settings permit a missing database URL so the API and its stateless liveness
endpoint can start without waking or requiring Neon.
"""

from functools import lru_cache

from pydantic import SecretStr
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
