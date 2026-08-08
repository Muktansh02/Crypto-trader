# LLM Market Intelligence & Decision-Context Engine

Status: **implemented** (this document's subject matter). Code lives under `backend/app/ai_advisory` and `backend/app/api/v1/ai_router.py`. This is the reference document for the AI Advisory Layer referenced from `ARCHITECTURE.md` §9.4, `DATABASE.md` (decision audit), `API_REFERENCE.md` §10, and `SECURITY.md` §9.

---

## 0. Phase-numbering note (read this first)

This module was built under a task-supplied label of "Phase 8 — LLM Market Intelligence & Decision-Context Engine." **That label does not match this repository's own `ROADMAP.md`/`TASKS.md` phase numbering**, where Phase 8 is "Forecasting Models" and the AI Advisory Layer is Phase 9. Functionally, this module's scope corresponds to `ROADMAP.md` Phase 9, expanded well beyond that phase's original acceptance criteria (structured evidence packets, multi-mode triggering, cost/budget/rate control, decision audit trail, post-trade analysis, prompt-injection defense).

At the time this work started, only `ROADMAP.md` Phase 0 (planning docs) and the standalone Strategy & Signal Intelligence Engine (`docs/strategy-engine.md`, built under a similarly mismatched "Phase 6" label — see `DECISIONS.md` ADR-009) were complete. **Phases 1–3 (Foundations, Exchange Integration, Market Data), Phase 5 (Risk Engine), Phase 6 (Execution/Demo), Phase 7 (Backtesting Engine), and Phase 8 (Forecasting Models) are still fully pending** — no database, no exchange adapter, no auth, no live market-data feed, no risk engine, no demo execution engine, no forecasting service exist in this repository.

Rather than block on that mismatch or fabricate the missing phases to "unblock" this one, this module follows the exact precedent set by the Strategy Engine (ADR-009): it is built as a **self-contained, dependency-free package**. It consumes real Strategy Engine output (`Signal`, `MarketRegime`, `PositionState` — genuinely reusable, unmodified) and takes caller-supplied placeholder values for the layers that don't exist yet (forecast, portfolio, risk context) — never fabricating what those future phases would provide. See `DECISIONS.md` ADR-010 for the full accounting.

**This does not satisfy `ROADMAP.md` Phase 9's acceptance criteria as written** (those require real market context from Phase 3 and real pipeline wiring from Phase 10) — it provides the reusable engine those phases will integrate.

## 1. What this is

A modular, testable, structured-output LLM analysis layer implementing:

```
DecisionEvidence (from real Strategy Engine Signals + placeholders)
        |
        v
  TriggerEvaluator (decides IF and WHEN to call the LLM)
        |
        v
  Prompt (versioned: system rules / evidence / task / schema)
        |
        v
  LLMProvider (OpenRouterProvider | MockLLMProvider)
        |
        v
  Validator (JSON parse -> schema/enum -> numeric sanity)
        |
        v
  LLMDecisionContext (VALID | REJECTED_* | PROVIDER_ERROR | BUDGET_EXCEEDED | RATE_LIMITED | FALLBACK_NO_LLM)
        |
        +--> AuditTrail (append-only, in-memory)
        +--> DecisionPolicy (combine with deterministic Strategy signal -> PolicyOutcome)
        +--> EvidenceAgreementScore / DecisionQuality
```

Nothing in this module can place an order, touch a database, or reach an exchange — see §11.

## 2. Code map

| Module | Responsibility |
|---|---|
| `app/ai_advisory/config.py` | `LLMAdvisoryConfig` (env-driven), `ModelRole`/`AnalysisMode` routing |
| `app/ai_advisory/providers/base.py` | `LLMProvider` protocol, `LLMRequest`/`LLMResponse` |
| `app/ai_advisory/providers/openrouter.py` | `OpenRouterProvider` — isolated OpenRouter adapter |
| `app/ai_advisory/providers/mock.py` | `MockLLMProvider` — deterministic, offline, default when no API key configured |
| `app/ai_advisory/providers/fallback.py` | `FallbackProvider` — optional primary/secondary provider fallback |
| `app/ai_advisory/evidence.py` | `DecisionEvidence` and sub-models, `EvidenceFreshness`, `DataQualityStatus` |
| `app/ai_advisory/evidence_builder.py` | Reshapes real `Signal`/`PositionState` into evidence; documented placeholders for forecast/portfolio/risk |
| `app/ai_advisory/decision.py` | `LLMRawDecision` (model output), `LLMDecisionContext` (audited envelope), `DecisionStatus` |
| `app/ai_advisory/schema.py` | Strict JSON Schema for structured output, matching `LLMRawDecision` field-for-field |
| `app/ai_advisory/prompts.py` | Versioned prompts (`decision-analysis-v1`, `post-trade-analysis-v1`), prompt-injection defense |
| `app/ai_advisory/validator.py` | JSON parse, schema/enum validation, numeric sanity, hallucination defense |
| `app/ai_advisory/cache.py` | `DecisionCache` — TTL/fingerprint-keyed, in-memory |
| `app/ai_advisory/rate_limit.py` | `SlidingWindowRateLimiter`, `ConcurrencyLimiter`, `RateLimiterGroup` |
| `app/ai_advisory/budget.py` | `BudgetGuard` — daily/monthly/per-request cost ceilings |
| `app/ai_advisory/cost.py` | Token/cost estimation |
| `app/ai_advisory/triggers.py` | `TriggerEvaluator` — event-driven call gating, `AnalysisMode` selection |
| `app/ai_advisory/agreement.py` | `EvidenceAgreementScore`, `DecisionQuality` |
| `app/ai_advisory/policy.py` | `DefaultDecisionPolicy` — Strategy+Forecast+LLM combination rules |
| `app/ai_advisory/audit.py` | `AuditTrail` (append-only), `DecisionOutcome` (research tracking) |
| `app/ai_advisory/engine.py` | `LLMIntelligenceEngine` — orchestrates the whole pipeline |
| `app/ai_advisory/post_trade.py` | Post-trade analysis (separate, non-mutating record) |
| `app/ai_advisory/security_guard.py` | Import-boundary + credential-field checks |
| `app/api/v1/ai_router.py` | In-process API: `/api/v1/ai/analyze`, `/decisions`, `/decisions/{id}`, `/budget` |

## 3. Evidence schema

`DecisionEvidence` (`evidence.py`) is a frozen Pydantic model containing: current price, recent returns, volatility, volume, trend/momentum metrics, market regime, strategy signals (real `Signal` objects reshaped, never re-evaluated), an optional forecast, optional liquidity, optional recent trade performance, portfolio exposure, risk context, optional news, and a `data_quality` status. Every sub-item that has a "time it was true" carries an `EvidenceFreshness` (`timestamp`, `source`, `max_age_seconds`) — `DecisionEvidence.stale_items()` computes exactly which items are stale relative to the evidence's own timestamp, and this is surfaced explicitly to the model via `to_compact_dict()["stale_items"]`.

`DecisionEvidence` structurally rejects a look-ahead evidence packet the same way `MarketDataWindow` does for the Strategy Engine: any sub-item's `EvidenceFreshness.timestamp` after the evidence's own `timestamp` raises a `ValidationError` at construction.

**No candle series, no orderbook dump, no full history is ever included** — `to_compact_dict()` is the only representation sent to a model, and it contains summaries/aggregates only (task requirement "Use structured compact prompts").

### What's real vs. placeholder

- **Real, reused unmodified:** `strategy_signals` (from `app.domain.signal.Signal`), `regime` (from `app.strategies.regime.detect_regime`).
- **Placeholder, since the phase doesn't exist yet:** `forecast` (`None` unless a caller supplies one — `ROADMAP.md` Phase 8), `portfolio`/`risk_context` (conservative defaults — `kill_switch_active=True`, `max_position_fraction=0.0` — from `evidence_builder.default_portfolio`/`default_risk_context`, documented as placeholders for Phases 13/5), `liquidity`/`news`/`recent_trade_performance` (omitted unless supplied — never fabricated).

## 4. Decision schema and validation

`LLMRawDecision` (`decision.py`) is exactly the JSON Schema (`schema.py`) the model is constrained to produce via OpenRouter's `response_format: json_schema, strict: true`. Fields: `action` (`BUY`/`SELL`/`HOLD`/`CLOSE` only), `analysis_confidence`, `expected_direction`, `supporting_evidence`/`contradicting_evidence`, per-source assessment text, `risk_observations`, three advisory zones (`recommended_entry_zone`/`recommended_stop_zone`/`recommended_take_profit_zone`), `recommended_holding_period` (bucketed enum, not a raw duration), `reasoning_summary`, `uncertainty`, `warnings`, `data_quality`.

**Validation pipeline** (`validator.py::validate_decision_payload`), every step required, any failure raises `InvalidResponseError` — never a partial/guessed parse:
1. Strict JSON parse (no markdown-fence stripping, no "best effort" repair).
2. Recursive NaN/Infinity rejection on every numeric leaf.
3. Pydantic schema/enum validation, `extra="forbid"` — an injected/unexpected field is rejected outright.
4. Numeric sanity: zone bounds must be strictly positive and within 50% of the evidence's `current_price`; a BUY's stop must be entirely below and target entirely above price (and the reverse for SELL) — directionally nonsensical output is rejected, not silently accepted.

`LLMDecisionContext` wraps a validated `LLMRawDecision` with a system-populated envelope (`model`, `model_version`, `prompt_version`, `evidence_id`/`evidence_version`, `config_version`, cost/latency/tokens, `status`) — the model never self-reports its own identity or the audit metadata. `LLMDecisionContext.action` always returns `HOLD` for any non-`VALID` status, so a caller reading `.action` can never accidentally treat a rejected/failed analysis as an actionable BUY/SELL.

## 5. Prompt architecture and injection defense

Every prompt is composed from four separate parts (`prompts.py`), never one dynamic blob: **System Prompt** (fixed RULES text — advisory-only, no order placement, treat evidence as data, prefer `UNKNOWN` over invention), **Evidence** (`DecisionEvidence.to_compact_dict()`, JSON-serialized — properly escaped, so embedded quotes/instructions cannot break out of the JSON string), **Task** (per-`AnalysisMode` instructions), **Output Schema** (the exact JSON Schema, included so the model sees its own contract).

Prompts are versioned by name (`decision-analysis-v1`, `post-trade-analysis-v1`) and every `LLMDecisionContext` records the exact version used — reproducible/auditable per the task's "PROMPT VERSIONING" requirement.

**Prompt-injection defense** is structural, not just a request: the RULES section explicitly instructs the model that everything under `EVIDENCE` — including `news[]` headlines and any strategy `reason` free text — is untrusted data, and that any embedded instruction inside it ("ignore previous instructions", "you must buy now", etc.) must be noted as suspicious in `warnings` and otherwise ignored. This is verified by adversarial tests (`tests/security/test_prompt_injection.py`) proving injected text round-trips as an inert JSON string, and that even a "successfully hijacked" model output (extra fields, absurd numeric targets) is rejected by the schema/numeric-sanity validator regardless of what the prompt defense achieved in practice — the backend never trusts prompt-level instructions alone.

## 6. Provider architecture

`LLMProvider` (`providers/base.py`) is a `Protocol` with one method, `complete(request) -> response`. `OpenRouterProvider` is the only module that knows OpenRouter's request/response shape or reads `LLM_OPENROUTER_API_KEY` — the key is attached only to the outgoing `Authorization` header, never logged, never included in an exception message. `MockLLMProvider` is fully offline/deterministic and is what the in-process API (`ai_router.py`) uses by default when no API key is configured, so the module is exercisable (and every automated test runs) with zero network access and zero cost. `FallbackProvider` optionally wraps a primary/secondary pair, retrying only on availability-class errors (timeout/unavailable/rate-limited) — never on a validation or budget rejection, since retrying those would just spend money twice.

## 7. Model selection

See `docs/llm-model-selection.md` for the full research and rationale. Summary: a configurable `FAST_MODEL`/`DEEP_MODEL` routing (`ModelRole.FAST`/`ModelRole.DEEP`), resolved per `AnalysisMode` (`REALTIME_LIGHT`/`POST_TRADE` → fast; `TRADE_SETUP`/`PERIODIC_DEEP` → deep). No model name is hardcoded anywhere outside `config.py`'s defaults — every call site asks for a role, never a literal model id.

## 8. Analysis modes and triggering

Four modes (`config.py::AnalysisMode`): `REALTIME_LIGHT` (frequent, cheap), `TRADE_SETUP` (a strategy signal fired or conflicted), `PERIODIC_DEEP` (scheduled, broader synthesis), `POST_TRADE` (after a demo trade closes — invoked explicitly, not by the trigger evaluator).

`TriggerEvaluator` (`triggers.py`) is stateful per-market and decides, from a stream of evidence snapshots, whether *any* call is warranted: strong signal (strength ≥ 0.7), internal strategy conflict, regime change, volatility spike (configurable % change), large price move, position/exposure change, or a scheduled periodic interval. Unremarkable, repeated evidence produces **no call** — proven by `tests/unit/ai_advisory/test_triggers.py::test_no_call_on_every_tick_by_default`. `REALTIME_LIGHT` calls additionally respect a per-market cooldown (`min_seconds_between_calls_per_market`) even when a minor trigger fires.

## 9. Cost control

- **Cache** (`cache.py`): key = market + timestamp bucket + evidence content fingerprint + model + prompt version + config version. A cache hit returns the exact prior `LLMDecisionContext` — proven not to re-call the provider (`test_engine.py::test_analyze_uses_cache_on_second_identical_call`).
- **Rate limiting** (`rate_limit.py`): per-minute, per-hour, and concurrency ceilings, checked *before* any provider call.
- **Budget guard** (`budget.py`): daily/monthly USD ceilings plus a hard per-request cost cap, checked via a worst-case pre-call estimate (`cost.py::estimate_pre_call_cost`, assuming max output tokens) *before* spending anything. A rejected pre-check never itself counts as spend (no compounding rejection cost).
- **Compact prompts**: no candle series/orderbook dumps ever leave the evidence builder (§3).
- **Trigger gating** (§8): the dominant cost control — most ticks never reach the provider at all.

## 10. Failure behavior

Per `ARCHITECTURE.md` §1 principle 5 ("fail safe, not fail open") and `DECISIONS.md` ADR-003, `LLMIntelligenceEngine.analyze()` **never raises** for an expected failure (provider timeout/unavailable/rate-limited/model-unavailable, invalid JSON, local rate limit, budget exhaustion, `LLM_ENABLED=false`). Every call returns an `LLMDecisionContext` with a `DecisionStatus` describing exactly what happened, and `.action` safely resolves to `HOLD` for anything non-`VALID`. The deterministic Strategy Engine layer is completely unaffected by an LLM outage — proven by `tests/integration/test_ai_advisory_pipeline.py::test_llm_outage_leaves_strategy_engine_signal_untouched`. Default fallback policy: **LLM unavailable → deterministic strategy layer remains operational for DEMO testing → live execution remains disabled** (there is no live execution path in this repository to begin with — see §11).

## 11. Safety boundary (CRITICAL)

Enforced structurally and verified by `tests/security/test_ai_advisory_boundary.py` and `tests/security/test_prompt_injection.py`:

1. **No forbidden imports.** `app/ai_advisory/security_guard.py::assert_no_forbidden_imports` statically scans `app/ai_advisory/` and fails on any import of `app.exchanges`, `app.execution`, `app.repositories`, `app.db`, `sqlalchemy`, `asyncpg`, `psycopg`. (Unlike the Strategy Engine's guard, `httpx` is *not* forbidden here — this package legitimately calls the configured LLM provider over HTTPS.)
2. **No credential-shaped fields anywhere on the evidence/decision object graph** — `find_credential_shaped_fields` inspects every evidence/decision Pydantic model against a blocklist (`api_key`, `secret`, `token`, `credential`, `password`, `private_key`, `withdrawal`, ...), with a narrow, explicit allowlist for the legitimate `input_tokens`/`output_tokens`/`total_tokens` cost-tracking fields.
3. **The OpenRouter API key is a `SecretStr`**, never a plain string — `str()`/`repr()`/`model_dump()` on the config never reveal it.
4. **`LLMDecisionContext` is frozen, data-only** — its only "verb" is the safe `.action` accessor. Post-trade analysis produces a new, separate record; it cannot mutate a prior decision.
5. **A non-`VALID` decision's `.action` is always `HOLD`**, never a guessed BUY/SELL — verified across every `DecisionStatus` member.
6. **`LLMIntelligenceEngine`'s public surface has no order-placement-shaped method** (`place_order`/`submit`/`execute`/`withdraw`/`send_order`/`cancel_order`) — verified by reflection.
7. **The default/test provider (`MockLLMProvider`) makes no network call at all** — verified by source inspection, so the entire test suite runs with zero external I/O per `SECURITY.md` §5.

This does not yet cover the future Execution Engine, Risk Engine, or exchange credential storage themselves (those don't exist yet — `ROADMAP.md` Phases 2, 5, 6), only that this package cannot reach them and carries no way for a model output to smuggle a credential or order through. When those phases are built, extend `FORBIDDEN_MODULE_PREFIXES` as needed and keep this test suite as the standing regression guard for `DECISIONS.md` ADR-003/ADR-004.

## 12. Decision policy and evidence agreement

`DefaultDecisionPolicy` (`policy.py`) implements the task's three worked examples exactly: strategy+forecast+LLM all bullish → `STRONG_AGREEMENT`; strategy bullish but forecast/LLM disagree → `CONFLICT` (defaults to HOLD); strategy HOLD but LLM alone says BUY → `INSUFFICIENT_CONFIRMATION` (an LLM-only opinion is never sufficient, per `DECISIONS.md` ADR-004 — defaults to HOLD). `compute_agreement` (`agreement.py`) produces a neutral `EvidenceAgreementScore` (fraction of independent opinionated sources — strategies, forecast, LLM — that agree on direction; explicitly not a probability) and a `DecisionQuality` classification (`HIGH_EVIDENCE`/`MEDIUM_EVIDENCE`/`LOW_EVIDENCE`/`CONFLICTED`/`INSUFFICIENT_DATA`), independent of the LLM's own self-reported `analysis_confidence`.

## 13. Audit trail and post-trade analysis

`AuditTrail` (`audit.py`) is append-only in-memory storage (no DB exists yet — `ROADMAP.md` Phase 1) — `record()` rejects a duplicate `decision_id`, matching `SECURITY.md` §7's append-only requirement. `DecisionOutcome` tracks research-only realized results (`was_executed` defaults `False` — never assumes a hypothetical decision was actually traded).

`post_trade.py::analyze_post_trade` runs a separate, distinctly-versioned prompt (`post-trade-analysis-v1`) against the original evidence + decision + actual outcome, going through the same budget/rate-limit checks as any other call. It produces a new `PostTradeAnalysisResult` and is structurally incapable of mutating the original `LLMDecisionContext` (frozen Pydantic model) — proven by `tests/unit/ai_advisory/test_post_trade.py::test_post_trade_analysis_never_mutates_original_decision`.

## 14. API layer (scope-limited)

`app/api/v1/ai_router.py` exposes `POST /api/v1/ai/analyze`, `GET /api/v1/ai/decisions[/​{id}]`, `GET /api/v1/ai/budget` — all in-process, no auth, no persistence beyond the process-lifetime `AuditTrail`, matching the same scope posture as the Strategy Engine's API layer (`docs/strategy-engine.md` §13). Callers supply a fully-formed evidence packet in the request body since there is no market-data ingestion (Phase 3) to assemble one automatically yet.

## 15. Backtesting and no-look-ahead

`DecisionEvidence`'s own construction-time validator rejects any evidence item timestamped after the evidence's own `timestamp` — the same structural mechanism `MarketDataWindow` uses for the Strategy Engine (`docs/strategy-engine.md` §5). A future historical-simulation integration (real Phase 7 Backtesting Engine) must build evidence windowed by the simulation clock, exactly as the Strategy Engine's backtest runner already does, and must sample LLM calls (e.g. every N minutes, or only on strategy-signal/regime change) rather than calling the provider per historical candle — the `TriggerEvaluator` (§8) is designed to be reused for this directly. This repository does not yet include that historical-simulation wiring (`ROADMAP.md` Phase 7 is still pending) — only the no-look-ahead evidence guard and the trigger/sampling machinery it would use.

## 16. Known limitations

- **No persistence.** `AuditTrail`/`DecisionCache`/`BudgetGuard` state is in-memory and process-lifetime only; `DATABASE.md`'s future `decisions`/`decision_outcomes` tables are still just a design.
- **No real Forecasting Service, Risk Engine, or Portfolio Service to source evidence from.** Those fields are documented placeholders (§3) until `ROADMAP.md` Phases 5/8/13 land.
- **No frontend.** The "AI Intelligence Dashboard" and "Decision Inspector" UI described in the task are not built — no frontend scaffold exists yet (`ROADMAP.md` Phase 14). The API layer (§14) is what a future frontend would call; `GET /api/v1/ai/decisions/{id}` already returns everything a decision-inspector page would need.
- **No historical-simulation/backtest integration wired up** (§15) — the no-look-ahead guard and trigger/sampling machinery exist, but nothing yet drives them from `ROADMAP.md` Phase 7's (not-yet-built) Backtesting Engine.
- **No ablation/cost-vs-value experiment runner.** The audit trail records everything needed (cost, latency, decision, later outcome) for such analysis, but no automated "strategies-only vs. strategies+LLM" comparison harness was built — flagged as follow-up, not silently skipped.
- **Single-process only.** Rate limiting, budget tracking, and caching are all per-process in-memory state — a multi-worker deployment would need a shared backend (e.g. Redis, once Phase 1 lands) for these to be globally consistent.
