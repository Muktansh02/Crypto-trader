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

Unlike when this section was first written, the Execution Engine and exchange credential storage now exist on this trunk (`app/execution/`, `app/services/credential_vault.py`) — but this `RiskEngine` is **not yet wired in front of them**; `DemoExecutionEngine`'s order path still runs only `BasicDemoRiskGate` (§11a's simpler ARCHITECTURE.md §7 gate). Wiring this `RiskEngine` in as the actual mandatory gate is Decision Pipeline (repo Phase 10) scope — until then, treat this section as describing a verified-in-isolation component, not yet a verified end-to-end safety property of the running demo-order path.

## 11d. Production Infrastructure / Fail-Closed Boundary (Implemented — external task label "Phase 12", DEMO ONLY; see `DECISIONS.md` ADR-032)

`app/ops/` adds a *third*, independent layer that can block a demo order, on top of §11a (`BasicDemoRiskGate`) and the separate, not-yet-wired-in `RiskEngine` (§11c): `DemoAccountService._raise_if_new_orders_blocked` refuses new orders (HTTP 503, `TradingHaltedError`) when either is true —

- `SystemStateService.state` is not `NORMAL` (i.e. `DEGRADED`/`HALTED`/`MAINTENANCE` — set by an operator, a watchdog escalation, or `MAINTENANCE_MODE=true` at startup).
- `MarketHealthTracker` reports the traded symbol's market data `STALE`/`INVALID`.

This check runs *before* any engine/ledger state is touched — a rejected order never partially executes. `SystemStateService`/`MarketHealthTracker` are in-memory, single-process, and never increase risk or approve anything themselves (they can only block, matching the "veto/shrink, never expand" principle §11c enforces for the Risk Engine proper) — see `docs/disaster-recovery.md` and `docs/operations-runbook.md` for the full failure-mode reasoning. `app/ops/watchdog.py` additionally proves a generic, tested supervised-restart mechanism (escalates to `HALTED` + a `CRITICAL` alert after exhausting its restart budget, rather than either crash-looping forever or silently going quiet) — verified this session with real crash/restart/escalation unit tests (`tests/unit/test_ops_watchdog.py`), not just described.

## 12. Compliance Note

This platform executes financial trades. Depending on jurisdiction and deployment scale, regulatory obligations (KYC/AML, financial services licensing, tax reporting) may apply. This is a technical security document, not legal advice — a compliance review is recommended before enabling Live trading for any user beyond the platform operator, and should be tracked as an explicit task before `ROADMAP.md`'s own Phase 12 (Live Trading Enablement — not the external task label "Phase 12" documented throughout this file, which is production infrastructure for DEMO-only operation and does not touch Live trading at all; see `DECISIONS.md` ADR-032) exits "pending."
