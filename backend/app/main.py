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

Startup recovery order (task spec §"STARTUP RECOVERY", DECISIONS.md
ADR-032): (1) validate configuration/safety flags — fail fast and loudly if
unsafe; (2) connect to the database with retry; (3) run/verify schema;
(4) wire market data / demo / risk-adjacent services; (5) start the
heartbeat watchdog. Trading is never marked ready before all of the above
succeed — see `/health/ready`.
"""

from __future__ import annotations

import asyncio
import datetime as dt
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.v1.ai_router import router as ai_v1_router
from app.api.v1.risk_router import router as risk_v1_router
from app.api.v1.router import api_router
from app.core.config import ConfigValidationError, get_settings
from app.core.logging import configure_logging, get_logger
from app.core.rate_limit import RateLimitMiddleware
from app.core.security_headers import SecurityHeadersMiddleware
from app.db.base import Base, make_engine, make_session_factory, wait_for_db
from app.domain.errors import ExchangeError
from app.exchanges.base import ExchangeReadOnlyClient
from app.exchanges.coindcx.provider import CoinDCXProvider
from app.forecasting.service import ForecastingService
from app.ops.alerts import AlertService, AlertSeverity
from app.ops.heartbeat import HeartbeatRecorder, HeartbeatSnapshot, heartbeat_loop
from app.ops.state import OperationalState, SystemStateService
from app.ops.watchdog import Watchdog
from app.research.runner import ResearchService
from app.services.account_sync_service import AccountSyncService
from app.services.backtest_service import BacktestService
from app.services.credential_vault import CredentialVault
from app.services.demo_account_service import DemoAccountService
from app.services.market_health import MarketHealthTracker
from app.services.replay_service import ReplayService

logger = get_logger(__name__)


async def _collect_heartbeat_snapshot(app: FastAPI) -> HeartbeatSnapshot:
    settings = app.state.settings
    details: dict[str, object] = {}
    status = "healthy"

    try:
        from sqlalchemy import text

        async with app.state.session_factory() as session:
            await session.execute(text("SELECT 1"))
        details["database"] = "ok"
    except Exception as exc:  # noqa: BLE001 - health signal only, never fatal to the beat
        details["database"] = f"error: {exc}"
        status = "degraded"

    details["market_data_streams"] = len(app.state.market_health.all())
    details["operational_state"] = app.state.system_state.state.value
    if app.state.system_state.state != OperationalState.NORMAL:
        status = "degraded"

    return HeartbeatSnapshot(
        bot_id=settings.heartbeat_bot_id,
        version=settings.release_id,
        status=status,
        last_processed_event="heartbeat_tick",
        details=details,
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    configure_logging()

    # Step 1: validate configuration/safety before anything else.
    try:
        settings.validate_startup_or_raise()
    except ConfigValidationError:
        logger.critical("startup_config_validation_failed", environment=settings.environment)
        raise

    engine = make_engine(settings)
    session_factory = make_session_factory(engine)

    # Step 2: connect to the database with retry (task spec "DATABASE
    # CONNECTION"). A database that never becomes reachable must fail
    # startup loudly, not let every request 500 forever.
    await wait_for_db(
        engine,
        max_retries=settings.db_connect_max_retries,
        base_delay_seconds=settings.db_connect_retry_base_delay_seconds,
    )

    # Step 3: schema. Dev/test auto-create; production-like environments run
    # `alembic upgrade head` as an explicit deploy step (DECISIONS.md ADR-010).
    if settings.auto_create_schema and settings.environment not in (
        "production",
        "production-demo",
    ):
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

    # Step 4: operational-state / alerting / heartbeat infrastructure
    # (task spec §"WATCHDOG"/"HEARTBEAT"/"ALERTING", DECISIONS.md ADR-032).
    app.state.system_state = SystemStateService(maintenance_mode=settings.maintenance_mode)
    app.state.alerts = AlertService(
        session_factory=session_factory,
        webhook_url=settings.alert_webhook_url,
        webhook_provider=settings.alert_webhook_provider,
    )
    app.state.heartbeat_recorder = HeartbeatRecorder(session_factory)

    # Phase 5 — Demo Trading Engine, Market Replay, Backtesting Foundation.
    # `demo_account_service` is the only thing here that can ever produce a
    # simulated order/fill; it holds no reference to any order-placement
    # capable exchange client — see app/execution/live_engine.py and
    # tests/security/test_no_live_execution.py. Wired with the market-data
    # staleness gate and the operational-state gate (both fail-closed) —
    # see app/services/demo_account_service.py::_raise_if_new_orders_blocked.
    app.state.demo_account_service = DemoAccountService(
        market_client,
        market_health=app.state.market_health,
        system_state=app.state.system_state,
    )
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

    # Phase 11 — Forward Testing / Paper Trading. Unlike the orchestrator
    # registry above, `ForwardTestSession` state is DB-backed and
    # restart-recoverable — `recover_sessions` reattaches every session
    # that was RUNNING/PAUSED when the process last stopped (task spec
    # "Recover session after restart") before the app starts serving
    # traffic. See app/forward_testing/recovery.py.
    app.state.forward_test_registry = {}
    from app.forward_testing.recovery import recover_sessions

    await recover_sessions(app)

    # Phase 12 — Research Lab (Quantitative Research & Evaluation
    # Laboratory). Pure orchestration over the modules above
    # (Strategy/Forecasting/AI Advisory/Risk/Backtesting/Forward
    # Testing/Readiness); holds no state of its own beyond what
    # `app/research/runner.py::ResearchService` documents. It never places
    # orders or touches the exchange client — see
    # tests/security/test_research_isolation.py.
    app.state.research_service = ResearchService()

    # Step 5: start the heartbeat under watchdog supervision. Escalation
    # (restart budget exhausted) halts new-order placement and raises a
    # CRITICAL alert rather than crashing the process — task spec
    # §"WATCHDOG": "mark unhealthy, stop new trades, attempt safe recovery,
    # alert user." See DECISIONS.md ADR-032 for why this supervises the
    # heartbeat loop specifically rather than a (currently nonexistent)
    # trading bot loop.
    async def _on_watchdog_escalation(exc: BaseException) -> None:
        app.state.system_state.set_state(
            OperationalState.HALTED,
            reason=f"heartbeat watchdog escalated after repeated crashes: {exc}",
            actor="watchdog",
        )
        await app.state.alerts.emit(
            severity=AlertSeverity.CRITICAL,
            code="watchdog_escalation",
            message=f"heartbeat watchdog escalated: {exc}",
        )

    watchdog = Watchdog(
        name="heartbeat",
        coro_factory=lambda: heartbeat_loop(
            app.state.heartbeat_recorder,
            lambda: _collect_heartbeat_snapshot(app),
            interval_seconds=settings.heartbeat_interval_seconds,
            sleep_fn=asyncio.sleep,
        ),
        max_restarts=settings.watchdog_max_restarts,
        restart_window_seconds=settings.watchdog_restart_window_seconds,
        backoff_base_seconds=settings.watchdog_backoff_base_seconds,
        backoff_max_seconds=settings.watchdog_backoff_max_seconds,
        on_escalate=_on_watchdog_escalation,
    )
    app.state.watchdog = watchdog
    app.state.heartbeat_task = asyncio.create_task(
        watchdog.run_forever(), name="heartbeat-watchdog"
    )

    app.state.started_at = dt.datetime.now(dt.UTC)
    logger.info(
        "app_startup",
        live_trading_enabled=settings.live_trading_enabled,
        demo_only=settings.demo_only,
        environment=settings.environment,
        release_id=settings.release_id,
    )
    try:
        yield
    finally:
        # Graceful shutdown (task spec §"GRACEFUL SHUTDOWN"): stop
        # accepting new work before tearing down connections. New demo
        # orders are already blocked by MAINTENANCE below; existing
        # in-flight requests are allowed to finish by uvicorn/ASGI before
        # this finally block runs.
        app.state.system_state.set_state(
            OperationalState.MAINTENANCE, reason="graceful shutdown", actor="system"
        )

        from app.forward_testing.runner import ForwardTestRunner
        from app.orchestrator.trading_orchestrator import TradingOrchestrator

        for orchestrator in list(app.state.orchestrator_registry.values()):
            if isinstance(orchestrator, TradingOrchestrator):
                await orchestrator.stop()
        for runner in list(app.state.forward_test_registry.values()):
            if isinstance(runner, ForwardTestRunner):
                # Graceful process shutdown, not a stop *request* — leave
                # the session's DB status as RUNNING/PAUSED so the next
                # startup's recover_sessions() reattaches it, rather than
                # marking it STOPPED (which would be a lie about intent).
                # Best-effort: a task/poller a caller (e.g. a test) already
                # tore down independently must not fail the whole shutdown
                # — mirrors the tolerance `TradingOrchestrator.stop()` above
                # already has for its own task cancellation.
                for poller in runner._pollers:  # noqa: SLF001 - shutdown-only internal access
                    try:
                        poller.stop()
                    except Exception:  # noqa: BLE001
                        pass
                for task in runner._tasks:  # noqa: SLF001
                    try:
                        task.cancel()
                    except Exception:  # noqa: BLE001
                        pass

        app.state.heartbeat_task.cancel()
        try:
            await app.state.heartbeat_task
        except asyncio.CancelledError:
            pass
        await market_provider.aclose()
        await engine.dispose()
        logger.info("app_shutdown")


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Crypto Trader — Phase 12: Production Infrastructure & Reliability (DEMO ONLY)",
        version=settings.app_version,
        lifespan=lifespan,
    )
    # Middleware order matters: Starlette wraps outer-to-inner in *reverse*
    # add order — the last `add_middleware` call ends up outermost (sees the
    # request first, the response last). CORS is added first (innermost of
    # this trio, so it still fully owns preflight handling before anything
    # else runs), then rate limiting, then security headers last/outermost
    # — so every response gets security headers applied, including a 429
    # from RateLimitMiddleware short-circuiting before reaching the app.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_allowed_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_middleware(RateLimitMiddleware, settings=settings)
    app.add_middleware(SecurityHeadersMiddleware, settings=settings)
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
