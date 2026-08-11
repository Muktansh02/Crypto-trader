from __future__ import annotations

import pytest

from app.core.config import ConfigValidationError, Settings


def _settings(**overrides) -> Settings:
    base = {
        "_env_file": None,
        "DATABASE_URL": "sqlite+aiosqlite:///./x.db",
        "JWT_SECRET_KEY": "a-real-secret",
        "CREDENTIAL_VAULT_MASTER_KEY": "a-real-vault-key",
    }
    base.update(overrides)
    return Settings(**base)


def test_development_boots_with_placeholder_secrets() -> None:
    settings = _settings(
        ENVIRONMENT="development",
        JWT_SECRET_KEY="CHANGE_ME_IN_ENV_NEVER_COMMIT",
        CREDENTIAL_VAULT_MASTER_KEY="CHANGE_ME_GENERATE_WITH_Fernet.generate_key()",
    )
    settings.validate_startup_or_raise()  # must not raise


def test_production_demo_rejects_placeholder_jwt_secret() -> None:
    settings = _settings(
        ENVIRONMENT="production-demo",
        JWT_SECRET_KEY="CHANGE_ME_IN_ENV_NEVER_COMMIT",
        DATABASE_URL="postgresql+asyncpg://u:p@host/db",
    )
    with pytest.raises(ConfigValidationError, match="JWT_SECRET_KEY"):
        settings.validate_startup_or_raise()


def test_production_demo_rejects_placeholder_vault_key() -> None:
    settings = _settings(
        ENVIRONMENT="production-demo",
        CREDENTIAL_VAULT_MASTER_KEY="CHANGE_ME_GENERATE_WITH_Fernet.generate_key()",
        DATABASE_URL="postgresql+asyncpg://u:p@host/db",
    )
    with pytest.raises(ConfigValidationError, match="CREDENTIAL_VAULT_MASTER_KEY"):
        settings.validate_startup_or_raise()


def test_production_demo_rejects_wildcard_cors() -> None:
    settings = _settings(
        ENVIRONMENT="production-demo",
        CORS_ALLOWED_ORIGINS="*",
        DATABASE_URL="postgresql+asyncpg://u:p@host/db",
    )
    with pytest.raises(ConfigValidationError, match="CORS_ALLOWED_ORIGINS"):
        settings.validate_startup_or_raise()


def test_production_demo_rejects_sqlite() -> None:
    settings = _settings(ENVIRONMENT="production-demo", DATABASE_URL="sqlite+aiosqlite:///./x.db")
    with pytest.raises(ConfigValidationError, match="DATABASE_URL"):
        settings.validate_startup_or_raise()


def test_production_demo_passes_with_real_config() -> None:
    settings = _settings(
        ENVIRONMENT="production-demo", DATABASE_URL="postgresql+asyncpg://u:p@host/db"
    )
    settings.validate_startup_or_raise()  # must not raise


def test_invalid_environment_value_rejected() -> None:
    with pytest.raises(ValueError, match="ENVIRONMENT"):
        _settings(ENVIRONMENT="production")


def test_demo_only_and_live_trading_are_hard_clamped() -> None:
    settings = _settings(DEMO_ONLY="false", LIVE_TRADING_ENABLED="true")
    # Both properties ignore the raw field value entirely.
    assert settings.demo_only is True
    assert settings.live_trading_enabled is False


def test_release_id_includes_version_and_commit() -> None:
    settings = _settings()
    assert settings.app_version in settings.release_id
    assert "+" in settings.release_id
