"""AI Advisory / LLM Market Intelligence layer.

Status note (read before assuming more is implemented than actually is):
this package is a **standalone, self-contained module**, built the same way
the Strategy & Signal Intelligence Engine was (see `docs/strategy-engine.md`
§0 and `DECISIONS.md` ADR-009): no database, no exchange adapter, no auth,
and no live market-data/forecast/portfolio/risk feed. It consumes evidence
handed to it directly (built from real Strategy Engine `Signal`/`MarketRegime`
/`PositionState` objects where those exist, and caller-supplied placeholder
values elsewhere) and returns a structured `LLMDecisionContext` — never an
order, never a position size, never a risk-limit override.

See `docs/llm-architecture.md` for the full design and `DECISIONS.md`
ADR-010 for why this was built ahead of `ROADMAP.md` Phases 1-3/5-8.

Everything in this package is advisory-only per `ARCHITECTURE.md` §9.4 and
`DECISIONS.md` ADR-003/ADR-004: nothing here can place an order, touch a
database, access exchange credentials, or bypass the (future) Risk Engine —
enforced structurally, see `app/ai_advisory/security_guard.py` and
`tests/security/test_ai_advisory_boundary.py`.
"""

from __future__ import annotations
