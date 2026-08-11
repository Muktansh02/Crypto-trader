# API_REFERENCE.md — API Reference

Status: **Auth (minimal), Exchange Connection, Account, Market Data, Health, Demo Trading, Backtesting, Market Replay, Strategies (§5), Forecasting (§5a), Risk Configuration (§6), AI Advisory (§6a), and the Research Lab (§6b) endpoints are implemented** (backend/app/api/v1/). Everything else below remains **Planned**. Update each entry from "Planned" to "Implemented" (with real request/response schemas) as it ships — do not let this document drift from reality; `ROADMAP.md` Phase 19 includes a full reconciliation pass as a safety net, but every phase should update this incrementally.

Interactive OpenAPI docs are served by FastAPI at `/api/docs` when the backend is running.

---

## 1. Conventions

- **Base path:** `/api/v1/...` — all endpoints versioned from day one.
- **Format:** JSON request/response bodies; `Content-Type: application/json`.
- **Auth:** Bearer JWT in `Authorization` header, except `/api/v1/auth/*` endpoints. Refresh tokens via `POST /api/v1/auth/refresh`.
- **Errors:** consistent envelope — `{"error": {"code": "string", "message": "string", "details": {...}}}` with appropriate HTTP status codes (400 validation, 401 auth, 403 authorization, 404 not found, 409 conflict, 429 rate-limited, 500 server error).
- **Pagination:** cursor-based for list endpoints — `?cursor=...&limit=...`, response includes `next_cursor`.
- **Idempotency:** mutating endpoints that trigger order placement accept an `Idempotency-Key` header, mapped to `orders.client_order_id`.
- **Real-time:** a single authenticated WebSocket endpoint `/api/v1/ws` multiplexes subscriptions (market data ticks, order/position updates, decision events) via a subscribe/unsubscribe message protocol — avoids one-socket-per-concern sprawl.
- **RBAC:** each endpoint below notes the minimum role required (`viewer` < `trader` < `admin`).

## 2. Auth (Implemented — minimal subset; see `DECISIONS.md` ADR-011)

| Method | Path | Description | Min Role | Status |
|---|---|---|---|---|
| POST | `/api/v1/auth/register` | Create a user account (`email`, `password` min 10 chars) | — (public) | Implemented |
| POST | `/api/v1/auth/login` | Authenticate, issue an access + refresh token pair (JWT, HS256) | — | Implemented |
| POST | `/api/v1/auth/refresh` | Exchange refresh token for new access token | — | Planned |
| POST | `/api/v1/auth/logout` | Invalidate refresh token | viewer | Planned |
| POST | `/api/v1/auth/mfa/enroll` | Begin TOTP MFA enrollment | viewer | Planned |
| POST | `/api/v1/auth/mfa/verify` | Confirm MFA enrollment / step-up auth | viewer | Planned |

There is currently no RBAC — every authenticated user has implicit `trader`-equivalent access to their own account's endpoints only (`accounts.user_id` scoping). "Min Role" above reflects the target design, not enforced behavior yet.

`POST /auth/login` response: `{"access_token": str, "refresh_token": str, "token_type": "bearer"}`. Access tokens expire in 15 minutes, refresh tokens in 7 days (not yet consumable — no `/auth/refresh` endpoint exists yet).

## 3. Exchange Connection & Account (Implemented — read-only only)

No generic `/accounts` CRUD exists yet — connection is CoinDCX-specific and scoped to the authenticated user's implicit single CoinDCX account (auto-created on first `/exchange/connect`).

| Method | Path | Description | Status |
|---|---|---|---|
| POST | `/api/v1/exchange/connect` | Body `{api_key, api_secret}`. Verifies against CoinDCX **before** persisting (encrypted, envelope encryption); returns `{connected: bool, masked_api_key: str}` — the plaintext key/secret are never returned or logged. | Implemented |
| DELETE | `/api/v1/exchange/disconnect` | Revoke stored credentials for the current user's CoinDCX account. Returns `{disconnected: bool}`. | Implemented |
| POST | `/api/v1/exchange/verify` | Re-check stored credentials are still valid against CoinDCX. Returns `{verified: bool}`. | Implemented |
| GET | `/api/v1/exchange/status` | `{connection: ExchangeConnectionStatus, market_data_health: StreamHealth[], live_trading_enabled: false}` | Implemented |
| GET | `/api/v1/account/info` | Canonical `ExchangeAccount` (account id, email, status) from CoinDCX, via stored credentials. | Implemented |
| GET | `/api/v1/account/balances` | `{balances: ExchangeBalance[]}` — `available`/`locked` per currency. | Implemented |

No endpoint places, cancels, or modifies an order, or moves funds — see `ARCHITECTURE.md` §5 and `app/exchanges/base.py`.

## 4. Market Data (Implemented — read-only, all require auth per this platform's convention)

| Method | Path | Description | Status |
|---|---|---|---|
| GET | `/api/v1/market/symbols` | All markets: `{markets: Market[]}` | Implemented |
| GET | `/api/v1/market/symbols/{symbol}` | One market's metadata | Implemented |
| GET | `/api/v1/market/ticker/{symbol}` | Current ticker snapshot | Implemented |
| GET | `/api/v1/market/orderbook/{symbol}?depth=` | Order book (`depth` 1–200, default 50) | Implemented |
| GET | `/api/v1/market/trades/{symbol}?limit=` | Recent trades (`limit` 1–500, default 50) | Implemented |
| GET | `/api/v1/market/candles?symbol=&interval=&start=&end=` | Historical OHLCV. `interval` must be one of `CandleInterval` (`1m`,`5m`,`15m`,`30m`,`1h`,`2h`,`4h`,`6h`,`8h`,`12h`,`1d`,`3d`,`1w`,`1M`) | Implemented |
| WS | `market.ticks.{symbol}` (via `/api/v1/ws`) | Live tick stream subscription (multiplexed WS gateway to the frontend) | Planned — the backend's internal CoinDCX WebSocket manager exists (`app/exchanges/coindcx/websocket.py`) and feeds `MarketDataService`, but nothing re-broadcasts it to frontend clients yet |

## 5. Strategies (Implemented — repo `ROADMAP.md` Phase 4, merged from `phase-6-strategy-signals`; see `DECISIONS.md` ADR-020/ADR-024)

**Status note:** `GET /api/v1/strategies`, `GET /api/v1/strategies/{id}`, `POST /api/v1/signals/generate`, `POST /api/v1/regimes/detect`, and `POST /api/v1/backtests/run` are implemented in `backend/app/api/v1/strategy_routes.py`, mounted under the main `api_router` (so they now share the app's auth middleware config the same as every other route — Min Role below is still aspirational, since RBAC itself isn't implemented, see `DECISIONS.md` ADR-023). Candles are supplied in the request body per call — there is still no `strategy_configs` DB table (strategies are configured per-request via `StrategyConfig`, not persisted). See `docs/strategy-engine.md` §13 for exact request/response shapes. The remaining rows are still Planned.

| Method | Path | Description | Min Role | Status |
|---|---|---|---|---|
| GET | `/api/v1/strategies` | List registered strategies + parameter schemas | viewer | **Implemented** (in-memory, config not persisted) |
| GET | `/api/v1/strategies/{id}` | Strategy detail (params, timeframes, preferred regimes) | viewer | **Implemented** (in-memory, config not persisted) |
| POST | `/api/v1/strategies` | Create a strategy (draft status) | trader | Planned |
| PUT | `/api/v1/strategies/{id}/config` | Update parameters (creates new `strategy_configs` version) | trader | Planned |
| POST | `/api/v1/strategies/{id}/enable` | Enable in a given mode (demo/forward_test/live) | trader (live requires MFA step-up) | Planned |
| POST | `/api/v1/strategies/{id}/disable` | Disable | trader | Planned |
| POST | `/api/v1/signals/generate?strategy_id=...` | Generate one signal from supplied candles | trader | **Implemented** (in-memory) |
| POST | `/api/v1/regimes/detect` | Detect market regime from supplied candles | viewer | **Implemented** (in-memory) |
| POST | `/api/v1/backtests/run?strategy_id=...` | Run the scope-limited backtest runner over supplied candles | trader | **Implemented** (in-memory; a second, independent runner from §8's Backtesting Engine — see `CLAUDE.md` §9 Known Issues) |

## 5a. Forecasting (Implemented — repo `ROADMAP.md` Phase 8, external task spec "Phase 7")

Pre-trained time-series forecasting — an information source for the Strategy Engine, never a trade trigger (`app/forecasting/`; see `docs/model-selection.md`). All endpoints require auth. Nothing in this router prefix can place an order, touch a balance, or read exchange credentials — see `SECURITY.md` and `tests/security/test_forecasting_isolation.py`.

| Method | Path | Description |
|---|---|---|
| GET | `/api/v1/forecasting/models` | List registered model IDs (`baseline-naive`/`baseline-drift`/`baseline-moving-average`/`baseline-ses`/`chronos-bolt-small`) + per-model health |
| POST | `/api/v1/forecasting/forecast` | Generate a forecast (`market`, `exchange`, `interval`, `horizon`, optional `model_id`/`context_candles`/`as_of`) from already-stored candles — never fetches live from the exchange mid-request. Returns a standardized `Forecast` (point predictions, prediction interval where the model supports one, direction, expected return, uncertainty score — see `app/forecasting/schema.py` for what each field does and does not mean). `422` if there's insufficient stored history; `503` if the requested model failed to load (e.g. `chronos-bolt-small` without its optional dependency installed, or an unreachable model hub) |
| GET | `/api/v1/forecasting/forecasts/{market}?limit=` | Recently generated, persisted forecasts for a market |
| GET | `/api/v1/forecasting/health` | Per-model health snapshot (loaded/healthy, forecast/failure counts, last latency) |

Note: forecasting cannot originate a trade by itself. Its only path to influencing a decision is `app.forecasting.trading_evaluation.ForecastAwareStrategy`, which can downgrade an existing strategy signal to HOLD (or leave it unchanged) — never upgrade HOLD to a trade, never bypass the Strategy Engine. That wrapper is not yet wired to any automated order-placement path (no Decision Pipeline exists — repo Phase 10) — see `PROJECT_CONTEXT.md`.

## 6. Risk Configuration (Partially Implemented — see note)

**Status note:** the rows below marked **Implemented** exist today in `backend/app/api/v1/risk_router.py`, without persistence — a single process-lifetime `RiskEngine` instance backs every call. **As of external task label "Phase 12" (DECISIONS.md ADR-032), the six mutating endpoints marked "auth required" below now require a valid bearer token** (`emergency-stop`/`kill-switch` specifically via a DB-independent signature-only check so they stay reachable during a database outage — see `app/api/deps.py::require_authenticated_token`); read-only endpoints remain open. `Min Role` (viewer/trader/admin) is still aspirational — there is no RBAC, only "authenticated or not" (Phase 1 gap, `DECISIONS.md` ADR-023). Per-strategy risk-profile rows (`{id}/risk-profile`) remain Planned since there is no `strategies` DB table yet to key them on (Phase 1). See `docs/risk-engine.md` §11 for exact request/response shapes.

| Method | Path | Description | Min Role | Status |
|---|---|---|---|---|
| GET | `/api/v1/strategies/{id}/risk-profile` | Get risk profile per mode | viewer | Planned |
| PUT | `/api/v1/strategies/{id}/risk-profile` | Update risk profile (audit-logged) | admin | Planned |
| GET | `/api/v1/risk/config` | Current global risk configuration | viewer | **Implemented** (in-memory, no auth) |
| POST | `/api/v1/risk/config/profile` | Switch profile (CONSERVATIVE/BALANCED/AGGRESSIVE), versioned + audit-logged | admin | **Implemented** (in-memory, **auth required**) |
| POST | `/api/v1/risk/evaluate` | Run the Risk Engine gate over a proposed signal → `RiskDecision` | trader | **Implemented** (in-memory, no auth) |
| GET | `/api/v1/risk/exposure` | Current capital/exposure/drawdown snapshot | viewer | **Implemented** (in-memory, no auth) |
| GET | `/api/v1/risk/circuit-breakers` | List all circuit breaker states | viewer | **Implemented** (in-memory, no auth) |
| POST | `/api/v1/risk/circuit-breakers/{type}/reset` | Manually reset a tripped breaker | admin | **Implemented** (in-memory, **auth required**) |
| GET / POST | `/api/v1/risk/emergency-stop` | Get/toggle the global emergency stop | admin | **Implemented** (in-memory; POST **auth required**, DB-independent check) |
| GET | `/api/v1/risk/kill-switch` | Current kill-switch state | viewer | **Implemented** (in-memory, no auth) |
| POST | `/api/v1/risk/kill-switch` | Trip/reset the manual kill switch | admin | **Implemented** (in-memory, **auth required**, DB-independent check) |
| GET | `/api/v1/risk/events/decisions` \| `/rejected` \| `/reduced` | Risk decision audit log (Rejected Trade Explorer) | viewer | **Implemented** (in-memory, no auth) |
| GET | `/api/v1/risk/events/circuit-breakers` \| `/emergency-stop` \| `/config-changes` | Risk event audit trail | viewer | **Implemented** (in-memory, no auth) |
| POST | `/api/v1/risk/equity` | Mark-to-market equity update (drives drawdown breaker) | trader | **Implemented** (in-memory, no auth; bookkeeping hook for the future Execution Engine) |
| POST | `/api/v1/risk/exits` | Record a closed position (releases capital/exposure, updates loss trackers) | trader | **Implemented** (in-memory, no auth; bookkeeping hook for the future Execution Engine) |
| POST | `/api/v1/risk/drawdown/reset` | Manually clear a drawdown-triggered halt | admin | **Implemented** (in-memory, **auth required**) |

## 6a. AI Advisory / LLM Market Intelligence (Partially Implemented — see note)

**Status note:** implemented today in `backend/app/api/v1/ai_router.py`, but **unauthenticated and without persistence** — a fully-formed `DecisionEvidence` packet is supplied in the request body per call (there is no automated market-data/forecast/portfolio/risk ingestion yet to assemble one; the trunk's real Strategy/Forecasting/Risk data isn't wired into evidence construction), the `AuditTrail`/`DecisionCache`/`BudgetGuard` are in-process/in-memory only, and Min Role below is aspirational (not enforced) until Phase 1's JWT auth is applied to this router. Uses `MockLLMProvider` (no network call, no cost) unless `LLM_OPENROUTER_API_KEY` is configured. See `docs/llm-architecture.md` §14 for exact request/response shapes.

| Method | Path | Description | Min Role | Status |
|---|---|---|---|---|
| POST | `/api/v1/ai/analyze` | Run one LLM analysis (`REALTIME_LIGHT`/`TRADE_SETUP`/`PERIODIC_DEEP`) over a supplied evidence packet, returning a validated `LLMDecisionContext` | trader | **Implemented** (in-memory, no auth) |
| GET | `/api/v1/ai/decisions` | List recent decisions from the in-process audit trail (filter by `market`, `limit`) | viewer | **Implemented** (in-memory, no auth) |
| GET | `/api/v1/ai/decisions/{id}` | Decision-inspector detail for one prior decision | viewer | **Implemented** (in-memory, no auth) |
| GET | `/api/v1/ai/budget` | Current daily/monthly LLM spend vs. configured budget, cache hit/miss stats (no secrets) | viewer | **Implemented** (in-memory, no auth) |

Note: this API returns `LLMDecisionContext` objects only — never an order, never a position size. See `ARCHITECTURE.md` §9.4/§9.3 and `docs/llm-architecture.md` §11 for why: every decision still passes through the Risk Engine (§6 above) before anything could reach execution. As of this session, that full pass-through *is* automated end-to-end for a bot that has AI Advisory enabled — see §6b below and `docs/autonomous-demo.md` §3 — though this `/api/v1/ai/analyze` endpoint itself remains a standalone, manually-invoked call, not driven by the orchestrator directly (the orchestrator builds its own evidence and calls the engine in-process, not via HTTP).

## 6b. Autonomous Demo Trading Orchestrator (Implemented — `ROADMAP.md` Phase 10, this session)

Mounted at `/api/v1/orchestrator`, behind the same JWT auth every other authenticated endpoint uses. Bots are held in-process only (`app.state.orchestrator_registry`), not persisted — a process restart loses running bots but never demo account state. See `docs/autonomous-demo.md` for the full design.

| Method | Path | Description | Status |
|---|---|---|---|
| POST | `/api/v1/orchestrator/bots` | Create a bot (server-side-validated `BotConfig`); starts `STOPPED` | **Implemented** |
| GET | `/api/v1/orchestrator/bots` | List the caller's bots + health | **Implemented** |
| GET | `/api/v1/orchestrator/bots/{id}` | One bot's config + health | **Implemented** |
| POST | `/api/v1/orchestrator/bots/{id}/start` | `STOPPED`/`HALTED` -> `RUNNING`; runs `assert_demo_only()` first | **Implemented** |
| POST | `/api/v1/orchestrator/bots/{id}/pause` | `RUNNING`/`DEGRADED` -> `PAUSED` (position monitor keeps running) | **Implemented** |
| POST | `/api/v1/orchestrator/bots/{id}/resume` | `PAUSED` -> `RUNNING` | **Implemented** |
| POST | `/api/v1/orchestrator/bots/{id}/stop` | -> `STOPPED`; cancels background tasks, preserves open positions | **Implemented** |
| POST | `/api/v1/orchestrator/bots/{id}/emergency-stop` | Immediate halt + activates the real `RiskEngine.state.emergency_stop` | **Implemented** |
| POST | `/api/v1/orchestrator/bots/{id}/reset-emergency-stop` | Explicit reset — required before resuming after an emergency stop | **Implemented** |
| GET | `/api/v1/orchestrator/bots/{id}/decisions` | Recent `TradeDecision` audit records (reads the `ExecutionEvent` table) | **Implemented** |

Note: nothing under this prefix can place a *real* order — every bot only ever drives `DemoAccountService`/`DemoExecutionEngine`, never `LiveExecutionEngine`. See `tests/security/test_orchestrator_demo_only.py` for the layered proof, including a full bot lifecycle run with the shared HTTP transport monkeypatched to raise if ever called.

## 6b. Research Lab (Implemented — external task label "Phase 11" originally, "Phase 12" this session; see `docs/research-lab.md`, `DECISIONS.md` ADR-032, ADR-037, ADR-038)

Quantitative research/evaluation harness — every endpoint only ever runs historical, simulated backtests through the same `DemoExecutionEngine` `/api/v1/backtests` uses; nothing here can enable live trading or place an order (`tests/security/test_research_isolation.py`). All endpoints require auth (unlike §6/§6a, this router is mounted through the standard `api_router`/JWT-auth-applying path, not directly on `app`).

| Method | Path | Description |
|---|---|---|
| POST | `/api/v1/research/experiments` | Runs a full experiment synchronously from a supplied `ExperimentConfig` body (ablation across configured variants, optional walk-forward/sensitivity/Monte Carlo/bootstrap/train-validation-test overfitting check), persists it, and returns a summary + warnings + executive summary |
| GET | `/api/v1/research/experiments` | List the current user's experiments |
| GET | `/api/v1/research/experiments/{id}` | Full detail: stored config, per-variant/window runs with their metrics (including `llm_cost_usd`), and every research warning |
| GET | `/api/v1/research/experiments/{id}/report?format=json\|csv\|html` | Export the stored report (JSON is persisted eagerly at run time; CSV/HTML are generated by the CLI's `generate-report` command — see `docs/research-lab.md` §14) |
| POST | `/api/v1/research/compare` | Body `{experiment_ids: [...], criteria?: [...]}` — risk-adjusted ranking across already-run experiments (never by return alone; default criteria `sortino_ratio, max_drawdown_pct, profit_factor, total_return_pct`) |
| GET | `/api/v1/research/stats` | Multiple-testing tracking (task spec §"Multiple Testing Warning"): experiment/strategy/market/configuration counts tested by the current user — see `docs/research-lab.md` §25 |
| POST | `/api/v1/research/candidates` | Creates a `StrategyCandidate` (status `RESEARCH`) from a completed experiment — see `docs/research-lab.md` §19 |
| GET | `/api/v1/research/candidates` | List the current user's candidates, optionally filtered by `?status=` |
| GET | `/api/v1/research/candidates/{id}` | Full detail: config snapshot, evidence summary, review history |
| POST | `/api/v1/research/candidates/{id}/transition` | Non-approval state changes (`RESEARCH`→`CANDIDATE`→`REVIEW_REQUIRED`→`REJECTED`, `APPROVED_FOR_DEMO`→`DEPRECATED`) — structurally rejects `status="APPROVED_FOR_DEMO"` |
| POST | `/api/v1/research/candidates/{id}/approve` | The *only* endpoint that can set `status="APPROVED_FOR_DEMO"` — requires `REVIEW_REQUIRED` state and a non-empty `justification`; records the caller as `reviewed_by`; returns any `REGRESSION` warning against the previous approved version without blocking the approval |

Note: `ExperimentConfig` structurally cannot authorize more than 100% capital deployment or reference a `live_trading` toggle (no such field exists) — see `app/research/config.py`. Nothing in this router (including the candidate-approval endpoints) can start/stop a `ForwardTestSession` or `TradingOrchestrator` bot, or place an order. See `docs/research-lab.md` for the full ablation-variant/methodology reference.

## 7. Orders & Execution — generic/Live (Planned — Phase 6, extended Phase 12)

| Method | Path | Description | Min Role |
|---|---|---|---|
| GET | `/api/v1/orders` | List orders (filter by account/strategy/mode/status) | viewer |
| GET | `/api/v1/orders/{id}` | Order detail incl. fills | viewer |
| POST | `/api/v1/orders/{id}/cancel` | Cancel an open order | trader |
| WS | `orders.updates.{account_id}` | Live order/fill status stream | viewer |

Note: there is intentionally no generic "place order" endpoint — orders only originate from an approved `TradeDecision` inside the platform (`ARCHITECTURE.md` §9, §11). Manual/discretionary order placement against a *real* exchange, if ever supported, is a distinct, explicitly risk-gated future capability and would be documented separately, not layered onto this endpoint set silently. This section is unrelated to §7a below, which is fully simulated.

## 7a. Demo Trading (Implemented — see `DECISIONS.md` ADR-015/ADR-019 for repo-phase mapping)

All endpoints require auth. Every value returned is computed server-side (`app/services/demo_account_service.py`) from the ledger/position/order state in the database — no endpoint accepts a client-supplied balance, price, or P&L (task spec §"Frontend API Safety"). Nothing in this router prefix, or anywhere in the codebase, can place a real CoinDCX order — see `SECURITY.md` and `tests/security/test_no_live_execution.py`.

| Method | Path | Description |
|---|---|---|
| POST | `/api/v1/demo/accounts` | Create a demo account (name, base_currency, initial_capital, risk limits, fee/slippage/latency config) |
| GET | `/api/v1/demo/accounts` | List the current user's demo accounts |
| GET | `/api/v1/demo/accounts/{account_id}` | Get one demo account's configuration |
| POST | `/api/v1/demo/accounts/{account_id}/reset` | Wipe orders/fills/positions/trade journal, restore wallet to `initial_capital` |
| GET | `/api/v1/demo/accounts/{account_id}/portfolio` | Authoritative wallet snapshot: cash/asset/portfolio value, unrealized/realized P&L, fees, return % |
| GET | `/api/v1/demo/accounts/{account_id}/positions?open_only=` | List positions (default open-only) |
| POST | `/api/v1/demo/accounts/{account_id}/positions/{symbol}/close` | Manual full-close (submits a MARKET sell for the entire held quantity) |
| GET | `/api/v1/demo/accounts/{account_id}/orders?symbol=` | List orders |
| POST | `/api/v1/demo/accounts/{account_id}/orders` | Place a manual demo order (`market`/`limit`/`stop_loss`/`take_profit`/`stop_limit`/`trailing_stop`) — simulated fill against live CoinDCX market data (order book if available, else ticker-based fallback) |
| POST | `/api/v1/demo/accounts/{account_id}/orders/{order_id}/cancel` | Cancel an open/partially-filled order; releases its cash/asset reservation |
| POST | `/api/v1/demo/accounts/{account_id}/orders/evaluate?symbol=` | Re-check open conditional/limit orders for `symbol` against the latest market data (triggers stop-loss/take-profit/trailing-stop, retries partial fills) — no background scheduler exists yet, so this is polled explicitly |
| GET | `/api/v1/demo/accounts/{account_id}/trades?limit=` | Trade journal (closed round-trip/partial-close trades, with gross/net P&L, fees, slippage) |

## 7b. Market Replay (Implemented)

A replay session is bound to an existing demo account — fills apply to that account's real ledger/positions/orders via the same path a live manual order uses. This is a request/response REST API, not a persistent connection; "speed" governs how many bars one `advance()` call processes (stored on the session for UI reference) rather than a server-side sleep loop.

| Method | Path | Description |
|---|---|---|
| POST | `/api/v1/replay/sessions` | Create a session (demo_account_id, symbol, interval, start, end, exchange) |
| GET | `/api/v1/replay/sessions` | List the current user's replay sessions |
| GET | `/api/v1/replay/sessions/{id}` | Get one session's state (status, cursor_index, speed) |
| POST | `/api/v1/replay/sessions/{id}/speed` | Set speed (`paused`/`1x`/`2x`/`5x`/`10x`/`50x`/`100x`/`max`) |
| POST | `/api/v1/replay/sessions/{id}/pause` | Pause |
| POST | `/api/v1/replay/sessions/{id}/advance` | Advance `bars` bars (defaults to a count derived from the session's speed); evaluates every open order for the symbol against each bar, returns `{status, cursor_index, progress_pct, bars_processed, fills, trades}` |

## 8. Backtesting (Implemented)

Replays stored historical candles (`GET /market/candles`'s underlying table) through the identical `DemoExecutionEngine` used for live Demo Trading — see `ARCHITECTURE.md` §12. No Strategy Engine exists yet, so a backtest run today has no automated `on_bar` order-placement hook; it validates the execution/portfolio/metrics machinery against real historical data.

| Method | Path | Description |
|---|---|---|
| POST | `/api/v1/backtests` | Run a backtest synchronously (symbol, interval, start, end, initial_capital, exchange, risk limits) — returns the completed result immediately, including metrics |
| GET | `/api/v1/backtests` | List the current user's backtests |
| GET | `/api/v1/backtests/{id}` | Full result: config, summary metrics, trade list, equity curve. Any metric requiring more sample size than available is `null`, never fabricated (see the run's `warnings`) |

`final_capital`, `total_return_pct`, `max_drawdown_pct`, `sharpe_ratio`, `sortino_ratio`, `calmar_ratio`, `win_rate`, `profit_factor` are all nullable — `app/backtesting/metrics.py` labels a metric unavailable rather than guessing when the sample size is insufficient (e.g. no losing trades yet for `profit_factor`, fewer than 2 equity-curve periods for `sharpe_ratio`).

## 9. Forward Testing (Implemented — `ROADMAP.md` Phase 11, this session)

Mounted at `/api/v1/forward-testing`, behind the same JWT auth every other authenticated endpoint uses. Sessions are DB-persisted (`ForwardTestSession`) and restart-recoverable — see `docs/forward-testing.md`. This supersedes the originally-planned `/api/v1/forward-tests/{strategy_id}` shape below with a session-based one (a caller can run several concurrent sessions per strategy, e.g. an LLM-on/LLM-off pair).

| Method | Path | Description | Status |
|---|---|---|---|
| POST | `/api/v1/forward-testing/sessions` | Create a session (server-validated `ForwardTestSessionConfig`); starts `CREATED` | **Implemented** |
| GET | `/api/v1/forward-testing/sessions` | List the caller's sessions | **Implemented** |
| GET | `/api/v1/forward-testing/sessions/{id}` | One session's config + live health (if running in this process) | **Implemented** |
| POST | `/api/v1/forward-testing/sessions/{id}/start` | Validates preconditions (safety/DB/market-data/risk-engine), `CREATED` -> `RUNNING` | **Implemented** |
| POST | `/api/v1/forward-testing/sessions/{id}/pause` | `RUNNING` -> `PAUSED` (market data/health monitoring keep running) | **Implemented** |
| POST | `/api/v1/forward-testing/sessions/{id}/resume` | `PAUSED` -> `RUNNING`; never resets the portfolio | **Implemented** |
| POST | `/api/v1/forward-testing/sessions/{id}/stop` | -> `STOPPED`; historical rows remain immutable | **Implemented** |
| GET | `/api/v1/forward-testing/sessions/{id}/decisions` | Decision journal (every outcome, traded or not; filterable by outcome) | **Implemented** |
| GET | `/api/v1/forward-testing/sessions/{id}/metrics` | Latest rolling metrics per window/market/strategy/regime scope | **Implemented** |
| GET | `/api/v1/forward-testing/sessions/{id}/reconciliation` | Reconciliation run history (NORMAL/WARNING/CRITICAL) | **Implemented** |
| GET | `/api/v1/forward-testing/sessions/{id}/alerts` | Alert history | **Implemented** |
| GET | `/api/v1/forward-testing/sessions/{id}/readiness` | Evaluates + returns all 12 Readiness Engine gates (Phase 12 adds `research_validation`, reading completed Research Lab experiments for the session's strategy — see `docs/research-lab.md` §20) | **Implemented** |
| GET | `/api/v1/forward-testing/sessions/{id}/report?format=json\|csv\|html` | Full report export (PDF not implemented — no PDF library in this repo) | **Implemented** |

Note: nothing under this prefix can place a *real* order — every session only ever drives `DemoAccountService`/`DemoExecutionEngine` via the unmodified `DecisionPipeline`, never `LiveExecutionEngine`. `ForwardTestSessionConfig.mode` is a fixed `Literal["demo"]` — a live configuration cannot even be constructed, let alone submitted. See `tests/security/test_forward_testing_demo_only.py` for the layered proof.

## 10. Decision Audit (Planned — Phase 10)

| Method | Path | Description | Min Role |
|---|---|---|---|
| GET | `/api/v1/decisions` | List decisions (filter by strategy/mode/symbol/time range) | viewer |
| GET | `/api/v1/decisions/{id}` | Full decision detail: contributing signals, risk evaluation, resulting order | viewer |

## 11. Portfolio & Analytics (Planned — Phase 13)

| Method | Path | Description | Min Role |
|---|---|---|---|
| GET | `/api/v1/portfolio/{account_id}/positions` | Current positions | viewer |
| GET | `/api/v1/portfolio/{account_id}/pnl` | Realized/unrealized PnL, equity curve | viewer |
| GET | `/api/v1/analytics/{strategy_id}` | Performance metrics (Sharpe, drawdown, win rate, etc.) for a strategy | viewer |

## 12. Notifications (Planned — Phase 15)

| Method | Path | Description | Min Role |
|---|---|---|---|
| GET | `/api/v1/notifications` | List notifications for current user | viewer |
| PUT | `/api/v1/notifications/preferences` | Configure alert channels/preferences | viewer |

## 13. Health & Observability

| Method | Path | Description | Status |
|---|---|---|---|
| GET | `/api/v1/health` | Liveness probe — `{"status": "ok"}` | Implemented |
| GET | `/api/v1/health/live` | Alias of `/health` under the orchestrator-conventional name | Implemented |
| GET | `/api/v1/health/ready` | Readiness probe — DB, CoinDCX REST, risk engine, demo execution, operational state; returns `{"status", "ready_for_trading", "checks": {...}}` | Implemented |
| GET | `/api/v1/health/detailed` | Component breakdown for the dashboard: operational-state history, latest heartbeat, watchdog restart count/escalation, market-data stream health, recent alerts | Implemented (external "Phase 12", DECISIONS.md ADR-032) |
| GET | `/api/v1/health/version` | App version, git commit, release id, environment, schema migration head, risk-configuration version, safety flags | Implemented (external "Phase 12") |
| GET | `/metrics` | Prometheus metrics (internal network only) | Planned — Phase 16 |

---

## Status Legend

All endpoints above are currently **Planned**, meaning: specified here, not yet implemented. As each phase in `ROADMAP.md` implements its endpoints, replace the relevant table rows with full request/response schemas (or link to generated OpenAPI docs served by FastAPI at `/api/docs`) and mark them **Implemented**.
