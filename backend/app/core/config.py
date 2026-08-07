"""Application configuration, loaded from environment variables / .env.

Every setting used by the database layer lives here so nothing reads
``os.environ`` directly elsewhere (per CLAUDE.md §4 — secrets and config are
never hardcoded, always loaded through this module).
"""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = Field(default="development", alias="APP_ENV")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")

    db_host: str = Field(default="localhost", alias="DB_HOST")
    db_port: int = Field(default=5432, alias="DB_PORT")
    db_name: str = Field(default="crypto_trader_dev", alias="DB_NAME")
    db_user: str = Field(default="postgres", alias="DB_USER")
    db_password: SecretStr = Field(default=SecretStr(""), alias="DB_PASSWORD")

    db_pool_size: int = Field(default=10, alias="DB_POOL_SIZE")
    db_max_overflow: int = Field(default=20, alias="DB_MAX_OVERFLOW")
    db_pool_timeout_seconds: int = Field(default=30, alias="DB_POOL_TIMEOUT_SECONDS")
    db_pool_recycle_seconds: int = Field(default=1800, alias="DB_POOL_RECYCLE_SECONDS")
    db_echo: bool = Field(default=False, alias="DB_ECHO")

    credentials_encryption_key: SecretStr = Field(
        default=SecretStr(""), alias="CREDENTIALS_ENCRYPTION_KEY"
    )

    @property
    def database_url(self) -> str:
        """Async SQLAlchemy URL (asyncpg driver)."""
        password = self.db_password.get_secret_value()
        auth = f"{self.db_user}:{password}" if password else self.db_user
        return f"postgresql+asyncpg://{auth}@{self.db_host}:{self.db_port}/{self.db_name}"

    @property
    def sync_database_url(self) -> str:
        """Sync SQLAlchemy URL (psycopg2 driver) — used by Alembic offline mode only."""
        password = self.db_password.get_secret_value()
        auth = f"{self.db_user}:{password}" if password else self.db_user
        return f"postgresql+psycopg2://{auth}@{self.db_host}:{self.db_port}/{self.db_name}"


@lru_cache
def get_settings() -> Settings:
    return Settings()
