# API_REFERENCE.md — API Reference

Status: **no endpoints implemented yet.** This document defines the API conventions and the planned endpoint catalog so implementation is consistent. Update each entry from "Planned" to "Implemented" (with real request/response schemas) as it ships — do not let this document drift from reality; `ROADMAP.md` Phase 19 includes a full reconciliation pass as a safety net, but every phase should update this incrementally.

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

## 2. Auth (Planned — Phase 1)

| Method | Path | Description | Min Role |
|---|---|---|---|
| POST | `/api/v1/auth/register` | Create a user account | — (public, subject to registration policy) |
| POST | `/api/v1/auth/login` | Authenticate, issue access+refresh tokens | — |
| POST | `/api/v1/auth/refresh` | Exchange refresh token for new access token | — |
| POST | `/api/v1/auth/logout` | Invalidate refresh token | viewer |
| POST | `/api/v1/auth/mfa/enroll` | Begin TOTP MFA enrollment | viewer |
| POST | `/api/v1/auth/mfa/verify` | Confirm MFA enrollment / step-up auth | viewer |

## 3. Accounts & Exchange Credentials (Planned — Phase 2)

| Method | Path | Description | Min Role |
|---|---|---|---|
| GET | `/api/v1/accounts` | List accounts for current user | viewer |
| POST | `/api/v1/accounts` | Create an account bound to an exchange | trader |
| POST | `/api/v1/accounts/{account_id}/credentials` | Store encrypted exchange API credentials | trader |
| DELETE | `/api/v1/accounts/{account_id}/credentials` | Revoke stored credentials | trader |
| GET | `/api/v1/accounts/{account_id}/balance` | Current balance (live from exchange adapter, cached) | viewer |

## 4. Market Data (Planned — Phase 3)

| Method | Path | Description | Min Role |
|---|---|---|---|
| GET | `/api/v1/market/symbols` | List supported trading symbols | viewer |
| GET | `/api/v1/market/candles` | Historical OHLCV (`symbol`, `interval`, `start`, `end`) | viewer |
| GET | `/api/v1/market/ticker/{symbol}` | Current ticker snapshot | viewer |
| WS | `market.ticks.{symbol}` (via `/api/v1/ws`) | Live tick stream subscription | viewer |

## 5. Strategies (Partially Implemented — see note)

**Status note:** `GET /api/v1/strategies`, `GET /api/v1/strategies/{id}`, `POST /api/v1/signals/generate`, `POST /api/v1/regimes/detect`, and `POST /api/v1/backtests/run` are implemented today in `backend/app/api/v1/router.py`, but **unauthenticated and without persistence** — candles are supplied in the request body per call, there is no `strategy_configs` DB table yet, and Min Role below is aspirational (not enforced) until Phase 1 auth exists. See `docs/strategy-engine.md` §13 for exact request/response shapes. The remaining rows are still Planned.

| Method | Path | Description | Min Role | Status |
|---|---|---|---|---|
| GET | `/api/v1/strategies` | List registered strategies + parameter schemas | viewer | **Implemented** (in-memory, no auth) |
| GET | `/api/v1/strategies/{id}` | Strategy detail (params, timeframes, preferred regimes) | viewer | **Implemented** (in-memory, no auth) |
| POST | `/api/v1/strategies` | Create a strategy (draft status) | trader | Planned |
| PUT | `/api/v1/strategies/{id}/config` | Update parameters (creates new `strategy_configs` version) | trader | Planned |
| POST | `/api/v1/strategies/{id}/enable` | Enable in a given mode (demo/forward_test/live) | trader (live requires MFA step-up) | Planned |
| POST | `/api/v1/strategies/{id}/disable` | Disable | trader | Planned |
| POST | `/api/v1/signals/generate?strategy_id=...` | Generate one signal from supplied candles | trader | **Implemented** (in-memory, no auth) |
| POST | `/api/v1/regimes/detect` | Detect market regime from supplied candles | viewer | **Implemented** (in-memory, no auth) |
| POST | `/api/v1/backtests/run?strategy_id=...` | Run the scope-limited backtest runner over supplied candles | trader | **Implemented** (in-memory, no auth; not the full Phase 7 Backtesting Engine) |

## 6. Risk Configuration (Partially Implemented — see note)

**Status note:** the rows below marked **Implemented** exist today in `backend/app/api/v1/risk_router.py`, but **unauthenticated and without persistence** — a single process-lifetime `RiskEngine` instance backs every call, and `Min Role` is aspirational (not enforced) until Phase 1 auth exists. Per-strategy risk-profile rows (`{id}/risk-profile`) remain Planned since there is no `strategies` DB table yet to key them on (Phase 1). See `docs/risk-engine.md` §11 for exact request/response shapes.

| Method | Path | Description | Min Role | Status |
|---|---|---|---|---|
| GET | `/api/v1/strategies/{id}/risk-profile` | Get risk profile per mode | viewer | Planned |
| PUT | `/api/v1/strategies/{id}/risk-profile` | Update risk profile (audit-logged) | admin | Planned |
| GET | `/api/v1/risk/config` | Current global risk configuration | viewer | **Implemented** (in-memory, no auth) |
| POST | `/api/v1/risk/config/profile` | Switch profile (CONSERVATIVE/BALANCED/AGGRESSIVE), versioned + audit-logged | admin | **Implemented** (in-memory, no auth) |
| POST | `/api/v1/risk/evaluate` | Run the Risk Engine gate over a proposed signal → `RiskDecision` | trader | **Implemented** (in-memory, no auth) |
| GET | `/api/v1/risk/exposure` | Current capital/exposure/drawdown snapshot | viewer | **Implemented** (in-memory, no auth) |
| GET | `/api/v1/risk/circuit-breakers` | List all circuit breaker states | viewer | **Implemented** (in-memory, no auth) |
| POST | `/api/v1/risk/circuit-breakers/{type}/reset` | Manually reset a tripped breaker | admin | **Implemented** (in-memory, no auth) |
| GET / POST | `/api/v1/risk/emergency-stop` | Get/toggle the global emergency stop | admin | **Implemented** (in-memory, no auth) |
| GET | `/api/v1/risk/kill-switch` | Current kill-switch state | viewer | **Implemented** (in-memory, no auth) |
| POST | `/api/v1/risk/kill-switch` | Trip/reset the manual kill switch | admin | **Implemented** (in-memory, no auth) |
| GET | `/api/v1/risk/events/decisions` \| `/rejected` \| `/reduced` | Risk decision audit log (Rejected Trade Explorer) | viewer | **Implemented** (in-memory, no auth) |
| GET | `/api/v1/risk/events/circuit-breakers` \| `/emergency-stop` \| `/config-changes` | Risk event audit trail | viewer | **Implemented** (in-memory, no auth) |
| POST | `/api/v1/risk/equity` | Mark-to-market equity update (drives drawdown breaker) | trader | **Implemented** (in-memory, no auth; bookkeeping hook for the future Execution Engine) |
| POST | `/api/v1/risk/exits` | Record a closed position (releases capital/exposure, updates loss trackers) | trader | **Implemented** (in-memory, no auth; bookkeeping hook for the future Execution Engine) |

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

## 13. Health & Observability (Planned — Phase 1 / 16)

| Method | Path | Description | Min Role |
|---|---|---|---|
| GET | `/api/v1/health` | Liveness probe | — (public, no sensitive data) |
| GET | `/api/v1/health/ready` | Readiness probe (DB/Redis/exchange connectivity) | — |
| GET | `/metrics` | Prometheus metrics (internal network only) | — (network-restricted, not user-role-gated) |

---

## Status Legend

All endpoints above are currently **Planned**, meaning: specified here, not yet implemented. As each phase in `ROADMAP.md` implements its endpoints, replace the relevant table rows with full request/response schemas (or link to generated OpenAPI docs served by FastAPI at `/api/docs`) and mark them **Implemented**.
