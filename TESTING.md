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

## 5. Running Tests

**Strategy & Signal Intelligence Engine + AI Advisory / LLM Market Intelligence Engine (implemented today, see `docs/strategy-engine.md` and `docs/llm-architecture.md`):**
```
cd backend
python3.12 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

pytest -q                  # 263 tests: tests/unit, tests/integration, tests/security — no infra required
ruff check app tests       # lint
black --check app tests    # format check
isort --check-only app tests
mypy app                   # strict type check (app/ only; tests/ excluded per pyproject.toml)
```
Neither module has a DB/exchange dependency, and the AI Advisory layer's default `MockLLMProvider` (used unless `LLM_OPENROUTER_API_KEY` is set) makes no network call — every test above runs with no external services and no LLM API cost.

**Everything else (Target — Phase 1):** exact commands will be finalized with the Phase 1 tooling setup, expected shape:
```
# Backend (once Phase 1+ adds DB/exchange-dependent code)
pytest                     # unit + integration (integration requires docker-compose services up)
pytest -m unit             # unit only, fast, no infra required

# Frontend
npm test                   # or pnpm test
```

## 6. CI Enforcement

Per `DEPLOYMENT.md` §3: lint, type-check, and the full test suite (excluding any explicitly-marked live-sandbox tests) run on every PR and must pass before merge. No skipping CI checks (`--no-verify` or equivalent) except in the rare, explicitly user-approved cases described in the project's git safety rules.

## 7. Manual/UI Verification

Per project-wide standards, UI or frontend changes (Phase 14 onward) must be manually exercised in a real browser (golden path + key edge cases) before being reported complete — automated tests verify correctness, not the actual look-and-feel or a end-to-end lived experience, and both are required.

## 8. Status

The Strategy & Signal Intelligence Engine (`backend/`, see `docs/strategy-engine.md`) has a real suite: 122 tests (unit/integration/security), including automated look-ahead/leakage detection, warm-up handling, determinism/reproducibility, timeframe-alignment, and the CRITICAL SAFETY TEST proving strategies cannot reach execution/persistence/credentials.

The AI Advisory / LLM Market Intelligence Engine (`backend/app/ai_advisory`, see `docs/llm-architecture.md`) adds 141 further tests (unit/security/prompt-injection/integration): evidence/schema/validator correctness, numeric-sanity rejection (out-of-range zones, wrong-direction stops/targets, NaN/Infinity), cache/rate-limit/budget behavior (including "a rejected pre-check never itself counts as spend"), trigger-system gating (proving no call happens on every tick), decision-policy worked examples, provider failure modes (timeout/unavailable/rate-limited/model-unavailable/empty response, each with retry-then-fallback), CRITICAL SECURITY TESTS (no forbidden imports, no credential-shaped fields, no order-placement-shaped methods, non-`VALID` decisions always resolve to `HOLD`), and adversarial prompt-injection tests (malicious news/fake signals/malformed evidence/injected JSON — all structurally neutralized). An integration test wires a real Strategy Engine `Signal` through evidence-building to a mock LLM decision and back, proving genuine reuse rather than a parallel stand-in.

`ruff`, `black`, and `mypy --strict` are all clean over `app/` for both modules. No CI wiring exists yet (no GitHub Actions workflow — that's Phase 1), and no tests exist for anything outside these two modules since no other application code exists yet.
