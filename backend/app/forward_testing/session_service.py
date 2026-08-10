"""Session CRUD + validation (task spec "START SESSION": "1. Validate
configuration. 2. Validate safety flags. 3. Validate database. 4. Validate
market data. 5. Validate Decision Pipeline. 6. Validate Risk Engine. 7.
Initialize paper portfolio. 8. Record exact configuration. 9. Start
collecting evidence.")."""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Literal, cast

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.db import forward_test_repository as ft_repo
from app.db.models import ForwardTestSession, User
from app.exchanges.base import ExchangeReadOnlyClient
from app.forward_testing.factory import build_risk_configuration, risk_configuration_snapshot
from app.forward_testing.models import ForwardTestSessionConfig
from app.forward_testing.safety import assert_forward_test_demo_only
from app.services.demo_account_service import DemoAccountNotFoundError, DemoAccountService


class SessionValidationError(RuntimeError):
    pass


async def validate_start_preconditions(
    session: AsyncSession,
    *,
    settings: Settings,
    market_client: ExchangeReadOnlyClient,
    config: ForwardTestSessionConfig,
) -> None:
    """Raises `SessionValidationError`/`LiveTradingAttemptedError` if any
    precondition fails — never silently proceeds."""
    # 1 + 2: configuration + safety flags. `ForwardTestSessionConfig`
    # already structurally rejects a live mode (models.py); this re-checks
    # the three independent process-level clamps too.
    assert_forward_test_demo_only(settings)

    # 3: database reachability — a trivial round-trip.
    from sqlalchemy import text

    try:
        await session.execute(text("SELECT 1"))
    except Exception as exc:  # noqa: BLE001
        raise SessionValidationError(f"database validation failed: {exc}") from exc

    # 4: market data reachability — at least one configured market must
    # return a ticker.
    try:
        await market_client.get_ticker(config.markets[0])
    except Exception as exc:  # noqa: BLE001
        raise SessionValidationError(f"market data validation failed: {exc}") from exc

    # 5 + 6: Decision Pipeline / Risk Engine construction must not raise.
    try:
        build_risk_configuration(config)
    except Exception as exc:  # noqa: BLE001
        raise SessionValidationError(f"risk engine validation failed: {exc}") from exc


async def create_session(
    session: AsyncSession,
    *,
    user: User,
    config: ForwardTestSessionConfig,
    demo_account_service: DemoAccountService,
) -> ForwardTestSession:
    if config.demo_account_id is not None:
        try:
            account = await demo_account_service.get_account(session, user, config.demo_account_id)
        except DemoAccountNotFoundError as exc:
            raise SessionValidationError(str(exc)) from exc
    else:
        account = await demo_account_service.create_account(
            session,
            user,
            name=f"forward-test: {config.name}",
            initial_capital=Decimal(str(config.starting_capital)),
        )

    risk_config = build_risk_configuration(config)
    row = await ft_repo.create_session(
        session,
        user_id=user.id,
        demo_account_id=account.id,
        name=config.name,
        strategy_ids=list(config.strategy_ids),
        strategy_version="v1",
        markets=list(config.markets),
        timeframes=[tf.value for tf in config.timeframes],
        use_forecast=config.use_forecast,
        forecast_model_id=config.forecast_model_id,
        use_ai_advisory=config.use_ai_advisory,
        llm_model=config.llm_model,
        llm_prompt_version=config.llm_prompt_version,
        risk_configuration_version=risk_config.version,
        risk_configuration_snapshot=risk_configuration_snapshot(risk_config),
        starting_capital=Decimal(str(config.starting_capital)),
        baseline_backtest_id=config.baseline_backtest_id,
        created_by=config.created_by,
    )
    await session.commit()
    return row


async def get_owned_session(
    session: AsyncSession, *, user: User, session_id: uuid.UUID
) -> ForwardTestSession:
    row = await ft_repo.get_session(session, session_id)
    if row is None or row.user_id != user.id:
        raise SessionValidationError(f"forward test session {session_id} not found")
    return row


def config_from_row(row: ForwardTestSession) -> ForwardTestSessionConfig:
    """Reconstructs the config a session was *created* with (before its
    immutable `config_snapshot` is written at first start) — used to
    (re)validate/(re)start. Once `config_snapshot` is non-empty, that JSON
    blob — not this reconstruction — is the authoritative record."""
    from app.strategies.market_types import Timeframe

    return ForwardTestSessionConfig(
        name=row.name,
        demo_account_id=row.demo_account_id,
        starting_capital=float(row.starting_capital),
        markets=tuple(row.markets),
        timeframes=tuple(Timeframe(tf) for tf in row.timeframes),
        strategy_ids=tuple(row.strategy_ids),
        use_forecast=row.use_forecast,
        forecast_model_id=row.forecast_model_id,
        use_ai_advisory=row.use_ai_advisory,
        llm_model=row.llm_model,
        llm_prompt_version=row.llm_prompt_version or "v1",
        risk_profile=_infer_profile(row.risk_configuration_snapshot),
        baseline_backtest_id=row.baseline_backtest_id,
        created_by=row.created_by,
    )


def _infer_profile(snapshot: dict) -> Literal["conservative", "balanced", "aggressive"]:
    profile = str(snapshot.get("profile", "")).lower()
    if profile in ("conservative", "balanced", "aggressive"):
        return cast(Literal["conservative", "balanced", "aggressive"], profile)
    return "conservative"
