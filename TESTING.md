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

## 5. Running Tests (Verified — Phase 2/3)

```
# Backend (from backend/)
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
export DATABASE_URL="sqlite+aiosqlite:///:memory:"
export JWT_SECRET_KEY="dev-only-do-not-use-in-prod"
export CREDENTIAL_VAULT_MASTER_KEY=$(python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())")
pytest -q                  # 115 tests, all unit + integration, no external network or real DB required
mypy app                   # clean
ruff check app tests       # clean
black --check app tests && isort --check-only app tests

# Frontend (from frontend/)
npm install
npm run lint                # next lint — clean
npx tsc --noEmit            # clean
npm run build                # production build — succeeds
npx vitest run               # 9 tests, all passing
```

Every backend integration test in `tests/integration/` uses either `MockExchangeProvider`/`MockWebSocketFeed`, `respx`-mocked HTTP, or an in-memory sqlite DB via `tests/conftest.py` fixtures — none require live CoinDCX credentials or a running Postgres/Redis. No `live_sandbox`-marked tests exist yet (would require real CoinDCX sandbox credentials, out of scope without them).

## 6. CI Enforcement

Per `DEPLOYMENT.md` §3: lint, type-check, and the full test suite (excluding any explicitly-marked live-sandbox tests) run on every PR and must pass before merge. No skipping CI checks (`--no-verify` or equivalent) except in the rare, explicitly user-approved cases described in the project's git safety rules.

## 7. Manual/UI Verification

Per project-wide standards, UI or frontend changes (Phase 14 onward) must be manually exercised in a real browser (golden path + key edge cases) before being reported complete — automated tests verify correctness, not the actual look-and-feel or a end-to-end lived experience, and both are required.

## 8. Status

115 backend tests + 9 frontend tests exist and pass (see §5 for commands). Backend line coverage is ~74% overall as of this session, concentrated gaps in `app/exchanges/coindcx/provider.py` (partially covered by `tests/integration/test_coindcx_provider.py`, but not every branch) and `app/services/account_sync_service.py` (covered indirectly via `tests/integration/test_api_auth_and_exchange.py`, not unit-tested directly). No coverage threshold is enforced in CI yet because no CI exists yet (`DEPLOYMENT.md`). `risk/` and `decision_pipeline/` don't exist yet, so the "must cover every rule/branch" bar in §3 doesn't apply to anything yet — it will become binding the moment those packages exist.
