"""Quantitative Research & Evaluation Laboratory (external task label
"Phase 11"; does not correspond 1:1 to any single `ROADMAP.md` phase — see
`DECISIONS.md` ADR-032 for the numbering mapping).

This package answers one question: does the trading system built in Phases
1-10 actually have predictive/trading value, and under what conditions? It
is a *research harness*, not a new trading capability — nothing here
originates, approves, or places a trade. It reuses the existing Strategy
Engine (`app.strategies`), Forecasting layer (`app.forecasting`), AI
Advisory layer (`app.ai_advisory`), Risk Engine (`app.risk`), and
Backtesting Engine (`app.backtesting`) exactly as built; it does not
duplicate any of their logic.

Design constraints, enforced structurally (see `security_guard.py` and
`tests/security/test_research_isolation.py`, mirroring the pattern used by
`app.strategies`/`app.forecasting`/`app.ai_advisory`/`app.risk`):
  - Never imports `app.exchanges` (all market data is read from already-
    ingested, stored candles — a research run never calls a live exchange).
  - Never imports `app.services.credential_vault` or
    `app.services.account_sync_service` (no exchange credential can reach
    this package).
  - Never imports `app.execution.live_engine` (no live order path).
  - Never sets `Settings.live_trading_enabled`/`LIVE_TRADING_ENABLED` to
    true, and never disables a risk limit via experiment configuration
    (`config.py::ExperimentConfig` rejects any attempt to do either).

See `docs/research-lab.md` for the full design: methodology, walk-forward
evaluation, ablation studies, statistical evaluation, leakage protection,
and known limitations.
"""

from __future__ import annotations
