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

## 5. Running Tests (Verified — Phase 5 in task-spec terms / repo Phase 6+7)

```
# Backend (from backend/)
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
export DATABASE_URL="sqlite+aiosqlite:///:memory:"
export JWT_SECRET_KEY="dev-only-do-not-use-in-prod"
export CREDENTIAL_VAULT_MASTER_KEY=$(python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())")
pytest -q                  # 339 tests, all passing (see §8 for a note on transient flakiness observed once under background resource contention)
mypy app                   # clean
ruff check app tests       # clean
black --check app tests    # clean
isort --check-only app tests  # 2 informational disagreements with ruff's own isort rule on multi-line `from X import (...)` blocks — see pyproject.toml [tool.isort] note; `ruff check --fix` is authoritative

# Frontend (from frontend/)
npm install
npm run lint                # next lint — clean
npx tsc --noEmit            # clean
npm run build                # production build — succeeds
npx vitest run               # 9 tests, all passing
```

Every backend integration test in `tests/integration/` uses either `MockExchangeProvider`/`MockWebSocketFeed`, `respx`-mocked HTTP, or an in-memory sqlite DB via `tests/conftest.py` fixtures — none require live CoinDCX credentials or a running Postgres/Redis. No `live_sandbox`-marked tests exist yet (would require real CoinDCX sandbox credentials, out of scope without them).

**Demo Trading / Backtesting / Replay tests** (`tests/unit/test_order_state_machine.py`, `test_fees.py`, `test_slippage.py`, `test_market_simulator.py`, `test_stops.py`, `test_position_and_ledger.py`, `test_risk_gate.py`, `test_demo_engine.py`, `test_replay_engine.py`, `test_metrics.py`; `tests/integration/test_demo_trading_api.py`, `test_backtest_api.py`, `test_replay_api.py`, `test_recovery.py`; `tests/security/test_no_live_execution.py`) cover: every order-state-machine transition (valid and invalid), fee/slippage/spread computation, order-book-walk and synthetic-candle-volume liquidity, partial fills, stop-loss/take-profit/trailing-stop trigger logic (including a no-look-ahead test asserting ATR computed on a fixed window is unaffected by appending a "future" bar with a wide range beyond that window), the full demo order lifecycle end-to-end through the real HTTP API, replay determinism (same input → byte-identical equity curve regardless of step-by-step vs. `run_to_completion`), metrics' "label unavailable, don't fabricate" behavior, and application-restart recovery (a second `TestClient`/app instance against the same on-disk SQLite file recovers open orders, positions, portfolio, and trade history byte-for-byte).

## 6. CI Enforcement

Per `DEPLOYMENT.md` §3: lint, type-check, and the full test suite (excluding any explicitly-marked live-sandbox tests) run on every PR and must pass before merge. No skipping CI checks (`--no-verify` or equivalent) except in the rare, explicitly user-approved cases described in the project's git safety rules.

## 7. Manual/UI Verification

Per project-wide standards, UI or frontend changes must be manually exercised in a real browser (golden path + key edge cases) before being reported complete — automated tests verify correctness, not the actual look-and-feel or an end-to-end lived experience, and both are required. Verified this session: register → create demo account → place a market order (fills against `MockExchangeProvider` data) → portfolio value updates correctly → close position → trade journal records the round trip with correct net P&L → Backtests page renders. Console checked clean of unexpected errors (only the expected pre-login 401/404s on the read-only exchange dashboard).

## 8. Status

339 backend tests + 9 frontend tests exist, all passing (verified across repeated full-suite runs). Two tests (`tests/integration/test_market_data_service.py::test_ticker_sampling_throttles_db_writes`, `::test_handle_orderbook_event_updates_state_manager_and_samples`) were observed intermittently failing earlier in this session while background dev-server processes (used for the manual browser verification below) were competing for resources — reproduced identically on the unmodified Phase 4 baseline at the time (`git stash` verification), so unrelated to Demo Trading/Backtesting/Replay code; not a logic bug in this session's work, flagged here in case the flakiness recurs under CI load. Backend line coverage is not freshly measured this session; prior baseline was ~74% overall, concentrated gaps in `app/exchanges/coindcx/provider.py` and `app/services/account_sync_service.py`. No coverage threshold is enforced in CI yet because no CI exists yet (`DEPLOYMENT.md`). `decision_pipeline/` doesn't exist yet, and `risk/`/`strategies/` exist only as thin integration-boundary interfaces (`app/risk/interface.py`, `app/strategies/interface.py`) — the "must cover every rule/branch" bar in §3 applies to `BasicDemoRiskGate`'s account-level checks (covered by `tests/unit/test_risk_gate.py`) but not to the full Risk Engine specified in `RISK_ENGINE.md`, which remains unimplemented.

**Mandatory critical safety test** (task spec): `tests/security/test_no_live_execution.py` proves a demo order cannot reach any CoinDCX live order endpoint via four independent checks — static import analysis (no `app.exchanges`/HTTP-client import in `demo_engine.py`/`live_engine.py`), structural isolation (`DemoExecutionEngine` holds no exchange-client reference), behavioral (`LiveExecutionEngine` raises unconditionally from every method), and a full demo-order-lifecycle integration test with `AsyncHTTPClient.request` (the one shared transport every CoinDCX REST call goes through) monkeypatched to raise if invoked at all. All four pass.
