from __future__ import annotations

from fastapi import APIRouter

from app.api.v1 import (
    account,
    auth,
    backtests,
    demo,
    exchange,
    forecasting_routes,
    forward_testing_routes,
    health,
    markets,
    orchestrator_routes,
    replay,
    research_routes,
    strategy_routes,
)

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(exchange.router)
api_router.include_router(account.router)
api_router.include_router(markets.router)
api_router.include_router(demo.router)
api_router.include_router(backtests.router)
api_router.include_router(replay.router)
api_router.include_router(strategy_routes.router)
api_router.include_router(forecasting_routes.router)
api_router.include_router(orchestrator_routes.router)
api_router.include_router(forward_testing_routes.router)
api_router.include_router(research_routes.router)
