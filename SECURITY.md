# SECURITY.md — Security Policy & Controls

This platform handles real financial credentials and, once Live Trading (`ROADMAP.md` Phase 12) is enabled, real funds. Security is not a late-stage add-on — every phase must satisfy the applicable controls below before it is considered complete.

Status: policy defined; controls are implemented incrementally, with a dedicated hardening/audit pass in Phase 17.

### Implementation status (Phase 2/3 — CoinDCX Integration & Market Data)

- **Implemented:** exchange credential envelope encryption (`app/services/credential_vault.py` — per-record Fernet data key, wrapped by a master key that never touches the database), Argon2 password hashing, JWT access/refresh issuance, `mask_secret()` used everywhere a key might otherwise reach a log line or response, credentials verified against CoinDCX *before* being persisted (`AccountSyncService.connect`), no endpoint or code path that places an order, `LIVE_TRADING_ENABLED` hard-clamped `False` in code (not just config), typed exchange errors (`to_public_dict()`) so raw provider payloads never reach API responses, CORS restricted to an explicit allow-list (`CORS_ALLOWED_ORIGINS`, no wildcard default).
- **Not yet implemented** (tracked in `DECISIONS.md` ADR-011 and `TASKS.md`): RBAC (`admin`/`trader`/`viewer`), MFA, refresh-token rotation/revocation table, rate limiting on `/auth/*` (the CoinDCX-facing rate limiter exists; the platform's own public-facing auth endpoints are not yet self-rate-limited), dependency/secrets scanning in CI (no CI exists yet), `audit_log` table (connection events are logged in `connection_events`, but role/config-change auditing doesn't exist because roles/config-editing don't exist yet).
- **Known frontend issue:** `npm audit` reports several Next.js advisories whose only fix is the 16.x line (this app is pinned to `14.2.35`, the latest 14.x patch — see `DECISIONS.md` ADR-014). Upgrade before production exposure.

### Implementation status (Demo Trading Engine, Market Replay, Backtesting — task-spec Phase 5 / repo `ROADMAP.md` Phase 6+7)

- **Demo/live-execution safety boundary (mandatory critical safety test — task spec):** `app/execution/demo_engine.py` and `app/execution/live_engine.py` import nothing from `app/exchanges/` or any HTTP client — verified by static AST import analysis in `tests/security/test_no_live_execution.py`, not just by convention. `DemoExecutionEngine` holds no `ExchangeProvider`/`ExchangeReadOnlyClient` reference in any constructor argument or instance attribute (also asserted, not assumed). `LiveExecutionEngine` raises `LiveTradingDisabledError` unconditionally from `__init__` and from every method regardless of arguments — there is no code path that reaches it, and no future code path can accidentally "just work" since it has no real implementation to fall through to. `Settings.live_trading_enabled` remains hard-clamped `False` independently of both of the above (defense in depth, per the pattern established in Phase 2/3). A full demo-order-lifecycle integration test additionally monkeypatches `AsyncHTTPClient.request` — the one shared transport every CoinDCX REST call (public and authenticated alike) goes through — to raise if invoked at all during account creation, market/limit/stop-loss order placement, cancellation, conditional-order evaluation, and position closing; it never fires.
- **Frontend/API trust boundary:** no Demo Trading endpoint accepts a client-supplied balance, price, fill quantity, or P&L value — every number in `DemoWalletState`/`Order`/`Fill`/`TradeJournalEntry` responses is computed server-side from the ledger/position/order rows (`app/services/demo_account_service.py`), per task spec §"Frontend API Safety". Verified in `tests/integration/test_demo_trading_api.py::test_frontend_cannot_supply_balance_or_price`.
- **Ledger integrity:** `VirtualLedger` (`app/portfolio/ledger.py`) raises `InsufficientBalanceError` rather than allowing `available_balance` to go negative; order-quantity reservation (`lock_cash`/`lock_asset` on transition to OPEN) prevents two concurrently open orders from double-spending the same funds (`DECISIONS.md` ADR-018). Selling more than a position holds raises rather than silently clamping (`app/portfolio/position_engine.py::reduce_position`).
- **Fee schedule is a documented placeholder**, not an assumed CoinDCX rate — see `DECISIONS.md` ADR-016. Do not treat demo P&L as an exact prediction of live economics until an operator configures the real schedule.
- **Not yet implemented:** the full `RISK_ENGINE.md` Risk Engine (position-sizing formula, exposure caps, drawdown circuit breaker, kill switch) — only `BasicDemoRiskGate`'s account-level limit checks exist (`DECISIONS.md` ADR-019). RBAC/MFA/refresh-token revocation, CI, docker-compose remain open from Phase 1 (unchanged this session).

---

## 1. Threat Model (Summary)

Primary assets to protect:
1. **Exchange API credentials** (CoinDCX keys/secrets) — compromise enables unauthorized trading/withdrawal on the linked account.
2. **User authentication credentials and sessions** — compromise enables account takeover.
3. **Trading decision integrity** — tampering with strategy config, risk limits, or the decision pipeline could cause financial loss even without credential theft.
4. **Historical/market data integrity** — corrupted data could silently degrade strategy/forecasting quality.

Primary threat actors: external attackers (credential theft, API abuse), malicious/compromised dependencies (supply chain), and internal misconfiguration (overly broad permissions, accidental secret exposure).

## 2. Secrets Management

- No secrets (API keys, DB passwords, JWT signing keys, Claude API key) are ever committed to source control. `.env` files are gitignored; only `.env.example` (placeholder values) is committed.
- Local/dev: environment variables via `.env` + `docker-compose`.
- Production: a managed secrets manager (e.g., AWS Secrets Manager, HashiCorp Vault, or equivalent chosen in `DEPLOYMENT.md`) — not plain environment variables baked into images.
- Exchange API credentials are stored **encrypted at rest** using envelope encryption (a per-record data key encrypted by a master key held in the secrets manager/KMS, never in the application database). See `DATABASE.md` §3 `exchange_credentials`.
- Secrets are never logged, never returned in API responses (even to their owner, beyond a masked identifier), and excluded from error messages/stack traces.
- **Startup validation (Implemented, external task label "Phase 12" — see `DECISIONS.md` ADR-032):** `app/core/config.py::Settings.validate_startup_or_raise()`, called first thing in `app/main.py`'s lifespan, refuses to start the process — before it serves any traffic — if, outside `ENVIRONMENT=development`/`test`: `JWT_SECRET_KEY`/`CREDENTIAL_VAULT_MASTER_KEY` is a known placeholder value, `CORS_ALLOWED_ORIGINS` contains `*`, or `DATABASE_URL` is sqlite. This closed a real gap found this session: `docker-compose.yml`'s own dev placeholder vault key was not even a syntactically valid Fernet key and would have crashed the API container on boot.

## 3. Authentication & Authorization

- Passwords hashed with Argon2 (preferred) or bcrypt, never reversible encryption. **Implemented**: Argon2id via `app/core/security.py`.
- JWT access tokens are short-lived; refresh tokens are longer-lived, rotated on use, and revocable (server-side session/refresh-token table, not purely stateless). **Partially implemented**: access/refresh token *issuance* exists; refresh-token *rotation/revocation* does not yet (`DECISIONS.md` ADR-023) — a fuller design exists on the superseded `phase-3-auth-vault` branch, not merged.
- MFA (TOTP) is mandatory before an account can enable Live trading (`RISK_ENGINE.md` §12, `ROADMAP.md` Phase 12); optional but encouraged otherwise. **Not implemented** — moot today since Live trading is hard-clamped unreachable regardless (see §11c below and `DECISIONS.md` ADR-032).
- RBAC (`admin`/`trader`/`viewer`) enforced at the API layer on every endpoint — see `API_REFERENCE.md` for per-endpoint minimum roles. **Not implemented** — every authenticated user currently has the same implicit access; there is no role differentiation. What *is* implemented (external task label "Phase 12", `DECISIONS.md` ADR-032): the Risk Engine's mutating endpoints (`/api/v1/risk/{config/profile,emergency-stop,kill-switch,circuit-breakers/*/reset,drawdown/reset}`) now require *any* authenticated user (`app/api/deps.py::get_current_user`, or the DB-independent `require_authenticated_token` for `emergency-stop`/`kill-switch` specifically, chosen so those two stay reachable during a database outage) — previously fully open to anonymous callers. `/api/v1/ai/*` remains fully unauthenticated (documented gap, `CLAUDE.md` §9) — it has no config-mutation endpoint to gate the same way, since its configuration is env-var-only.

## 4. Input Validation & Injection Prevention

- All request bodies validated via Pydantic schemas at the API boundary — reject, don't sanitize-and-continue, on invalid input.
- Database access exclusively through SQLAlchemy's parameterized query interface — no raw string-interpolated SQL, ever.
- Any shell/subprocess invocation (should be rare/none in application code) must avoid string-interpolated commands; use argument lists, never `shell=True` with user-influenced input. `scripts/{backup_db,restore_db}.sh` (external task label "Phase 12") invoke `pg_dump`/`pg_restore`/`psql` with argument lists, not interpolated shell strings.
- Error responses never leak stack traces, raw database errors, or provider secrets — see `main.py`'s `ExchangeError` handler (returns only a whitelisted public representation) and `SECURITY.md` §7 for structured error codes generally.

## 5. Network & Transport Security

- All external traffic over TLS (HTTPS/WSS) — no plaintext endpoints, including internal-facing ones once deployed beyond localhost. **Not yet deployed anywhere real to enforce this against** — see `docs/production-demo-deployment.md`; whichever hosting provider is chosen terminates TLS at its edge/load balancer.
- Exchange API calls (CoinDCX) validate TLS certificates; no disabling of certificate verification anywhere in the codebase, including tests (use mocked adapters instead).
- **Rate limiting (Implemented, external task label "Phase 12"):** `app/core/rate_limit.py::RateLimitMiddleware` — per-client-IP, per-path-prefix sliding-window limits (`/api/v1/auth` tightest, then `/api/v1/risk`/`/api/v1/ai`, then a looser default), returns `429` with `Retry-After: 60`. In-memory/per-process — not effective across multiple replicas without a shared backend (documented limitation, `docs/operations-runbook.md`).
- **Security response headers (Implemented, external task label "Phase 12"):** `app/core/security_headers.py::SecurityHeadersMiddleware` — `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`, `Content-Security-Policy: default-src 'none'` (this is a JSON API, not a page renderer), `Permissions-Policy`, and `Strict-Transport-Security` outside `development`/`test`.
- `/metrics` (Prometheus) and any internal admin surfaces are network-restricted, not exposed to the public internet. (`/metrics` itself is still Planned — Phase 16.)

## 6. Least Privilege

- Database roles scoped per service where practical (e.g., the market-data ingestion path does not need write access to `exchange_credentials`).
- Exchange API keys themselves should be created with the minimum CoinDCX permission scope the platform needs (e.g., trading enabled, withdrawal disabled) — documented as a setup requirement for users connecting an account.
- CI/CD service accounts and cloud IAM roles scoped to only what each pipeline stage needs.

## 7. Audit Logging

- Every trading-relevant action (order placement, risk limit change, kill-switch toggle, strategy enable/disable, credential add/remove, role change) is recorded in `audit_log` or the Decision Audit Log (`DATABASE.md` §3), including actor, timestamp, and before/after state where applicable.
- Audit logs are append-only at the application layer; production deployment should also restrict `UPDATE`/`DELETE` at the DB-permission level for these tables (Phase 5/18).

## 8. Dependency & Supply Chain Security

- Automated dependency vulnerability scanning in CI (e.g., `pip-audit`/`npm audit` or a dedicated tool) starting Phase 1, gating merges on critical findings.
- Secrets-scanning in CI (e.g., pre-commit + CI hook) to catch accidental credential commits before merge.
- Pin dependency versions; review and update deliberately, not via unreviewed auto-upgrades in production.
- Pre-trained model weights (`app/forecasting/chronos_model.py`'s `amazon/chronos-bolt-small`, downloaded from Hugging Face Hub on first use) are treated as untrusted downloaded artifacts, not code executed with elevated trust: `chronos-forecasting` loads weights via `transformers`/`safetensors`, not Python `pickle`, so a compromised weights file cannot execute arbitrary code on load (unlike a `torch.load`-of-a-pickle pattern). The model ID and pinned `chronos-forecasting` version are recorded in `docs/model-selection.md` for reproducibility; no user-supplied or arbitrary model path is ever accepted (`ChronosBoltForecastModel` hardcodes the Hugging Face repo ID — see the task's "Do not allow arbitrary model uploads from users").

## 9. AI Advisory Layer (Claude) Specific Controls

- Prompts sent to the Claude API must not include user credentials, exchange API keys/secrets, or other user PII beyond what is strictly necessary for market-context analysis (`ARCHITECTURE.md` §9.4).
- Advisory responses are treated as untrusted input for control-flow purposes — the Advisory Layer can only contribute a bounded, weighted opinion into the Signal Aggregator; it cannot execute code, alter risk limits, or directly place orders (enforced structurally per `DECISIONS.md` ADR-003/ADR-004).
- API keys for the Claude API follow the same secrets-management rules as exchange credentials (§2).

## 9a. AI Advisory / LLM Layer Execution Boundary (Implemented)

The AI Advisory / LLM Market Intelligence Engine (`backend/app/ai_advisory/`, `backend/app/api/v1/ai_router.py`; see `docs/llm-architecture.md`) is the second piece of `ARCHITECTURE.md` ADR-004's "no single source can trigger a trade" boundary to actually exist (after the Strategy Engine, §11a), and is enforced structurally, not just by convention:

- A static import scan (`app/ai_advisory/security_guard.py::assert_no_forbidden_imports`, run in `tests/security/test_ai_advisory_boundary.py`) fails the build if `app/ai_advisory/` imports `app.exchanges`, `app.execution`, `app.repositories`, `app.db`, `sqlalchemy`, `asyncpg`, or `psycopg`. (Unlike the Strategy Engine's guard, `httpx` is not forbidden — this layer legitimately calls the configured LLM provider over HTTPS.)
- Every evidence/decision Pydantic model (`DecisionEvidence`, `PortfolioEvidence`, `RiskContextEvidence`, `LLMRawDecision`, `LLMDecisionContext`, and their sub-models) is checked field-by-field against the same credential-keyword blocklist used for the Strategy Engine (`api_key`, `secret`, `token`, `credential`, `password`, `private_key`, `withdrawal`, ...) — no exchange secret can ever reach a prompt through this package's own types.
- `LLM_OPENROUTER_API_KEY` is a Pydantic `SecretStr`; `str()`/`repr()`/`model_dump()` on the config never reveal it, verified directly by test.
- `LLMDecisionContext` is a frozen, data-only Pydantic model whose only "verb" is a safe `.action` accessor that always resolves to `HOLD` for any non-`VALID` status — verified across every failure mode so a rejected/failed LLM analysis can never be misread as an actionable BUY/SELL.
- `LLMIntelligenceEngine`'s public surface is asserted (by reflection) to contain nothing order/execution-shaped (`place_order`/`submit`/`execute`/`withdraw`/`send_order`/`cancel_order`).
- The evidence packet the LLM sees is validated to contain no data timestamped after the evidence's own `as_of` (mirrors the Strategy Engine's `MarketDataWindow` look-ahead guard) — the LLM cannot be handed future information even accidentally.
- Adversarial prompt-injection tests (`tests/security/test_prompt_injection.py`) prove: injected instruction text embedded in evidence (fake news, fake strategy signals, malformed/conflicting/extreme evidence) round-trips as inert, properly-escaped JSON data rather than altering prompt structure; and a hypothetically "hijacked" model response (extra fields, absurd numeric targets) is still rejected by strict schema (`extra="forbid"`) and numeric-sanity validation regardless of what the prompt-level defense achieved — the backend never trusts prompt instructions alone.

Execution Engine, Risk Engine, and exchange credential storage now all exist on this trunk (`app/execution/`, `app/risk/`, `app/services/credential_vault.py`) — this guard confirms the AI Advisory layer cannot reach any of the real modules, not just hypothetical future ones, and carries no mechanism for a model output to smuggle a credential, order, or risk-limit override through. Keep this test suite as the standing regression guard for ADR-003/ADR-004 as the module evolves.

## 10. Incident Response (Baseline)

- Any suspected credential compromise: rotate the affected credentials immediately (exchange API keys via CoinDCX account, platform JWT signing keys, DB credentials as needed), trip the manual kill switch if trading integrity is in question, and review the audit log for the affected window.
- A documented, tested incident-response runbook is a Phase 17/18 deliverable; this section will be expanded with concrete escalation steps and contacts at that point.

## 11. Responsible Disclosure

Until a dedicated security contact/process is established, security concerns about this project should be raised directly with the project owner rather than filed as public issues, given the financial nature of the platform. This section will be updated with a formal process before Live Trading (Phase 12) is enabled for any real account.

## 11a. Strategy Engine Execution Boundary (Implemented)

The Strategy & Signal Intelligence Engine (`backend/app/strategies/`, `backend/app/domain/`; see `docs/strategy-engine.md`) is the first piece of `ARCHITECTURE.md` ADR-004's "no single source can trigger a trade" boundary to actually exist, and it is enforced structurally, not just by convention:

- A static import scan (`app/strategies/security_guard.py::assert_no_forbidden_imports`, run in `tests/security/test_no_live_execution.py`) fails the build if `app/strategies/` or `app/domain/` imports any execution/persistence/network module (`app.exchanges`, `app.execution`, `app.repositories`, `app.db`, `sqlalchemy`, `httpx`, `requests`, `aiohttp`, `websockets`).
- `Signal` and `PositionState` are frozen, inert Pydantic models with no method that performs an action — verified by reflection over their public members.
- `StrategyContext`/`StrategyConfig` are checked field-by-field against a credential-keyword blocklist (`api_key`, `secret`, `token`, `credential`, `password`, ...) to confirm no exchange credential can reach a strategy.
- `IStrategy`'s public surface is asserted to be exactly its documented lifecycle methods — nothing else is exposed for a strategy to be driven through.

Execution Engine and exchange credential storage now exist (`app/execution/`, `app/services/credential_vault.py` — Phases 2/6 in `ROADMAP.md`), so this section's guard now also confirms the Strategy Engine cannot reach those real modules, not just hypothetical ones. §11b/§11c below cover the Forecasting and Risk Engine layers' own equivalent boundaries — extend `FORBIDDEN_MODULE_PREFIXES` in each layer's own `security_guard.py` as needed and keep all three test suites as the standing regression guard for ADR-004.

## 11b. Forecasting Layer Execution Boundary (Implemented)

The Forecasting layer (`backend/app/forecasting/`; see `docs/model-selection.md`) is an information source consulted alongside the Strategy Engine, never a trade trigger — enforced structurally, mirroring §11a's pattern:

- A static import scan (`app/forecasting/security_guard.py::assert_no_forbidden_imports`, run in `tests/security/test_forecasting_isolation.py`) fails the build if `app/forecasting/` imports `app.exchanges`, `app.execution`, `app.services.credential_vault`, or `app.services.account_sync_service`. Unlike §11a's stricter guard, `app.db`/`sqlalchemy` are deliberately *not* forbidden — the layer legitimately persists `Forecast` records for reproducibility/evaluation; persisting a forecast is not executing a trade.
- `Forecast` is a frozen, inert Pydantic model with no method that performs an action — verified by reflection over its public members, same as `Signal` in §11a.
- `Forecast`/`ForecastMetadata` are checked field-by-field against the same credential-keyword blocklist as `StrategyContext`.
- `ForecastFilter` (PASS/REJECT/NEUTRAL classification) is asserted to expose no method beyond `evaluate()` — it cannot place an order regardless of its verdict.
- `ForecastAwareStrategy` (`app/forecasting/trading_evaluation.py` — the only place a forecast can influence a trading decision) is statically proven, via AST inspection of `generate_signal`, to construct only `SignalAction.HOLD` — it can downgrade an existing strategy signal but never originate or upgrade one to a trade-opening action.
- No module under `app/forecasting/` references `Settings.live_trading_enabled`/`LIVE_TRADING_ENABLED` in either direction.

`app/forecasting/chronos_model.py` — the only module that imports `chronos`/`torch` — makes an outbound network call to Hugging Face Hub to download model weights (no other module in the layer performs network I/O; candles are always sourced from the already-ingested DB, never fetched live mid-forecast). That call is bounded by an explicit timeout (`HF_HUB_DOWNLOAD_TIMEOUT`) and, at the service layer, an overall `asyncio.wait_for` bound (`app/forecasting/service.py`), so an unreachable/slow model host degrades to a clean, timed error rather than hanging a request indefinitely or blocking the FastAPI event loop (all `ForecastModel`/registry calls run via `asyncio.to_thread`, off the event loop).

## 11c. Risk Engine Safety Boundary (Implemented)

The Risk, Position Sizing & Capital Management Engine (`backend/app/risk/`, `backend/app/domain/risk.py`; see `docs/risk-engine.md`) is the second piece of ADR-004's boundary and the *first* piece of the "Risk Engine can only veto/shrink, never expand" absolute rule to exist — both enforced structurally:

- **No forbidden imports.** `app/risk/security_guard.py::assert_no_forbidden_imports_in_risk_package` reuses the Strategy Engine's own static scanner (`app/strategies/security_guard.py`) against `app/risk/` — fails the build on any import of `app.exchanges`, `app.execution`, `app.repositories`, `app.db`, `sqlalchemy`, `httpx`, `requests`, `aiohttp`, `websockets`, or similar (`tests/security/test_risk_bypass.py`).
- **No credential-shaped fields.** `RiskDecisionContext`, `RiskConfiguration`, and `RiskDecision` are checked field-by-field against the same credential-keyword blocklist pattern as the Strategy Engine's `StrategyContext` check.
- **Never increases risk.** `RiskDecision` (`app/domain/risk.py`) refuses to construct if `approved_quantity > requested_quantity`, `approved_capital > requested_capital`, or if a `REJECTED` decision carries nonzero approved amounts — checked on *every* construction via a Pydantic model validator, not just at the one call site inside `RiskEngine.evaluate`. This is the concrete mechanism behind RISK_ENGINE.md's "Absolute Rule": no caller — LLM-suggested, strategy-suggested, or a future compromised code path — can produce an inflated approval.
- **Hard platform ceilings cannot be bypassed by configuration.** `RiskConfiguration.__post_init__` enforces module-level ceilings (`app/risk/config.py`: max risk-per-trade %, max portfolio/single-asset exposure %, max drawdown %, min cash reserve %, max daily/weekly loss % of capital, min risk/reward floor) unconditionally on every construction, regardless of profile (`AGGRESSIVE` included) or caller.
- **Live-safety.** `LIVE_TRADING_ENABLED = False` / `DEMO_ONLY = True` are hardcoded module constants; `RiskEngine.__init__` defensively raises if `LIVE_TRADING_ENABLED` is ever true. The engine holds no exchange credential, has no method that places an order, and only returns a `RiskDecision` for a future Execution Engine to consume — verified by `tests/security/test_risk_critical.py::test_critical_live_safety`.
- **Capital cannot be double-spent under concurrency.** `RiskEngine.evaluate` holds one lock for the full evaluate-then-reserve sequence; `CapitalLedger.try_reserve` is all-or-nothing. Proven with real OS threads (not mocked) in `tests/unit/test_risk_capital_concurrency.py` and `tests/security/test_risk_critical.py`, including the task's exact "two concurrent ₹8,000 requests against a ₹10,000 limit" scenario.

Unlike when this section was first written, the Execution Engine and exchange credential storage now exist on this trunk (`app/execution/`, `app/services/credential_vault.py`), and — as of the Decision Pipeline (§11d below) — this `RiskEngine` **is now genuinely wired in front of every orchestrator-originated order**, called by `app.decision_pipeline.pipeline.DecisionPipeline` upstream of `DemoAccountService.place_order()`. `DemoExecutionEngine`'s own internal order path still separately runs only `BasicDemoRiskGate` (§11a's simpler gate) — the two gates are not unified into one (`DECISIONS.md` ADR-033), but both are now real, both run, and an order placed through the orchestrator passes both.

## 11d. Autonomous Demo Trading Orchestrator Safety Boundary (Implemented)

The Decision Pipeline (`backend/app/decision_pipeline/`) and Orchestrator (`backend/app/orchestrator/`; see `docs/autonomous-demo.md`) are the concrete, continuously-running realization of ADR-004's "no single source can trigger a trade" boundary — DEMO-ONLY enforced at multiple independent layers, per the task's explicit "not just a frontend toggle" requirement:

- **Three independent DEMO-ONLY checks**, all structurally impossible to bypass: `Settings.live_trading_enabled`'s hard clamp (`app/core/config.py`, pre-existing), the Risk Engine's own `LIVE_TRADING_ENABLED` module constant check (`app/risk/pipeline.py`, pre-existing), and `app/orchestrator/safety.py::assert_demo_only()` — verified by a structural test (`tests/security/test_orchestrator_demo_only.py`) to be the literal first statement executed in `TradingOrchestrator.start()`, not just documented as such.
- **No direct CoinDCX or live-execution imports.** Static AST analysis (`test_orchestrator_demo_only.py`) fails the build if any module in `app/orchestrator/` imports anything containing `coindcx`, or if any file in that package imports `app.execution.live_engine`. The same check runs against `app.decision_pipeline.pipeline`.
- **The only path to placing an order** is `DemoAccountService.place_order` (called from `DecisionPipeline._execute`), which in turn only ever drives `DemoExecutionEngine` — never `LiveExecutionEngine`, which remains the permanently-disabled stub `tests/security/test_no_live_execution.py` already proves.
- **Behavioral proof.** A full bot lifecycle — create, start, one real decision-evaluation cycle, stop — is run against the real app with the shared HTTP transport (`app.services.http_client.AsyncHTTPClient.request`, the one method every outbound exchange call funnels through) monkeypatched to raise `AssertionError` if invoked at all. The orchestrator only ever talks to the injected `ExchangeReadOnlyClient`/`MockExchangeProvider` in that test — it never reaches the real network path.
- **Emergency stop reaches every consumer of the Risk Engine, not just the orchestrator.** `TradingOrchestrator.emergency_stop()` activates `RiskEngine.state.emergency_stop` directly — since `RiskEngine.evaluate()` checks that controller on every call regardless of caller, this halts new entries for *any* code path sharing that engine instance, and requires an explicit `reset_emergency_stop()`; it never auto-clears.
- **Stop-loss/take-profit execution never depends on the LLM.** The position-monitor loop (`TradingOrchestrator._monitor_positions_once`) calls the pre-existing, deterministic `DemoAccountService.evaluate_open_orders` — the AI Advisory layer is never in that call path.

No withdrawal, transfer, or wallet-send capability exists anywhere reachable from this module, or anywhere else in the codebase — see §6 above for the platform-wide least-privilege posture this inherits, not bypasses.

## 11e. Forward Testing / Paper Trading Safety Boundary (Implemented)

Forward Testing (`backend/app/forward_testing/`; see `docs/forward-testing.md`) adds a **fourth** independent DEMO-ONLY layer on top of §11d's three, then reuses the Decision Pipeline/Orchestrator's existing execution boundary unmodified — it introduces no new path to a real order:

- **A live configuration cannot be constructed, not just rejected at runtime.** `ForwardTestSessionConfig.mode: Literal["demo"]` (pydantic) — a caller passing `"mode": "live"` gets a `ValidationError` (`422` at the API layer, via `CreateSessionIn.mode` mirroring the same `Literal`) before `assert_forward_test_demo_only()`, `Settings.live_trading_enabled`, or the Risk Engine's own check are even reached. `tests/security/test_forward_testing_demo_only.py::test_config_rejects_live_mode_at_construction` and `test_config_has_no_field_that_could_select_a_live_execution_path` (reflects over every field name for a `live`/`real_money`/`real_trading`/`withdraw` substring) prove this structurally, not just for the one field a developer remembered to check.
- **`assert_forward_test_demo_only()`** (`app/forward_testing/safety.py`) re-checks `Settings.live_trading_enabled` and `app.risk.config.LIVE_TRADING_ENABLED`/`DEMO_ONLY` and is verified, by source inspection (not just a docstring claim), to be the literal first statement of `ForwardTestRunner.start()`.
- **Static structural boundary.** `app/forward_testing/security_guard.py` fails the build if any module under `app/forward_testing/` or `app/readiness/` imports `app.execution.live_engine` or any `coindcx`-named module, and separately scans every file (except the guard itself) for the literal text `withdraw`/`withdrawal`/`wallet-send`/`wallet_send` — the task spec's explicit "LIVE SAFETY" search list, enforced by CI rather than left as a one-time manual check.
- **The only path to placing an order** is the same one §11d already proves: `DecisionPipeline._execute` → `DemoAccountService.place_order` → `DemoExecutionEngine`, reused unmodified — `ForwardTestRunner` constructs and calls `DecisionPipeline` exactly as `TradingOrchestrator` does, adding no alternative execution path.
- **Behavioral proof.** A full session lifecycle — create, start, stop — is run against the real app via the real HTTP API with the shared `AsyncHTTPClient.request` monkeypatched to raise if ever called (`test_full_session_lifecycle_never_calls_the_shared_http_transport`).

No withdrawal, transfer, or wallet-send capability exists anywhere reachable from this module either — see §6.

## 11f. Research Lab Execution Boundary (Implemented)

The Quantitative Research & Evaluation Laboratory (`backend/app/research/`, `backend/app/api/v1/research_routes.py`; external task label "Phase 11" originally, "Phase 12" this session — see `docs/research-lab.md`, `DECISIONS.md` ADR-032, ADR-037, ADR-038) only ever runs historical, simulated backtests — it is the fourth piece of ADR-004's "no single source can trigger a trade" boundary, and (unlike §11a-c, which forbid `app.db`/`sqlalchemy` entirely) it legitimately needs the DB for experiment persistence and the full execution/risk/forecast/LLM stack it evaluates, so its boundary is narrower and enforced differently:

- **No live exchange or credential reach.** `app/research/security_guard.py::assert_no_forbidden_imports_in_research` (run in `tests/security/test_research_isolation.py`) fails the build if `app/research/` imports `app.exchanges`, `app.services.credential_vault`, `app.services.account_sync_service`, or `app.execution.live_engine` — every candle it reads comes from already-ingested DB rows (`app.db.repository.get_candles`), never a live exchange call mid-experiment.
- **Structural capital-deployment ceiling.** `ExperimentConfig.risk.max_capital_deployed_pct` (`app/research/config.py`) rejects any value over 100 at construction time via a Pydantic validator — a config can never authorize more capital deployment than exists, and there is no `live_trading` field on the model at all for a config to enable.
- **Runtime backstop.** `app/research/runner.py::_assert_experiment_is_safe` independently re-checks `Settings.live_trading_enabled` (hard-clamped `False`, §above) and the capital ceiling before every experiment run — defense in depth even if a config were somehow constructed by a path that bypassed the Pydantic validator (e.g. a direct object mutation in a test).
- **Live-safety.** Every order the research pipeline ever constructs (`app/research/pipeline.py::build_on_bar`) flows through the identical `DemoExecutionEngine`/`BasicDemoRiskGate` path `POST /api/v1/backtests` and Demo Trading already use — see §"Demo/live-execution safety boundary" above; the Research Lab adds no new order-construction code path, only a new *caller* of the existing, already-verified-safe one.
- **LLM cost/safety.** `app/research/llm_replay.py::build_llm_provider` defaults every experiment to the offline `MockLLMProvider` (`LLMSpec.use_real_provider=False`) regardless of `LLM_OPENROUTER_API_KEY` — a research run never spends real money or makes a real network call unless a config explicitly opts in, mirroring `/api/v1/ai`'s own default (§9a above).

## 11g. Strategy Candidate Approval Boundary (Implemented, this session)

The `StrategyCandidate` human-approval workflow (`app/research/candidates.py`, `/api/v1/research/candidates*`; see `docs/research-lab.md` §19) is the only path from a research result toward demo eligibility, and is itself bounded the same way as §11f above:

- **Authenticated on every endpoint.** All five candidate/stats endpoints require `Depends(get_current_user)` — verified by `tests/security/test_research_isolation.py::test_candidate_endpoints_require_authentication` (each returns `401` without a bearer token).
- **`APPROVED_FOR_DEMO` is reachable through exactly one function.** `transition_candidate()` structurally refuses `new_status="APPROVED_FOR_DEMO"`; only `approve_candidate()` can set it, and only when the candidate is `REVIEW_REQUIRED`, the caller supplies a non-empty justification, and the caller's authenticated identity is recorded as `reviewed_by`. A static AST test (`tests/security/test_research_isolation.py::test_no_automatic_promotion_path_exists_in_source`) proves this is the *only* place in `app/research/` that assigns that status literal — not just a behavioral claim.
- **No execution reach.** `app/research/candidates.py` imports nothing from `app.orchestrator`, `app.forward_testing`, or `app.decision_pipeline` (`tests/security/test_research_isolation.py::test_candidate_workflow_has_no_forbidden_imports`) — approving a candidate cannot start a bot, start/stop a `ForwardTestSession`, or place an order. It only ever reads/writes `strategy_candidates`/`experiments` rows.
- **`APPROVED_FOR_DEMO` does not itself enable anything.** No code anywhere in this repository reads `StrategyCandidate.status` to auto-configure a bot, a forward-test session, or any live-trading gate — it is currently a human-visible marker only, consistent with task spec §"No Automatic Optimization Loop": "Do NOT implement: experiment → automatically change strategy → trade → optimize → repeat."

## 11d. Production Infrastructure / Fail-Closed Boundary (Implemented — external task label "Phase 12", DEMO ONLY; see `DECISIONS.md` ADR-032)

`app/ops/` adds a *third*, independent layer that can block a demo order, on top of §11a (`BasicDemoRiskGate`) and the separate, not-yet-wired-in `RiskEngine` (§11c): `DemoAccountService._raise_if_new_orders_blocked` refuses new orders (HTTP 503, `TradingHaltedError`) when either is true —

- `SystemStateService.state` is not `NORMAL` (i.e. `DEGRADED`/`HALTED`/`MAINTENANCE` — set by an operator, a watchdog escalation, or `MAINTENANCE_MODE=true` at startup).
- `MarketHealthTracker` reports the traded symbol's market data `STALE`/`INVALID`.

This check runs *before* any engine/ledger state is touched — a rejected order never partially executes. `SystemStateService`/`MarketHealthTracker` are in-memory, single-process, and never increase risk or approve anything themselves (they can only block, matching the "veto/shrink, never expand" principle §11c enforces for the Risk Engine proper) — see `docs/disaster-recovery.md` and `docs/operations-runbook.md` for the full failure-mode reasoning. `app/ops/watchdog.py` additionally proves a generic, tested supervised-restart mechanism (escalates to `HALTED` + a `CRITICAL` alert after exhausting its restart budget, rather than either crash-looping forever or silently going quiet) — verified this session with real crash/restart/escalation unit tests (`tests/unit/test_ops_watchdog.py`), not just described.

## 12. Compliance Note

This platform executes financial trades. Depending on jurisdiction and deployment scale, regulatory obligations (KYC/AML, financial services licensing, tax reporting) may apply. This is a technical security document, not legal advice — a compliance review is recommended before enabling Live trading for any user beyond the platform operator, and should be tracked as an explicit task before `ROADMAP.md`'s own Phase 12 (Live Trading Enablement — not the external task label "Phase 12" documented throughout this file, which is production infrastructure for DEMO-only operation and does not touch Live trading at all; see `DECISIONS.md` ADR-032) exits "pending."
