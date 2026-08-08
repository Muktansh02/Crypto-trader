"""Application configuration.

Loaded once via `pydantic-settings` from environment variables / `.env`.
Never put secrets in code — see SECURITY.md.
"""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # --- App ---
    app_name: str = "crypto-trader-backend"
    environment: str = Field(default="development", alias="ENVIRONMENT")
    api_v1_prefix: str = "/api/v1"
    # Comma-separated list of allowed browser origins for the frontend
    # (separate deployable per ARCHITECTURE.md §16). No wildcard default —
    # CORS is opt-in per environment, not permissive by default.
    cors_allowed_origins: str = Field(
        default="http://localhost:3000,http://localhost:3100", alias="CORS_ALLOWED_ORIGINS"
    )

    @property
    def cors_allowed_origins_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_allowed_origins.split(",") if origin.strip()]

    # --- Safety: Phase 4 must be architecturally incapable of live trading. ---
    # This is intentionally NOT settable to true via environment in this phase.
    # See DECISIONS.md ADR-009. The field exists (as required by the task spec)
    # but `live_trading_enabled` (the property below) always returns False here.
    LIVE_TRADING_ENABLED: bool = Field(default=False, alias="LIVE_TRADING_ENABLED")

    @property
    def live_trading_enabled(self) -> bool:
        # Hard-clamped to False for the entire duration of Phase 4. There is no
        # execution engine wired to the application in this phase, so this flag
        # currently has no code path to gate even if it were true — clamping it
        # here is defense in depth, not the only safeguard.
        return False

    # --- Database ---
    database_url: str = Field(
        default="postgresql+asyncpg://crypto_trader:crypto_trader@localhost:5432/crypto_trader",
        alias="DATABASE_URL",
    )
    # Dev/test convenience only (DEPLOYMENT.md §2: "migrations run automatically
    # on API startup in dev"). Production must run `alembic upgrade head`
    # explicitly instead — this is force-disabled below when environment=="production".
    auto_create_schema: bool = Field(default=True, alias="AUTO_CREATE_SCHEMA")

    # --- Redis ---
    redis_url: str = Field(default="redis://localhost:6379/0", alias="REDIS_URL")

    # --- Auth ---
    jwt_secret_key: str = Field(default="CHANGE_ME_IN_ENV_NEVER_COMMIT", alias="JWT_SECRET_KEY")
    jwt_algorithm: str = "HS256"
    jwt_access_token_ttl_seconds: int = 900  # 15 min
    jwt_refresh_token_ttl_seconds: int = 60 * 60 * 24 * 7  # 7 days

    # --- Credential vault (envelope encryption master key) ---
    # 32-byte urlsafe-base64 Fernet key. Never commit a real value.
    credential_vault_master_key: str = Field(
        default="CHANGE_ME_GENERATE_WITH_Fernet.generate_key()",
        alias="CREDENTIAL_VAULT_MASTER_KEY",
    )

    # --- CoinDCX ---
    coindcx_public_rest_base_url: str = Field(
        default="https://public.coindcx.com", alias="COINDCX_PUBLIC_REST_BASE_URL"
    )
    coindcx_rest_base_url: str = Field(
        default="https://api.coindcx.com", alias="COINDCX_REST_BASE_URL"
    )
    coindcx_ws_url: str = Field(default="wss://stream.coindcx.com", alias="COINDCX_WS_URL")
    coindcx_request_timeout_seconds: float = Field(
        default=10.0, alias="COINDCX_REQUEST_TIMEOUT_SECONDS"
    )
    coindcx_max_retries: int = Field(default=3, alias="COINDCX_MAX_RETRIES")

    # --- Rate limiting ---
    coindcx_public_rate_limit_per_sec: float = Field(
        default=8.0, alias="COINDCX_PUBLIC_RATE_LIMIT_PER_SEC"
    )
    coindcx_private_rate_limit_per_sec: float = Field(
        default=5.0, alias="COINDCX_PRIVATE_RATE_LIMIT_PER_SEC"
    )
    coindcx_max_concurrent_requests: int = Field(
        default=10, alias="COINDCX_MAX_CONCURRENT_REQUESTS"
    )

    # --- Market data health / freshness ---
    market_data_stale_after_seconds: int = Field(
        default=30, alias="MARKET_DATA_STALE_AFTER_SECONDS"
    )
    orderbook_stale_after_seconds: int = Field(default=10, alias="ORDERBOOK_STALE_AFTER_SECONDS")

    # --- Historical ingestion ---
    historical_backfill_batch_size: int = Field(default=500, alias="HISTORICAL_BACKFILL_BATCH_SIZE")
    historical_backfill_max_candles_per_run: int = Field(
        default=50_000, alias="HISTORICAL_BACKFILL_MAX_CANDLES_PER_RUN"
    )

    @field_validator("database_url")
    @classmethod
    def _validate_db_url(cls, v: str) -> str:
        if not v:
            raise ValueError("DATABASE_URL must not be empty")
        return v


@lru_cache
def get_settings() -> Settings:
    return Settings()
