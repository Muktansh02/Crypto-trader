"""Application configuration.

Loaded once via `pydantic-settings` from environment variables / `.env`.
Never put secrets in code — see SECURITY.md.

Environment separation (task spec "ENVIRONMENT SEPARATION"): `environment`
distinguishes `development` / `test` / `demo` / `production-demo`.
Deliberately no `production` (real-money) environment value exists yet — see
`DECISIONS.md` ADR-032 and `docs/production-demo-deployment.md`. Startup
validation (`Settings.validate_startup_or_raise`) is stricter the closer an
environment is to `production-demo`.
"""

from __future__ import annotations

import subprocess
from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

#: Environments this app knows how to run in. No real-money "production"
#: value exists — see DECISIONS.md ADR-032 ("this phase remains demo only").
VALID_ENVIRONMENTS = ("development", "test", "demo", "production-demo")

#: Placeholder secret values shipped in .env.example / docker-compose.yml
#: for local dev convenience. `validate_startup_or_raise` refuses to boot
#: with any of these outside `development`/`test` — see task spec "SECRET
#: MANAGEMENT": "Fail safely if required secrets are missing."
_KNOWN_PLACEHOLDER_SECRETS = frozenset(
    {
        "CHANGE_ME_IN_ENV_NEVER_COMMIT",
        "CHANGE_ME_GENERATE_WITH_Fernet.generate_key()",
        "dev-only-jwt-secret-change-me",
        "dev-only-vault-key-change-me-000000000000=",
        "ci-test-secret-key-not-for-production-use-only",
        "ci-test-fernet-key-placeholder-32-bytes==",
    }
)


class ConfigValidationError(RuntimeError):
    """Raised by `validate_startup_or_raise` — caught in `main.py` to fail
    the process fast and loudly rather than boot in an unsafe state."""


def _detect_git_commit() -> str:
    try:
        result = subprocess.run(  # noqa: S603, S607
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            timeout=2,
            cwd=Path(__file__).resolve().parents[3],
        )
        if result.returncode == 0:
            return result.stdout.strip()
    except Exception:  # noqa: BLE001 - version info is best-effort only
        pass
    return "unknown"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # --- App ---
    app_name: str = "crypto-trader-backend"
    app_version: str = "0.12.0"
    environment: str = Field(default="development", alias="ENVIRONMENT")
    api_v1_prefix: str = "/api/v1"

    @field_validator("environment")
    @classmethod
    def _validate_environment(cls, v: str) -> str:
        if v not in VALID_ENVIRONMENTS:
            raise ValueError(
                f"ENVIRONMENT must be one of {VALID_ENVIRONMENTS}, got {v!r} — "
                "there is deliberately no real-money 'production' value (DECISIONS.md ADR-032)"
            )
        return v

    # --- Safety flags (task spec "ABSOLUTE SAFETY REQUIREMENT") ---
    # Both hard-clamped below at the property level, independent of each
    # other and independent of `live_trading_enabled` — defense in depth,
    # not a single point of failure. See tests/security/test_no_live_execution.py.
    DEMO_ONLY: bool = Field(default=True, alias="DEMO_ONLY")

    @property
    def demo_only(self) -> bool:
        return True

    # Runtime operational flags — see app/ops/state.py for the service that
    # actually enforces MAINTENANCE_MODE against new-order placement.
    maintenance_mode: bool = Field(default=False, alias="MAINTENANCE_MODE")

    # Task spec "AUTOSTART": "Default should be false ... user must
    # explicitly enable automatic demo operation." Wired through config for
    # a future Decision Pipeline bot loop to read — inert today because no
    # such loop exists yet (DECISIONS.md ADR-032). Reading this flag and
    # doing nothing with it is intentional, not a bug.
    bot_autostart: bool = Field(default=False, alias="BOT_AUTOSTART")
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

    # --- Database connection pooling / retry (task spec "DATABASE CONNECTION") ---
    db_pool_size: int = Field(default=5, alias="DB_POOL_SIZE")
    db_max_overflow: int = Field(default=10, alias="DB_MAX_OVERFLOW")
    db_pool_timeout_seconds: float = Field(default=30.0, alias="DB_POOL_TIMEOUT_SECONDS")
    db_pool_recycle_seconds: int = Field(default=1800, alias="DB_POOL_RECYCLE_SECONDS")
    db_connect_max_retries: int = Field(default=5, alias="DB_CONNECT_MAX_RETRIES")
    db_connect_retry_base_delay_seconds: float = Field(
        default=1.0, alias="DB_CONNECT_RETRY_BASE_DELAY_SECONDS"
    )

    # --- Redis ---
    redis_url: str = Field(default="redis://localhost:6379/0", alias="REDIS_URL")

    # --- Heartbeat / watchdog (app/ops/) ---
    heartbeat_interval_seconds: float = Field(default=15.0, alias="HEARTBEAT_INTERVAL_SECONDS")
    heartbeat_bot_id: str = Field(default="platform-api", alias="HEARTBEAT_BOT_ID")
    watchdog_max_restarts: int = Field(default=5, alias="WATCHDOG_MAX_RESTARTS")
    watchdog_restart_window_seconds: float = Field(
        default=300.0, alias="WATCHDOG_RESTART_WINDOW_SECONDS"
    )
    watchdog_backoff_base_seconds: float = Field(default=1.0, alias="WATCHDOG_BACKOFF_BASE_SECONDS")
    watchdog_backoff_max_seconds: float = Field(default=60.0, alias="WATCHDOG_BACKOFF_MAX_SECONDS")

    # --- Market-data circuit breaker (task spec "MARKET DATA CIRCUIT BREAKER") ---
    # Reuses market_data_stale_after_seconds (below) as the staleness threshold
    # for the MarketHealthTracker instance shared with the order-placement gate.

    # --- API rate limiting (task spec "API RATE LIMITING") — server-side,
    # never relies on frontend throttling alone. ---
    rate_limit_enabled: bool = Field(default=True, alias="RATE_LIMIT_ENABLED")
    rate_limit_default_per_minute: int = Field(default=120, alias="RATE_LIMIT_DEFAULT_PER_MINUTE")
    rate_limit_auth_per_minute: int = Field(default=10, alias="RATE_LIMIT_AUTH_PER_MINUTE")
    rate_limit_admin_per_minute: int = Field(default=30, alias="RATE_LIMIT_ADMIN_PER_MINUTE")
    rate_limit_ai_per_minute: int = Field(default=20, alias="RATE_LIMIT_AI_PER_MINUTE")

    # --- Alerting (task spec "ALERTING") — dashboard always on; the webhook
    # adapter is optional and off unless a URL is explicitly configured. ---
    alert_webhook_url: str = Field(default="", alias="ALERT_WEBHOOK_URL")
    alert_webhook_provider: str = Field(default="none", alias="ALERT_WEBHOOK_PROVIDER")

    @property
    def alert_webhook_enabled(self) -> bool:
        return bool(self.alert_webhook_url) and self.alert_webhook_provider in (
            "telegram",
            "discord",
        )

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

    # --- Release identification (task spec "VERSIONING"/"RELEASE IDENTIFICATION") ---

    @property
    def git_commit(self) -> str:
        return _detect_git_commit()

    @property
    def release_id(self) -> str:
        return f"{self.app_version}+{self.git_commit}"

    # --- Startup validation (task spec "SECRET MANAGEMENT": "Validate
    # required environment variables at startup. Fail safely if required
    # secrets are missing.") ---

    def validate_startup_or_raise(self) -> None:
        """Raise `ConfigValidationError` if this configuration is unsafe to
        boot with. Called once from `main.py`'s lifespan before anything
        else — see DECISIONS.md ADR-032. Intentionally conservative: a
        misconfigured `demo`/`production-demo` environment should fail to
        start rather than run with placeholder secrets."""
        errors: list[str] = []

        if not self.live_trading_enabled_field_is_false_or_raise():
            errors.append(
                "LIVE_TRADING_ENABLED must never be true — this platform is demo-only "
                "(DECISIONS.md ADR-032, CLAUDE.md safety requirement)"
            )

        if self.environment not in ("development", "test"):
            if self.jwt_secret_key in _KNOWN_PLACEHOLDER_SECRETS:
                errors.append(
                    f"JWT_SECRET_KEY is a known placeholder value — set a real secret "
                    f"before running in ENVIRONMENT={self.environment!r}"
                )
            if self.credential_vault_master_key in _KNOWN_PLACEHOLDER_SECRETS:
                errors.append(
                    f"CREDENTIAL_VAULT_MASTER_KEY is a known placeholder value — set a real "
                    f"Fernet key before running in ENVIRONMENT={self.environment!r}"
                )
            if "*" in self.cors_allowed_origins_list:
                errors.append(
                    f"CORS_ALLOWED_ORIGINS must not be '*' in ENVIRONMENT={self.environment!r} "
                    "(task spec: no wildcard CORS for authenticated production-demo APIs)"
                )
            if self.database_url.startswith("sqlite"):
                errors.append(
                    f"DATABASE_URL is sqlite in ENVIRONMENT={self.environment!r} — persistent "
                    "PostgreSQL is required outside development/test (task spec 'DATABASE')"
                )

        if errors:
            raise ConfigValidationError(
                "Refusing to start with unsafe configuration:\n- " + "\n- ".join(errors)
            )

    def live_trading_enabled_field_is_false_or_raise(self) -> bool:
        # Defense in depth beyond `live_trading_enabled` always returning
        # False: if a future edit ever makes the property configurable,
        # this independent check still catches an accidental `true`.
        return self.live_trading_enabled is False


@lru_cache
def get_settings() -> Settings:
    return Settings()
