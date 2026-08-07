# Strategy & Signal Intelligence Engine

Status: **implemented** (this document's subject matter). Code lives under `backend/app/{domain,strategies,api}`. This is the reference document for the Strategy Engine referenced from `ARCHITECTURE.md` §7, `DATABASE.md` §3 (`strategies`/`strategy_configs`), and `API_REFERENCE.md` §5.

---

## 0. Phase-numbering note

This engine was built under a task labeled "Phase 6 — Strategy & Signal Intelligence Engine." **That label does not match this repository's own `ROADMAP.md`/`TASKS.md` phase numbering**, where Phase 4 is "Strategy Engine & Technical Indicators," Phase 5 is "Risk Engine," and Phase 6 is "Execution Engine & Demo Trading." At the time this work started, only `ROADMAP.md` Phase 0 (planning/docs) was complete — Phases 1–3 (Foundations, Exchange Integration, Market Data) had not been built.

Rather than block on that mismatch or fabricate Phases 1–3 to "unblock" this one, this engine was built as a **self-contained, dependency-free module**: it has no database, no exchange adapter, and no auth, and it does not pretend otherwise. It corresponds functionally to `ROADMAP.md` Phase 4, plus a scoped-down slice of Phase 7 (a lightweight backtest runner — see §12), Phase 10 (a Strategy-Engine-only signal aggregator, not the full multi-source Decision Pipeline), and Phase 13 (in-memory performance metrics only). See `DECISIONS.md` ADR-009 and `PROJECT_CONTEXT.md` for the full accounting of what is and is not done. **Phases 1–3 and the real Phase 4/7/10/13 deliverables in `ROADMAP.md` are still pending** and should be planned as normal next work, not assumed complete because this module exists.

## 1. What this is

A modular, testable, deterministic trading-strategy and signal engine implementing:

```
RawMarketData -> Validation -> FeatureCalculation -> FeatureSnapshot -> Strategy -> Signal
                                                                              |
                                                                    Signal Filters (data quality,
                                                                    regime, confidence, RR, liquidity,
                                                                    volatility, cooldown, dedup, position)
                                                                              |
                                                                    Signal Aggregator (ensemble)
                                                                              |
                                                                    AggregatedSignal (still not an order)
```

Nothing in this module can place an order, touch a database, or reach the network — see §11.

## 2. Code map

| Module | Responsibility |
|---|---|
| `app/domain/market.py` | `Candle`, `Timeframe`, `MarketDataWindow` — exchange-neutral, look-ahead-safe by construction |
| `app/domain/signal.py` | `Signal`, `SignalAction`, `SignalStrength`, `MarketRegime`, `FeatureSnapshot` |
| `app/domain/position.py` | Read-only `PositionState` strategies use for position awareness |
| `app/strategies/features/indicators.py` | Causal indicator library (SMA/EMA/RSI/MACD/ATR/Bollinger/ADX/ROC/Momentum/VWAP) |
| `app/strategies/features/pipeline.py` | `compute_features`, `validate_market_data` (Data Quality Gate), `FeatureSet` |
| `app/strategies/features/normalization.py` | `ZScoreNormalizer`/`MinMaxNormalizer` — fit-once, leakage-safe |
| `app/strategies/regime.py` | Deterministic `detect_regime` (TRENDING_UP/DOWN, SIDEWAYS, HIGH/LOW_VOLATILITY, UNKNOWN) |
| `app/strategies/base.py` | `IStrategy`, `ParameterSpec`, `StrategyConfig`/`build_config`, `StrategyContext` |
| `app/strategies/{trend_following,momentum,mean_reversion,breakout,dca}.py` | The 5 reference strategies |
| `app/strategies/registry.py` | Enable/disable/lookup strategies by ID |
| `app/strategies/ensemble.py` | `aggregate()` — majority/weighted/confidence-weighted/regime-selected/strategy-ranking |
| `app/strategies/filters.py` | `SignalFilterChain` — data quality, regime, confidence, RR, liquidity, volatility, cooldown, dedup, position |
| `app/strategies/backtest.py` | Lightweight, no-look-ahead, cost-aware backtest runner (see §12) |
| `app/strategies/metrics.py` | Return/win-rate/profit-factor/drawdown/Sharpe/Sortino/expectancy, regime-segmented |
| `app/strategies/security_guard.py` | Static import-boundary check used by the CRITICAL SAFETY TEST |
| `app/api/v1/*` | In-process FastAPI endpoints over all of the above (no auth/DB — see §13) |

## 3. Signal model

`Signal` (`app/domain/signal.py`) is a frozen Pydantic model with: `signal_id`, `timestamp`, `market`, `timeframe`, `strategy_id`, `strategy_version`, `action` (`BUY`/`SELL`/`HOLD`/`CLOSE`), `strength` (see below), `entry_zone`, `stop_loss`, `take_profit`, `expected_holding_period_seconds`, `features_used`, `indicators_used`, `regime`, `reason`, `feature_snapshot`, `data_timestamp`, `expiry`, `metadata`.

### Signal confidence

`SignalStrength` explicitly separates four distinct concepts, per the project's non-negotiable rule that confidence is not probability unless calibrated:

- **`strength`** (0–1): how strongly the strategy's own deterministic rules fired (e.g. how far past an ADX threshold).
- **`model_confidence`** (0–1): the strategy's self-reported confidence in this signal. Still rule-based, not statistical, in this phase.
- **`estimated_probability`** (optional, 0–1): **left `None` by every Phase 6 strategy.** None of them have a calibrated statistical basis for a probability estimate — setting this field requires a documented calibration method (e.g. Platt scaling against a labeled historical outcome set), which does not exist yet. A future ML-based strategy or the Forecasting Engine (`ROADMAP.md` Phase 8) may populate it once calibrated.
- **`expected_return` / `risk_reward_ratio`** (optional): informational point estimates only. They are never used to size a position — position sizing belongs to the future Risk Engine (`ROADMAP.md` Phase 5).

## 4. Feature engineering

Feature set (`FeatureSet` in `pipeline.py`), chosen deliberately narrow rather than an indicator-sprawl list: price/returns/log-returns, SMA (fast/slow), EMA (fast/slow), RSI, MACD (line/signal/histogram), ATR, Bollinger Bands, ADX, rate-of-change, momentum, VWAP, volume-change%, high/low range%, distance-from-SMA%. Each was picked to cover one of: trend direction, trend strength, momentum, mean-reversion distance, volatility, and liquidity — the dimensions the 5 reference strategies and the regime detector actually consume. No indicator was added "just in case."

Every series is **NOT_READY (`None`) until warmed up** — never silently coalesced to `0.0`. `FeatureSet.is_ready(*names)` is the required check before a strategy uses a value; `test_indicators.py::test_indicators_never_return_zero_as_a_silent_not_ready_placeholder` guards this directly.

## 5. Look-ahead protection

Structural, not just disciplined:

1. `MarketDataWindow` (`app/domain/market.py`) **rejects at construction** any candle whose `close_time` is after the window's `as_of`, and rejects non-monotonic candle ordering. A strategy literally cannot be handed future data through this type.
2. Every indicator is **prefix-stable**: `indicator(series[:i])[j] == indicator(series)[j]` for all `j < i`. `tests/unit/test_lookahead.py` verifies this for every indicator by truncating input at multiple cut points and diffing.
3. The backtest runner (`backtest.py`) builds a fresh `MarketDataWindow` from `candles[: i + 1]` at each step `i`, and any resulting trade fills at candle `i + 1`'s **open**, never the signal candle's own close.
4. `test_backtest_signal_unaffected_by_mutating_future_candles` mutates candles after a window's cutoff and asserts the computed features are unchanged — proving the window, not the full dataset, is a strategy's entire world.

## 6. Warm-up handling

Every indicator declares its own minimum lookback and returns `None` below it (see `indicators.py` docstring). Every strategy also declares `min_history_candles` and checks `features.is_ready(...)` before considering a non-HOLD action; below that, it returns an explicit `HOLD` with a `"warm-up: X/Y candles"` or `"NOT_READY: ..."` reason (`tests/unit/test_warmup.py`).

## 7. The 5 reference strategies

| Strategy | ID | Core logic | Preferred regimes |
|---|---|---|---|
| Trend Following | `trend-following` | EMA fast/slow crossover, confirmed by ADX trend strength + volume | `TRENDING_UP`, `TRENDING_DOWN` |
| Momentum | `momentum` | ROC + momentum + RSI (avoid overbought) + volume confirmation | `TRENDING_UP` |
| Mean Reversion | `mean-reversion` | Bollinger lower-band touch + RSI oversold, **explicitly refuses to trade** in `HIGH_VOLATILITY` regime or high ADX/ATR% | `SIDEWAYS` |
| Breakout | `breakout` | Close breaks the prior N-bar range (excludes the current candle from its own range), confirmed by volume + ATR expansion | `HIGH_VOLATILITY` |
| DCA / Scheduled Entry | `dca` | Fixed-interval entries up to `max_entries`/`max_capital`, with a price-based stop condition; **makes no profitability claim** (`expected_return` always unset) | none (regime-agnostic) |

All parameters are declared via `ParameterSpec` (type/default/min/max/description) and validated by `build_config` — no hard-coded thresholds in decision logic. Every signal (including HOLD) carries a human-readable `reason` built from the strategy's actual evaluated state — never LLM-generated.

## 8. Regime detection

`detect_regime()` (`app/strategies/regime.py`) is a pure function of a `FeatureSet`, independently unit-tested without any strategy involved. Priority order: insufficient data → `UNKNOWN`; ATR% extremes → `HIGH_VOLATILITY`/`LOW_VOLATILITY`; ADX ≥ threshold → `TRENDING_UP`/`TRENDING_DOWN` (by EMA fast vs. slow); otherwise `SIDEWAYS`. Volatility is checked before trend because an extreme-volatility regime changes how any trend signal should be treated regardless of ADX.

## 9. Ensemble / signal aggregation

`app/strategies/ensemble.py::aggregate()` combines multiple strategies' signals for one market/timestamp using an explicit, configurable method — **never a blind average**:

- `MAJORITY_VOTE`, `WEIGHTED_VOTE` (per-strategy configurable weights), `CONFIDENCE_WEIGHTED`, `REGIME_SELECTED` (only strategies that declare the current regime as preferred are eligible), `STRATEGY_RANKING` (first ranked strategy with a tradeable signal wins).
- Conflicting `BUY`+`SELL` signals, unresolved ties, or "no strategy applicable" all default to `HOLD` — evidence must be sufficient, never guessed.

This is distinct from the future Decision Pipeline's Signal Aggregator (`ARCHITECTURE.md` §9.2), which will additionally combine Forecasting and AI Advisory input and apply the Risk Engine gate. This module only combines Strategy Engine outputs.

## 10. Signal filters, data quality, deduplication

`app/strategies/filters.py::SignalFilterChain` applies, in order: Data Quality Gate (presence/freshness/sufficiency — via `validate_market_data`) → regime compatibility → minimum confidence → minimum reward/risk → minimum liquidity (volume) → maximum volatility (ATR%) → cooldown → fingerprint-based duplicate suppression → position awareness (`can_buy`/`can_sell`). Any rejection **downgrades to HOLD with an explicit reason** (e.g. `DATA_QUALITY_FAILURE`, `LOW_CONFIDENCE`, `COOLDOWN_ACTIVE`, `DUPLICATE_SIGNAL`, `POSITION_INELIGIBLE`) rather than silently dropping the signal.

## 11. Safety boundary (CRITICAL)

Enforced structurally and verified by `tests/security/test_no_live_execution.py`:

1. **No forbidden imports.** `app/strategies/security_guard.py::assert_no_forbidden_imports` statically scans `app/strategies/` and `app/domain/` and fails on any import of an execution/persistence/network module (`app.exchanges`, `app.execution`, `app.repositories`, `app.db`, `sqlalchemy`, `httpx`, `requests`, `aiohttp`, `websockets`, etc.).
2. **`Signal` and `PositionState` are frozen, inert data** — no method on either performs an action; verified by reflecting over their public members.
3. **`StrategyContext`/`StrategyConfig` carry no exchange adapter, DB session, or credential-shaped field** — verified by field-name inspection against a credential-keyword blocklist.
4. **`IStrategy`'s public surface is exactly the documented lifecycle** (`initialize`/`calculate_features`/`generate_signal`/`on_market_data`/`on_order_update`/`on_position_update`/`shutdown`) — nothing else is exposed for a strategy to be driven through.

## 12. Backtesting (scope-limited)

`app/strategies/backtest.py::run_backtest` is an event-driven, no-look-ahead, transaction-cost-aware runner **built specifically to test Phase 6 strategies**, not the full `ARCHITECTURE.md` §12 Backtesting Engine (`ROADMAP.md` Phase 7). It does not have: a vectorized mode, job persistence/API-triggered async runs, or a Risk Engine gate (Phase 5 doesn't exist yet). Phase 7 should absorb or replace this runner rather than duplicate its no-look-ahead windowing and cost model.

Transaction costs (`TransactionCostConfig`: fee bps + slippage bps) are always applied; every reported metric is **net**, never gross. Position sizing is a fixed fraction of equity per trade — a backtest-only simplification since real sizing belongs to the Risk Engine. Every strategy is benchmarked against buy-and-hold (`buy_and_hold_return_pct`) and cash (`cash_benchmark_return_pct`, always 0%) — a strategy making money is not by itself treated as success.

## 13. API layer (scope-limited)

`app/api/v1/router.py` exposes `GET /api/v1/strategies[/​{id}]`, `POST /api/v1/signals/generate`, `POST /api/v1/regimes/detect`, `POST /api/v1/backtests/run` — all operating **in-memory on candles supplied in the request body**. There is no auth, no persistence, and no live market-data ingestion (`ROADMAP.md` Phases 1–3 are not implemented) — see `API_REFERENCE.md` §5 for the status marker. Do not deploy this beyond local development/testing of the Strategy Engine.

## 14. Determinism & reproducibility

Given the same candles, strategy version, and config, `run_backtest` produces bit-identical signals, equity curve, and metrics (`tests/unit/test_determinism.py`). Feature computation has no hidden state, randomness, or wall-clock dependency.

## 15. Known limitations

- **No Risk Engine.** Nothing here enforces position sizing, exposure caps, drawdown circuit breakers, or a kill switch — those are `ROADMAP.md` Phase 5 and are a hard prerequisite before any of this touches real execution.
- **No persistence.** `StrategyConfig`/`Signal`/backtest results are in-memory only; `DATABASE.md`'s `strategies`/`strategy_configs`/`decisions` tables are still just a design, not implemented.
- **No live/forward-test data feed.** The engine only consumes candles handed to it; there is no CoinDCX adapter or Market Data Service (Phases 2–3) to feed it live data for real forward testing.
- **No frontend.** The Market Regime Visualization, Strategy Comparison, and Signal Explorer UIs described in the originating task are not built — there is no frontend scaffold yet (`ROADMAP.md` Phase 14), and building a throwaway UI with nothing durable to back it (no DB, no auth) was judged not worth the scope. The API layer in §13 is what a future frontend would call.
- **No walk-forward/optimization tooling.** Train/validation/test window splitting and walk-forward evaluation infrastructure (explicitly requested to *prevent* overfitting, not enable optimization) is not built. This is flagged as follow-up work, not silently skipped.
- **Indicators are pure Python, not vectorized.** No numpy/pandas dependency was introduced (`ROADMAP.md` Phase 1 hasn't set up the dependency-management baseline this would normally ride on) — fine for the data sizes exercised here, but a real backtest over years of 1-minute data would benefit from vectorization in Phase 7.
- **No multi-timeframe strategies were implemented**, though the infrastructure (`StrategyContext.windows: dict[Timeframe, MarketDataWindow]`, `IStrategy.required_timeframes`) supports declaring more than one; all 5 reference strategies currently declare a single timeframe (H1).
