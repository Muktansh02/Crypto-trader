# DATABASE.md — Database Design

Status: **Authentication, RBAC, Secure Credential Vault, and Settings tables are implemented** — `backend/app/db/models/`, migrated via Alembic (`backend/alembic/versions/`, initial revision `initial auth, user, vault, settings schema`). All other entities below (`accounts`, `strategies`, `orders`, `trades`, `positions`, `decisions`, `forecasts`, `advisory_opinions`, `notifications`, and the TimescaleDB hypertables in §4) remain design-only, pending their respective `ROADMAP.md` phases. §3 marks each entity's status explicitly.

---

## 1. Engine Choice

PostgreSQL 16 with the TimescaleDB extension (see `DECISIONS.md` ADR-006). One physical database engine, two usage patterns:
- **Relational tables** (standard Postgres tables): users, accounts, strategies, orders, trades, positions, risk configs, decision audit log.
- **Hypertables** (TimescaleDB): OHLCV candles, raw ticks — partitioned by time for efficient range queries and retention policies.

Redis is used alongside Postgres for caching and background-job queueing, not as a system of record — anything Redis holds must be reconstructable from Postgres.

## 2. Naming Conventions

Per `CLAUDE.md` §5: tables `snake_case` plural; primary key `id` (UUID, generated server-side); foreign keys `<referenced_table_singular>_id`; timestamps `created_at`/`updated_at` (`timestamptz`, UTC). Money/quantity fields use `numeric` (never floating point) with explicit precision/scale per asset class.

## 3. Core Entities (Relational)

### `users` — **Implemented**
Authentication identity. `id` (UUID), `email` (unique, case-normalized), `password_hash` (Argon2id, nullable for future OAuth-only accounts), `first_name`, `last_name`, `timezone`, `currency_preference`, `theme_preference`, `status` (`pending_verification`/`active`/`suspended`/`deactivated`), `email_verified_at`, `failed_login_attempts`, `locked_until`, `last_login_at`, `mfa_enabled`, `mfa_secret_encrypted` (schema only — MFA flows not yet implemented, see `SECURITY.md` §13), `deleted_at` (soft delete), `created_at`, `updated_at`. Model: `backend/app/db/models/user.py`.

### `roles` / `permissions` / `role_permissions` / `user_roles` — **Implemented**
RBAC (`DECISIONS.md` ADR-009). `roles`: `id`, `name` (`admin`/`trader`/`viewer`, extensible — DB-editable, not hardcoded). `permissions`: `id`, `code` (unique, e.g. `credentials:write_self`). `role_permissions`: `role_id`, `permission_id` — many-to-many, defines what each role grants. `user_roles`: `user_id`, `role_id` — many-to-many, defines what each user has. Seeded idempotently at startup from `app/domain/user.DEFAULT_ROLE_PERMISSIONS` by `app/db/seed.py`, editable afterwards via the Admin API. Model: `backend/app/db/models/user.py`.

### `oauth_accounts` — **Implemented (schema only, no OAuth flow yet)**
`id`, `user_id`, `provider`, `provider_user_id`, unique on `(provider, provider_user_id)`. Reserved for a future OAuth login phase; see `DECISIONS.md` ADR-013. Model: `backend/app/db/models/user.py`.

### `refresh_tokens` — **Implemented**
Server-tracked login sessions backing refresh-token rotation, "remember me", logout, and logout-everywhere (`DECISIONS.md` ADR-010). `id`, `user_id`, `token_hash` (SHA-256 of the opaque token — plaintext token never stored), `family_id` (all tokens descended from one login share a family; reuse of a revoked token revokes the whole family), `device_info`, `ip_address`, `user_agent`, `remember_me`, `expires_at`, `revoked_at`, `replaced_by_id` (self-FK, links a token to its rotation successor). Model: `backend/app/db/models/token.py`.

### `email_verification_tokens` / `password_reset_tokens` — **Implemented**
`id`, `user_id`, `token_hash` (SHA-256 of a signed JWT — see `backend/app/core/security.py`), `expires_at`, `used_at`. One-time-use, invalidated on issuance of a new token for the same user. Model: `backend/app/db/models/token.py`.

### `user_settings` — **Implemented**
Centralized settings, one row per user. `id`, `user_id` (unique), `notification_preferences`, `dashboard_preferences`, `trading_settings`, `risk_settings`, `ai_preferences` (future AI/advisory tuning), `forecasting_settings` (future) — all `jsonb`, default `{}`, validated at the API boundary by Pydantic schemas rather than a DB-level JSON schema. Model: `backend/app/db/models/settings.py`.

### `audit_log` (general, non-trading) — **Implemented**
See full definition further down this section (moved there to avoid duplicate entries — implementation matches the design below).

### `accounts` — design only (Phase 2)
A tradeable account belonging to a user, scoped to one exchange. `id`, `user_id`, `exchange_name` (e.g. `coindcx`), `display_name`, `mode_default` (`demo`/`forward_test`/`live`), `created_at`. **Not yet implemented** — this phase's `exchange_credentials` (below) is scoped directly to `user_id` rather than `account_id` because `accounts` doesn't exist yet. When Phase 2 introduces `accounts`, `exchange_credentials.user_id` will need an additive migration path to `account_id` (or `accounts` becomes a thin wrapper and both columns coexist) — tracked as a Phase 2 decision, not resolved here.

### `exchange_credentials` — **Implemented (see note above on `account_id`)**
Encrypted API credentials, versioned per rotation (`DECISIONS.md` ADR-011). `id`, `user_id` (see note above — designed as `account_id` in the original plan, implemented against `user_id` since `accounts` doesn't exist yet), `exchange_name` (plain string, not a DB enum — see `app/domain/credential.SupportedExchange`; adding an exchange never requires a migration), `label` (default `"default"`, supports multiple credential sets per exchange), `api_key_ciphertext`, `api_secret_ciphertext`, `api_passphrase_ciphertext` (nullable — some exchanges require a passphrase), `masked_api_key` (non-sensitive preview, computed once at write time), `version` (increments on rotation), `status` (`active`/`rotated`/`revoked`), `is_active`, `rotated_at`, `last_validated_at`, `last_validation_ok`, `superseded_by_id` (self-FK to the row that replaced this one on rotation). A partial unique index enforces at most one *active* credential per `(user_id, exchange_name, label)` while allowing rotated/revoked history rows to coexist. Never exposes plaintext or ciphertext via any API response — see `SECURITY.md`. Model: `backend/app/db/models/credential.py`.

### `credential_audit_log` — **Implemented**
Dedicated audit trail for the vault, separate from the general `audit_log` so credential access/rotation history stays queryable per-credential without scanning the general log. `id`, `credential_id`, `actor_user_id`, `action` (`created`/`rotated`/`revoked`/`accessed`/`validated`/`validation_failed`), `ip_address`, `metadata_json`, `created_at`. Model: `backend/app/db/models/credential.py`.

### `strategies`
Strategy definitions. `id`, `name`, `strategy_type` (maps to an `IStrategy` implementation), `owner_id` (user), `status` (`draft`/`backtesting`/`forward_testing`/`live_eligible`/`live`/`disabled`), `created_at`, `updated_at`.

### `strategy_configs`
Versioned parameter sets for a strategy (so parameters can change without losing history). `id`, `strategy_id`, `version`, `parameters` (`jsonb`), `advisory_enabled`, `advisory_weight`, `created_at`, `is_active`.

### `risk_profiles`
Per strategy + mode risk configuration (`RISK_ENGINE.md`). `id`, `strategy_id`, `mode` (`demo`/`forward_test`/`live`), `max_position_pct`, `max_asset_exposure_pct`, `max_strategy_exposure_pct`, `max_portfolio_exposure_pct`, `max_daily_loss_pct`, `max_drawdown_pct`, `default_stop_loss_pct`, `created_at`, `updated_at`.

### `orders`
Every order the platform has submitted (simulated or real). `id`, `account_id`, `strategy_id`, `mode`, `exchange_order_id` (nullable for simulated), `client_order_id` (idempotency key), `symbol`, `side`, `order_type`, `quantity`, `price`, `status`, `submitted_at`, `filled_at`, `cancelled_at`.

### `trades` (fills)
Individual fill events against an order (supports partial fills). `id`, `order_id`, `quantity`, `price`, `fee`, `executed_at`.

### `positions`
Current and historical position state per account+symbol. `id`, `account_id`, `symbol`, `quantity`, `average_entry_price`, `unrealized_pnl`, `realized_pnl`, `opened_at`, `closed_at` (nullable while open).

### `decisions` (Decision Audit Log)
Immutable, append-only record of every `TradeDecision` produced by the pipeline, whether or not it resulted in an order (`ARCHITECTURE.md` §9.5). `id`, `strategy_id`, `mode`, `symbol`, `timestamp`, `aggregated_action`, `aggregated_confidence`, `contributing_signals` (`jsonb` — strategy signals, forecast, advisory opinion, each with source + verdict), `risk_evaluation` (`jsonb` — rule-by-rule outcome), `resulting_order_id` (nullable), `created_at`. No updates or deletes permitted at the application layer — enforced via a DB-level rule/trigger once implemented.

### `forecasts`
Persisted forecasting-model outputs for audit/backtesting reproducibility. `id`, `model_name`, `model_version`, `symbol`, `horizon`, `predicted_at`, `forecast_value`, `confidence_interval`, `created_at`.

### `advisory_opinions`
Persisted Claude advisory responses (`ARCHITECTURE.md` §9.4). `id`, `strategy_id`, `symbol`, `prompt_hash`, `prompt_text`, `response_stance`, `response_confidence`, `response_rationale`, `model_version`, `requested_at`, `latency_ms`.

### `notifications`
Alert delivery log. `id`, `user_id`, `channel` (`email`/`webhook`/`push`), `event_type`, `payload` (`jsonb`), `status`, `created_at`, `delivered_at`.

### `audit_log` (general, non-trading) — **Implemented**
Configuration, permission, and account lifecycle changes (role changes, credential status changes handled separately in `credential_audit_log` above; this table currently records registration, login, lockout, logout-everywhere, password change/reset, email verification, profile updates, and admin actions). `id`, `actor_user_id`, `action`, `target_type`, `target_id`, `before` (`jsonb`), `after` (`jsonb`), `ip_address`, `request_id` (correlates to `X-Request-ID`, see `SECURITY.md` §5), `created_at`. Trading-specific events (risk limit edits, kill-switch toggles) will be added when those features exist (Phase 5+). Model: `backend/app/db/models/audit.py`.

## 4. Time-Series Entities (TimescaleDB Hypertables)

### `candles`
OHLCV data. Hypertable partitioned on `time`. Columns: `time`, `exchange_name`, `symbol`, `interval` (e.g. `1m`/`5m`/`1h`/`1d`), `open`, `high`, `low`, `close`, `volume`. Composite unique constraint on `(exchange_name, symbol, interval, time)`. Continuous aggregates roll `1m` candles up to larger intervals rather than re-ingesting.

### `ticks`
Raw trade/quote stream, used for high-fidelity backtesting and live pricing. Hypertable partitioned on `time`. Columns: `time`, `exchange_name`, `symbol`, `price`, `quantity`, `side`. Aggressive retention policy (e.g. 30–90 days) — long-term analysis relies on `candles`, not raw ticks.

Retention and compression policies (TimescaleDB native features) are configured per table in Phase 3 and documented here once finalized with concrete values.

## 5. Relationships (Summary)

```
users 1---* exchange_credentials            [implemented; see §3 note on account_id vs user_id]
users 1---* credential_audit_log (via exchange_credentials)
users *---* roles (via user_roles)          [implemented]
roles *---* permissions (via role_permissions)  [implemented]
users 1---1 user_settings                   [implemented]
users 1---* refresh_tokens                  [implemented]
users 1---* email_verification_tokens       [implemented]
users 1---* password_reset_tokens           [implemented]
users 1---* oauth_accounts                  [implemented, unused until OAuth phase]
users 1---* audit_log (as actor)            [implemented]
--- design only, pending later phases ---
users 1---* accounts 1---* exchange_credentials  [superseded by the user_id-scoped design above until Phase 2]
users 1---* strategies 1---* strategy_configs
strategies 1---* risk_profiles (one per mode)
strategies 1---* decisions
accounts 1---* orders 1---* trades
accounts 1---* positions
decisions *---1 orders (nullable — a decision may not result in an order)
strategies 1---* forecasts (via symbol/time correlation, not a hard FK)
strategies 1---* advisory_opinions
```

## 6. Migrations

Alembic manages schema migrations; no manual schema edits against any environment. Every schema change ships as a migration file committed alongside the code change that needs it, per `CONTRIBUTING.md`. Destructive migrations (drops, type-narrowing) require an explicit backward-compatible rollout plan (add-then-backfill-then-drop across separate deploys) once the platform has real data.

**Implemented:** `backend/alembic/` is configured (`env.py` loads `DATABASE_URL` from `app.core.config`, autogenerate enabled against `Base.metadata`). One migration exists, generated from and verified against the models in `backend/app/db/models/` (`alembic check` reports no drift). Run `alembic upgrade head` from `backend/` with `DATABASE_URL` set; the dev `docker-compose.yml` runs it automatically on container start.

## 7. Data Integrity Rules

- All monetary/quantity columns are `numeric` with asset-appropriate precision — never `float`/`double`. Not yet exercised (no monetary columns exist in this phase's tables).
- Foreign keys enforced at the DB level, not just application level (all FKs above use explicit `ondelete` behavior — `CASCADE` for owned child rows, `SET NULL` for audit/history references that must survive their parent's deletion).
- `audit_log` and `credential_audit_log` are append-only by application convention now (no `UPDATE`/`DELETE` call sites exist in the repository layer for either); DB-permission-level enforcement remains a Phase 5/18 hardening item, same as `decisions` once it exists.
- Exchange credentials are always encrypted at the application layer before insertion (`VaultService`, never the repository or API layer) — the database never stores plaintext secrets (`SECURITY.md`, `DECISIONS.md` ADR-011).
- Credential uniqueness ("at most one active credential per user/exchange/label") is enforced by a **partial unique index** (`WHERE is_active`), not a plain unique constraint — this is what allows rotation to keep superseded rows for audit history without violating uniqueness. Enforced at the DB level in both PostgreSQL (`postgresql_where`) and SQLite (`sqlite_where`, used by the test suite) via the same `Index` definition.
- Users are soft-deleted (`deleted_at`), never hard-deleted, so `DELETE /api/v1/users/me` preserves referential integrity for existing credentials/audit history while excluding the user from lookups (`UserRepository` filters `deleted_at IS NULL` by default).

## 8. Status

`users`, `roles`, `permissions`, `role_permissions`, `user_roles`, `oauth_accounts`, `refresh_tokens`, `email_verification_tokens`, `password_reset_tokens`, `user_settings`, `exchange_credentials`, `credential_audit_log`, and `audit_log` exist, are migrated, and are exercised by the integration test suite (`backend/tests/integration/`) against a real PostgreSQL instance. Everything else in this document — `accounts`, `strategies`/`strategy_configs`, `risk_profiles`, `orders`/`trades`/`positions`, `decisions`, `forecasts`, `advisory_opinions`, `notifications`, and the TimescaleDB hypertables (§4) — remains design-only pending `ROADMAP.md` Phases 2–15.
