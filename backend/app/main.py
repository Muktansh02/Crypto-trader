"""FastAPI app entrypoint.

SCOPE NOTE: this exposes only the Phase 6 Strategy & Signal Intelligence
Engine's in-process API (see app/api/v1/router.py). There is no auth, no
database, and no exchange connectivity — those are Phase 1-3 dependencies
per ROADMAP.md and are not implemented in this codebase yet. Do not deploy
this as-is for anything beyond local development/testing of the strategy
engine.
"""

from __future__ import annotations

from fastapi import FastAPI

from app.api.v1.router import router as v1_router

app = FastAPI(title="Crypto Trader — Strategy Engine (Phase 6)", version="0.1.0")
app.include_router(v1_router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
