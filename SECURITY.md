# SECURITY.md — Security Policy & Controls

This platform handles real financial credentials and, once Live Trading (`ROADMAP.md` Phase 12) is enabled, real funds. Security is not a late-stage add-on — every phase must satisfy the applicable controls below before it is considered complete.

Status: **Authentication, RBAC, and the Secure API Credential Vault are implemented** (`backend/app/core/security.py`, `backend/app/core/encryption.py`, `backend/app/services/auth_service.py`, `backend/app/services/vault_service.py`). Exchange integration (§5's "Exchange API calls (CoinDCX)" bullet), MFA enforcement, and the Phase 17 hardening/audit pass remain pending. See §13 for the current gap list.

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
- Exchange API credentials are stored **encrypted at rest** using envelope encryption: a fresh per-field AES-256-GCM data key (DEK) encrypts the secret, and the DEK itself is wrapped with a master key (KEK) resolved from the `VAULT_MASTER_KEY` environment variable (see `DEPLOYMENT.md`/`.env.example` — production wiring is via the platform secrets manager, never a plain env var baked into an image). Implemented in `backend/app/core/encryption.py` (`EnvelopeEncryptor`, `MasterKeyRegistry`); see `DATABASE.md` §3 `exchange_credentials` and `DECISIONS.md` ADR-011. Master-key rotation re-wraps DEKs (`EnvelopeEncryptor.rewrap`) without re-encrypting stored secrets.
- Secrets are never logged, never returned in API responses (even to their owner) — API responses expose only a non-sensitive masked preview (`masked_api_key`, computed once at write time so listing credentials never requires decrypting the vault) — and excluded from error messages/stack traces.

## 3. Authentication & Authorization

- Passwords hashed with **Argon2id** (`argon2-cffi`, `backend/app/core/security.py`), never reversible encryption. Enforced password policy (min length, character classes, common-password/email-substring rejection) in `backend/app/core/password_policy.py`.
- JWT access tokens (HS256, 15 min default) are short-lived and stateless, carrying the user's role names and flattened permission codes so RBAC checks don't need a DB round-trip per request. Refresh tokens are opaque random values, longer-lived (7 days, 30 with "remember me"), stored server-side only as a SHA-256 hash, and **rotated on every use** — reuse of an already-rotated token revokes the entire session family (theft/reuse detection). See `DECISIONS.md` ADR-010.
- `POST /api/v1/auth/logout` revokes one session; `POST /api/v1/auth/logout-everywhere` revokes every active session for the user.
- Failed-login brute-force protection: accounts lock for a configurable window (`ACCOUNT_LOCKOUT_MINUTES`, default 15) after `MAX_FAILED_LOGIN_ATTEMPTS` (default 5) consecutive failures. Login/register/password-reset-request endpoints are rate-limited per source IP (`backend/app/core/rate_limit.py`; in-memory by default, Redis-backed implementation included for multi-instance deployments via `RATE_LIMIT_BACKEND=redis`).
- MFA (TOTP) is **not yet implemented** — `users.mfa_enabled`/`mfa_secret_encrypted` columns exist as schema scaffolding only. It remains mandatory before Live trading per `RISK_ENGINE.md` §12/`ROADMAP.md` Phase 12, and must be built out before that phase, not assumed complete. See §13.
- RBAC is **permission-based**, not role-name-based: fine-grained `Permission` codes (`backend/app/domain/user.py`) are bundled into DB-editable `Role`s (`admin`/`trader`/`viewer`, seeded at startup by `backend/app/db/seed.py`), enforced via `require_permission(code)` FastAPI dependencies (`backend/app/api/deps.py`) — never a role-name string comparison. See `DECISIONS.md` ADR-009.
- Email verification and password-reset flows are implemented behind an `EmailSender` port (`backend/app/services/email_sender.py`) with a dev-only console adapter; real delivery (SMTP/SES) is a `ROADMAP.md` Phase 15 (Notifications) deliverable — the auth flows themselves do not block on it.

## 4. Input Validation & Injection Prevention

- All request bodies validated via Pydantic schemas at the API boundary — reject, don't sanitize-and-continue, on invalid input.
- Database access exclusively through SQLAlchemy's parameterized query interface — no raw string-interpolated SQL, ever.
- Any shell/subprocess invocation (should be rare/none in application code) must avoid string-interpolated commands; use argument lists, never `shell=True` with user-influenced input.

## 5. Network & Transport Security

- All external traffic over TLS (HTTPS/WSS) — no plaintext endpoints, including internal-facing ones once deployed beyond localhost.
- Exchange API calls (CoinDCX) validate TLS certificates; no disabling of certificate verification anywhere in the codebase, including tests (use mocked adapters instead). Not yet applicable — no exchange adapter exists until `ROADMAP.md` Phase 2.
- Rate limiting on public-facing endpoints (especially `/auth/*`) implemented — see §3. CSRF protection is deliberately not wired into the current bearer-token-only API; see `DECISIONS.md` ADR-012 for why, and `backend/app/core/csrf.py` for the reserved implementation.
- Security headers (`X-Content-Type-Options`, `X-Frame-Options`, `Content-Security-Policy`, `Referrer-Policy`, `Permissions-Policy`, HSTS in production) applied to every response via `backend/app/core/middleware.py`. Every request/response also carries an `X-Request-ID` correlation header, threaded through structured logs via `backend/app/core/logging.py`.
- CORS is explicit-allowlist (`CORS_ALLOWED_ORIGINS`), not wildcard, configured per environment.
- `/metrics` (Prometheus) and any internal admin surfaces are network-restricted, not exposed to the public internet. (`/metrics` itself is a Phase 16 deliverable, not yet implemented.)

## 6. Least Privilege

- Database roles scoped per service where practical (e.g., the market-data ingestion path does not need write access to `exchange_credentials`).
- Exchange API keys themselves should be created with the minimum CoinDCX permission scope the platform needs (e.g., trading enabled, withdrawal disabled) — documented as a setup requirement for users connecting an account.
- CI/CD service accounts and cloud IAM roles scoped to only what each pipeline stage needs.

## 7. Audit Logging

- Every trading-relevant action (order placement, risk limit change, kill-switch toggle, strategy enable/disable, credential add/remove, role change) is recorded in `audit_log` or the Decision Audit Log (`DATABASE.md` §3), including actor, timestamp, and before/after state where applicable.
- **Implemented for this phase's scope**: registration, login, failed-login/lockout, logout-everywhere, password change/reset, email verification, profile updates, and every credential vault mutation (create/rotate/revoke) and access (`backend/app/services/audit_service.py` for general events, `credential_audit_log` for vault-specific events via `backend/app/repositories/credential_repository.py`'s `CredentialAuditLogRepository`) are recorded with actor, request ID, and before/after state where applicable. Reviewable via `GET /api/v1/admin/audit-log` (requires `audit:read` permission).
- Audit logs are append-only at the application layer; production deployment should also restrict `UPDATE`/`DELETE` at the DB-permission level for these tables (Phase 5/18).

## 8. Dependency & Supply Chain Security

- Automated dependency vulnerability scanning in CI (`pip-audit`, `.github/workflows/backend-ci.yml`) starting Phase 1; currently advisory (non-blocking) until the finding baseline is reviewed — gating on critical findings is a Phase 17 hardening item.
- Secrets-scanning in CI is not yet configured — tracked in §13.
- Pin dependency versions (`backend/pyproject.toml` uses `>=,<` range pins); review and update deliberately, not via unreviewed auto-upgrades in production.

## 9. AI Advisory Layer (Claude) Specific Controls

- Prompts sent to the Claude API must not include user credentials, exchange API keys/secrets, or other user PII beyond what is strictly necessary for market-context analysis (`ARCHITECTURE.md` §9.4).
- Advisory responses are treated as untrusted input for control-flow purposes — the Advisory Layer can only contribute a bounded, weighted opinion into the Signal Aggregator; it cannot execute code, alter risk limits, or directly place orders (enforced structurally per `DECISIONS.md` ADR-003/ADR-004).
- API keys for the Claude API follow the same secrets-management rules as exchange credentials (§2).

## 10. Incident Response (Baseline)

- Any suspected credential compromise: rotate the affected credentials immediately (exchange API keys via CoinDCX account, platform JWT signing keys, DB credentials as needed), trip the manual kill switch if trading integrity is in question, and review the audit log for the affected window.
- A documented, tested incident-response runbook is a Phase 17/18 deliverable; this section will be expanded with concrete escalation steps and contacts at that point.

## 11. Responsible Disclosure

Until a dedicated security contact/process is established, security concerns about this project should be raised directly with the project owner rather than filed as public issues, given the financial nature of the platform. This section will be updated with a formal process before Live Trading (Phase 12) is enabled for any real account.

## 12. Compliance Note

This platform executes financial trades. Depending on jurisdiction and deployment scale, regulatory obligations (KYC/AML, financial services licensing, tax reporting) may apply. This is a technical security document, not legal advice — a compliance review is recommended before enabling Live trading for any user beyond the platform operator, and should be tracked as an explicit task before Phase 12 exits "pending."

## 13. Known Gaps (Tracked, Not Silent)

Honest accounting of what this phase's implementation does **not** yet cover, so nothing here is mistaken for "done":

- **MFA (TOTP) is not implemented.** Schema columns exist (`users.mfa_enabled`, `mfa_secret_encrypted`); enrollment/verification endpoints do not. Required before `ROADMAP.md` Phase 12 (Live Trading).
- **No bootstrap path for the first admin user.** `POST /api/v1/admin/users/{id}/roles` itself requires an existing admin (`admin:manage_roles`), so the very first admin must currently be granted via a direct DB operation or a one-off script — there is no seed-admin flow. Should be resolved before any non-development deployment (e.g., a `create-first-admin` CLI/migration gated by an environment flag, or a Phase-17 hardening task).
- **Secrets-scanning is not wired into CI.** Dependency scanning (`pip-audit`) runs advisory; secrets-scanning (e.g., gitleaks/truffleHog) does not run yet.
- **CSRF middleware exists but is unused** — correct for the current bearer-only API (`DECISIONS.md` ADR-012), but must be wired in before any cookie-based session flow ships.
- **Docker image build was not verified end-to-end in the development sandbox** used to produce this phase (network egress to the Docker Hub CDN was blocked); the `Dockerfile`/`docker-compose.yml` follow standard, reviewed patterns but should be built and smoke-tested in an environment with registry access before being relied on.
- **CoinDCX/exchange TLS validation, `/metrics`, and the Notifications email adapter** are out of scope for this phase by design (`ROADMAP.md` Phases 2, 16, 15 respectively) — listed here only so §5/§7/§8 above aren't misread as claiming they exist.
