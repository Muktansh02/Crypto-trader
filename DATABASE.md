# DATABASE.md — Database Design

Status: **implemented** (Phase 2 — Core Domain & Database). Schema, SQLAlchemy models, Alembic migrations, repositories, and tests exist under `backend/`. No CoinDCX integration, trading logic, or AI advisory logic exists yet — this phase is domain modeling and persistence only, per `CLAUDE.md` and `ROADMAP.md`.

---

## 1. Engine Choice

PostgreSQL 16, one physical database, two usage patterns:
- **Relational tables** (standard Postgres tables): users, accounts, strategies, orders, trades, positions, risk configs, and 25 other entities — see §3.
- **Partitioned tables**: `candles` and `order_book_snapshots`, partitioned by `time` (RANGE partitioning) — see §4.

**TimescaleDB status:** ADR-006 (`DECISIONS.md`) named TimescaleDB as the target extension for hypertables. It is **not installed** in this environment (self-hosted PostgreSQL 16 without the extension). Rather than block Phase 2 on infrastructure provisioning, `candles`/`order_book_snapshots` are implemented as native PostgreSQL **declarative RANGE partitions** on `time` (see ADR-011 in `DECISIONS.md`). This gives the same query-pruning and retention-drop benefits as a hypertable, with one difference: partitions are provisioned explicitly (a migration today, an operational job in Phase 3) rather than automatically. When TimescaleDB becomes available, `SELECT create_hypertable('candles', 'time', migrate_data => true)` converts this same table in place — no application code change required, because all reads/writes go through `CandleRepository`/`OrderBookSnapshotRepository`, never raw partition names.

Redis is specified (ADR-006) for caching/queueing in later phases — not used by this phase, since no caching or background jobs exist yet.

## 2. Naming Conventions

Per `CLAUDE.md` §5, enforced consistently across all 35 tables:
- **Tables:** `snake_case`, plural (`orders`, `risk_profiles`).
- **Primary key:** `id`, `UUID`, server-generated via `gen_random_uuid()` (built into PostgreSQL 13+, no extension required).
  - **Documented exceptions:** `user_roles` (pure M2M association — composite PK `(user_id, role_id)` is the correct relational shape, a surrogate key would be redundant) and `candles`/`order_book_snapshots` (partitioned tables — PostgreSQL requires the partition column in every unique/primary key, so the natural composite key `(market_id, interval, time)` / `(market_id, time, sequence)` already uniquely identifies a row).
- **Foreign keys:** `<referenced_table_singular>_id` (`user_id`, `strategy_id`, `market_id`).
- **Timestamps:** `created_at` / `updated_at`, always `timestamptz`, UTC, server-managed (`DEFAULT now()`, `ON UPDATE` trigger-equivalent via SQLAlchemy `onupdate`). Append-only tables (`audit_logs`, `execution_logs`, `performance_metrics`, `favorites`, `watchlist_items`) use `created_at` only — no `updated_at`, because a row is never mutated in place.
- **Money/quantity columns:** `numeric(28, 10)` — never `float`/`double` (`DATABASE.md` §7, `SECURITY.md` §4). Percent fields use `numeric(5, 2)` (0–100.00).
- **Enums:** two deliberately different representations (see ADR-013 in `DECISIONS.md`):
  - **Native PostgreSQL `ENUM`** for sets fixed by architecture/ADR (`trading_mode`, `order_status`, `wallet_type`, …) — DB-level validation, smaller storage, but a new value requires a migration (`ALTER TYPE ... ADD VALUE`).
  - **Plain indexed `varchar`** for operationally extensible sets (`exchange_name`, `roles.name`, `risk_rules.rule_type`, `market_alerts.condition_type`, `candles.interval`) — a new value is a data change, not a schema migration, because the architecture explicitly expects these to grow (multi-exchange support, new risk rules, new alert types).
  - **Bug fixed during this phase:** SQLAlchemy's default `Enum` type stores the Python member *name* (`'DEMO'`), not `.value` (`'demo'`) — silently incompatible with every `server_default` and plain string comparison in this codebase. Fixed once, centrally, via `values_callable` in `Base.type_annotation_map` (`app/db/models/base.py`) rather than per-column — see the regression test `test_native_enum_types_use_lowercase_values` in `tests/integration/test_migrations.py`.

## 3. Entities

35 tables, organized by bounded context. Each entry: purpose, key columns, constraints, and why. Full column lists are in the SQLAlchemy models (`backend/app/db/models/`) — this section documents *design intent*, not a column-by-column reference that will drift from the code.

### 3.1 Identity & Access (`app/db/models/identity.py`)

| Table | Purpose |
|---|---|
| `users` | Authentication identity. `email` unique + `CHECK` (coarse format guard), `password_hash` (Argon2, never reversible — `app/core/security.hash_password`), `mfa_enabled`/`mfa_secret_encrypted`, `is_active`. |
| `roles` | RBAC roles. Plain `varchar` `name` (not an enum — see §2), seeded `admin`/`trader`/`viewer` via migration `3258f1e795b2`. |
| `user_roles` | `users` ↔ `roles` many-to-many. Composite PK, `ON DELETE CASCADE` both directions. |
| `dashboard_preferences` | One-to-one per user: `theme`, `timezone`, `layout`/`widgets` (`jsonb`). `ON DELETE CASCADE` from `users`. |

### 3.2 Exchange Accounts & Credentials (`exchange.py`)

| Table | Purpose |
|---|---|
| `exchange_accounts` | A tradeable account belonging to a user, scoped to one exchange (`exchange_name` is `varchar`, multi-exchange-ready per ADR-005). `user_id` FK has **no cascade** — a user with linked accounts cannot be hard-deleted (must be deactivated), since accounts anchor financial history. |
| `api_credentials` | Encrypted exchange API credentials, one-to-one with `exchange_accounts` (`ON DELETE CASCADE` — credentials have no meaning without their account). `api_key_encrypted`/`api_secret_encrypted`/`passphrase_encrypted` are ciphertext from `app.core.security.CredentialCipher` (Fernet/AES). **The database never stores plaintext** (`SECURITY.md` §2) — enforced at the application layer, verified by `test_create_account_and_encrypted_credential`. |

### 3.3 Wallets & Portfolio (`wallet.py`, `portfolio.py`)

| Table | Purpose |
|---|---|
| `wallets` | **Demo Wallet and Live Wallet, unified.** `wallet_type` (`demo`/`live`) distinguishes them on one physical table rather than two — see ADR-010. Balances per `(exchange_account, wallet_type, currency)`, `available_balance`/`locked_balance` both `CHECK >= 0`. |
| `portfolios` | Account-level rollup per `(exchange_account, mode)` — `mode` is the 3-value `trading_mode` (demo/forward_test/live), a broader set than `wallet_type` because Forward-Test has its own portfolio view even though it shares the demo wallet's capital (ARCHITECTURE.md §13). |
| `portfolio_assets` | Per-coin holdings within a portfolio. `unique(portfolio_id, coin_id)`, `quantity CHECK >= 0`. |

### 3.4 Market Reference Data (`market.py`, `market_data.py`)

| Table | Purpose |
|---|---|
| `coins` | Asset reference data (BTC, ETH, USDT, …), exchange-independent. `symbol` unique. |
| `markets` | A tradeable pair on a specific exchange (`unique(exchange_name, symbol)`), FKs to `coins` for base/quote, precision and min/max order size fields the Risk Engine and Execution Engine will read in later phases. |
| `candles` | OHLCV, **partitioned by `time`** (§4). Composite PK `(market_id, interval, time)`. `interval CHECK IN ('1m','5m','15m','30m','1h','4h','1d','1w')`, plus `high >= low/open/close` and `low <= open/close` CHECKs — a malformed candle cannot be inserted. |
| `order_book_snapshots` | Point-in-time depth snapshot, **partitioned by `time`**. PK `(market_id, time, sequence)`, `bids`/`asks` as `jsonb`. |

### 3.5 Trading Ledger (`trading.py`)

| Table | Purpose |
|---|---|
| `orders` | Every order the platform has submitted (simulated or real). `client_order_id` is the OMS idempotency key (`ARCHITECTURE.md` §11), unique. `filled_quantity CHECK <= quantity`. `strategy_id`/`trading_session_id` nullable (manual orders have neither). |
| `trades` | Individual fills against an order (partial fills supported). `ON DELETE CASCADE` from `orders` — a fill has no meaning without its parent order. |
| `positions` | Current/historical position per `(exchange_account, market)`. `CHECK (status = 'closed') = (closed_at IS NOT NULL)` — the status and the timestamp can never disagree. |

### 3.6 Strategy & Risk (`strategy.py`, `risk.py`)

| Table | Purpose |
|---|---|
| `strategies` | Strategy definitions, `unique(owner_id, name)`, `status` lifecycle enum (`draft → backtesting → forward_testing → live_eligible → live`/`disabled`). |
| `strategy_parameters` | **Normalized, not a single `jsonb` blob** — one row per parameter, versioned (`unique(strategy_id, version, param_key)`), so individual parameters are queryable/indexable and per-parameter history survives across versions (ADR-012). |
| `risk_profiles` | Aggregate limits per `(strategy, mode)` — every `*_pct` field `CHECK` bounded `(0, 100]`, matching `RISK_ENGINE.md` §2-§4 exactly. |
| `risk_rules` | Individual toggleable rules under a profile. `rule_type` is `varchar` (extensible — new rule types are data, not migrations), `action CHECK IN ('veto','downsize','alert')` mirrors the Risk Engine's one-directional authority (`ARCHITECTURE.md` §1.2, `DECISIONS.md` ADR-004: the engine can only veto/shrink, never upgrade). |

### 3.7 Forecasting & AI Advisory (`ai.py`)

| Table | Purpose |
|---|---|
| `forecast_results` | Quantitative model output (`ARCHITECTURE.md` §8) — `model_name`/`model_version` for reproducibility, `confidence_score CHECK` in `[0,1]`. |
| `ai_analyses` | Persisted Claude `AdvisoryOpinion` (`ARCHITECTURE.md` §9.4). `prompt_hash` indexed for cache lookups (avoid redundant Claude calls). `response_confidence CHECK` in `[0,1]`. Prompts/rationale retained for audit per `SECURITY.md` §9 (PII/secret exclusion is enforced by the calling service, not this table). |

### 3.8 Notifications, Sessions, Logs, Audit (`notification.py`, `session.py`, `audit.py`)

| Table | Purpose |
|---|---|
| `notifications` | Alert delivery log. `channel` (email/webhook/push/in_app), `status` lifecycle (pending → sent/delivered/failed). |
| `trading_sessions` | One run of a strategy against an account in a mode — parent context for `orders`/`execution_logs`/`performance_metrics`. |
| `execution_logs` | **Append-only** (`CreatedAtMixin`, no `updated_at`). Granular OMS log — submission attempts, retries, reconciliation events (`ARCHITECTURE.md` §11). Distinct from `audit_logs`, which is non-trading admin activity. |
| `audit_logs` | **Append-only.** Config/permission changes: risk limit edits, role changes, kill-switch toggles, credential add/remove (`SECURITY.md` §7). `before`/`after` as `jsonb` for diffing. |

### 3.9 System Configuration (`system.py`)

| Table | Purpose |
|---|---|
| `system_settings` | Key/value global config (`jsonb` value), `is_secret` flag so a future admin UI knows to mask it. |
| `feature_flags` | `is_enabled` + `rollout_pct CHECK` in `[0,100]` for staged rollouts. |

### 3.10 Analytics & Testing (`analytics.py`)

| Table | Purpose |
|---|---|
| `test_runs` | **Backtests and Forward Tests, unified** — `run_type` (`backtest`/`forward_test`) distinguishes them on one physical table, matching ADR-002's "same pipeline, different execution target" philosophy (ADR-009). Backtests require a `data_start_at`/`data_end_at` window (enforced by `TestRunCreate` in the Pydantic schema, not a DB CHECK — see §7). |
| `performance_metrics` | Shared across a live `trading_session` or a `test_run` — `CHECK num_nonnulls(trading_session_id, test_run_id) = 1` (exactly one, enforced at the DB level) so a strategy's paper and live performance are computed by the same code path and directly comparable (`ARCHITECTURE.md` §15). |

### 3.11 Journal, Watchlists, Alerts (`journal.py`, `watchlist.py`)

| Table | Purpose |
|---|---|
| `trade_journal_entries` | User's manual notes on a trade/order — `tags` (`text[]`), `sentiment CHECK IN ('positive','neutral','negative')`. |
| `watchlists` | Named, user-curated market lists (`unique(user_id, name)`) — distinct from `favorites` (see below). |
| `watchlist_items` | `watchlists` ↔ `markets` junction with `sort_order`. |
| `favorites` | A single unnamed "pinned" set per user+market (`unique(user_id, market_id)`) — simpler than a named watchlist, for the common "just star it" case. |
| `market_alerts` | User-defined price/volume conditions. `condition_type` is `varchar` (extensible, same reasoning as `risk_rules.rule_type`). |

## 4. Partitioning Strategy (`candles`, `order_book_snapshots`)

Both tables are declared `postgresql_partition_by="RANGE (time)"` in SQLAlchemy and partitioned monthly by an Alembic migration (`4ded01b6751b`):
- One partition per calendar month, `[start, start + 1 month)`, covering 3 months back to 12 months forward from the migration's run date.
- A `<table>_default` partition catches any row outside that window (a Phase-3 job provisioning next month's partition ahead of time is expected, but a missing partition must never turn into a hard insert failure).
- Naming: `candles_2026_08`, `order_book_snapshots_2026_08`, etc.

**Operational note (tracked for Phase 3):** provisioning future partitions on an ongoing basis (a scheduled job creating next month's partition, and dropping/archiving partitions past the retention window — `ticks`-equivalent aggressive retention is specified in `ARCHITECTURE.md` §6) is *not* implemented in this phase; only the initial window is. This is a deliberate scope boundary, not an oversight — Phase 2 is schema and persistence, not market-data ingestion.

## 5. ER Diagram

```mermaid
erDiagram
    USERS ||--o{ USER_ROLES : has
    ROLES ||--o{ USER_ROLES : "granted via"
    USERS ||--o| DASHBOARD_PREFERENCES : has
    USERS ||--o{ EXCHANGE_ACCOUNTS : owns
    USERS ||--o{ STRATEGIES : owns
    USERS ||--o{ NOTIFICATIONS : receives
    USERS ||--o{ TRADE_JOURNAL_ENTRIES : writes
    USERS ||--o{ WATCHLISTS : curates
    USERS ||--o{ FAVORITES : pins
    USERS ||--o{ MARKET_ALERTS : configures
    USERS ||--o{ AUDIT_LOGS : "acts as"

    EXCHANGE_ACCOUNTS ||--o| API_CREDENTIALS : has
    EXCHANGE_ACCOUNTS ||--o{ WALLETS : holds
    EXCHANGE_ACCOUNTS ||--o{ PORTFOLIOS : has
    EXCHANGE_ACCOUNTS ||--o{ ORDERS : places
    EXCHANGE_ACCOUNTS ||--o{ POSITIONS : holds
    EXCHANGE_ACCOUNTS ||--o{ TRADING_SESSIONS : runs

    PORTFOLIOS ||--o{ PORTFOLIO_ASSETS : contains
    COINS ||--o{ PORTFOLIO_ASSETS : "valued as"
    COINS ||--o{ MARKETS : "base/quote of"

    MARKETS ||--o{ CANDLES : "priced in"
    MARKETS ||--o{ ORDER_BOOK_SNAPSHOTS : "depth of"
    MARKETS ||--o{ ORDERS : "traded on"
    MARKETS ||--o{ POSITIONS : "held on"
    MARKETS ||--o{ FORECAST_RESULTS : "forecast for"
    MARKETS ||--o{ AI_ANALYSES : "analyzed for"
    MARKETS ||--o{ WATCHLIST_ITEMS : "listed in"
    MARKETS ||--o{ FAVORITES : "favorited as"
    MARKETS ||--o{ MARKET_ALERTS : "alerted on"
    MARKETS ||--o{ TEST_RUNS : "tested against"

    STRATEGIES ||--o{ STRATEGY_PARAMETERS : configures
    STRATEGIES ||--o{ RISK_PROFILES : bounded_by
    STRATEGIES ||--o{ ORDERS : generates
    STRATEGIES ||--o{ POSITIONS : generates
    STRATEGIES ||--o{ TRADING_SESSIONS : "runs as"
    STRATEGIES ||--o{ AI_ANALYSES : "advised for"
    STRATEGIES ||--o{ TEST_RUNS : "tested as"

    RISK_PROFILES ||--o{ RISK_RULES : enforces

    ORDERS ||--o{ TRADES : fills
    ORDERS ||--o{ EXECUTION_LOGS : logs
    ORDERS ||--o{ TRADE_JOURNAL_ENTRIES : annotated_by

    TRADING_SESSIONS ||--o{ ORDERS : contains
    TRADING_SESSIONS ||--o{ EXECUTION_LOGS : logs
    TRADING_SESSIONS ||--o{ PERFORMANCE_METRICS : measured_by

    TEST_RUNS ||--o{ PERFORMANCE_METRICS : measured_by

    WATCHLISTS ||--o{ WATCHLIST_ITEMS : contains

    USERS {
        uuid id PK
        varchar email UK
        varchar password_hash
        bool is_active
        bool mfa_enabled
    }
    EXCHANGE_ACCOUNTS {
        uuid id PK
        uuid user_id FK
        varchar exchange_name
        varchar default_mode
    }
    WALLETS {
        uuid id PK
        uuid exchange_account_id FK
        varchar wallet_type
        varchar currency
        numeric available_balance
    }
    PORTFOLIOS {
        uuid id PK
        uuid exchange_account_id FK
        varchar mode
        numeric total_equity
    }
    MARKETS {
        uuid id PK
        varchar exchange_name
        varchar symbol
        uuid base_coin_id FK
        uuid quote_coin_id FK
    }
    CANDLES {
        uuid market_id PK,FK
        varchar interval PK
        timestamptz time PK
        numeric open
        numeric high
        numeric low
        numeric close
    }
    ORDERS {
        uuid id PK
        uuid exchange_account_id FK
        uuid strategy_id FK
        uuid market_id FK
        varchar client_order_id UK
        varchar status
    }
    TRADES {
        uuid id PK
        uuid order_id FK
        numeric quantity
        numeric price
    }
    POSITIONS {
        uuid id PK
        uuid exchange_account_id FK
        uuid market_id FK
        uuid strategy_id FK
        varchar status
    }
    STRATEGIES {
        uuid id PK
        uuid owner_id FK
        varchar name
        varchar status
    }
    RISK_PROFILES {
        uuid id PK
        uuid strategy_id FK
        varchar mode
        numeric max_daily_loss_pct
    }
    RISK_RULES {
        uuid id PK
        uuid risk_profile_id FK
        varchar rule_type
        varchar action
    }
    TEST_RUNS {
        uuid id PK
        uuid strategy_id FK
        varchar run_type
        varchar status
    }
    PERFORMANCE_METRICS {
        uuid id PK
        uuid trading_session_id FK
        uuid test_run_id FK
        numeric sharpe_ratio
    }
```

*(Reference/junction tables with no further children — `roles`, `user_roles`, `coins`, `dashboard_preferences`, `api_credentials`, `portfolio_assets`, `order_book_snapshots`, `strategy_parameters`, `forecast_results`, `ai_analyses`, `notifications`, `execution_logs`, `audit_logs`, `system_settings`, `feature_flags`, `trade_journal_entries`, `watchlist_items`, `favorites`, `market_alerts` — are described in §3 and omitted from the entity-attribute boxes above only to keep the diagram legible; every relationship they participate in is drawn.)*

## 6. Relationships (Full List)

| Relationship | Cardinality | On Delete | Why |
|---|---|---|---|
| `users` → `user_roles` → `roles` | M:N | CASCADE both sides | RBAC assignment is disposable metadata. |
| `users` → `dashboard_preferences` | 1:1 | CASCADE | Pure UI preference, meaningless without the user. |
| `users` → `exchange_accounts` | 1:N | **no cascade** (RESTRICT by omission) | Accounts anchor financial/audit history — a user with accounts must be deactivated (`is_active = false`), not deleted. Verified by `test_cannot_delete_user_with_exchange_account`. |
| `users` → `strategies` | 1:N | no cascade | Same reasoning — strategies have trading history attached. |
| `users` → `notifications`, `trade_journal_entries`, `watchlists`, `favorites`, `market_alerts` | 1:N | CASCADE | Personal artifacts, not financial records. |
| `exchange_accounts` → `api_credentials` | 1:1 | CASCADE | Credentials have no meaning without their account. |
| `exchange_accounts` → `wallets` | 1:N | CASCADE | Balances are owned entirely by the account. |
| `exchange_accounts` → `portfolios`, `orders`, `positions`, `trading_sessions` | 1:N | no cascade | Financial/audit records — never silently deleted. |
| `portfolios` → `portfolio_assets` | 1:N | CASCADE | Asset rows have no independent meaning. |
| `coins` → `markets` (base, quote) | 1:N (×2 FKs) | no cascade | Reference data; a coin used by a market cannot vanish underneath it. |
| `markets` → `candles`, `order_book_snapshots`, `orders`, `positions`, `forecast_results`, `ai_analyses`, `watchlist_items`, `favorites`, `market_alerts`, `test_runs` | 1:N | no cascade | Market reference data is long-lived; nothing cascades from it. |
| `strategies` → `strategy_parameters`, `risk_profiles` | 1:N | CASCADE | Config owned entirely by the strategy. |
| `strategies` → `orders`, `positions`, `trading_sessions`, `ai_analyses`, `test_runs` | 1:N, nullable FK | no cascade | A strategy can be referenced by trading history without owning it exclusively (manual orders have `strategy_id IS NULL`). |
| `risk_profiles` → `risk_rules` | 1:N | CASCADE | Rules have no meaning without their profile. |
| `orders` → `trades` | 1:N | CASCADE | A fill has no meaning without its order. |
| `orders` → `execution_logs`, `trade_journal_entries` | 1:N, nullable FK | no cascade | Logs/journal entries can outlive query convenience joins; not deleted with the order. |
| `trading_sessions` → `orders`, `execution_logs` | 1:N, nullable FK | CASCADE (execution_logs only) | Execution logs are session-scoped detail; orders reference the session but are independent financial records. |
| `trading_sessions` / `test_runs` → `performance_metrics` | 1:N, exclusive-or FK | CASCADE | Metrics are derived data, disposable if their source run/session is deleted. `CHECK num_nonnulls(...) = 1` enforces exactly one source. |
| `watchlists` → `watchlist_items` | 1:N | CASCADE | Items have no meaning without their watchlist. |

## 7. Migrations

Alembic manages schema migrations (async engine template, `backend/alembic/`); no manual schema edits against any environment. Current history:

1. **`bc1efa8d5335` — initial enterprise domain schema.** All 35 tables, all constraints/indexes, autogenerated from the SQLAlchemy models and reviewed by hand (added explicit `DROP TYPE` statements to the downgrade for every native enum — Alembic's autogenerate does not emit these, so without them a downgrade-then-upgrade cycle fails on "type already exists"; caught by `test_migrations.py`'s full round-trip test during this phase's build).
2. **`4ded01b6751b` — initial time partitions.** Creates the monthly + default partitions for `candles`/`order_book_snapshots` (§4). Hand-written (partitioning isn't autogenerate-able).
3. **`3258f1e795b2` — seed default RBAC roles.** Data migration inserting `admin`/`trader`/`viewer` with `ON CONFLICT (name) DO NOTHING` (idempotent).

Every schema change ships as a migration file committed alongside the code change that needs it (`CONTRIBUTING.md`). Destructive migrations (drops, type-narrowing) require an explicit backward-compatible rollout plan once the platform has real data — not yet applicable (no production data exists).

**Running migrations:**
```bash
cd backend
poetry install
cp .env.example .env   # fill in DB_PASSWORD and CREDENTIALS_ENCRYPTION_KEY
poetry run alembic upgrade head
```

## 8. Application Layer (SQLAlchemy Models, Repositories, DB Services)

```
backend/app/
├── core/
│   ├── config.py       # pydantic-settings; DATABASE_URL and pool sizing from env
│   ├── security.py     # CredentialCipher (Fernet), Argon2 password hashing
│   └── logging.py      # structlog JSON logging
├── db/
│   ├── models/          # 18 modules, one per bounded context, all imported by __init__.py
│   │   ├── base.py       # Base, UUIDPKMixin, TimestampMixin, CreatedAtMixin, enum type_annotation_map
│   │   ├── enums.py       # Python enums backing native Postgres ENUMs
│   │   └── ...            # identity, exchange, wallet, portfolio, market, market_data, trading,
│   │                       # strategy, risk, ai, notification, session, audit, system, analytics,
│   │                       # journal, watchlist
│   └── session.py        # async engine + pooling, transaction() unit-of-work, retry_on_transient_db_error
├── repositories/          # one module per model module; BaseRepository[T] generic CRUD + typed subclasses
└── domain/schemas/        # Pydantic Create/Read schema pairs per entity — validation + serialization
```

### 8.1 Connection Pooling

`app/db/session.py` creates one process-wide async engine (`asyncpg` driver) with pooling from settings: `DB_POOL_SIZE` (default 10), `DB_MAX_OVERFLOW` (default 20), `DB_POOL_TIMEOUT_SECONDS` (30), `DB_POOL_RECYCLE_SECONDS` (1800, avoids stale connections), `pool_pre_ping=True` (detects dropped connections before use).

### 8.2 Transactions

`transaction()` is the unit-of-work context manager services use: commits on clean exit, rolls back and re-raises on any exception. `get_session()` is the lower-level variant for callers that manage their own commit boundary (used by repository tests).

### 8.3 Retry

`retry_on_transient_db_error()` (in `app/db/session.py`, built on `tenacity`) wraps repository read methods with exponential-backoff retry — but **only** for transient errors (`OperationalError`, generic `DBAPIError` — connection loss, deadlock). `IntegrityError` (constraint violations) is deliberately never retried: retrying a duplicate key or a failed `CHECK` cannot succeed and must surface immediately to the caller.

### 8.4 Repositories

`BaseRepository[ModelType]` (generic CRUD: `get`, `get_or_404`, `list`, `count`, `create`, `update`, `delete`, `delete_by_id`) is subclassed per entity with bespoke query methods (`UserRepository.get_by_email`, `OrderRepository.get_by_client_order_id`, `RiskRuleRepository.list_enabled_for_profile`, …). Three tables without a surrogate `id` (`user_roles`, `candles`, `order_book_snapshots`) have hand-written repositories keyed on their natural composite key instead of subclassing `BaseRepository`.

### 8.5 Domain Schemas (Validation, Serialization, Type Safety)

Every entity has a Pydantic `*Create` schema (write-path validation — the API boundary layer, `SECURITY.md` §4) and a `*Read` schema (`from_attributes=True`, constructs directly from the ORM instance). Validation mirrors the DB's `CHECK` constraints at the application boundary (defense in depth — both layers reject the same invalid input, independently):
- `OrderCreate`: limit/stop orders require `price`/`stop_price`.
- `CandleCreate`: OHLC consistency (`low <= open,close <= high`), valid interval.
- `RiskRuleCreate`: `action`/`comparison_operator` restricted to the documented sets.
- `TestRunCreate`: backtests require a `data_start_at`/`data_end_at` window (not a DB `CHECK` — deliberately app-layer only, since a forward-test legitimately has neither).
- `PerformanceMetricCreate`: exactly one of `trading_session_id`/`test_run_id`, mirroring the DB `CHECK`.
- `UserCreate`: email normalized to lowercase, password length-bounded (hashing happens in the service layer, never in the schema).
- `ApiCredentialCreate`/`ApiCredentialRead`: plaintext key material accepted on write, **never** returned on read (not even encrypted) — a credential read exposes metadata only.

## 9. Performance & Scalability

- **Indexes:** every foreign key used in a lookup has an index (see model `index=True` / `__table_args__`); status/mode columns used in filtering (`orders.status`, `positions.status`, `strategies.status`, `trading_sessions.status`) are indexed for the "list open orders" / "list running sessions" query shape repositories actually use.
- **Partitioning:** `candles`/`order_book_snapshots` partitioned by month (§4) — queries scoped to a time range only scan relevant partitions, and old partitions can be dropped (not row-by-row deleted) once a retention policy is implemented in Phase 3, matching `ARCHITECTURE.md` §6's stated retention requirement for tick-equivalent data.
- **Numeric precision:** `numeric(28, 10)` throughout for money/quantity — supports up to 18 integer digits, enough headroom for any realistic balance/quantity while remaining exact (no float rounding error compounding over millions of trades).
- **Millions of rows:** the two tables expected to reach that scale (`candles`, `order_book_snapshots`) are exactly the two that are partitioned; every other table's expected cardinality (users, strategies, orders even at high trading frequency) is orders of magnitude smaller and served fine by standard B-tree indexes.
- **Connection pooling** (§8.1) bounds the number of concurrent DB connections regardless of request concurrency, avoiding connection exhaustion under load.

## 10. Security

- **Encryption at rest:** exchange API credentials never touch the database as plaintext — `CredentialCipher` (Fernet/AES, keyed by `CREDENTIALS_ENCRYPTION_KEY`) encrypts before every write, decrypts only when a caller explicitly needs the plaintext (never in a `Read` schema). Verified by `test_create_account_and_encrypted_credential`.
- **Password hashing:** Argon2 via `passlib`, one-way, verified by `test_password_hash_roundtrip`.
- **DB-level enforcement, not just app-level:** every validation rule that matters for data integrity (positive quantities, bounded percentages, valid enum values, exactly-one-of pairs) is a `CHECK`/`UNIQUE`/`ENUM` constraint, not only a Pydantic validator — an application bug cannot write invalid data even if it bypasses the schema layer. Verified by `tests/integration/test_relationships.py`.
- **Audit trail:** `audit_logs` (config/permission changes) and `execution_logs` (trading engine activity) are both append-only by convention (`CreatedAtMixin`, no `updated_at`); DB-permission-level enforcement (`REVOKE UPDATE, DELETE`) is a Phase 5/18 hardening task, not yet applied.
- **No secrets in source control:** `.env` is gitignored; `.env.example` documents every variable with a placeholder.

## 11. Testing

Real PostgreSQL, not SQLite/mocks — this schema uses native `ENUM`, `JSONB`, `ARRAY`, declarative partitioning, and `CHECK` constraints that a lighter substitute can't faithfully exercise (`TESTING.md` §2).

```bash
cd backend
createdb crypto_trader_test   # once, if it doesn't already exist
poetry run pytest             # unit + integration (integration resets & migrates crypto_trader_test each session)
poetry run pytest -m unit     # unit only, no database required
```

- **`tests/unit/test_schema_validation.py`** — 23 tests, Pydantic schema validation, no DB.
- **`tests/integration/test_migrations.py`** — the migration chain applies cleanly (verified transitively by every integration test's session fixture), all 35 tables exist, partitioning is real, the enum-values regression is caught, `gen_random_uuid()` works.
- **`tests/integration/test_repositories.py`** — CRUD roundtrips across identity, exchange accounts/credentials, wallets, markets/candles (including the `upsert` conflict path), orders/trades, strategies/parameters, risk profiles/rules, notifications, watchlists/favorites.
- **`tests/integration/test_relationships.py`** — cascade deletes, restricted deletes, unique constraints, `CHECK` constraints, invalid enum values — all asserted at the database level via `IntegrityError`.

65/65 tests passing as of this phase's completion. The full Alembic migration chain (`upgrade head` → `downgrade base` → `upgrade head`) was verified to round-trip cleanly on both `crypto_trader_dev` and `crypto_trader_test`.

## 12. Status

Implemented: full schema (35 tables), 3 migrations, SQLAlchemy models, repository layer, DB service layer (pooling/transactions/retry), Pydantic domain schemas, 65 passing tests. Not implemented (by design, later phases): CoinDCX adapter (Phase 2 per `ROADMAP.md`... note the numbering collision with this document's own "Phase 2" — see `PROJECT_CONTEXT.md` for the resolution), trading/decision-pipeline logic, AI advisory calls, ongoing partition provisioning, DB-permission-level append-only enforcement, Redis caching.
