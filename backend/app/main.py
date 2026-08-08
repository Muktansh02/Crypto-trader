"""Application entrypoint. Wires config, logging, DB, the shared public
CoinDCX read-only client, and the API router.

Nothing in this module (or anything it imports) can place an order — see
app/exchanges/base.py for the architectural boundary, and
app/core/config.py::Settings.live_trading_enabled for the hard-clamped flag.

Also mounts the Risk, Position Sizing & Capital Management Engine's
in-process API (app/api/v1/risk_router.py) and the AI Advisory / LLM
Market Intelligence API (app/api/v1/ai_router.py). Both still back
themselves with a single process-lifetime instance rather than
`app.state`/DB-backed config — see docs/risk-engine.md Sec 13 and
docs/llm-architecture.md for the documented limitations to close out in a
later phase.
"""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.v1.ai_router import router as ai_v1_router
from app.api.v1.risk_router import router as risk_v1_router
from app.api.v1.router import api_router
from app.core.config import get_settings
from app.core.logging import configure_logging, get_logger
from app.db.base import Base, make_engine, make_session_factory
from app.domain.errors import ExchangeError
from app.exchanges.base import ExchangeReadOnlyClient
from app.exchanges.coindcx.provider import CoinDCXProvider
from app.forecasting.service import ForecastingService
from app.services.account_sync_service import AccountSyncService
from app.services.backtest_service import BacktestService
from app.services.credential_vault import CredentialVault
from app.services.demo_account_service import DemoAccountService
from app.services.market_health import MarketHealthTracker
from app.services.replay_service import ReplayService

logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    configure_logging()

    engine = make_engine(settings)
    session_factory = make_session_factory(engine)

    if settings.auto_create_schema and settings.environment != "production":
        from app.db import models  # noqa: F401 - register models on Base.metadata

        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

    market_provider = CoinDCXProvider(settings)
    market_client = ExchangeReadOnlyClient(market_provider)

    app.state.settings = settings
    app.state.engine = engine
    app.state.session_factory = session_factory
    app.state.market_provider = market_provider
    app.state.market_client = market_client
    app.state.market_health = MarketHealthTracker(
        stale_after_seconds=settings.market_data_stale_after_seconds
    )
    app.state.credential_vault = CredentialVault(settings.credential_vault_master_key)
    app.state.account_sync_service = AccountSyncService(settings, app.state.credential_vault)

    # Phase 5 — Demo Trading Engine, Market Replay, Backtesting Foundation.
    # `demo_account_service` is the only thing here that can ever produce a
    # simulated order/fill; it holds no reference to any order-placement
    # capable exchange client — see app/execution/live_engine.py and
    # tests/security/test_no_live_execution.py.
    app.state.demo_account_service = DemoAccountService(market_client)
    app.state.backtest_service = BacktestService()
    app.state.replay_service = ReplayService(app.state.demo_account_service)

    # Phase 8 — Forecasting. `ForecastingService` only wires the model
    # registry/cache/health tracker together at construction time; it does
    # not load any model weights until the first `/forecasting/forecast`
    # request for that model_id (registry.py's lazy-singleton pattern) —
    # startup stays fast even though chronos-forecasting/torch are heavy
    # dependencies.
    app.state.forecasting_service = ForecastingService()

    # Phase 10 — Autonomous Demo Trading Orchestrator. In-process only, keyed
    # by bot_id — see app/api/v1/orchestrator_routes.py. No bot is started
    # automatically; every bot starts STOPPED and requires an explicit
    # POST .../start (assert_demo_only() runs on every start() call too).
    app.state.orchestrator_registry = {}

    logger.info("app_startup", live_trading_enabled=settings.live_trading_enabled)
    try:
        yield
    finally:
        from app.orchestrator.trading_orchestrator import TradingOrchestrator

        for orchestrator in list(app.state.orchestrator_registry.values()):
            if isinstance(orchestrator, TradingOrchestrator):
                await orchestrator.stop()
        await market_provider.aclose()
        await engine.dispose()
        logger.info("app_shutdown")


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Crypto Trader — Phase 5: Demo Trading Engine & Backtesting Foundation",
        version="0.5.0",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_allowed_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(api_router, prefix=settings.api_v1_prefix)
    # risk_v1_router/ai_v1_router each carry their own explicit "/api/v1/..."
    # prefix already, so they are mounted directly on `app` rather than
    # nested under api_router (which would double the "/api/v1" segment).
    app.include_router(risk_v1_router)
    app.include_router(ai_v1_router)

    @app.exception_handler(ExchangeError)
    async def exchange_error_handler(_request: Request, exc: ExchangeError) -> JSONResponse:
        # Never leak raw provider payloads/credentials — only the
        # whitelisted public representation (SECURITY.md §2).
        return JSONResponse(status_code=502, content={"error": exc.to_public_dict()})

    return app


app = create_app()
