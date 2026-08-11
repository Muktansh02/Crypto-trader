# DATABASE.md — Database Design

Status: **partially implemented.** Alembic migration `0001` (`backend/alembic/versions/0001_phase4_initial_schema.py`) creates a minimal `users`/`accounts`/`exchange_credentials` subset (see `DECISIONS.md` ADR-011 — no `roles`/`user_roles` yet) plus the full market-data schema below. Migration `0002` (`backend/alembic/versions/0002_phase5_demo_trading_schema.py`) adds the Demo Trading/Backtesting/Replay schema — see §3.2 below. Migration `0003` adds the Forecasting schema (`forecasts`/`forecast_evaluations`, §3.3). Migration `0004` adds the Research Lab schema (`dataset_versions`/`experiments`/`experiment_runs`/`experiment_metrics`/`experiment_trades`/`experiment_equity_points`/`experiment_warnings`/`experiment_artifacts`, §3.4). `strategies`, `strategy_configs`, `risk_profiles`, `decisions`, `advisory_opinions`, `notifications`, `audit_log` remain **design only**, unchanged from this document's original target — they belong to later phases. `orders`/`trades` (fills)/`positions` in §3 below describe the *original, generic, later-phase* design; the schema actually implemented for this phase is Demo/Backtest-scoped (`demo_orders`/`demo_fills`/`demo_positions` and `backtest_trades`) rather than these generic tables — see §3.2. This document defines the target schema so implementation is consistent with the architecture in `ARCHITECTURE.md`; §3.1/§3.2/§3.3/§3.4/§4 below are new sections documenting what's actually implemented.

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

**Implementation status:** not created — this table does not exist. `backend/app/risk/config.py::RiskConfiguration` is the in-memory, versioned shape this table (plus a `risk_configuration_versions` history table and the `risk_events`/`circuit_breaker_events`/`emergency_stop_events` shapes covered by `app/risk/audit.py::RiskEventLog`) will eventually map to; see `docs/risk-engine.md` §3/§10. `RiskConfiguration` already carries `version`/`created_at`/`updated_at`/`actor`/`change_reason` on every instance, so the eventual migration is additive (persist what already exists), not a redesign.

### `orders`
Every order the platform has submitted (simulated or real). `id`, `account_id`, `strategy_id`, `mode`, `exchange_order_id` (nullable for simulated), `client_order_id` (idempotency key), `symbol`, `side`, `order_type`, `quantity`, `price`, `status`, `submitted_at`, `filled_at`, `cancelled_at`.

### `trades` (fills)
Individual fill events against an order (supports partial fills). `id`, `order_id`, `quantity`, `price`, `fee`, `executed_at`.

### `positions`
Current and historical position state per account+symbol. `id`, `account_id`, `symbol`, `quantity`, `average_entry_price`, `unrealized_pnl`, `realized_pnl`, `opened_at`, `closed_at` (nullable while open).

### `decisions` (Decision Audit Log)
Immutable, append-only record of every `TradeDecision` produced by the pipeline, whether or not it resulted in an order (`ARCHITECTURE.md` §9.5). `id`, `strategy_id`, `mode`, `symbol`, `timestamp`, `aggregated_action`, `aggregated_confidence`, `contributing_signals` (`jsonb` — strategy signals, forecast, advisory opinion, each with source + verdict), `risk_evaluation` (`jsonb` — rule-by-rule outcome), `resulting_order_id` (nullable), `created_at`. No updates or deletes permitted at the application layer — enforced via a DB-level rule/trigger once implemented.

### `forecasts` — **Implemented, see §3.3** (this planning-stage sketch is superseded by the actual `forecasts` table below; kept here only as the original design note)
Persisted forecasting-model outputs for audit/backtesting reproducibility. `id`, `model_name`, `model_version`, `symbol`, `horizon`, `predicted_at`, `forecast_value`, `confidence_interval`, `created_at`.

### `advisory_opinions`
Persisted Claude advisory responses (`ARCHITECTURE.md` §9.4). `id`, `strategy_id`, `symbol`, `prompt_hash`, `prompt_text`, `response_stance`, `response_confidence`, `response_rationale`, `model_version`, `requested_at`, `latency_ms`.

**Implementation status:** an in-memory shape of this table already exists and is exercised end-to-end (no DB) — `backend/app/ai_advisory/decision.py::LLMDecisionContext` (the audited envelope) and `backend/app/ai_advisory/audit.py::AuditTrail` (an append-only in-memory store enforcing the same "no update/delete" rule this table will need at the DB-permission level). Fields map closely but not 1:1 — `LLMDecisionContext` additionally carries `evidence_id`/`evidence_version`/`prompt_version`/`config_version` (task requirement "PROMPT VERSIONING"), `status` (`VALID`/`REJECTED_*`/`PROVIDER_ERROR`/`BUDGET_EXCEEDED`/`RATE_LIMITED`/`FALLBACK_NO_LLM`), and cost/token-estimate fields (`input_tokens`/`output_tokens`/`estimated_cost_usd`). A future `decision_outcomes` table (not yet designed here) would persist `backend/app/ai_advisory/audit.py::DecisionOutcome` — see `docs/llm-architecture.md` §13. The trunk already has Alembic migrations (`0001`-`0003`) for its other tables; reconcile this `advisory_opinions` schema with the as-built `LLMDecisionContext` shape when a migration for it is actually added, rather than treating either as authoritative in isolation.

### `notifications`
Alert delivery log. `id`, `user_id`, `channel` (`email`/`webhook`/`push`), `event_type`, `payload` (`jsonb`), `status`, `created_at`, `delivered_at`.

### `audit_log` (general, non-trading)
Configuration and permission changes (risk limit edits, role changes, kill-switch toggles). `id`, `actor_user_id`, `action`, `target_type`, `target_id`, `before` (`jsonb`), `after` (`jsonb`), `created_at`.

## 3.1 Implemented (Phase 2/3 — Exchange Integration & Market Data)

Implemented in migration `0001`, models in `backend/app/db/models.py`. `users`/`accounts` here are a minimal subset of §3 above (no `roles`/`user_roles` — see `DECISIONS.md` ADR-011); `exchange_credentials` matches §3's design exactly.

### `users` (minimal)
`id` (uuid), `email` (unique), `password_hash`, `created_at`, `updated_at`. No `mfa_enabled`/`mfa_secret_encrypted` yet.

### `accounts` (minimal)
`id`, `user_id` (FK), `exchange_name`, `display_name`, `created_at`, `updated_at`. No `mode_default` yet (no Demo/Forward-Test/Live modes exist to default to).

### `exchange_credentials`
As designed in §3: `id`, `account_id` (FK, unique — one credential set per account), `exchange_name`, `encrypted_api_key`, `encrypted_api_secret`, `wrapped_data_key`, `encryption_key_id`, `created_at`, `updated_at`, `rotated_at`.

### `markets`
Normalized market metadata (canonical `Market` model). `id`, `exchange`, `symbol` (canonical, e.g. `BTC-INR`), `exchange_symbol` (native), `base_currency`, `target_currency`, `min_quantity`, `max_quantity`, `min_notional`, `price_precision`, `quantity_precision`, `step_size`, `order_types` (json), `status`, `extra` (json — exchange-specific overflow fields), `created_at`, `updated_at`. Unique on `(exchange, symbol)`.

### `ingestion_status`
Historical-backfill bookkeeping. `id`, `exchange`, `symbol`, `interval`, `mode` (`backfill`/`incremental`/`scheduled`/`manual`), `status` (`pending`/`running`/`completed`/`failed`/`paused`), `range_start`, `range_end`, `cursor` (resume point), `candles_ingested`, `last_error`, `created_at`, `updated_at`. Unique on `(exchange, symbol, interval, mode)` — each mode tracks its own progress independently.

### `data_validation_failures`
Quarantine log for rejected/invalid inbound market data. `id`, `time`, `exchange`, `symbol` (nullable), `source` (`rest`/`websocket`/`historical_backfill`), `reason`, `raw_payload` (json).

## 3.2 Implemented (Phase 5/6/7 in repo `ROADMAP.md` terms — Demo Trading, Backtesting, Replay)

Implemented in migration `0002`, models in `backend/app/db/models.py` (bottom section). See `DECISIONS.md` ADR-019 for asset-holdings-via-`Position`-not-a-separate-table, ADR-018 for the reservation model these tables support. Domain-layer IDs are `uuid4` hex strings (`app.domain.trading.new_id()`); every table below uses a real `uuid` primary key, converted losslessly at the persistence boundary (`backend/app/db/demo_repository.py::_to_uuid`/`_from_uuid`).

### `demo_accounts`
A fully isolated paper-trading account. `id`, `user_id` (FK), `name`, `exchange_name`, `base_currency`, `status` (`active`/`reset`), `initial_capital`, `max_capital` (nullable), `max_position_size_pct`, `max_open_positions`, `max_capital_deployed_pct`, `maker_fee_bps`, `taker_fee_bps`, `slippage_model` + `slippage_config` (json), `latency_ms`, `latency_jitter_ms`, `reset_at`, `created_at`, `updated_at`.

### `demo_wallets`
Cash accounting only (1:1 with `demo_accounts`) — asset holdings live in `demo_positions`, not here (ADR-019). `id`, `account_id` (FK, unique), `available_balance`, `locked_balance`, `realized_pnl_total`, `fees_paid_total`, `created_at`, `updated_at`.

### `demo_orders`
Mirrors `app.domain.trading.Order` field-for-field. `id`, `client_order_id`, `account_id` (FK), `symbol`, `side`, `order_type`, `status`, `requested_quantity`, `price`, `stop_price`, `trailing_stop` (json, nullable), `filled_quantity`, `average_fill_price`, `fees`, `slippage_cost`, `created_at`, `submitted_at`, `filled_at`, `cancelled_at`, `execution_reason`, `strategy_id`, `signal_id`, `risk_decision_id`.

### `demo_fills`
One row per (possibly partial) execution. `id`, `order_id` (FK), `account_id` (FK), `symbol`, `side`, `quantity`, `price`, `fee`, `slippage`, `bid`/`ask`/`mid`/`spread`/`spread_pct` (spread captured at execution time, never assumed zero), `liquidity_source` (`orderbook`/`synthetic_candle_volume`/`fallback_reference_price`), `latency_ms`, `executed_at`.

### `demo_positions`
One row per (account, symbol) — the sole source of truth for asset holdings (ADR-019). `id`, `account_id` (FK), `symbol`, `quantity`, `average_entry_price`, `realized_pnl`, `fees_paid`, `opened_at`, `closed_at`, `updated_at`. Unique on `(account_id, symbol)`.

### `demo_trades`
Trade-journal entry per closed/reduced position (one per SELL fill that realizes P&L). `id`, `account_id` (FK), `symbol`, `side`, `order_type`, `entry_price`, `exit_price`, `quantity`, `gross_pnl`, `fees`, `slippage`, `net_pnl`, `strategy_id`, `signal_id`, `opened_at`, `closed_at`, `reason` (`position_closed`/`position_reduced`), `market_conditions`/`risk_config`/`execution_details` (json).

### `demo_portfolio_snapshots`
Equity-curve time series for a demo account, one row per fill. `id`, `account_id` (FK), `time`, `cash_value`, `asset_value`, `portfolio_value`, `unrealized_pnl`, `realized_pnl`, `fees_paid_total`, `total_return`, `return_pct`.

### `backtests`
One row per backtest run — config + summary results + reproducibility metadata (task spec §"Reproducibility"). `id`, `user_id` (FK), `name` (nullable), `symbol`, `interval`, `exchange`, `base_currency`, `start_time`, `end_time`, `initial_capital`, `final_capital` (nullable), `status` (`running`/`completed`/`no_data`), `config` (json), `dataset_version`, `strategy_version`, `config_version`, `fee_model_version`, `slippage_model_version`, `execution_model_version`, `software_version`, `total_return_pct`/`max_drawdown_pct`/`sharpe_ratio`/`sortino_ratio`/`calmar_ratio`/`win_rate`/`profit_factor` (all nullable — `None` when the sample size is insufficient, never fabricated), `num_trades`, `warnings` (json list), `created_at`, `completed_at`.

### `backtest_trades`
Same shape as `demo_trades`, scoped by `backtest_id` instead of `account_id` (kept as a separate table rather than one shared `trades` table with a nullable dual-FK, so referential integrity is enforced for both contexts at the DB level).

### `backtest_equity_points`
Equity-curve time series for a completed backtest. `id`, `backtest_id` (FK), `time`, `portfolio_value`.

### `market_replay_sessions`
Play/pause/speed-controlled replay session state, persisted so a session survives an application restart mid-replay (task spec §"Recovery"). `id`, `user_id` (FK), `demo_account_id` (FK, nullable), `symbol`, `interval`, `exchange`, `start_time`, `end_time`, `initial_capital`, `speed` (`paused`/`1x`/`2x`/`5x`/`10x`/`50x`/`100x`/`max`), `status` (`paused`/`running`/`completed`), `cursor_index`, `created_at`, `updated_at`.

### `execution_events`
Append-only execution/audit event log — durable counterpart to the in-process `EventBus` (`backend/app/events/bus.py`), which only lives for the duration of one request. `id`, `time`, `account_id` (FK, nullable), `backtest_id` (FK, nullable), `event_type`, `payload` (json).

**Reused, not extended, for the Decision Pipeline (`ROADMAP.md` Phase 10, this session):** `app.decision_pipeline.pipeline.DecisionPipeline` writes one row per evaluation with `event_type="decision_pipeline_evaluated"` and `payload` = `TradeDecision.to_audit_payload()` (the strategy signal, forecast, AI decision, policy outcome, and risk decision, each serialized). No new table was added — `execution_events` already had exactly the right shape (append-only, JSON payload, keyed by `account_id`) for this audit trail, and reusing it means `GET /api/v1/orchestrator/bots/{id}/decisions` and the pre-existing Demo Trading order/fill events share one queryable log. See `app.db.demo_repository.list_execution_events` (new read helper) and `docs/autonomous-demo.md` §3.

## 3.3 Implemented (Phase 8 in repo `ROADMAP.md` terms — Forecasting)

### `forecasts`
Persisted `app.forecasting.schema.Forecast` output (migration `0003`). `id`, `forecast_id` (string UUID, unique — matches the in-process `Forecast.forecast_id`), `market`, `generated_at`, `horizon`, `status` (`success`/`rejected_data_quality`/`rejected_unsupported_horizon`/`error`), `model_id`, `model_version`, `model_library_version`, `feature_version`, `input_data_timestamp`, `inference_latency_ms`, `last_observed_value`, `expected_return_pct`, `direction`, `uncertainty_score`, `steps` (json — a handful of `{step_index, target_time, predicted_value, interval}` entries, never a raw tensor per the task spec's "Do NOT unnecessarily store huge raw tensors"), `warnings` (json), `created_at`. Indexed on `(market, generated_at)` and `model_id`.

### `forecast_evaluations`
Realized-outcome comparison for a stored forecast, recorded once the target time has actually passed — never fabricated before the outcome is known. `id`, `forecast_id` (FK → `forecasts.forecast_id`, cascade delete), `evaluated_at`, `target_time`, `predicted_value`, `actual_value`, `absolute_error`, `direction_correct` (nullable bool), `within_prediction_interval` (nullable bool). Indexed on `forecast_id`.

## 3.4 Implemented (Phase 11 in repo `ROADMAP.md` terms — Forward Testing / Readiness)

Implemented in migration `0004`, models in `backend/app/db/models.py`. Full design: `docs/forward-testing.md`. A forward-test session's own portfolio state is **not** duplicated here — it trades through a regular `demo_accounts` row (§3.2), reusing `demo_wallets`/`demo_orders`/`demo_fills`/`demo_positions`/`demo_trades`/`demo_portfolio_snapshots` unchanged.

### `forward_test_sessions`
One row per forward-test session. `id`, `user_id` (FK), `demo_account_id` (FK), `name`, `status` (`CREATED`/`RUNNING`/`PAUSED`/`STOPPED`/`COMPLETED`/`FAILED`/`HALTED`), `strategy_ids`/`markets`/`timeframes` (json), `use_forecast`/`forecast_model_id`/`forecast_version`, `use_ai_advisory`/`llm_model`/`llm_prompt_version`, `risk_configuration_version`, `risk_configuration_snapshot` (json), `starting_capital`, `config_snapshot` (json — the full immutable configuration, written once at first start, never updated — "experiment immutability"), `git_commit`, `baseline_backtest_id` (FK → `backtests.id`, nullable), `drift_state`, `reconciliation_state`, `start_time`/`end_time`, `stop_reason`, `created_by`, `created_at`/`updated_at`.

### `forward_test_decisions`
One row per decision-evaluation cycle (traded or not) — the decision journal. `id`, `session_id` (FK), `decision_id` (links to the same decision's `ExecutionEvent` audit row via `DecisionPipeline`'s own payload, when the pipeline was actually reached), `market`/`timeframe`/`strategy_id`/`strategy_version`, `outcome` (`NO_TRADE`/`HOLD`/`INSUFFICIENT_CONFIDENCE`/`RISK_REJECT`/`RISK_APPROVED_EXECUTED`/`RISK_REDUCED_EXECUTED`/`EXECUTION_FAILED`/`STALE_MARKET_DATA`/...), `reason`, `regime`, `forecast_direction`/`forecast_confidence`/`forecast_model_version`, `llm_stance`/`llm_model`, `risk_status`, `order_id`, `market_observation_at`/`decision_at`/`order_at`/`fill_at`/`execution_latency_ms`, `evidence` (json — the full `TradeDecision.to_audit_payload()` when the pipeline was reached). Indexed on `(session_id, decision_at)` and `(session_id, outcome)`.

### `forward_test_metrics_snapshots`
Periodically-computed metrics, scoped by window/market/strategy/regime — never one aggregated, misleading number. `id`, `session_id` (FK), `computed_at`, `window` (`24h`/`7d`/`30d`/`all`), `scope_type` (`session`/`market`/`strategy`/`regime`), `scope_value`, `sample_size`, `insufficient_sample`, `metrics` (json — the full `PerformanceMetrics` shape, reused from `app.backtesting.metrics`).

### `forward_test_reconciliation_runs`
One row per reconciliation pass. `id`, `session_id` (FK), `run_at`, `status` (`NORMAL`/`WARNING`/`CRITICAL`), `mismatches` (json list), `detail` (json).

### `forward_test_market_data_events`
Connection loss / gap / stale-data / reconnect log — gaps are recorded, never silently hidden. `id`, `session_id` (FK), `time`, `event_type` (`GAP`/`STALE`/`RECONNECT`/`DISCONNECT`), `symbol`, `detail` (json).

### `forward_test_alerts`
Always-on dashboard alert log (no external delivery integration exists yet — see `docs/forward-testing.md` §16). `id`, `session_id` (FK, nullable), `severity` (`INFO`/`WARNING`/`CRITICAL`), `alert_type`, `message`, `payload` (json), `created_at`.

### `readiness_evidence`
Append-only per-gate readiness evaluation, with mandatory provenance. `id`, `subject_type` (`forward_test_session`), `subject_id`, `gate_id`, `status` (`PASS`/`WATCH`/`FAIL`/`INSUFFICIENT_EVIDENCE`), `source`, `source_id`, `configuration_version`, `calculation_method`, `detail` (json), `evaluated_at`. A new evaluation adds new rows — `latest_readiness_evidence` (repository helper) reads the most recent row per `gate_id`.

## 3.5 Implemented (external task label "Phase 12" — Quantitative Research & Evaluation Laboratory; see `DECISIONS.md` ADR-032, ADR-035, `docs/research-lab.md`)

Implemented in migration `0005`, models in `backend/app/db/models.py`. Deliberately separate from `backtests`/`backtest_trades`/`backtest_equity_points` (§3.2) — an experiment run carries research-specific provenance (ablation variant, dataset version, warnings) a plain ad-hoc backtest row doesn't model; neither duplicates the other's schema. `experiments`/`experiment_runs` also read (never write) `forward_test_sessions`/`readiness_evidence` (§3.4) as an additional evidence source — no new FK is added from Forward Testing into Research, keeping the dependency one-directional.

### `dataset_versions`
One identified, versioned market-data slice. `id`, `version` (unique, a hash of exchange/symbol/interval/period/candle-count), `exchange`, `symbol`, `interval`, `start_time`, `end_time`, `candle_count`, `coverage_pct`, `gap_count`, `duplicate_count`, `source`, `cleaning_method`, `timezone`, `created_at`.

### `experiments`
One experiment. `id`, `experiment_id` (unique, human-chosen), `user_id` (FK), `name`, `description`, `tags` (json), `config` (json — the full `ExperimentConfig`, persisted verbatim at creation and never mutated afterward — task spec "Experiment Immutability"), `config_fingerprint`, `dataset_version_id` (FK, nullable), `status` (`PENDING`/`RUNNING`/`COMPLETED`/`FAILED`/`INSUFFICIENT_SAMPLE`/`PRODUCTION_CANDIDATE`/`REJECTED`), `git_commit`, `software_version`, `started_at`, `completed_at`, `created_at`.

### `experiment_runs`
One (experiment, run_type, variant[, window/parameter]) execution — one experiment fans out into many runs (one per ablation variant, one per walk-forward window, one per sensitivity sweep point). `id`, `experiment_id` (FK), `run_type` (`backtest`/`walk_forward_window`/`ablation_variant`/`sensitivity_point`/`monte_carlo`/`bootstrap`), `variant` (nullable), `window_index` (nullable), `parameter_label` (nullable), `config` (json), `status`, `final_capital`, `num_trades`, `started_at`, `completed_at`.

### `experiment_metrics`
A narrow (run, name) → value table rather than dozens of nullable columns, so adding a new metric never requires a migration. `id`, `run_id` (FK), `name`, `value` (nullable float), `unit` (nullable), `is_available` (bool), `unavailable_reason` (nullable) — mirrors `app.backtesting.metrics`'s "label unavailable, never fabricate" rule at the persistence layer.

### `experiment_trades` / `experiment_equity_points`
Same shape as `backtest_trades`/`backtest_equity_points` (§3.2), scoped by `run_id` instead of `backtest_id` — kept as separate tables (not a shared table with a nullable dual-FK) for the same referential-integrity reason `DATABASE.md` already uses for `backtest_trades` vs. `demo_trades`.

### `experiment_warnings`
One research warning (task spec "Research Warnings") — never deleted, never hidden. `id`, `experiment_id` (FK), `run_id` (FK, nullable), `category`, `severity` (`INFO`/`WARNING`/`CRITICAL`), `message`, `created_at`.

### `experiment_artifacts`
A generated report export. `id`, `experiment_id` (FK), `run_id` (FK, nullable), `artifact_type` (`report_json`/`report_csv`/`report_html`), `content` (text — JSON/CSV/HTML are all text; this platform has no object storage implemented yet, so reports are stored inline rather than in S3/MinIO — a deliberate, documented interim choice), `created_at`.

### `strategy_candidates`
A configuration that may be promoted for demo use — never automatically. `id`, `experiment_id` (FK), `user_id` (FK), `name`, `status` (`RESEARCH`/`CANDIDATE`/`REVIEW_REQUIRED`/`REJECTED`/`APPROVED_FOR_DEMO`/`DEPRECATED`), `config_snapshot` (json, immutable), `evidence_summary` (json — ablation/baseline/regime/robustness findings backing the candidate), `reviewed_by` (nullable — the authenticated user who approved/rejected), `reviewed_at`, `review_notes`, `created_at`/`updated_at`. Every `status` transition into `APPROVED_FOR_DEMO` requires `reviewed_by` to be set — enforced in `app/research/execute.py`, not just by convention.

## 3.6 Implemented (external task label "Phase 12" — Production Infrastructure/Reliability, DEMO ONLY; see `DECISIONS.md` ADR-039)

### `system_heartbeats`
Durable heartbeat row, one per beat (migration `0007` — renumbered from `0004` during the six-branch consolidation merge, `DECISIONS.md` ADR-041, since `0004` was already claimed by §3.4's Forward Testing schema). `id`, `recorded_at`, `bot_id`, `process_id`, `version` (the app's `release_id` — version+git commit), `status` (`healthy`/`degraded`), `last_processed_event`, `details` (json — component health snapshot: DB reachability, market-data stream count, operational state). Written by `app/ops/heartbeat.py::HeartbeatRecorder` every `HEARTBEAT_INTERVAL_SECONDS`, pruned to the most recent `retention_max_rows` per `bot_id`. Indexed on `(bot_id, recorded_at)`.

### `alert_events`
Append-only alert log (task spec §"ALERTING"/"CRITICAL ALERTS"). `id`, `created_at`, `severity` (`INFO`/`WARNING`/`CRITICAL`), `code`, `message`, `context` (json), `delivered_webhook` (bool — whether the optional Telegram/Discord adapter successfully delivered it, independent of whether it's persisted here, which always happens). Written by `app/ops/alerts.py::AlertService.emit`. Indexed on `created_at`.

## 4. Time-Series Entities (TimescaleDB Hypertables)

### `candles` (Implemented)
OHLCV data. Composite primary key `(time, exchange, symbol, interval)` doubles as the dedup/upsert key (`ON CONFLICT DO NOTHING`). Columns: `time`, `exchange`, `symbol`, `interval` (`1m`/`5m`/`15m`/`30m`/`1h`/`2h`/`4h`/`6h`/`8h`/`12h`/`1d`/`3d`/`1w`/`1M`), `open`, `high`, `low`, `close`, `volume` — all price/quantity columns `NUMERIC(38,18)`. Converted to a TimescaleDB hypertable in migration `0001` when the extension is present (silently skipped otherwise, e.g. local sqlite/plain-Postgres). No continuous aggregates yet (planned once multi-timeframe rollups are needed).

### `market_trades` (Implemented — supersedes the originally-planned `ticks` name)
Raw trade prints (renamed from this document's original `ticks` to avoid clashing with the `trades` table in §3, which is reserved for order *fills*, Phase 6+). `id`, `time`, `exchange`, `symbol`, `trade_id`, `price`, `quantity`, `side`. Unique on `(exchange, symbol, trade_id)` for dedup. Hypertable + **90-day retention policy** (`add_retention_policy`) when TimescaleDB is present.

### `ticker_snapshots` (Implemented)
*Sampled* ticker history (not one row per tick — the authoritative "current" ticker lives in Redis, see `ARCHITECTURE.md` §6 and `DECISIONS.md` ADR-012). Composite PK `(time, exchange, symbol)`. Columns: `last_price`, `bid`, `ask`, `volume_24h`. Written at most once per `ticker_sample_interval_seconds` (default 5s) per symbol by `MarketDataService`. Hypertable + **30-day retention policy**.

### `order_book_snapshots` (Implemented)
*Sampled* depth snapshots (top-N levels as JSON, not a row per WebSocket update). `id`, `time`, `exchange`, `symbol`, `bids` (json), `asks` (json), `sequence`. Written at most once per `orderbook_sample_interval_seconds` (default 5s) per symbol; the full-fidelity current state lives in-memory in `OrderBookStateManager`, not this table. Hypertable + **30-day retention policy**.

### `connection_events` (Implemented)
Append-only connection/health event log (connect, disconnect, verify, rate-limit, circuit-breaker trip). `id`, `time`, `exchange`, `event_type`, `detail`. Hypertable + **180-day retention policy**.

See `DECISIONS.md` ADR-012 for the full sampling/retention reasoning.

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

users 1---* demo_accounts 1---1 demo_wallets
demo_accounts 1---* demo_orders 1---* demo_fills
demo_accounts 1---* demo_positions
demo_accounts 1---* demo_trades
demo_accounts 1---* demo_portfolio_snapshots
demo_accounts 1---* market_replay_sessions (via demo_account_id)
users 1---* backtests 1---* backtest_trades
backtests 1---* backtest_equity_points

users 1---* experiments 1---* experiment_runs 1---* experiment_trades
experiment_runs 1---* experiment_equity_points
experiment_runs 1---* experiment_metrics
experiments 1---* experiment_warnings
experiments 1---* experiment_artifacts
experiments *---1 dataset_versions
experiments 1---* strategy_candidates
users 1---* forward_test_sessions 1---* forward_test_decisions
forward_test_sessions 1---* forward_test_metrics_snapshots
forward_test_sessions 1---* forward_test_reconciliation_runs
forward_test_sessions 1---* forward_test_alerts
```

## 6. Migrations

Alembic manages schema migrations; no manual schema edits against any environment. Every schema change ships as a migration file committed alongside the code change that needs it, per `CONTRIBUTING.md`. Destructive migrations (drops, type-narrowing) require an explicit backward-compatible rollout plan (add-then-backfill-then-drop across separate deploys) once the platform has real data.

## 7. Data Integrity Rules

- All monetary/quantity columns are `numeric` with asset-appropriate precision — never `float`/`double`.
- Foreign keys enforced at the DB level, not just application level.
- `decisions` and `audit_log` are append-only by convention now, enforced by DB permissions/triggers once implemented (Phase 5/10).
- Exchange credentials are always encrypted at the application layer before insertion — the database never stores plaintext secrets (`SECURITY.md`).

## 8. Status

Migration `0001` (`backend/alembic/versions/0001_phase4_initial_schema.py`) implements the minimal `users`/`accounts`/`exchange_credentials` subset plus the full market-data schema (§3.1, §4). Migration `0002` (`backend/alembic/versions/0002_phase5_demo_trading_schema.py`) implements the Demo Trading/Backtesting/Replay schema (§3.2). Migration `0003` (`backend/alembic/versions/0003_phase8_forecasting_schema.py`) implements the Forecasting schema (§3.3). Migration `0004` (`backend/alembic/versions/0004_phase11_forward_testing_schema.py`) implements the Forward Testing / Readiness schema (§3.4). Migration `0005` (`backend/alembic/versions/0005_phase12_research_lab_schema.py`) implements the Research Lab schema (§3.5). Migration `0006` (`backend/alembic/versions/0006_phase12_strategy_candidates.py`) adds an indexed `experiments.strategy_id` column and the `strategy_candidates` table (§3.5). Migration `0007` (`backend/alembic/versions/0007_phase12_ops_schema.py`, renumbered from `0004` during the six-branch consolidation merge — `DECISIONS.md` ADR-041) implements `system_heartbeats`/`alert_events` (§3.6). All seven are verified against sqlite in the test suite. Separately, on the branch that built `0007` (before renumbering), `0001` through what was then its own `0004` were run upgrade → downgrade → upgrade end-to-end against a real local PostgreSQL 16 instance — the first time in this repo's history any migration had been verified against real Postgres rather than sqlite only; the TimescaleDB *extension* itself was still not installed in that instance (plain PostgreSQL 16), so the hypertable-creation code path's graceful degradation to plain tables when the extension is absent was exercised and confirmed working, but the hypertable/retention-policy code path itself remains unverified against a real TimescaleDB instance. **The renumbered, fully-merged `0001`–`0007` chain has not itself been re-run against Postgres** — do that before relying on it in a real deployment. `strategies`, `strategy_configs`, `risk_profiles`, `decisions`, `advisory_opinions`, `notifications`, `audit_log` remain undesigned-in-code, per the original target in §3 (`forecasts`/`forecast_evaluations`, the Forward Testing/Readiness/Research Lab tables, and `system_heartbeats`/`alert_events` are now implemented — see §3.3/§3.4/§3.5/§3.6 — the planning-stage sketch under §3 is superseded for those). This document will be updated further as later phases implement the remaining schema.
