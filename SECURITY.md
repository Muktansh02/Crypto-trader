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

## 9a. AI Advisory / LLM Layer Execution Boundary (Implemented)

The AI Advisory / LLM Market Intelligence Engine (`backend/app/ai_advisory/`, `backend/app/api/v1/ai_router.py`; see `docs/llm-architecture.md`) is the second piece of `ARCHITECTURE.md` ADR-004's "no single source can trigger a trade" boundary to actually exist (after the Strategy Engine, §11a), and is enforced structurally, not just by convention:

- A static import scan (`app/ai_advisory/security_guard.py::assert_no_forbidden_imports`, run in `tests/security/test_ai_advisory_boundary.py`) fails the build if `app/ai_advisory/` imports `app.exchanges`, `app.execution`, `app.repositories`, `app.db`, `sqlalchemy`, `asyncpg`, or `psycopg`. (Unlike the Strategy Engine's guard, `httpx` is not forbidden — this layer legitimately calls the configured LLM provider over HTTPS.)
- Every evidence/decision Pydantic model (`DecisionEvidence`, `PortfolioEvidence`, `RiskContextEvidence`, `LLMRawDecision`, `LLMDecisionContext`, and their sub-models) is checked field-by-field against the same credential-keyword blocklist used for the Strategy Engine (`api_key`, `secret`, `token`, `credential`, `password`, `private_key`, `withdrawal`, ...) — no exchange secret can ever reach a prompt through this package's own types.
- `LLM_OPENROUTER_API_KEY` is a Pydantic `SecretStr`; `str()`/`repr()`/`model_dump()` on the config never reveal it, verified directly by test.
- `LLMDecisionContext` is a frozen, data-only Pydantic model whose only "verb" is a safe `.action` accessor that always resolves to `HOLD` for any non-`VALID` status — verified across every failure mode so a rejected/failed LLM analysis can never be misread as an actionable BUY/SELL.
- `LLMIntelligenceEngine`'s public surface is asserted (by reflection) to contain nothing order/execution-shaped (`place_order`/`submit`/`execute`/`withdraw`/`send_order`/`cancel_order`).
- The evidence packet the LLM sees is validated to contain no data timestamped after the evidence's own `as_of` (mirrors the Strategy Engine's `MarketDataWindow` look-ahead guard) — the LLM cannot be handed future information even accidentally.
- Adversarial prompt-injection tests (`tests/security/test_prompt_injection.py`) prove: injected instruction text embedded in evidence (fake news, fake strategy signals, malformed/conflicting/extreme evidence) round-trips as inert, properly-escaped JSON data rather than altering prompt structure; and a hypothetically "hijacked" model response (extra fields, absurd numeric targets) is still rejected by strict schema (`extra="forbid"`) and numeric-sanity validation regardless of what the prompt-level defense achieved — the backend never trusts prompt instructions alone.

Like §11a, this does not yet cover the future Execution Engine, Risk Engine, or exchange credential storage themselves (Phases 2, 5, 6) — only that the AI Advisory layer cannot reach them and carries no mechanism for a model output to smuggle a credential, order, or risk-limit override through. Extend `FORBIDDEN_MODULE_PREFIXES` in `app/ai_advisory/security_guard.py` as those phases are built, and keep this test suite as the standing regression guard for ADR-003/ADR-004.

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

## 12. Compliance Note

This platform executes financial trades. Depending on jurisdiction and deployment scale, regulatory obligations (KYC/AML, financial services licensing, tax reporting) may apply. This is a technical security document, not legal advice — a compliance review is recommended before enabling Live trading for any user beyond the platform operator, and should be tracked as an explicit task before Phase 12 exits "pending."
