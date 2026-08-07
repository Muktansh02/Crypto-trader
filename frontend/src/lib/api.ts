/**
 * Thin typed fetch wrapper for the backend API.
 *
 * Security note (SECURITY.md): the JWT access token is kept in memory +
 * sessionStorage only (cleared on tab close), never a plaintext exchange
 * API key/secret — those never leave the connect form as anything but a
 * one-way POST body; the backend never echoes them back (see
 * ConnectResponse — only a masked key is returned).
 */

const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000/api/v1";
const TOKEN_STORAGE_KEY = "crypto_trader_access_token";

let inMemoryToken: string | null = null;

export function getToken(): string | null {
  if (inMemoryToken) return inMemoryToken;
  if (typeof window !== "undefined") {
    inMemoryToken = window.sessionStorage.getItem(TOKEN_STORAGE_KEY);
  }
  return inMemoryToken;
}

export function setToken(token: string | null): void {
  inMemoryToken = token;
  if (typeof window !== "undefined") {
    if (token) window.sessionStorage.setItem(TOKEN_STORAGE_KEY, token);
    else window.sessionStorage.removeItem(TOKEN_STORAGE_KEY);
  }
}

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
    this.name = "ApiError";
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const token = getToken();
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(init?.headers as Record<string, string> | undefined),
  };
  if (token) headers["Authorization"] = `Bearer ${token}`;

  const response = await fetch(`${API_BASE_URL}${path}`, { ...init, headers });
  if (!response.ok) {
    let message = response.statusText;
    try {
      const body = await response.json();
      message = body?.detail ? JSON.stringify(body.detail) : message;
    } catch {
      // ignore body parse failures, fall back to statusText
    }
    throw new ApiError(response.status, message);
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

// --- Types (mirror backend response shapes; see API_REFERENCE.md) ---

export interface TokenPair {
  access_token: string;
  refresh_token: string;
  token_type: string;
}

export interface ConnectionStatus {
  exchange: string;
  rest_state: string;
  websocket_state: string;
  authenticated: boolean;
  last_successful_sync: string | null;
  last_error: string | null;
  last_error_at: string | null;
  reconnect_attempts: number;
}

export interface StreamHealth {
  exchange: string;
  symbol: string;
  stream: string;
  last_update_at: string | null;
  quality: "live" | "stale" | "unknown" | "invalid";
  connected: boolean;
}

export interface ExchangeStatusResponse {
  connection: ConnectionStatus;
  market_data_health: StreamHealth[];
  live_trading_enabled: boolean;
}

export interface ExchangeBalance {
  currency: string;
  available: string;
  locked: number | string;
}

export interface Market {
  symbol: string;
  exchange_symbol: string;
  base_currency: string;
  target_currency: string;
  status: string;
}

// --- Auth ---

export async function register(email: string, password: string): Promise<void> {
  await request("/auth/register", { method: "POST", body: JSON.stringify({ email, password }) });
}

export async function login(email: string, password: string): Promise<TokenPair> {
  const tokens = await request<TokenPair>("/auth/login", {
    method: "POST",
    body: JSON.stringify({ email, password }),
  });
  setToken(tokens.access_token);
  return tokens;
}

export function logout(): void {
  setToken(null);
}

// --- Exchange connection ---

export async function connectExchange(
  apiKey: string,
  apiSecret: string
): Promise<{ connected: boolean; masked_api_key: string }> {
  return request("/exchange/connect", {
    method: "POST",
    body: JSON.stringify({ api_key: apiKey, api_secret: apiSecret }),
  });
}

export async function disconnectExchange(): Promise<{ disconnected: boolean }> {
  return request("/exchange/disconnect", { method: "DELETE" });
}

export async function verifyExchange(): Promise<{ verified: boolean }> {
  return request("/exchange/verify", { method: "POST" });
}

export async function getExchangeStatus(): Promise<ExchangeStatusResponse> {
  return request("/exchange/status");
}

// --- Account (read-only) ---

export async function getAccountBalances(): Promise<{ balances: ExchangeBalance[] }> {
  return request("/account/balances");
}

// --- Market data (read-only) ---

export async function getMarkets(): Promise<{ markets: Market[] }> {
  return request("/market/symbols");
}
