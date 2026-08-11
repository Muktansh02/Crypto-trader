# TESTING.md — Testing Strategy

Status: **no test suite exists yet** — there is no application code to test. This document defines the testing standard every phase in `ROADMAP.md` must meet, per the project's non-negotiable rule that every feature ships with tests.

---

## 1. Principles

- **Every feature ships with tests in the same change that introduces it.** "I'll add tests later" is not an acceptable state to commit.
- **Test the domain layer without infrastructure.** Because `domain/` has no framework/DB dependencies (`ARCHITECTURE.md` §4), business rules (risk sizing math, signal aggregation, strategy logic) must be unit-testable with plain Python objects — no DB or network required.
- **The Risk Engine and Decision Pipeline are the highest-bar-tested code in the system.** Bugs there have direct financial consequences; they require the most thorough coverage, including adversarial/edge-case scenarios, not just the happy path.
- **Backtests double as regression tests.** A fixed historical window run through a reference strategy with known expected output (`ROADMAP.md` Phase 7) is checked into the test suite so a change that silently alters trading behavior is caught automatically.

## 2. Test Levels

### Unit Tests
- Scope: a single function/class in isolation (indicator calculation, a risk rule, a signal-aggregation weight computation, a Pydantic model validator).
- Tooling: `pytest` (backend), Jest/Vitest + React Testing Library (frontend).
- No network, no real database — use in-memory fakes or mocks for anything external.

### Integration Tests
- Scope: multiple components together, including real (test) infrastructure — e.g., an API endpoint through to a test PostgreSQL database, or the CoinDCX adapter against a sandbox/testnet or recorded fixtures.
- Tooling: `pytest` with ephemeral Postgres/Redis via `docker-compose` (CI) or testcontainers-equivalent.
- Exchange integration tests prefer CoinDCX's sandbox/testnet where available; where not available, use recorded/replayed fixtures rather than hitting production endpoints from CI.

### End-to-End Tests
- Scope: full user flows through the API (and, once the frontend exists, through the UI) — e.g., "enable a strategy in Demo mode and observe a simulated fill end-to-end."
- Tooling: `pytest` against a running API for backend-only E2E; Playwright (browser already available in CI/dev environments per project tooling) for UI flows once Phase 14 exists.

### Backtest Regression Tests
- Scope: a fixed reference strategy over a fixed historical data window, asserting trade count/PnL/key metrics match a checked-in expected result within tolerance.
- Purpose: catch unintended behavior drift in Strategy Engine, Risk Engine, or Decision Pipeline changes.

### Property-Based / Fuzz Tests (targeted)
- Scope: numerically sensitive code — position sizing, PnL calculation, order quantity/precision handling — using `hypothesis` to generate edge-case inputs (zero/negative equity, extreme volatility, precision boundaries).

## 3. Coverage Expectations

- No hard blanket percentage target (chasing a number over meaningful coverage is discouraged), but:
  - `risk/` and `decision_pipeline/`: must cover every rule/branch, including veto and downsize paths, before merge.
  - `exchanges/`: every adapter method needs at least one integration test against sandbox/fixtures, plus unit tests for request/response translation and error mapping.
  - `execution/`: idempotency, retry, and reconciliation logic require explicit tests for failure/retry scenarios, not just the success path.
- CI enforces a minimum coverage threshold (exact number to be set once the initial test suite exists in Phase 1 — an early arbitrary target like 80% backend line coverage is a reasonable starting point, revisited as the codebase matures).

## 4. Test Data & Fixtures

- Historical market data fixtures (small, checked-in CSV/parquet samples) for deterministic backtest and indicator tests — no test depends on live network data.
- Exchange API responses recorded as fixtures for adapter tests, refreshed deliberately (not silently) when CoinDCX's API changes.
- No real exchange credentials or real Claude API keys in test configuration — mocked/faked adapters by default; a small, explicitly-marked set of "live sandbox" tests may use real sandbox credentials injected via CI secrets, run separately from the default fast test suite.

## 5. Running Tests (Verified — repo Phases 1/4/6/7/8, post branch-consolidation; see `DECISIONS.md` ADR-020)

```
# Backend (from backend/)
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"       # add ".[dev,forecasting]" to also pull chronos-forecasting/torch (optional, large)
export DATABASE_URL="sqlite+aiosqlite:///:memory:"
export JWT_SECRET_KEY="dev-only-do-not-use-in-prod"
export CREDENTIAL_VAULT_MASTER_KEY=$(python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())")
pytest -q                  # 911 tests as of this session (600 trunk + 124 Risk Engine + 141 AI Advisory + Research Lab) — verify actual count/pass status after further changes
mypy app                   # clean
ruff check app tests       # clean
black --check app tests    # clean
isort --check-only app tests  # 2 informational disagreements with ruff's own isort rule on multi-line `from X import (...)` blocks — see pyproject.toml [tool.isort] note; `ruff check --fix` is authoritative

# Frontend (from frontend/)
npm install
npm run lint                # next lint — clean
npx tsc --noEmit            # clean
npm run build                # production build — succeeds
npx vitest run               # 16 tests, all passing
```
Risk Engine tests (`tests/unit/test_risk_capital_concurrency.py` and the rest of `app/risk/`'s 124 tests, merged onto this trunk — see `DECISIONS.md` ADR-030) have no DB/exchange dependency; the concurrency tests use real `threading.Thread`s against a shared `RiskEngine`, still no external infra required. AI Advisory tests (`app/ai_advisory/`'s 141 tests, merged onto this trunk — see `DECISIONS.md` ADR-031) have no DB/exchange dependency either, and the default `MockLLMProvider` (used unless `LLM_OPENROUTER_API_KEY` is set) makes no network call — every test above runs with no external services and no LLM API cost.

Tests in `tests/unit/test_forecasting_chronos_model.py` (the real Chronos-Bolt adapter, mocked pipeline) `pytest.importorskip` on `torch`/`chronos` — they're skipped, not failed, when the optional `forecasting` extra isn't installed. Every other forecasting test (baselines, input pipeline, filter, cache, health, registry, evaluation, calibration, market-data adapter, `ForecastAwareStrategy`, storage, service, API) requires no optional dependency and always runs.

Every backend integration test in `tests/integration/` uses either `MockExchangeProvider`/`MockWebSocketFeed`, `respx`-mocked HTTP, or an in-memory sqlite DB via `tests/conftest.py` fixtures — none require live CoinDCX credentials or a running Postgres/Redis. No `live_sandbox`-marked tests exist yet (would require real CoinDCX sandbox credentials, out of scope without them).

**Demo Trading / Backtesting / Replay tests** (`tests/unit/test_order_state_machine.py`, `test_fees.py`, `test_slippage.py`, `test_market_simulator.py`, `test_stops.py`, `test_position_and_ledger.py`, `test_risk_gate.py`, `test_demo_engine.py`, `test_replay_engine.py`, `test_metrics.py`; `tests/integration/test_demo_trading_api.py`, `test_backtest_api.py`, `test_replay_api.py`, `test_recovery.py`; `tests/security/test_no_live_execution.py`) cover: every order-state-machine transition (valid and invalid), fee/slippage/spread computation, order-book-walk and synthetic-candle-volume liquidity, partial fills, stop-loss/take-profit/trailing-stop trigger logic (including a no-look-ahead test asserting ATR computed on a fixed window is unaffected by appending a "future" bar with a wide range beyond that window), the full demo order lifecycle end-to-end through the real HTTP API, replay determinism (same input → byte-identical equity curve regardless of step-by-step vs. `run_to_completion`), metrics' "label unavailable, don't fabricate" behavior, and application-restart recovery (a second `TestClient`/app instance against the same on-disk SQLite file recovers open orders, positions, portfolio, and trade history byte-for-byte).

**Strategy Engine tests** (`tests/unit/test_indicators.py`, `test_feature_pipeline.py`, `test_regime.py`, `test_strategies.py`, `test_ensemble.py`, `test_filters.py`, `test_lookahead.py`, `test_warmup.py`, `test_timeframe_alignment.py`, `test_determinism.py`, `test_versioning.py`, `test_normalization.py`, `test_position_awareness.py`; `tests/integration/test_api.py`, `test_backtest_integration.py`, `test_market_data_to_signal.py`; `tests/security/test_strategy_engine_isolation.py`) cover indicator correctness against known values, look-ahead-safety via prefix-stability (an indicator's value at index i never changes when more future data is appended), regime detection, the 5 reference strategies' entry/exit logic, ensemble conflict resolution, the filter chain, and the strategy engine's own execution/credential isolation boundary.

**Forecasting tests** (138 tests — `tests/unit/test_forecasting_schema.py`, `test_forecasting_input_pipeline.py` via `test_forecasting_lookahead.py`, `test_forecasting_market_data_adapter.py`, `test_forecasting_baselines.py`, `test_forecasting_evaluation.py`, `test_forecasting_filter.py`, `test_forecasting_cache.py`, `test_forecasting_health.py`, `test_forecasting_registry.py`, `test_forecasting_calibration.py`, `test_forecasting_chronos_model.py`, `test_forecasting_trading_evaluation.py`; `tests/integration/test_forecasting_storage.py`, `test_forecasting_service.py`, `test_forecasting_api.py`, `test_forecasting_backtest_integration.py`; `tests/security/test_forecasting_isolation.py`) cover:
- **Leakage** (`test_forecasting_lookahead.py`): explicit future-candle injection (rejected — a `MarketDataWindow`/`ForecastInput` cannot be constructed with data past `as_of`), timestamp gaps, duplicate timestamps, insufficient history, stale data, unsupported horizons — every one must and does fail validation rather than silently proceeding.
- **Reproducibility**: identical input → identical output, both for the baselines (pure functions, `test_forecasting_baselines.py::test_baseline_reproducibility_same_input_same_output`) and the Chronos-Bolt adapter's own transformation logic against a mocked pipeline (`test_forecasting_chronos_model.py::test_reproducibility_same_mocked_input_same_output`).
- **Failure modes**: model unavailable (dependency missing, weight download fails, or hangs past a bounded timeout — `test_generate_forecast_raises_model_unavailable_for_unloadable_model`/`..._when_load_hangs`), invalid/missing/corrupt input, model initialization failure.
- **Trading-relevant / incremental-value**: `test_forecasting_backtest_integration.py` reuses the Strategy Engine's own no-look-ahead backtest runner to run a reference strategy twice (with and without the forecast filter) over the identical candle sequence, and asserts the forecast-filtered run's trade count is never greater than the baseline's (structural proof the filter can only downgrade, never add, a trade).
- **Safety** (`tests/security/test_forecasting_isolation.py`): no forbidden import (`app.exchanges`/`app.execution`/`app.services.credential_vault`), `Forecast` is frozen inert data with no action method, no credential-shaped field on `Forecast`/`ForecastMetadata`, `ForecastFilter` exposes only `evaluate()`, `ForecastAwareStrategy.generate_signal` is proven via AST inspection to construct only `SignalAction.HOLD`, and no module references `live_trading_enabled`/`LIVE_TRADING_ENABLED`.

A true end-to-end Chronos-Bolt weight download could not be exercised in this session's sandbox (`huggingface.co` is blocked by the network egress policy — verified directly; see `docs/model-selection.md` §9), so `test_forecasting_chronos_model.py` mocks the pipeline's `predict_quantiles` return value against the actually-installed `chronos-forecasting==2.3.1` package's real method signatures (verified via `help()` introspection before writing the adapter, not guessed).

## 6. CI Enforcement

Per `DEPLOYMENT.md` §3 and `.github/workflows/ci.yml` (now implemented — see `DECISIONS.md` ADR-020/ADR-021): lint, type-check, and the full test suite run on every PR/push and must pass before merge. The `forecasting` optional extra (`chronos-forecasting`/`torch`) is *not* installed in CI — `test_forecasting_chronos_model.py`'s tests skip via `pytest.importorskip` rather than failing, keeping CI fast and independent of Hugging Face Hub network access. No skipping CI checks (`--no-verify` or equivalent) except in the rare, explicitly user-approved cases described in the project's git safety rules.

## 7. Manual/UI Verification

Per project-wide standards, UI or frontend changes must be manually exercised in a real browser (golden path + key edge cases) before being reported complete — automated tests verify correctness, not the actual look-and-feel or an end-to-end lived experience, and both are required.

Verified this session (Forecasting dashboard, `/forecasting`): register → login → seed candles → select a baseline model → generate forecast → current price/direction/expected-return/uncertainty tiles populate → chart renders the dashed prediction path + shaded interval band, clearly labeled "PREDICTION — ... not realized price" → predicted-steps table, model health table, and recent-forecasts table all populate correctly. Console checked clean of unexpected errors.

This same manual pass caught a real bug no automated test had caught: selecting `chronos-bolt-small` (whose weight download is blocked by this sandbox's network policy) hung the "Generating…" button indefinitely, because `ForecastingService` was calling `ForecastModel`/registry methods synchronously inside an async route handler, blocking FastAPI's entire event loop. Fixed by running those calls through `asyncio.to_thread` with a bounded `asyncio.wait_for` (see `DECISIONS.md` and the Phase 8 commit); re-verified live in the browser that the same flow now resolves to a visible, styled error banner within the timeout window, with the form remaining interactive throughout.

## 8. Status

**Post six-branch-consolidation-merge status (`DECISIONS.md` ADR-041) — re-verified as one combined suite:**
- **1065/1065 backend tests passing, 1 skipped** (optional Chronos-Bolt dependency not installed) — reconciles the two source branches' independently-reported counts (1008/1008 on the Decision-Pipeline/Forward-Testing/Research-Lab lineage, 898/898 on the production-ops lineage; the combined total isn't a simple sum since both lineages shared a common ancestor's tests). The `test_starting_twice_raises` flaky-under-load test documented in `DECISIONS.md` ADR-036 did not flake on this run.
- One test needed fixing post-merge: `tests/security/test_risk_engine_not_wired_to_demo_execution.py::TestRiskRouterEndpointsAreUnauthenticated::test_kill_switch_endpoint_has_no_auth_dependency` asserted the risk kill-switch endpoint was reachable *without* authentication — true when the system-audit branch wrote it (CRITICAL-2), no longer true once the production-ops branch's admin-auth work (`DECISIONS.md` ADR-039) merged in alongside it. Renamed to `TestRiskRouterKillSwitchRequiresAuth::test_kill_switch_endpoint_requires_auth` and flipped to assert `401`, turning it from a vulnerability proof into a regression test for the fix — see `docs/system-audit.md`'s post-merge editorial note.
- `ruff check`, `black --check`, and `mypy app` (235 source files) all clean on the merged trunk. Backend line coverage is not freshly measured post-merge. No coverage threshold is enforced in CI yet.
- Frontend: **16/16 tests passing**, `next lint` clean, `tsc --noEmit` clean, `next build` succeeds (12 routes now, including the new `/forward-testing`, `/forward-testing/[id]`, `/research`, `/research/[id]` pages).

- **`app/ops/`**: 41 tests — `tests/unit/test_ops_{state,heartbeat,watchdog,alerts}.py` (operational-state transitions, heartbeat persistence/retention/loop, watchdog restart-with-backoff/escalation/window-eviction, alert emit/webhook-delivery/webhook-failure-is-non-fatal/db-unavailable-is-non-fatal), `tests/unit/test_config_validation.py` (fail-fast startup validation per environment), `tests/integration/test_phase12_gates.py` (operational-state and market-data-staleness blocking real demo order placement through the API, security headers present, rate limiting returns 429), and admin-auth-enforcement tests appended to `tests/integration/test_risk_api.py` (mutating endpoints reject anonymous callers with 401; read-only endpoints remain open).
- **Backup/restore drill**: a real PostgreSQL 16 instance was available on the `app/ops/` source branch. `alembic upgrade head` → `downgrade -1` → `upgrade head` round-tripped cleanly against it; `scripts/backup_db.sh`/`scripts/restore_db.sh` were run end-to-end (backup → delete a row → restore → confirm the row count recovered) — see `docs/production-demo-deployment.md` §7/§9 for the exact commands and what remains unverified (TimescaleDB extension itself, real cloud deployment, `docker build`). Not re-run against this merged trunk's now-renumbered migration chain (`0001`–`0007`).

## 9. Research Lab Tests (external task label "Phase 11" when built, "Phase 12" this session; see `docs/research-lab.md` §17, `DECISIONS.md` ADR-037/ADR-038)

- **`tests/security/test_research_isolation.py`** — CRITICAL SAFETY TEST: `app/research/` imports no exchange/credential/live-execution module (mirrors the pattern in `app.strategies`/`app.forecasting`/`app.ai_advisory`/`app.risk`'s own boundary guards); `live_trading_enabled` hard-clamped false; `ExperimentConfig` cannot construct with >100% capital deployment; the runtime backstop (`runner.py::_assert_experiment_is_safe`) independently rejects a tampered config too.
- **`tests/integration/test_research_critical.py`** — the CRITICAL tests named explicitly in the task spec: LEAKAGE (future candles never change an earlier bar's equity-curve value), BACKTEST (a hand-calculable deterministic synthetic-market buy-and-hold result), FEE (a configured fee rate reduces final capital by the expected notional-scaled amount), SLIPPAGE (configured slippage strictly worsens the BUY fill vs. zero slippage), REPRODUCIBILITY (identical config + candles, run twice, byte-identical equity curve). CRITICAL DRAWDOWN lives in `tests/unit/research/test_metrics_ext.py` (hand-calculable synthetic equity curve, no backtest needed).
- **`tests/integration/test_research_ablation_smoke.py`** — every ablation variant A–F (baseline, strategy, +forecast, +LLM, +forecast+LLM, +full-risk-control) runs to completion over the same window using a real Strategy Engine reference strategy (`trend-following`) — this is what actually exercises the forecast/LLM/full-Risk-Engine wiring the narrower critical tests (variant A only) don't reach. Caught four real integration bugs before commit (see `DECISIONS.md` ADR-032 for the full list): the `on_bar` hook not being passed to the backtest runner at all; `StrategyContext.as_of` reading an unset optional field instead of the resolved window timestamp; the LLM evidence builder referencing a nonexistent `FeatureSet` field; `ForecastAwareStrategy`'s wrapper never being initialized.
- **`tests/integration/test_research_api.py`** — the DB-backed `POST /api/v1/research/experiments` → `GET .../experiments/{id}` → `GET .../report` round trip through the real HTTP API, plus a request-validation rejection test.
- **`tests/unit/research/`** — data quality (coverage/gaps/duplicate detection with a hand-verified missing-candle count), chronological splits (rejects out-of-order data) and walk-forward window generation (expanding/rolling, never looks beyond its own test-window boundary), `ExperimentConfig` validation/immutability/reproducibility-fingerprint, baseline strategies, ranking (never by return alone; missing metrics sort last, never as zero), research warnings, Monte Carlo/bootstrap seeded-reproducibility.
- Alembic migration `0005` (renumbered from the original branch's `0004` during this session's merge — `DECISIONS.md` ADR-038) verified against sqlite (upgrade → downgrade → re-upgrade round-trip, `alembic current` confirms `0005 (head)` before `0006` below is applied).
- Frontend: no new component-level tests for `/research`/`/research/[id]` (covered by the backend API integration test instead) — a future session should add tests matching `ForecastChart.test.tsx`'s pattern; `next build`/`next lint`/`tsc --noEmit` all pass with the new routes included, plus the Phase 12 candidate UI additions below.

## 10. Phase 12 Additions — Strategy Candidate / Readiness / Forward-Test / Cost / Overfitting (this session)

37 new tests, all passing, on top of the 971 that existed immediately after the branch merge:

- **`tests/unit/research/test_overfitting.py`** (3 tests) — `run_train_validation_test`'s chronological-split wiring: sufficiently-sized segments produce metrics for all three (train/validation/test), an undersized segment reports `None` rather than fabricating a metric, and configured split fractions are respected.
- **`tests/unit/test_readiness_research_gate.py`** (4 tests) — the new `research_validation` readiness gate as a pure function: `INSUFFICIENT_EVIDENCE` with no backing experiment, `PASS`/`FAIL` based on `CRITICAL` research-warning count, full provenance on every result.
- **`tests/unit/research/test_critical_generalization.py`** (1 test) — the task-spec-named CRITICAL TEST verbatim: Experiment A (good historical result, survives out-of-sample) vs. Experiment B (better historical result, poor out-of-sample) — only B is flagged `POOR_OUT_OF_SAMPLE_PERFORMANCE`.
- **`tests/unit/research/test_warnings_engine.py`** (+16 tests) — `TestOverfittingGeneralization` (the task-spec-named OVERFITTING TEST: train/validation excellent + test poor → `OVERFITTING`), `TestFragileParameterRegion` (sensitivity-driven isolated-peak finding now emits `FRAGILE_PARAMETER_REGION`, not `OVERFITTING`), `TestLowIncrementalValue` (the task-spec-named ABLATION TEST: negligible return delta + material LLM cost → `LOW_INCREMENTAL_VALUE`), `TestRegression`.
- **`tests/integration/test_research_candidates.py`** (6 tests) — the `StrategyCandidate` workflow end-to-end via the real HTTP API, including the task-spec-named NO-AUTOMATIC-PROMOTION TEST (a completed experiment's candidate starts `RESEARCH`; the generic transition endpoint refuses `APPROVED_FOR_DEMO`; approval requires `REVIEW_REQUIRED` state and a non-empty justification), the state machine (`REJECTED` terminal), listing/filtering, and `GET /research/stats`.
- **`tests/integration/test_research_forward_test_integration.py`** (5 tests) — the `research_validation` gate end-to-end against a real completed `Experiment` row, and `pull_real_forward_metrics`/`compare_backtest_to_forward` preferring real `ForwardTestSession` evidence over the walk-forward proxy.
- **`tests/integration/test_research_ablation_smoke.py::test_llm_cost_is_tracked_only_for_llm_consulting_variants`** (1 test) — `VariantResult.llm_cost_usd` is `0.0` for A/B/C and `>0.0` for D/E, `ComponentContribution.llm_cost_usd_delta` populated only for LLM-involving edges.
- **`tests/integration/test_research_api.py::test_run_experiment_with_overfitting_check_enabled`** (1 test) — `overfitting_check.enabled=True` wiring smoke test through the real API.
- **`tests/security/test_research_isolation.py`** (+3 tests) — `app/research/candidates.py` imports nothing from `app.orchestrator`/`app.forward_testing`/`app.decision_pipeline`; a static AST proof that the only place in `app/research/` that ever assigns `status="APPROVED_FOR_DEMO"` is inside `approve_candidate`; every candidate/stats endpoint returns `401` without a token.
- Alembic migration `0006` verified against sqlite (upgrade → downgrade → re-upgrade round-trip, `alembic current` confirms `0006 (head)`).
- Live-safety scan (task spec §"Live Safety"): `grep`-based scan of `app/research/`/`app/readiness/`/`app/api/v1/research_routes.py` for `LIVE_TRADING_ENABLED`/`withdraw`/`transfer`/`wallet-send`/`live order` found no occurrence outside documentation comments reaffirming the boundary.

- `risk/` now has two gates: the thin integration-boundary `BasicDemoRiskGate` (`app/risk/interface.py`, covered by `tests/unit/test_risk_gate.py`, wired into `DemoExecutionEngine`) and the fuller standalone `RiskEngine` (`backend/app/risk/`, see `docs/risk-engine.md`), covered by its own 124 tests plus integration coverage via `tests/integration/test_decision_pipeline.py` (`DecisionPipeline` calls `RiskEngine.evaluate()` for real, upstream of demo order placement — `DECISIONS.md` ADR-033) — and, this session, indirectly again via every Forward Testing test that reaches the pipeline (`ForwardTestRunner` reuses `DecisionPipeline` unmodified). The two gates are still not unified into one tested end-to-end path.
- `decision_pipeline/` / `orchestrator/` — unchanged this session; see their own prior entries below.
- `forward_testing/` (`backend/app/forward_testing`, this session, see `docs/forward-testing.md`) — `tests/integration/test_forward_testing.py` (26 tests): create/start/pause/resume/stop lifecycle, starting-twice rejection, paused-session-produces-no-decisions, `STALE_MARKET_DATA`/`NO_TRADE` outcome persistence, a real BUY executing and updating the portfolio/journal, the critical accounting-identity test (via the real `VirtualLedger`, not a reimplementation), reconciliation NORMAL/CRITICAL+auto-halt, crash-recovery (no duplicate trade, no corrupted balance across a simulated restart via `recover_sessions()`), readiness `INSUFFICIENT_EVIDENCE` on a fresh session vs. gates becoming evaluable with decisions present, and API-level create/start/pause/resume/stop + live-config-rejection smoke tests.
- `readiness/` (`backend/app/readiness`, this session, new package — see `DECISIONS.md` ADR-034) — covered by the same `test_forward_testing.py` (no separate unit-test file; the 11 gates are pure functions over a `ForwardTestEvidence` bundle, exercised via the engine's `evaluate()` call in the integration tests above).

**Mandatory critical safety tests** (task spec): `tests/security/test_no_live_execution.py` (demo orders), `tests/security/test_strategy_engine_isolation.py` (Strategy Engine), `tests/security/test_forecasting_isolation.py` (Forecasting layer), the Risk Engine's own security suite, the AI Advisory layer's own security suite, `tests/security/test_orchestrator_demo_only.py` (Orchestrator), and — new this session — `tests/security/test_forward_testing_demo_only.py` (9 tests: `ForwardTestSessionConfig` structurally rejects `mode="live"` at construction; `assert_forward_test_demo_only()` behavior; a structural proof `ForwardTestRunner.start()` calls it as its literal first statement; static import/forbidden-text scanning of `app/forward_testing/` and `app/readiness/`; and a full session create→start→stop lifecycle run via the real HTTP API with the shared HTTP transport `AsyncHTTPClient.request` monkeypatched to raise if ever called). Each independently proves its respective layer cannot reach a real CoinDCX order endpoint, exchange credentials, or bypass the layer beneath it — extended this session with `tests/security/test_research_isolation.py`'s candidate-workflow scan and no-automatic-promotion proof (§10). All 1008 tests pass.

### 8.1 Known test-suite quirk (not a correctness bug) — and a related, actually-fixed bug

Occasionally, running the full suite can still produce a `PytestUnhandledThreadExceptionWarning` ("Event loop is closed") from an `aiosqlite` background thread finishing a DB call after its own test's event loop has already closed — traced to a background task (`MarketPoller`/position-monitor/reconciliation loop, orchestrator *or* forward-testing) being cancelled mid-flight through an aiosqlite executor thread during test teardown. Not observed to cause test failures in any recent run — specific to the aiosqlite test backend's threading model, not necessarily present with the production `asyncpg` driver. See `docs/autonomous-demo.md` §16.

A related but distinct, **actually-fixed** issue this session: `ForwardTestRunner` spawns four concurrent background loops (one more than the orchestrator's three), and this session's own denser back-to-back `start()`/`stop()` test sequences reproducibly hit real `sqlite3.OperationalError: database is locked` errors and, once, an un-awaited-cancellation-driven corruption of an unrelated *later* test's connection pool — not just a benign warning. Fixed (not worked around): a 30s sqlite busy-timeout (`app/db/base.py`), deferring the reconciliation/analysis loops' first pass to after their first interval, and every test properly `await`-ing background-task cancellation before returning. Verified via 4+ consecutive clean full-suite runs after the fix, vs. reproducible failures before it. Full record: `DECISIONS.md` ADR-036.
