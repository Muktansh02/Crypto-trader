# Research Lab — Quantitative Research & Evaluation Laboratory

Status: **implemented across two sessions and reconciled onto one trunk in a
third** (external task label "Phase 11" when first built, "Phase 12" for the
strategy-validation/reconciliation session — see `DECISIONS.md` ADR-032,
ADR-037, ADR-038 for why this doesn't map 1:1 onto any single `ROADMAP.md`
phase). Code: `backend/app/research/`, `backend/app/db/models.py` (§ Phase
12 tables), `backend/app/db/research_repository.py`,
`backend/app/api/v1/research_routes.py` (mounted at `/api/v1/research`),
`backend/app/research/cli.py`, `experiments/*.yaml`,
`frontend/src/app/research/`.

**This document presents methodology, not results.** Nothing in this
document, the code, or any generated report should be read as a prediction
or guarantee of future trading performance — see §12 "Language Discipline".

**Phase 12 additions (this session)**, on top of the original Research Lab:
a `StrategyCandidate` human-approval workflow (§19), a Readiness Engine
integration providing research evidence to `app/readiness/` (§20), a real
Forward-Test evidence preference in `drift.py` over the walk-forward proxy
(§21), LLM cost tracking through the ablation/attribution pipeline feeding a
new `LOW_INCREMENTAL_VALUE` warning (§22), a train/validation/test
generalization check feeding a real `OVERFITTING` warning distinct from the
existing sensitivity-driven `FRAGILE_PARAMETER_REGION` flag (§23), a
`REGRESSION` check against the previously approved candidate (§24), and a
multiple-testing statistics endpoint (§25). See `CHANGELOG.md` and
`DECISIONS.md` ADR-038 for the full record, including the branch
reconciliation this required.

---

## 1. Objective

Determine whether the trading system built in Phases 1–10 has measurable
predictive/trading value, and under what conditions — comparing:

```
Baseline  →  Strategy  →  Strategy+Forecast  →  Strategy+LLM
→  Strategy+Forecast+LLM  →  Full Risk-Controlled System
```

using realistic execution assumptions (fees, slippage, spread, liquidity,
no look-ahead). The guiding rule (task spec): **optimize for robustness,
reproducibility, out-of-sample performance, and risk-adjusted performance —
never for a beautiful backtest.**

## 2. What This Reuses (nothing is duplicated)

| Component | Reused from |
|---|---|
| Execution (fees/slippage/spread/liquidity/partial fills) | `app.backtesting.runner.BacktestRunner` + `app.execution.demo_engine.DemoExecutionEngine` — the exact machinery Demo Trading and ordinary backtests use |
| No-look-ahead market data | `app.backtesting.replay.MarketReplayEngine.window()` + `app.strategies.market_types.MarketDataWindow`'s own structural guard |
| Strategy signals | `app.strategies.*` — the 5 reference strategies via `app.strategies.registry.default_registry()` |
| Forecasting | `app.forecasting.trading_evaluation.ForecastAwareStrategy` + `app.forecasting.registry.get_default_registry()` |
| AI Advisory | `app.ai_advisory.engine.LLMIntelligenceEngine` + `app.ai_advisory.policy.DefaultDecisionPolicy` + the offline `MockLLMProvider` |
| Risk gating | `app.risk.interface.BasicDemoRiskGate` (always, defense in depth) + `app.risk.pipeline.RiskEngine` (variant F only) |
| Core metrics | `app.backtesting.metrics.compute_performance_metrics` |

`app/research/` only adds: experiment configuration, temporal
splitting/walk-forward, the on_bar pipeline that wires the above together
per ablation variant, extended metrics (tail risk/drawdown
distribution/trade distribution/exposure), Monte Carlo/bootstrap,
sensitivity analysis, research warnings, an experiment registry (DB), a
report generator, a CLI, and a minimal dashboard.

## 3. No Future Leakage

At historical time T, only information available at or before T may be
used — for prices, indicators, forecasts, LLM evidence, regime, and risk
calculations alike. Enforced at three independent layers:

1. **Structural**: `MarketDataWindow`'s own validator rejects any candle
   closing after `as_of` (`app/strategies/market_types.py`).
2. **Access-pattern**: `MarketReplayEngine.window()` is the *only* way
   `app/research/pipeline.py::build_on_bar`'s closure can see history —
   it is always `candles[:cursor_index+1]`.
3. **Tested**: `tests/integration/test_research_critical.py::TestCriticalLeakage`
   runs the identical prefix of candles twice — once alone, once with
   wildly different future candles appended — and asserts the equity
   curve over the shared prefix is byte-identical.

The LLM evidence packet (`app/research/llm_replay.py::build_evidence_for_bar`)
and the Risk Engine context (`app/research/risk_adapter.py::evaluate_signal`)
are both built exclusively from the same past-only `Signal`/`FeatureSet`/
`PositionState` the strategy itself received — never from anything computed
later in the loop.

## 4. Temporal Data Splitting & Walk-Forward

`app/research/splits.py`:
- `chronological_split()` — contiguous TRAIN → VALIDATION → TEST segments
  (never shuffled; `NonChronologicalDataError` if candles aren't strictly
  ascending).
- `generate_walk_forward_windows()` — expanding or rolling train/test
  windows sliding across the series (`ExperimentConfig.walk_forward`).
  `app/research/walk_forward.py::run_walk_forward` runs the *test* segment
  of each window through the full pipeline and reports per-window metrics
  plus `WalkForwardResult.is_consistent` (majority of out-of-sample windows
  profitable — a coarse signal, not a statistical test; see §9).

The forecasting model itself remains pre-trained (per `docs/model-selection.md`
— zero-shot, never trained from scratch here); splits are used for strategy
evaluation/parameter selection/threshold selection, not model training.

## 5. Backtest Pipeline & Ablation Variants

`app/research/pipeline.py::build_on_bar` builds one `OnBarHook` per variant:

| Variant | Adds |
|---|---|
| `A_BASELINE` | A `baselines.py` strategy only (buy-and-hold / no-trade / naive-momentum / SMA-crossover / naive-forecast) |
| `B_STRATEGY` | A real Strategy Engine `IStrategy` |
| `C_STRATEGY_FORECAST` | B, wrapped in `ForecastAwareStrategy` (can only downgrade a signal to HOLD) |
| `D_STRATEGY_LLM` | B, combined with an LLM opinion via `DefaultDecisionPolicy` (never LLM-only, per ADR-004) |
| `E_STRATEGY_FORECAST_LLM` | C + D together |
| `F_FULL_RISK_CONTROLLED` | E, sized/vetoed by the full `RiskEngine` (not just `BasicDemoRiskGate`) |

Every variant still passes through `BasicDemoRiskGate` inside
`DemoExecutionEngine.submit_order` regardless — a gate can only shrink/veto
further, never re-expand what an earlier gate approved.

`app/research/ablation.py::run_ablation` runs every variant an
`ExperimentConfig` enables over the *same* candles and returns a
`VariantResult` per variant. `app/research/attribution.py` diffs adjacent
variants to attribute return/Sharpe/drawdown/trade-count changes to the
specific component each variant adds — **attribution, not causal proof**
(a diff over one historical window is suggestive, not a controlled
experiment).

### Order sizing note

A BUY's target capital is `available_cash × max_position_size_pct × (1 −
cushion)`, where `cushion = max(1%, configured_slippage_pct × 4)`. This
exists because `DemoExecutionEngine`'s reservation is priced at the
synthetic ask (spread only) — fees and any slippage are charged *on top* of
that reservation at fill time, so requesting literally 100% of available
cash reliably raises `InsufficientBalanceError` the moment any fee/slippage
is configured. This is a property of the (unmodified, already-tested)
execution engine's reservation model, not something the research lab works
around by weakening it.

## 6. Baselines

`app/research/baselines.py` — five `IStrategy` implementations, so every
baseline runs through the *identical* execution/fee/slippage machinery a
real strategy does:
- `BuyAndHoldStrategy` — buys once, holds forever.
- `NoTradeStrategy` — always HOLD (the floor every variant must beat net of fees).
- `NaiveMomentumStrategy` — BUY/CLOSE on simple price-vs-N-bars-ago comparison.
- `SMACrossoverStrategy` — textbook fast/slow SMA crossover.
- `NaiveForecastStrategy` — trades the direction of `app.forecasting.baselines.drift`.

## 7. Historical LLM Replay & Cost Control

`app/research/llm_replay.py`:
- `build_evidence_for_bar()` — builds a `DecisionEvidence` from the current
  bar's already-computed `Signal`/`FeatureSet`/`PositionState` only.
- `get_cached_or_analyze()` — `LLMIntelligenceEngine.analyze()` already
  checks its injected `DecisionCache` before calling the provider (keyed on
  evidence fingerprint + a configurable time bucket,
  `LLMSpec.decision_cache_bucket_seconds`), so repeated/nearby bars don't
  re-spend.
- `build_llm_provider()` — `LLMSpec.use_real_provider=False` (the default)
  forces the offline, deterministic `MockLLMProvider` regardless of
  `LLM_OPENROUTER_API_KEY`, so a research run never spends real money
  unless explicitly opted in.
- `build_engine()` — the Mock path uses deliberately generous budget/rate
  limits (a historical replay over hundreds of bars would otherwise trip
  `LLMAdvisoryConfig`'s production-tuned guards, 10 req/min / $2/day, after
  a handful of bars — see the function's own docstring); the real-provider
  path keeps the env-configured production limits untouched.

This satisfies "Experiment Replay": an experiment can be re-run against the
same historical window without additional LLM API calls once cached.

## 8. Full Risk Engine Integration (Variant F)

`app/research/risk_adapter.py`:
- `build_risk_engine()` — one `RiskEngine` instance per research run,
  carrying capital-reservation/drawdown/loss-streak state across the whole
  simulated period (mirrors one running account in production).
- `evaluate_signal()` — builds a `RiskDecisionContext` from the current
  bar's signal/position/price/spread/ATR/LLM-agreement-score and runs the
  full pipeline. `RiskDecisionContext` has no "requested quantity" field —
  the engine's own position-sizing methods determine size from
  configuration + market conditions, bounded above by the capital this
  function passes as `requested_capital` (the account's available cash for
  a BUY, or the position's notional value for a SELL/CLOSE).
- `pipeline.py` calls `RiskEngine.update_equity()` every bar (mark-to-market)
  and `RiskEngine.record_exit()` on every closed trade, so drawdown/
  daily-loss/loss-streak circuit breakers see the real simulated equity
  path.

## 9. Statistical Evaluation

- **Extended metrics** (`app/research/metrics_ext.py`): drawdown episodes
  (peak/trough/duration/recovery time, top-N), tail risk (worst
  day/week/trade, worst losing streak, historical VaR/ES at 95% — an
  *approximation* from a limited sample, never presented as a guarantee),
  trade distribution (returns per trade, holding periods, largest
  win/loss, profit concentration with an `is_profit_concentrated` fragility
  flag), and exposure/turnover/capital-utilization. Every metric needing a
  minimum sample that isn't met is `None` + a `warnings` note — never
  fabricated (same rule `app.backtesting.metrics` already enforces).
- **Monte Carlo** (`app/research/monte_carlo.py`): reorders/resamples a
  completed backtest's trade P&Ls (seeded `random.Random`, reproducible)
  to estimate a max-drawdown distribution and an approximate risk-of-ruin
  — **not treated as proof of future performance**.
- **Bootstrap** (`app/research/bootstrap.py`): percentile bootstrap
  confidence intervals on mean return-per-trade and win rate.
- **Sensitivity** (`app/research/sensitivity.py`): sweeps one strategy
  parameter across configured values, running a full backtest at each,
  and flags `HIGH_OVERFITTING_RISK` when profitability exists only at an
  isolated value with unprofitable neighbors on both sides. Never
  optimizes automatically — the objective is robustness, not finding the
  best parameter.

## 10. Research Warnings (never hidden)

`app/research/warnings_engine.py` — every applicable warning is collected
and persisted (`experiment_warnings` table), never silently dropped:
`DATA_LEAKAGE`, `INSUFFICIENT_SAMPLE`, `OVERFITTING`, `SURVIVORSHIP_BIAS`,
`LOOK_AHEAD_BIAS`, `HIGH_PARAMETER_COUNT`, `POOR_OUT_OF_SAMPLE_PERFORMANCE`,
`BACKTEST_FORWARD_DIVERGENCE`, `PROFIT_CONCENTRATION`, `MULTIPLE_TESTING`,
`PERFORMANCE_DRIFT`, and, new this session (Phase 12), `FRAGILE_PARAMETER_REGION`,
`LOW_INCREMENTAL_VALUE`, `REGRESSION` — see §22–§24. Severity is
`INFO`/`WARNING`/`CRITICAL`; `SURVIVORSHIP_BIAS` fires as a standing `INFO`
disclosure on *every* experiment (see §11), and a `CRITICAL
INSUFFICIENT_SAMPLE` sets the experiment's overall status to
`INSUFFICIENT_SAMPLE` rather than `COMPLETED`. Note: the sensitivity-driven
"profitable only at an isolated parameter value" finding is `FRAGILE_PARAMETER_REGION`
(task spec §"Robustness"), not `OVERFITTING` — `OVERFITTING` (task spec
§"Overfitting Detection") is reserved for the train/validation/test
generalization check in §23, a genuinely distinct concept kept separate on
purpose.

## 11. Known Bias / Limitations (documented, not silently assumed away)

- **Survivorship bias**: this platform has no delisted/inactive-market
  tracking. Every experiment evaluates only currently-tracked markets —
  disclosed unconditionally via `check_survivorship_bias`, not detected.
- **Forward-Test integration (Phase 12 update)**: a real Forward-Test Runner
  now exists (`app/forward_testing/`) and `app/research/drift.py`'s
  `pull_real_forward_metrics` prefers a real, completed `ForwardTestSession`'s
  evidence for the experiment's strategy when one exists — see §21. The
  walk-forward-window proxy (`DriftReport.is_proxy=True`) remains the
  fallback only when no such session exists yet for that strategy; it is
  still not the same guarantee a continuously-running, live-data forward
  test gives (no real latency, no live data-feed quirks).
- **No object storage**: `ExperimentArtifact.content` stores rendered
  reports inline in Postgres (JSON/CSV/HTML are all text) — this platform
  has no S3/MinIO object storage implemented yet (`ARCHITECTURE.md`); a
  deliberate, documented interim choice, revisit if report sizes ever
  become a real problem.
- **No PDF export**: task spec makes this conditional on existing project
  infrastructure supporting PDF generation — it doesn't, and adding a PDF
  toolchain for this alone would be an unjustified new dependency per
  `CLAUDE.md`. JSON/CSV/HTML cover the "exportable" requirement.
- **Regime-per-trade tracking**: `TradeJournalEntry` doesn't carry a regime
  label from this pipeline today, so `minimum_sample.min_regimes_observed`
  is conservatively reported as `1` rather than computed — see
  `runner.py::_execute_synchronously`'s own comment.
- **Fee schedule / CoinDCX WebSocket protocol / no real Postgres+TimescaleDB
  verification**: inherited, pre-existing limitations of the layers this
  package reuses — see `DECISIONS.md` ADR-016/ADR-009 and `CLAUDE.md` §9;
  not re-documented here.

## 12. Language Discipline

Per task spec: never "predicts the market", "guaranteed profit", "highest
profitability", "safe profit", or "will make money". Always "historical
performance", "simulated performance", "observed result", or "experimental
result". `app/research/report.py::assert_no_misleading_language` is a
regression guard against the literal forbidden phrases (not a substitute
for actually writing carefully) — every report template
(`ExperimentReport.to_html`/`to_dict`) includes an explicit disclaimer.

## 13. Experiment Registry & Reproducibility

DB tables (migration `0005`, `app/db/models.py`): `dataset_versions`,
`experiments` (config persisted verbatim at start, **never mutated** —
task spec §"Experiment Immutability"; also carries an indexed `strategy_id`
column since migration `0006`, denormalized from `config.strategy.strategy_id`
for the Readiness Engine/forward-test bridge — never the source of truth),
`experiment_runs` (one per ablation variant / walk-forward window /
sensitivity point), `experiment_metrics` (narrow name→value table, not
dozens of nullable columns — adding a new metric never requires a
migration; now also carries `llm_cost_usd` per run, see §22),
`experiment_trades`, `experiment_equity_points`, `experiment_warnings`,
`experiment_artifacts`, and (migration `0006`) `strategy_candidates` — see
§19.

`config_fingerprint()` (`app/research/config.py`) is a stable hash of the
full config (excluding `experiment_id`/`name`/`description`/`tags`) — two
runs with byte-identical configuration produce the identical fingerprint,
the mechanism `tests/unit/research/test_config.py::TestConfigFingerprint`
verifies. Given the same data, config, code, model, and assumptions,
results are reproducible within numerical (Decimal-exact for the backtest
engine) tolerance — see `TestCriticalReproducibility` in
`tests/integration/test_research_critical.py`.

## 14. API, CLI, Dashboard

- **API** (`/api/v1/research/*`, `app/api/v1/research_routes.py`):
  `POST /experiments` (runs synchronously and persists — matches
  `POST /api/v1/backtests`'s own convention, no async job queue exists yet),
  `GET /experiments`, `GET /experiments/{id}`,
  `GET /experiments/{id}/report?format=json|csv|html`, `POST /compare`
  (risk-adjusted ranking across already-run experiments), `GET /stats`
  (multiple-testing counts, §25), and the candidate-approval endpoints
  (`POST /candidates`, `GET /candidates`, `GET /candidates/{id}`,
  `POST /candidates/{id}/transition`, `POST /candidates/{id}/approve` — §19).
- **CLI** (`python -m app.research.cli <command> ...`,
  `app/research/cli.py`): `run-backtest`, `run-walk-forward`,
  `run-experiment`, `compare-experiments`, `generate-report`,
  `analyze-forward-test`, `run-sensitivity`, `run-monte-carlo`. Every
  command takes an `experiments/*.yaml` config path — nothing is
  hardcoded in Python. `analyze-forward-test` now pulls real forward-test
  evidence when available (§21) instead of only the walk-forward proxy.
- **Dashboard** (`/research`, `/research/{id}`,
  `frontend/src/app/research/`): experiments list + an ad-hoc JSON-config
  run form, a detail page (warnings, ablation/walk-forward run table, full
  stored config, a "Mark as candidate" action for completed experiments),
  and (Phase 12, this session) a "Strategy Candidates" panel — multiple-testing
  stats plus every candidate's status with the state-appropriate next
  action (mark candidate / request review / approve+justify / reject /
  deprecate). Deliberately minimal — no parameter-heatmap visualization or
  Monte-Carlo-distribution chart yet; the underlying data is available via
  the API for a future, richer dashboard pass.

## 15. Ranking (never by return alone)

`app/research/ranking.py::rank_experiments` — default criteria tuple
`(sortino_ratio, max_drawdown_pct, profit_factor, total_return_pct)`,
each configurable and explicit (task spec: "the ranking method must be
transparent"). A missing metric sorts after any real value regardless of
sign — "no data" is never treated as zero, in either direction.

## 16. Experiment Configs

`experiments/*.yaml` at the repo root (version-controlled, never
hardcoded in Python): `strategy_x.yaml` (A/B), `strategy_x_forecast.yaml`
(A/B/C), `strategy_x_llm.yaml` (A/B/D), `full_system.yaml` (A–F, plus
walk-forward/sensitivity/Monte Carlo enabled). All four use the
trend-following reference strategy as "strategy X" so their results are
directly comparable.

## 17. Testing

- `tests/security/test_research_isolation.py` — CRITICAL SAFETY TEST:
  `app/research/` imports no exchange/credential/live-execution module
  (mirrors the pattern already established for `app.strategies`/
  `app.forecasting`/`app.ai_advisory`/`app.risk`); `live_trading_enabled`
  hard-clamped false; `ExperimentConfig` structurally cannot authorize
  >100% capital deployment; the runtime backstop
  (`runner.py::_assert_experiment_is_safe`) independently rejects a
  tampered config too.
- `tests/integration/test_research_critical.py` — the CRITICAL tests named
  explicitly in the task spec: **LEAKAGE** (future candles never change an
  earlier decision), **BACKTEST** (hand-calculable synthetic-market
  buy-and-hold result), **FEE** (a configured fee rate reduces final
  capital by the expected amount), **SLIPPAGE** (configured slippage
  worsens the BUY fill), **REPRODUCIBILITY** (same input twice → identical
  equity curve). CRITICAL DRAWDOWN lives in
  `tests/unit/research/test_metrics_ext.py` (a hand-calculable synthetic
  equity curve, no backtest needed).
- `tests/integration/test_research_ablation_smoke.py` — every ablation
  variant A–F runs to completion over the same window using a real
  reference strategy (`trend-following`), exercising the forecast/LLM/full-
  Risk-Engine wiring the narrower critical tests (variant A only) don't
  reach.
- `tests/integration/test_research_api.py` — the DB-backed
  `POST /api/v1/research/experiments` → `GET .../experiments/{id}` →
  `GET .../report` round trip, plus a request-validation rejection test
  (>100% capital deployment → 422).
- `tests/unit/research/` — data quality (coverage/gaps/duplicates),
  chronological splits/walk-forward windows, config validation/fingerprint,
  baseline strategies, ranking (never by return alone; missing metrics
  sort last), research warnings, Monte Carlo/bootstrap
  seeded-reproducibility, and (Phase 12, this session)
  `test_overfitting.py` (train/validation/test split wiring),
  `test_warnings_engine.py`'s `TestOverfittingGeneralization`/
  `TestFragileParameterRegion`/`TestLowIncrementalValue`/`TestRegression`
  classes.
- `tests/unit/research/test_critical_generalization.py` — the task-spec-named
  CRITICAL TEST verbatim: Experiment A has a good historical result and
  survives out-of-sample; Experiment B has a *better* historical result but
  a poor out-of-sample result; only B is flagged
  `POOR_OUT_OF_SAMPLE_PERFORMANCE`.
- `tests/unit/test_readiness_research_gate.py` — the new `research_validation`
  readiness gate (§20) as a pure function: `INSUFFICIENT_EVIDENCE` with no
  backing experiment, `PASS`/`FAIL` based on CRITICAL research-warning count,
  never a fabricated `PASS`.
- `tests/integration/test_research_forward_test_integration.py` — the
  Readiness Engine's `research_validation` gate end-to-end against a real
  completed `Experiment` row (§20), and `pull_real_forward_metrics`/
  `compare_backtest_to_forward` preferring real `ForwardTestSession`
  evidence over the walk-forward proxy (§21).
- `tests/integration/test_research_candidates.py` — the `StrategyCandidate`
  workflow (§19) end-to-end via the real HTTP API: the task-spec-named
  NO-AUTOMATIC-PROMOTION TEST (a completed experiment's candidate starts at
  `RESEARCH`, the generic transition endpoint refuses to set
  `APPROVED_FOR_DEMO`, approval requires `REVIEW_REQUIRED` state and a
  non-empty justification), the state machine (`REJECTED` is terminal),
  listing/filtering, and `GET /research/stats`.
- `tests/integration/test_research_ablation_smoke.py::test_llm_cost_is_tracked_only_for_llm_consulting_variants`
  — the task-spec-named ABLATION TEST's wiring proof: `VariantResult.llm_cost_usd`
  is `0.0` for A/B/C and `> 0.0` for D/E (even against the offline
  `MockLLMProvider` — cost is estimated from the configured model name, not
  which provider actually served the request), and
  `ComponentContribution.llm_cost_usd_delta` is populated only for the
  `llm`/`forecast_and_llm` attribution edges.
- `tests/security/test_research_isolation.py` (extended, Phase 12) —
  `app/research/candidates.py` imports nothing from
  `app.orchestrator`/`app.forward_testing`/`app.decision_pipeline` in
  addition to the existing forbidden-import scan; a static AST proof that
  the *only* place in `app/research/` that ever assigns
  `status="APPROVED_FOR_DEMO"` is inside `approve_candidate`; and an
  unauthenticated-request test proving every candidate/stats endpoint
  returns `401` without a token.

Run: `pytest tests/unit/research tests/integration/test_research_*.py
tests/security/test_research_isolation.py -q`, or the full suite
(`pytest -q`) per `TESTING.md`.

## 19. Strategy Candidate / Human Approval (Phase 12)

Task spec §"Strategy Candidate"/"Human Approval"/"Research → Demo": the
*only* permitted path from a research result to something that could ever
be used for demo trading is

```
Research result → Candidate → Human Review → Explicit Approval →
Versioned demo configuration
```

`app/research/candidates.py` implements this as an explicit state machine
on the new `strategy_candidates` table (`app/db/models.py`, migration
`0006`):

```
RESEARCH → CANDIDATE → REVIEW_REQUIRED → REJECTED
                                        → APPROVED_FOR_DEMO → DEPRECATED
```

- `create_candidate()` — RESEARCH only, snapshots the backing `Experiment`'s
  config and a summary of its warnings/metrics (`evidence_summary`,
  immutable once created). Reachable from `POST /api/v1/research/candidates`
  or the "Mark as candidate" button on a completed experiment's dashboard
  page.
- `transition_candidate()` — every non-approval transition. **Structurally
  refuses `new_status="APPROVED_FOR_DEMO"`** — that status is only reachable
  through the function below. `REJECTED` and `DEPRECATED` are terminal.
- `approve_candidate()` — the *only* function anywhere in this codebase that
  can set `status="APPROVED_FOR_DEMO"`. Requires: the candidate to be in
  `REVIEW_REQUIRED`, a non-empty `justification` string, and the caller's
  authenticated `User` identity (recorded as `reviewed_by`/`reviewed_at`).
  Also computes a `REGRESSION` check (§24) against the strategy's previous
  approved candidate, if any, and returns it to the caller for display —
  **never blocking the approval**, per task spec "Do not automatically
  reject" (a human reviewer who has already read the regression warning can
  still approve).
- Nothing in this module (or anywhere in `app/research/`) starts/stops a
  `ForwardTestSession` or `TradingOrchestrator` bot, places an order, or
  writes to any table this package doesn't already own — verified
  structurally in `tests/security/test_research_isolation.py`.

## 20. Readiness Integration (Phase 12)

Task spec §"Readiness Integration": "The Research Lab must provide evidence
to the Readiness Engine." A new gate, `research_validation`
(`app/readiness/gates.py::gate_research_validation`), is the twelfth gate
`ReadinessEngine.evaluate()` runs (`app/readiness/engine.py`):

- `ForwardTestEvidenceProvider.collect()` (`app/readiness/evidence_provider.py`)
  now also queries `research_repository.list_completed_experiments_for_strategy`
  (read-only) for every `strategy_id` the forward-test session is running,
  and counts how many `CRITICAL`-severity research warnings those completed
  experiments carry.
- `gate_research_validation` is `INSUFFICIENT_EVIDENCE` when no completed
  experiment backs the session's strategy (never a fabricated `PASS`),
  `FAIL` when a backing experiment carries a `CRITICAL` warning (overfitting,
  fragile parameter region, poor out-of-sample performance, ...), else
  `PASS`.
- This is intentionally one-directional and read-only: the Research Lab
  feeds evidence *into* Readiness; nothing in `app/readiness/` can write to
  `experiments`/`strategy_candidates`, and nothing in `app/research/` can
  write to `forward_test_sessions`/`readiness_evidence`.

## 21. Forward Test Integration (Phase 12)

Task spec §"Forward Test Integration": "Pull real completed
`ForwardTestSession` results. Do not modify historical forward-test
results." `app/research/drift.py::pull_real_forward_metrics` reads (never
writes) the most recent `COMPLETED` `ForwardTestSession` for a strategy and
its `"all"`/`"session"`-scoped metrics snapshot's `total_return_pct`.
`compare_backtest_to_forward` prefers this real value
(`DriftReport.is_proxy=False`) when the caller supplies it, falling back to
the walk-forward-window proxy (`is_proxy=True`) only when no real session
exists yet for that strategy — the CLI's `analyze-forward-test` command
resolves and passes the real value automatically.

## 22. Cost Analysis (Phase 12)

Task spec §"Cost Analysis": "Track LLM calls, LLM estimated cost, ...
Compare LLM ON vs LLM OFF." `PipelineComponents.llm_cost_accumulator`
(`app/research/pipeline.py`) is an optional mutable out-parameter that
`on_bar` appends each `LLMDecisionContext.estimated_cost_usd` to when
present; `run_ablation` (`app/research/ablation.py`) passes one per variant
and stores the total on `VariantResult.llm_cost_usd` (persisted per run as
the `llm_cost_usd` metric). `compute_component_attribution`
(`app/research/attribution.py`) computes `llm_cost_usd_delta` for the
`llm`/`forecast_and_llm` attribution edges only (`None` for edges that don't
involve the LLM). Cost is estimated from the *configured model name*, not
which provider actually served the request — so it is measurable even
against the offline, free `MockLLMProvider` (task spec's own ABLATION TEST:
"LLM ON, LLM OFF with equal trading performance but higher LLM cost").

## 23. Low Incremental Value & Overfitting Generalization (Phase 12)

Two genuinely distinct checks, kept separate on purpose:

- **`LOW_INCREMENTAL_VALUE`** (`warnings_engine.py::check_low_incremental_value`,
  task spec §"Low Incremental Value"): fires when an LLM-including variant's
  return-pct delta over its non-LLM counterpart is small in magnitude while
  its LLM cost delta is material — "the added complexity/cost does not
  appear to be paying for itself." Never auto-rejects; surfaced for human
  review, same as every other research warning.
- **`OVERFITTING`** (`warnings_engine.py::check_overfitting_generalization`,
  task spec §"Overfitting Detection" / "Train / Validation / Test
  Separation"): a *new* check, run only when
  `ExperimentConfig.overfitting_check.enabled=True` (`app/research/overfitting.py::run_train_validation_test`,
  which chronologically splits the candle series via `splits.chronological_split`
  and backtests the primary variant on each segment independently — test is
  never used to select parameters). Fires when train and validation returns
  are both "excellent" (≥5%) but test return is "poor" (≤0%) — the exact
  scenario the task spec's OVERFITTING TEST names. Distinct from the
  pre-existing `FRAGILE_PARAMETER_REGION` (renamed this session from a
  category that used to overload `OVERFITTING` — `warnings_engine.py::check_overfitting`,
  driven by `sensitivity.py`'s isolated-parameter-peak detection): one is
  about a model that doesn't generalize across time, the other is about a
  model whose profitability collapses under small parameter perturbations.

## 24. Regression (Phase 12)

Task spec §"Regression": "Compare a candidate against the previous approved
demo version. Flag REGRESSION when performance materially deteriorates."
`warnings_engine.py::check_regression` compares a candidate's return-pct
against `research_repository.latest_approved_candidate_for_strategy`'s —
called automatically inside `approve_candidate` (§19) and returned to the
caller alongside the newly-approved candidate, never blocking the approval
itself.

## 25. Multiple Testing Statistics (Phase 12)

Task spec §"Multiple Testing Warning": beyond the existing per-run
`MULTIPLE_TESTING` warning (fires inside a single experiment's own
warnings when the *session* has run ≥5 experiments), `GET /api/v1/research/stats`
(`research_repository.multiple_testing_stats`) surfaces the user's running
totals — experiment count, distinct strategies/markets/configurations
tested — so a reviewer can judge selection-bias risk across an entire
research campaign, not just one run. Shown on the `/research` dashboard
above the candidates table, with an inline warning once the experiment
count reaches the same threshold (5) the per-run warning uses.

## 26. Explicitly Not Done

- No parameter-heatmap visualization or Monte-Carlo-distribution chart in
  the dashboard (data is available via the API).
- No async job queue for long-running experiments — `POST /experiments`
  runs synchronously (via `asyncio.to_thread`, so it doesn't block the
  event loop, but the HTTP request itself waits for completion), matching
  the existing `POST /api/v1/backtests` convention and the still-open
  Celery-vs-Arq decision (`DECISIONS.md` Open Questions).
- No frontend unit tests for the research pages — covered by the backend
  API integration tests instead; a future session should add
  component-level tests matching `ForecastChart.test.tsx`'s pattern.
- No real end-to-end run against a real Chronos-Bolt weight download or a
  real OpenRouter LLM call in this sandbox (same network-egress
  constraints as Phases 8/9 — `docs/model-selection.md` §9,
  `docs/llm-architecture.md`) — `experiments/*.yaml` default to the
  statistical forecast baseline and the offline `MockLLMProvider`
  specifically so the full pipeline is exercised without needing either.
- No automated Live-eligibility promotion-policy workflow on top of
  `APPROVED_FOR_DEMO` — that status still only changes what a human sees on
  the dashboard; nothing consumes it to auto-enable anything. See
  `docs/forward-testing.md` §16 and `ROADMAP.md` Phase 12 (repo numbering,
  Live Trading — unrelated to this session's external "Phase 12" label).
- No true infrastructure-cost tracking (compute/hosting) — only LLM
  estimated cost is tracked (§22), since that's the only per-decision cost
  this platform's existing instrumentation (`app.ai_advisory.cost`) already
  measures.
- No object storage, no PDF export, no per-trade regime tracking — carried
  over from the original session, still true; see the entries above.
