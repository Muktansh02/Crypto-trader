# API_REFERENCE.md — API Reference

Status: **Auth (minimal), Exchange Connection, Account, Market Data, and Health endpoints are implemented** (backend/app/api/v1/). Everything else below remains **Planned**. Update each entry from "Planned" to "Implemented" (with real request/response schemas) as it ships — do not let this document drift from reality; `ROADMAP.md` Phase 19 includes a full reconciliation pass as a safety net, but every phase should update this incrementally.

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

## 5. Strategies (Planned — Phase 4)

| Method | Path | Description | Min Role |
|---|---|---|---|
| GET | `/api/v1/strategies` | List strategies | viewer |
| POST | `/api/v1/strategies` | Create a strategy (draft status) | trader |
| GET | `/api/v1/strategies/{id}` | Strategy detail + active config | viewer |
| PUT | `/api/v1/strategies/{id}/config` | Update parameters (creates new `strategy_configs` version) | trader |
| POST | `/api/v1/strategies/{id}/enable` | Enable in a given mode (demo/forward_test/live) | trader (live requires MFA step-up) |
| POST | `/api/v1/strategies/{id}/disable` | Disable | trader |

## 6. Risk Configuration (Planned — Phase 5)

| Method | Path | Description | Min Role |
|---|---|---|---|
| GET | `/api/v1/strategies/{id}/risk-profile` | Get risk profile per mode | viewer |
| PUT | `/api/v1/strategies/{id}/risk-profile` | Update risk profile (audit-logged) | admin |
| GET | `/api/v1/risk/kill-switch` | Current kill-switch state | viewer |
| POST | `/api/v1/risk/kill-switch` | Trip/reset the manual kill switch | admin |

## 7. Orders & Execution (Planned — Phase 6, extended Phase 12)

| Method | Path | Description | Min Role |
|---|---|---|---|
| GET | `/api/v1/orders` | List orders (filter by account/strategy/mode/status) | viewer |
| GET | `/api/v1/orders/{id}` | Order detail incl. fills | viewer |
| POST | `/api/v1/orders/{id}/cancel` | Cancel an open order | trader |
| WS | `orders.updates.{account_id}` | Live order/fill status stream | viewer |

Note: there is intentionally no generic "place order" endpoint — orders only originate from an approved `TradeDecision` inside the platform (`ARCHITECTURE.md` §9, §11). Manual/discretionary order placement, if ever supported, is a distinct, explicitly risk-gated future capability and would be documented separately, not layered onto this endpoint set silently.

## 8. Backtesting (Planned — Phase 7)

| Method | Path | Description | Min Role |
|---|---|---|---|
| POST | `/api/v1/backtests` | Start a backtest run (strategy_id, symbol, date range, config) | trader |
| GET | `/api/v1/backtests/{id}` | Backtest run status | viewer |
| GET | `/api/v1/backtests/{id}/results` | Full results (trades, equity curve, metrics) | viewer |

## 9. Forward Testing (Planned — Phase 11)

| Method | Path | Description | Min Role |
|---|---|---|---|
| GET | `/api/v1/forward-tests/{strategy_id}` | Current forward-test status & promotion progress | viewer |
| POST | `/api/v1/forward-tests/{strategy_id}/start` | Begin forward-test run | trader |
| POST | `/api/v1/forward-tests/{strategy_id}/stop` | Stop forward-test run | trader |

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
| GET | `/api/v1/health/ready` | Readiness probe — checks DB connectivity and CoinDCX REST connection state, returns `{"status": "ok"\|"degraded", "checks": {...}}` | Implemented |
| GET | `/metrics` | Prometheus metrics (internal network only) | Planned — Phase 16 |

---

## Status Legend

All endpoints above are currently **Planned**, meaning: specified here, not yet implemented. As each phase in `ROADMAP.md` implements its endpoints, replace the relevant table rows with full request/response schemas (or link to generated OpenAPI docs served by FastAPI at `/api/docs`) and mark them **Implemented**.
