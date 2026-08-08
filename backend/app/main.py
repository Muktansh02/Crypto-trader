"""FastAPI app entrypoint.

SCOPE NOTE: this exposes the standalone Strategy & Signal Intelligence
Engine API (`app/api/v1/router.py`) and the standalone AI Advisory / LLM
Market Intelligence API (`app/api/v1/ai_router.py`). There is no auth, no
database, and no exchange connectivity — those are Phase 1-3 dependencies
per ROADMAP.md and are not implemented in this codebase yet. Do not deploy
this as-is for anything beyond local development/testing.
"""

from __future__ import annotations

from fastapi import FastAPI

from app.api.v1.ai_router import router as ai_v1_router
from app.api.v1.router import router as v1_router

app = FastAPI(title="Crypto Trader — Strategy Engine + AI Advisory", version="0.1.0")
app.include_router(v1_router)
app.include_router(ai_v1_router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
