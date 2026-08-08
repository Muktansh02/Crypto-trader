# DATABASE.md — Database Design

Status: **design only** — no database, migrations, or ORM models exist yet (Phase 1 onward in `ROADMAP.md`). This document defines the target schema so implementation is consistent with the architecture in `ARCHITECTURE.md`.

---

## 1. Engine Choice

PostgreSQL 16 with the TimescaleDB extension (see `DECISIONS.md` ADR-006). One physical database engine, two usage patterns:
- **Relational tables** (standard Postgres tables): users, accounts, strategies, orders, trades, positions, risk configs, decision audit log.
- **Hypertables** (TimescaleDB): OHLCV candles, raw ticks — partitioned by time for efficient range queries and retention policies.

Redis is used alongside Postgres for caching and background-job queueing, not as a system of record — anything Redis holds must be reconstructable from Postgres.

## 2. Naming Conventions

Per `CLAUDE.md` §5: tables `snake_case` plural; primary key `id` (UUID, generated server-side); foreign keys `<referenced_table_singular>_id`; timestamps `created_at`/`updated_at` (`timestamptz`, UTC). Money/quantity fields use `numeric` (never floating point) with explicit precision/scale per asset class.

## 3. Core Entities (Relational)

### `users`
Authentication identity. `id`, `email` (unique), `password_hash`, `mfa_enabled`, `mfa_secret_encrypted`, `created_at`, `updated_at`.

### `roles` / `user_roles`
RBAC. `roles`: `id`, `name` (`admin`/`trader`/`viewer`, extensible). `user_roles`: `user_id`, `role_id` — many-to-many.

### `accounts`
A tradeable account belonging to a user, scoped to one exchange. `id`, `user_id`, `exchange_name` (e.g. `coindcx`), `display_name`, `mode_default` (`demo`/`forward_test`/`live`), `created_at`.

### `exchange_credentials`
Encrypted API credentials per account. `id`, `account_id`, `exchange_name`, `api_key_encrypted`, `api_secret_encrypted`, `encryption_key_id` (envelope encryption reference), `created_at`, `rotated_at`. Never exposes plaintext via any API response — see `SECURITY.md`.

### `strategies`
Strategy definitions. `id`, `name`, `strategy_type` (maps to an `IStrategy` implementation), `owner_id` (user), `status` (`draft`/`backtesting`/`forward_testing`/`live_eligible`/`live`/`disabled`), `created_at`, `updated_at`.

**Implementation status:** not created — this table does not exist. `backend/app/strategies/base.py::StrategyConfig` is the in-memory shape this table (plus `strategy_configs` below) will eventually map to; see `docs/strategy-engine.md` §2/§7.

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

**Implementation status:** an in-memory shape of this table already exists and is exercised end-to-end (no DB) — `backend/app/ai_advisory/decision.py::LLMDecisionContext` (the audited envelope) and `backend/app/ai_advisory/audit.py::AuditTrail` (an append-only in-memory store enforcing the same "no update/delete" rule this table will need at the DB-permission level). Fields map closely but not 1:1 — `LLMDecisionContext` additionally carries `evidence_id`/`evidence_version`/`prompt_version`/`config_version` (task requirement "PROMPT VERSIONING"), `status` (`VALID`/`REJECTED_*`/`PROVIDER_ERROR`/`BUDGET_EXCEEDED`/`RATE_LIMITED`/`FALLBACK_NO_LLM`), and cost/token-estimate fields (`input_tokens`/`output_tokens`/`estimated_cost_usd`). A future `decision_outcomes` table (not yet designed here) would persist `backend/app/ai_advisory/audit.py::DecisionOutcome` — see `docs/llm-architecture.md` §13. Reconcile this schema with the as-built shape when Phase 1 DB migrations are added, rather than treating either as authoritative in isolation.

### `notifications`
Alert delivery log. `id`, `user_id`, `channel` (`email`/`webhook`/`push`), `event_type`, `payload` (`jsonb`), `status`, `created_at`, `delivered_at`.

### `audit_log` (general, non-trading)
Configuration and permission changes (risk limit edits, role changes, kill-switch toggles). `id`, `actor_user_id`, `action`, `target_type`, `target_id`, `before` (`jsonb`), `after` (`jsonb`), `created_at`.

## 4. Time-Series Entities (TimescaleDB Hypertables)

### `candles`
OHLCV data. Hypertable partitioned on `time`. Columns: `time`, `exchange_name`, `symbol`, `interval` (e.g. `1m`/`5m`/`1h`/`1d`), `open`, `high`, `low`, `close`, `volume`. Composite unique constraint on `(exchange_name, symbol, interval, time)`. Continuous aggregates roll `1m` candles up to larger intervals rather than re-ingesting.

### `ticks`
Raw trade/quote stream, used for high-fidelity backtesting and live pricing. Hypertable partitioned on `time`. Columns: `time`, `exchange_name`, `symbol`, `price`, `quantity`, `side`. Aggressive retention policy (e.g. 30–90 days) — long-term analysis relies on `candles`, not raw ticks.

Retention and compression policies (TimescaleDB native features) are configured per table in Phase 3 and documented here once finalized with concrete values.

## 5. Relationships (Summary)

```
users 1---* accounts 1---* exchange_credentials
users *---* roles (via user_roles)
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

## 7. Data Integrity Rules

- All monetary/quantity columns are `numeric` with asset-appropriate precision — never `float`/`double`.
- Foreign keys enforced at the DB level, not just application level.
- `decisions` and `audit_log` are append-only by convention now, enforced by DB permissions/triggers once implemented (Phase 5/10).
- Exchange credentials are always encrypted at the application layer before insertion — the database never stores plaintext secrets (`SECURITY.md`).

## 8. Status

No migrations exist yet. This document will be updated with the actual migration history and any deviations as Phases 1–13 implement the schema incrementally.
