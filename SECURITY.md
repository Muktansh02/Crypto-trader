# SECURITY.md — Security Policy & Controls

This platform handles real financial credentials and, once Live Trading (`ROADMAP.md` Phase 12) is enabled, real funds. Security is not a late-stage add-on — every phase must satisfy the applicable controls below before it is considered complete.

Status: policy defined; controls will be implemented incrementally starting Phase 1, with a dedicated hardening/audit pass in Phase 17.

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

## 11b. Risk Engine Safety Boundary (Implemented)

The Risk, Position Sizing & Capital Management Engine (`backend/app/risk/`, `backend/app/domain/risk.py`; see `docs/risk-engine.md`) is the second piece of ADR-004's boundary and the *first* piece of the "Risk Engine can only veto/shrink, never expand" absolute rule to exist — both enforced structurally:

- **No forbidden imports.** `app/risk/security_guard.py::assert_no_forbidden_imports_in_risk_package` reuses the Strategy Engine's own static scanner (`app/strategies/security_guard.py`) against `app/risk/` — fails the build on any import of `app.exchanges`, `app.execution`, `app.repositories`, `app.db`, `sqlalchemy`, `httpx`, `requests`, `aiohttp`, `websockets`, or similar (`tests/security/test_risk_bypass.py`).
- **No credential-shaped fields.** `RiskDecisionContext`, `RiskConfiguration`, and `RiskDecision` are checked field-by-field against the same credential-keyword blocklist pattern as the Strategy Engine's `StrategyContext` check.
- **Never increases risk.** `RiskDecision` (`app/domain/risk.py`) refuses to construct if `approved_quantity > requested_quantity`, `approved_capital > requested_capital`, or if a `REJECTED` decision carries nonzero approved amounts — checked on *every* construction via a Pydantic model validator, not just at the one call site inside `RiskEngine.evaluate`. This is the concrete mechanism behind RISK_ENGINE.md's "Absolute Rule": no caller — LLM-suggested, strategy-suggested, or a future compromised code path — can produce an inflated approval.
- **Hard platform ceilings cannot be bypassed by configuration.** `RiskConfiguration.__post_init__` enforces module-level ceilings (`app/risk/config.py`: max risk-per-trade %, max portfolio/single-asset exposure %, max drawdown %, min cash reserve %, max daily/weekly loss % of capital, min risk/reward floor) unconditionally on every construction, regardless of profile (`AGGRESSIVE` included) or caller.
- **Live-safety.** `LIVE_TRADING_ENABLED = False` / `DEMO_ONLY = True` are hardcoded module constants; `RiskEngine.__init__` defensively raises if `LIVE_TRADING_ENABLED` is ever true. The engine holds no exchange credential, has no method that places an order, and only returns a `RiskDecision` for a future Execution Engine to consume — verified by `tests/security/test_risk_critical.py::test_critical_live_safety`.
- **Capital cannot be double-spent under concurrency.** `RiskEngine.evaluate` holds one lock for the full evaluate-then-reserve sequence; `CapitalLedger.try_reserve` is all-or-nothing. Proven with real OS threads (not mocked) in `tests/unit/test_risk_capital_concurrency.py` and `tests/security/test_risk_critical.py`, including the task's exact "two concurrent ₹8,000 requests against a ₹10,000 limit" scenario.

Like §11a, this does not yet cover the future Execution Engine or exchange credential storage themselves (Phases 2, 6). When those phases are built, extend `FORBIDDEN_MODULE_PREFIXES` as needed and keep both test suites as the standing regression guard.

## 12. Compliance Note

This platform executes financial trades. Depending on jurisdiction and deployment scale, regulatory obligations (KYC/AML, financial services licensing, tax reporting) may apply. This is a technical security document, not legal advice — a compliance review is recommended before enabling Live trading for any user beyond the platform operator, and should be tracked as an explicit task before Phase 12 exits "pending."
