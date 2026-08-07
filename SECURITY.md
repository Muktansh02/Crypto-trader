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

## 3. Authentication & Authorization

- Passwords hashed with Argon2 (preferred) or bcrypt, never reversible encryption.
- JWT access tokens are short-lived; refresh tokens are longer-lived, rotated on use, and revocable (server-side session/refresh-token table, not purely stateless).
- MFA (TOTP) is mandatory before an account can enable Live trading (`RISK_ENGINE.md` §12, `ROADMAP.md` Phase 12); optional but encouraged otherwise.
- RBAC (`admin`/`trader`/`viewer`) enforced at the API layer on every endpoint — see `API_REFERENCE.md` for per-endpoint minimum roles. Authorization checks live in `services/`, not scattered across route handlers, so they are consistently applied and testable.

## 4. Input Validation & Injection Prevention

- All request bodies validated via Pydantic schemas at the API boundary — reject, don't sanitize-and-continue, on invalid input.
- Database access exclusively through SQLAlchemy's parameterized query interface — no raw string-interpolated SQL, ever.
- Any shell/subprocess invocation (should be rare/none in application code) must avoid string-interpolated commands; use argument lists, never `shell=True` with user-influenced input.

## 5. Network & Transport Security

- All external traffic over TLS (HTTPS/WSS) — no plaintext endpoints, including internal-facing ones once deployed beyond localhost.
- Exchange API calls (CoinDCX) validate TLS certificates; no disabling of certificate verification anywhere in the codebase, including tests (use mocked adapters instead).
- Rate limiting on public-facing endpoints (especially `/auth/*`) to blunt credential-stuffing and brute-force attempts.
- `/metrics` (Prometheus) and any internal admin surfaces are network-restricted, not exposed to the public internet.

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

This does not yet cover the future Execution Engine, Risk Engine, or exchange credential storage themselves (those don't exist yet — Phases 2, 5, 6 in `ROADMAP.md`), only that the Strategy Engine cannot reach them. When those phases are built, extend `FORBIDDEN_MODULE_PREFIXES` in `security_guard.py` as needed and keep this test suite as the standing regression guard for ADR-004.

## 11b. Forecasting Layer Execution Boundary (Implemented)

The Forecasting layer (`backend/app/forecasting/`; see `docs/model-selection.md`) is an information source consulted alongside the Strategy Engine, never a trade trigger — enforced structurally, mirroring §11a's pattern:

- A static import scan (`app/forecasting/security_guard.py::assert_no_forbidden_imports`, run in `tests/security/test_forecasting_isolation.py`) fails the build if `app/forecasting/` imports `app.exchanges`, `app.execution`, `app.services.credential_vault`, or `app.services.account_sync_service`. Unlike §11a's stricter guard, `app.db`/`sqlalchemy` are deliberately *not* forbidden — the layer legitimately persists `Forecast` records for reproducibility/evaluation; persisting a forecast is not executing a trade.
- `Forecast` is a frozen, inert Pydantic model with no method that performs an action — verified by reflection over its public members, same as `Signal` in §11a.
- `Forecast`/`ForecastMetadata` are checked field-by-field against the same credential-keyword blocklist as `StrategyContext`.
- `ForecastFilter` (PASS/REJECT/NEUTRAL classification) is asserted to expose no method beyond `evaluate()` — it cannot place an order regardless of its verdict.
- `ForecastAwareStrategy` (`app/forecasting/trading_evaluation.py` — the only place a forecast can influence a trading decision) is statically proven, via AST inspection of `generate_signal`, to construct only `SignalAction.HOLD` — it can downgrade an existing strategy signal but never originate or upgrade one to a trade-opening action.
- No module under `app/forecasting/` references `Settings.live_trading_enabled`/`LIVE_TRADING_ENABLED` in either direction.

`app/forecasting/chronos_model.py` — the only module that imports `chronos`/`torch` — makes an outbound network call to Hugging Face Hub to download model weights (no other module in the layer performs network I/O; candles are always sourced from the already-ingested DB, never fetched live mid-forecast). That call is bounded by an explicit timeout (`HF_HUB_DOWNLOAD_TIMEOUT`) and, at the service layer, an overall `asyncio.wait_for` bound (`app/forecasting/service.py`), so an unreachable/slow model host degrades to a clean, timed error rather than hanging a request indefinitely or blocking the FastAPI event loop (all `ForecastModel`/registry calls run via `asyncio.to_thread`, off the event loop).

## 12. Compliance Note

This platform executes financial trades. Depending on jurisdiction and deployment scale, regulatory obligations (KYC/AML, financial services licensing, tax reporting) may apply. This is a technical security document, not legal advice — a compliance review is recommended before enabling Live trading for any user beyond the platform operator, and should be tracked as an explicit task before Phase 12 exits "pending."
