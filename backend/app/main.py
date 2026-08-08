"""FastAPI app entrypoint.

SCOPE NOTE: this exposes the Strategy & Signal Intelligence Engine's
in-process API (see app/api/v1/router.py) and the Risk, Position Sizing &
Capital Management Engine's in-process API (see app/api/v1/risk_router.py).
There is no auth, no database, and no exchange connectivity — those are
Phase 1-3 dependencies per ROADMAP.md and are not implemented in this
codebase yet. Do not deploy this as-is for anything beyond local
development/testing. Live trading is categorically disabled — see
app/risk/config.py (LIVE_TRADING_ENABLED=False, DEMO_ONLY=True).
"""

from __future__ import annotations

from fastapi import FastAPI

from app.api.v1.risk_router import router as risk_v1_router
from app.api.v1.router import router as v1_router

app = FastAPI(title="Crypto Trader — Strategy & Risk Engines", version="0.2.0")
app.include_router(v1_router)
app.include_router(risk_v1_router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
