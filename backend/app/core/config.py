"""Application configuration, loaded from environment variables.

Per CLAUDE.md §4/§5 and SECURITY.md §2: no secrets are hardcoded here, every
value with production security implications has no insecure default that
would silently work in prod — required secrets fail startup if unset in a
non-dev environment.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )

    # --- App ---
    APP_NAME: str = "crypto-trader-api"
    ENVIRONMENT: Literal["development", "test", "staging", "production"] = "development"
    DEBUG: bool = False
    API_V1_PREFIX: str = "/api/v1"

    # --- Database ---
    DATABASE_URL: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/crypto_trader"
    DATABASE_ECHO: bool = False

    # --- Redis ---
    REDIS_URL: str = "redis://localhost:6379/0"
    RATE_LIMIT_BACKEND: Literal["memory", "redis"] = "memory"

    # --- JWT / Auth ---
    JWT_SECRET_KEY: str = Field(default="", description="HS256 signing key, required outside dev")
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 15
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    REFRESH_TOKEN_REMEMBER_ME_EXPIRE_DAYS: int = 30

    # --- Password policy ---
    PASSWORD_MIN_LENGTH: int = 12
    PASSWORD_REQUIRE_UPPER: bool = True
    PASSWORD_REQUIRE_LOWER: bool = True
    PASSWORD_REQUIRE_DIGIT: bool = True
    PASSWORD_REQUIRE_SPECIAL: bool = True

    # --- Account lockout / brute force ---
    MAX_FAILED_LOGIN_ATTEMPTS: int = 5
    ACCOUNT_LOCKOUT_MINUTES: int = 15

    # --- Rate limiting ---
    LOGIN_RATE_LIMIT_PER_MINUTE: int = 10
    REGISTER_RATE_LIMIT_PER_MINUTE: int = 5
    PASSWORD_RESET_RATE_LIMIT_PER_MINUTE: int = 5

    # --- Vault / envelope encryption ---
    VAULT_MASTER_KEY: str = Field(
        default="", description="Base64 32-byte AES-256 key, required outside dev"
    )
    VAULT_MASTER_KEY_VERSION: str = "v1"

    # --- CORS ---
    CORS_ALLOWED_ORIGINS: list[str] = Field(default_factory=lambda: ["http://localhost:3000"])

    # --- Security headers ---
    ENABLE_HSTS: bool = True

    @field_validator("CORS_ALLOWED_ORIGINS", mode="before")
    @classmethod
    def _split_csv(cls, v: object) -> object:
        if isinstance(v, str):
            return [origin.strip() for origin in v.split(",") if origin.strip()]
        return v

    def require_production_secrets(self) -> None:
        """Fail fast if security-critical secrets are missing outside dev/test."""
        if self.ENVIRONMENT in ("development", "test"):
            return
        missing = [
            name
            for name, value in (
                ("JWT_SECRET_KEY", self.JWT_SECRET_KEY),
                ("VAULT_MASTER_KEY", self.VAULT_MASTER_KEY),
            )
            if not value
        ]
        if missing:
            raise RuntimeError(
                f"Missing required secrets for ENVIRONMENT={self.ENVIRONMENT}: {', '.join(missing)}"
            )


@lru_cache
def get_settings() -> Settings:
    return Settings()
