# API_REFERENCE.md — API Reference

Status: **Auth, User Profile, Settings, Secure API Credential Vault, Admin foundation, and Health endpoints are implemented** (`backend/app/api/v1/`). Everything from §7 (Accounts & Exchange Credentials, superseded in part — see note) onward remains **Planned**. Full request/response schemas for implemented endpoints are generated automatically at `/api/docs` (OpenAPI) when the API is running; this document gives the endpoint catalog and RBAC map. `ROADMAP.md` Phase 19 includes a full reconciliation pass as a safety net, but every phase should update this incrementally.

---

## 1. Conventions

- **Base path:** `/api/v1/...` — all endpoints versioned from day one.
- **Format:** JSON request/response bodies; `Content-Type: application/json`.
- **Auth:** Bearer JWT in `Authorization` header, except `/api/v1/auth/*` endpoints. Refresh tokens via `POST /api/v1/auth/refresh`.
- **Errors:** consistent envelope — `{"error": {"code": "string", "message": "string", "details": {...}}}` with appropriate HTTP status codes (400 validation, 401 auth, 403 authorization, 404 not found, 409 conflict, 429 rate-limited, 500 server error).
- **Pagination:** implemented endpoints in this phase (Admin's user/audit-log listings) use simple `?limit=&offset=` — small, bounded datasets at this stage. Cursor-based (`?cursor=...&limit=...`, response `next_cursor`) remains the target convention for high-volume endpoints (orders, candles, decisions) in later phases; reconcile this note when those ship.
- **Idempotency:** mutating endpoints that trigger order placement accept an `Idempotency-Key` header, mapped to `orders.client_order_id`. Not yet applicable — no order endpoints exist.
- **Real-time:** a single authenticated WebSocket endpoint `/api/v1/ws` multiplexes subscriptions (market data ticks, order/position updates, decision events) via a subscribe/unsubscribe message protocol — avoids one-socket-per-concern sprawl. Not yet implemented.
- **RBAC:** each endpoint below notes the minimum permission required. Implemented endpoints enforce fine-grained permission codes (`DECISIONS.md` ADR-009, `app/domain/user.Permission`), summarized here by the closest `viewer`/`trader`/`admin` role for readability — see `SECURITY.md` §3 for the real permission codes.

## 2. Auth — **Implemented**

| Method | Path | Description | Min Role |
|---|---|---|---|
| POST | `/api/v1/auth/register` | Create a user account (issues an email-verification token) | — (public, rate-limited) |
| POST | `/api/v1/auth/login` | Authenticate, issue access+refresh tokens | — (public, rate-limited, account-lockout enforced) |
| POST | `/api/v1/auth/refresh` | Rotate refresh token, issue new access+refresh pair | — (valid refresh token required; reuse of a rotated token revokes the session family) |
| POST | `/api/v1/auth/logout` | Revoke one refresh token | — (valid refresh token required) |
| POST | `/api/v1/auth/logout-everywhere` | Revoke every active session for the current user | viewer |
| POST | `/api/v1/auth/password/change` | Change password (requires current password) | viewer |
| POST | `/api/v1/auth/password/reset-request` | Request a password-reset email | — (public, rate-limited, does not leak account existence) |
| POST | `/api/v1/auth/password/reset-confirm` | Complete a password reset with a token | — (public; token is the credential) |
| POST | `/api/v1/auth/email/verify-request` | Re-send the email-verification token | viewer |
| POST | `/api/v1/auth/email/verify-confirm` | Confirm email with a token | — (public; token is the credential) |
| GET | `/api/v1/auth/sessions` | List the current user's active refresh-token sessions | viewer |

MFA enrollment/verification endpoints are **not implemented** this phase — see `SECURITY.md` §13.

## 3. User Profile — **Implemented**

| Method | Path | Description | Min Role |
|---|---|---|---|
| GET | `/api/v1/users/me` | Get the current user's profile | viewer |
| PUT | `/api/v1/users/me` | Update profile fields (name, timezone, currency/theme preference) | viewer |
| DELETE | `/api/v1/users/me` | Soft-delete the current user's account | viewer |

## 4. Settings — **Implemented**

Centralized settings module covering user, trading, risk, notification, dashboard, and (for future phases) AI/forecasting preferences in one resource.

| Method | Path | Description | Min Role |
|---|---|---|---|
| GET | `/api/v1/settings/me` | Get current user's settings (creates defaults on first access) | viewer |
| PUT | `/api/v1/settings/me` | Partially update settings (only provided groups are touched) | viewer |

## 5. Secure API Credential Vault — **Implemented**

Never returns plaintext or ciphertext — only a masked preview and metadata. See `SECURITY.md` §2 and `DECISIONS.md` ADR-011 for the encryption design.

| Method | Path | Description | Min Role |
|---|---|---|---|
| GET | `/api/v1/credentials` | List the current user's active credentials (masked) | viewer |
| POST | `/api/v1/credentials` | Store new encrypted exchange API credentials | trader |
| POST | `/api/v1/credentials/{credential_id}/rotate` | Rotate a credential (creates a new version, deactivates the old one) | trader |
| DELETE | `/api/v1/credentials/{credential_id}` | Revoke a credential | trader |

Supported `exchange_name` values today: `coindcx`, `binance`, `kraken`, `coinbase`, `bybit`, `okx` (`app/domain/credential.SupportedExchange`) — adapters for all but CoinDCX (Phase 2) don't exist yet; the vault stores credentials for any of them without a schema change, per `ARCHITECTURE.md` §5.

## 6. Admin Foundation — **Implemented (API only, no dashboard UI)**

| Method | Path | Description | Min Role |
|---|---|---|---|
| GET | `/api/v1/admin/users` | List users | admin |
| PUT | `/api/v1/admin/users/{user_id}/status` | Change a user's account status (activate/suspend/deactivate) | admin |
| POST | `/api/v1/admin/users/{user_id}/roles` | Assign a role to a user | admin |
| DELETE | `/api/v1/admin/users/{user_id}/roles/{role_id}` | Remove a role from a user | admin |
| GET | `/api/v1/admin/audit-log` | List recent audit log entries | admin |

There is currently no bootstrap path to create the *first* admin — see `SECURITY.md` §13.

## 7. Health & Observability — **Implemented (partial)**

| Method | Path | Description | Min Role |
|---|---|---|---|
| GET | `/api/v1/health` | Liveness probe | — (public, no sensitive data) |
| GET | `/api/v1/health/ready` | Readiness probe (DB connectivity) | — |
| GET | `/metrics` | Prometheus metrics (internal network only) | Planned — Phase 16 |

## 8. Accounts & Exchange Credentials (Planned — Phase 2)

**Superseded in part:** the original plan scoped exchange credentials to an `accounts` entity; this phase implements the vault directly against `users` (see §5 above and `DATABASE.md` §3 note on `account_id` vs `user_id`) since `accounts` doesn't exist yet. Phase 2 must reconcile the two — either introduce `accounts` and migrate, or fold the `accounts` concept into what already exists.

| Method | Path | Description | Min Role |
|---|---|---|---|
| GET | `/api/v1/accounts` | List accounts for current user | viewer |
| POST | `/api/v1/accounts` | Create an account bound to an exchange | trader |
| GET | `/api/v1/accounts/{account_id}/balance` | Current balance (live from exchange adapter, cached) | viewer |

## 9. Market Data (Planned — Phase 3)

| Method | Path | Description | Min Role |
|---|---|---|---|
| GET | `/api/v1/market/symbols` | List supported trading symbols | viewer |
| GET | `/api/v1/market/candles` | Historical OHLCV (`symbol`, `interval`, `start`, `end`) | viewer |
| GET | `/api/v1/market/ticker/{symbol}` | Current ticker snapshot | viewer |
| WS | `market.ticks.{symbol}` (via `/api/v1/ws`) | Live tick stream subscription | viewer |

## 10. Strategies (Planned — Phase 4)

| Method | Path | Description | Min Role |
|---|---|---|---|
| GET | `/api/v1/strategies` | List strategies | viewer |
| POST | `/api/v1/strategies` | Create a strategy (draft status) | trader |
| GET | `/api/v1/strategies/{id}` | Strategy detail + active config | viewer |
| PUT | `/api/v1/strategies/{id}/config` | Update parameters (creates new `strategy_configs` version) | trader |
| POST | `/api/v1/strategies/{id}/enable` | Enable in a given mode (demo/forward_test/live) | trader (live requires MFA step-up) |
| POST | `/api/v1/strategies/{id}/disable` | Disable | trader |

## 11. Risk Configuration (Planned — Phase 5)

| Method | Path | Description | Min Role |
|---|---|---|---|
| GET | `/api/v1/strategies/{id}/risk-profile` | Get risk profile per mode | viewer |
| PUT | `/api/v1/strategies/{id}/risk-profile` | Update risk profile (audit-logged) | admin |
| GET | `/api/v1/risk/kill-switch` | Current kill-switch state | viewer |
| POST | `/api/v1/risk/kill-switch` | Trip/reset the manual kill switch | admin |

## 12. Orders & Execution (Planned — Phase 6, extended Phase 12)

| Method | Path | Description | Min Role |
|---|---|---|---|
| GET | `/api/v1/orders` | List orders (filter by account/strategy/mode/status) | viewer |
| GET | `/api/v1/orders/{id}` | Order detail incl. fills | viewer |
| POST | `/api/v1/orders/{id}/cancel` | Cancel an open order | trader |
| WS | `orders.updates.{account_id}` | Live order/fill status stream | viewer |

Note: there is intentionally no generic "place order" endpoint — orders only originate from an approved `TradeDecision` inside the platform (`ARCHITECTURE.md` §9, §11). Manual/discretionary order placement, if ever supported, is a distinct, explicitly risk-gated future capability and would be documented separately, not layered onto this endpoint set silently.

## 13. Backtesting (Planned — Phase 7)

| Method | Path | Description | Min Role |
|---|---|---|---|
| POST | `/api/v1/backtests` | Start a backtest run (strategy_id, symbol, date range, config) | trader |
| GET | `/api/v1/backtests/{id}` | Backtest run status | viewer |
| GET | `/api/v1/backtests/{id}/results` | Full results (trades, equity curve, metrics) | viewer |

## 14. Forward Testing (Planned — Phase 11)

| Method | Path | Description | Min Role |
|---|---|---|---|
| GET | `/api/v1/forward-tests/{strategy_id}` | Current forward-test status & promotion progress | viewer |
| POST | `/api/v1/forward-tests/{strategy_id}/start` | Begin forward-test run | trader |
| POST | `/api/v1/forward-tests/{strategy_id}/stop` | Stop forward-test run | trader |

## 15. Decision Audit (Planned — Phase 10)

| Method | Path | Description | Min Role |
|---|---|---|---|
| GET | `/api/v1/decisions` | List decisions (filter by strategy/mode/symbol/time range) | viewer |
| GET | `/api/v1/decisions/{id}` | Full decision detail: contributing signals, risk evaluation, resulting order | viewer |

## 16. Portfolio & Analytics (Planned — Phase 13)

| Method | Path | Description | Min Role |
|---|---|---|---|
| GET | `/api/v1/portfolio/{account_id}/positions` | Current positions | viewer |
| GET | `/api/v1/portfolio/{account_id}/pnl` | Realized/unrealized PnL, equity curve | viewer |
| GET | `/api/v1/analytics/{strategy_id}` | Performance metrics (Sharpe, drawdown, win rate, etc.) for a strategy | viewer |

## 17. Notifications (Planned — Phase 15)

| Method | Path | Description | Min Role |
|---|---|---|---|
| GET | `/api/v1/notifications` | List notifications for current user | viewer |
| PUT | `/api/v1/notifications/preferences` | Configure alert channels/preferences | viewer |

---

## Status Legend

Each section above is marked **Implemented** or **Planned**. For implemented endpoints, full request/response schemas are available at `/api/docs` (OpenAPI, generated from the running API) rather than duplicated here. As each remaining phase in `ROADMAP.md` implements its endpoints, add a row here and mark the section **Implemented**.
