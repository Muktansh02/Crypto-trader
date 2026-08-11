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

// --- Demo Trading (Phase 5) ---------------------------------------------
//
// Everything below talks to /api/v1/demo/*, /api/v1/backtests, and
// /api/v1/replay/* — all simulated-only. The backend computes every
// balance/price/P&L value; nothing here sends a value the server treats as
// authoritative (see backend app/services/demo_account_service.py).

export interface DemoAccount {
  id: string;
  name: string;
  exchange_name: string;
  base_currency: string;
  status: string;
  initial_capital: string;
  max_capital: string | null;
  max_position_size_pct: string;
  max_open_positions: number;
  max_capital_deployed_pct: string;
  maker_fee_bps: string;
  taker_fee_bps: string;
  slippage_model: string;
  slippage_config: Record<string, unknown>;
  latency_ms: number;
  latency_jitter_ms: number;
  created_at: string;
  reset_at: string | null;
}

export interface DemoWalletState {
  account_id: string;
  base_currency: string;
  available_balance: string;
  locked_balance: string;
  cash_value: string;
  asset_value: string;
  portfolio_value: string;
  unrealized_pnl: string;
  realized_pnl: string;
  fees_paid_total: string;
  total_return: string;
  return_pct: string;
  as_of: string;
}

export interface Position {
  position_id: string;
  account_id: string;
  symbol: string;
  quantity: string;
  average_entry_price: string;
  realized_pnl: string;
  fees_paid: string;
  opened_at: string | null;
  closed_at: string | null;
  updated_at: string;
}

export interface Order {
  order_id: string;
  client_order_id: string;
  account_id: string;
  symbol: string;
  side: "buy" | "sell";
  order_type: "market" | "limit" | "stop_loss" | "take_profit" | "stop_limit" | "trailing_stop";
  status: string;
  requested_quantity: string;
  price: string | null;
  stop_price: string | null;
  filled_quantity: string;
  average_fill_price: string | null;
  fees: string;
  slippage_cost: string;
  created_at: string;
  submitted_at: string | null;
  filled_at: string | null;
  cancelled_at: string | null;
  execution_reason: string | null;
  strategy_id: string | null;
  signal_id: string | null;
}

export interface Fill {
  fill_id: string;
  order_id: string;
  quantity: string;
  price: string;
  fee: string;
  slippage: string;
  bid: string | null;
  ask: string | null;
  liquidity_source: string;
  executed_at: string;
}

export interface TradeJournalEntry {
  trade_id: string;
  symbol: string;
  side: string;
  order_type: string;
  entry_price: string;
  exit_price: string;
  quantity: string;
  gross_pnl: string;
  fees: string;
  slippage: string;
  net_pnl: string;
  opened_at: string;
  closed_at: string;
  reason: string;
}

export interface RiskDecision {
  decision_id: string;
  verdict: "approved" | "reduced" | "rejected";
  reason: string;
  allowed_quantity: string | null;
  rules_fired: string[];
}

export interface OrderOutcome {
  order: Order;
  fills: Fill[];
  risk_decision: RiskDecision | null;
}

export interface CreateDemoAccountInput {
  name: string;
  base_currency?: string;
  initial_capital: string;
  max_capital?: string;
  max_position_size_pct?: string;
  max_open_positions?: number;
  max_capital_deployed_pct?: string;
  maker_fee_bps?: string;
  taker_fee_bps?: string;
  slippage_model?: string;
  latency_ms?: number;
}

export async function createDemoAccount(input: CreateDemoAccountInput): Promise<DemoAccount> {
  return request("/demo/accounts", { method: "POST", body: JSON.stringify(input) });
}

export async function listDemoAccounts(): Promise<{ accounts: DemoAccount[] }> {
  return request("/demo/accounts");
}

export async function getDemoAccount(accountId: string): Promise<DemoAccount> {
  return request(`/demo/accounts/${accountId}`);
}

export async function resetDemoAccount(accountId: string): Promise<DemoAccount> {
  return request(`/demo/accounts/${accountId}/reset`, { method: "POST" });
}

export async function getDemoPortfolio(accountId: string): Promise<DemoWalletState> {
  return request(`/demo/accounts/${accountId}/portfolio`);
}

export async function listDemoPositions(
  accountId: string,
  openOnly = true
): Promise<{ positions: Position[] }> {
  return request(`/demo/accounts/${accountId}/positions?open_only=${openOnly}`);
}

export async function closeDemoPosition(accountId: string, symbol: string): Promise<OrderOutcome> {
  return request(`/demo/accounts/${accountId}/positions/${encodeURIComponent(symbol)}/close`, {
    method: "POST",
  });
}

export async function listDemoOrders(accountId: string, symbol?: string): Promise<{ orders: Order[] }> {
  const qs = symbol ? `?symbol=${encodeURIComponent(symbol)}` : "";
  return request(`/demo/accounts/${accountId}/orders${qs}`);
}

export interface PlaceOrderInput {
  symbol: string;
  side: "buy" | "sell";
  order_type: Order["order_type"];
  quantity: string;
  price?: string;
  stop_price?: string;
  trailing_stop?: { trail_percent?: string; trail_amount?: string };
}

export async function placeDemoOrder(accountId: string, input: PlaceOrderInput): Promise<OrderOutcome> {
  return request(`/demo/accounts/${accountId}/orders`, { method: "POST", body: JSON.stringify(input) });
}

export async function cancelDemoOrder(accountId: string, orderId: string): Promise<{ order: Order }> {
  return request(`/demo/accounts/${accountId}/orders/${orderId}/cancel`, { method: "POST" });
}

export async function evaluateOpenOrders(
  accountId: string,
  symbol: string
): Promise<{ results: OrderOutcome[] }> {
  return request(`/demo/accounts/${accountId}/orders/evaluate?symbol=${encodeURIComponent(symbol)}`, {
    method: "POST",
  });
}

export async function listDemoTrades(accountId: string): Promise<{ trades: TradeJournalEntry[] }> {
  return request(`/demo/accounts/${accountId}/trades`);
}

// --- Backtesting ---

export interface BacktestSummary {
  id: string;
  name: string | null;
  symbol: string;
  interval: string;
  status: string;
  initial_capital: string;
  final_capital: string | null;
  total_return_pct: string | null;
  max_drawdown_pct: string | null;
  sharpe_ratio: string | null;
  sortino_ratio: string | null;
  win_rate: string | null;
  profit_factor: string | null;
  num_trades: number;
  warnings: string[];
  dataset_version: string;
  software_version: string;
  created_at: string;
  completed_at: string | null;
}

export interface RunBacktestInput {
  symbol: string;
  interval: string;
  start: string;
  end: string;
  initial_capital: string;
  exchange?: string;
  name?: string;
}

export async function runBacktest(
  input: RunBacktestInput
): Promise<{ backtest: BacktestSummary; metrics: Record<string, unknown> }> {
  return request("/backtests", { method: "POST", body: JSON.stringify(input) });
}

export async function listBacktests(): Promise<{ backtests: BacktestSummary[] }> {
  return request("/backtests");
}

export interface BacktestDetail {
  backtest: BacktestSummary;
  trades: TradeJournalEntry[];
  equity_curve: { time: string; portfolio_value: string }[];
}

export async function getBacktest(backtestId: string): Promise<BacktestDetail> {
  return request(`/backtests/${backtestId}`);
}

// --- Market Replay ---

export interface ReplaySession {
  id: string;
  demo_account_id: string | null;
  symbol: string;
  interval: string;
  exchange: string;
  start_time: string;
  end_time: string;
  initial_capital: string;
  speed: string;
  status: string;
  cursor_index: number;
}

export interface CreateReplaySessionInput {
  demo_account_id: string;
  symbol: string;
  interval: string;
  start: string;
  end: string;
  exchange?: string;
}

export async function createReplaySession(input: CreateReplaySessionInput): Promise<ReplaySession> {
  return request("/replay/sessions", { method: "POST", body: JSON.stringify(input) });
}

export async function listReplaySessions(): Promise<{ sessions: ReplaySession[] }> {
  return request("/replay/sessions");
}

export async function setReplaySpeed(replayId: string, speed: string): Promise<ReplaySession> {
  return request(`/replay/sessions/${replayId}/speed`, {
    method: "POST",
    body: JSON.stringify({ speed }),
  });
}

export async function pauseReplaySession(replayId: string): Promise<ReplaySession> {
  return request(`/replay/sessions/${replayId}/pause`, { method: "POST" });
}

export interface ReplayAdvanceResult {
  status: string;
  cursor_index: number;
  progress_pct: string;
  bars_processed: number;
  fills: number;
  trades: number;
}

export async function advanceReplaySession(
  replayId: string,
  bars?: number
): Promise<ReplayAdvanceResult> {
  return request(`/replay/sessions/${replayId}/advance`, {
    method: "POST",
    body: JSON.stringify(bars ? { bars } : {}),
  });
}

// --- Forecasting (Phase 8) -----------------------------------------------
//
// Talks to /api/v1/forecasting/*. The forecasting layer is an information
// source only — see CLAUDE.md's Phase 8 section and docs/model-selection.md.
// It never places an order; nothing here writes to a demo account.

export interface ForecastModelHealth {
  model_id: string;
  loaded: boolean;
  healthy: boolean;
  last_inference_at: string | null;
  last_inference_latency_ms: number | null;
  forecast_count: number;
  failed_forecast_count: number;
  data_validation_failure_count: number;
  error_count: number;
  last_error: string | null;
}

export interface ListForecastModelsResponse {
  available_model_ids: string[];
  health: Record<string, ForecastModelHealth>;
}

export async function listForecastModels(): Promise<ListForecastModelsResponse> {
  return request("/forecasting/models");
}

export type ForecastHorizon = "5m" | "15m" | "30m" | "1h" | "4h" | "1d";
export type ForecastDirection = "up" | "down" | "flat";
export type ForecastStatus =
  | "success"
  | "rejected_data_quality"
  | "rejected_unsupported_horizon"
  | "error";

export interface PredictionInterval {
  quantile_low: number;
  quantile_high: number;
  lower: number;
  upper: number;
  is_model_native: boolean;
}

export interface ForecastStep {
  step_index: number;
  target_time: string;
  predicted_value: number;
  interval: PredictionInterval | null;
}

export interface ForecastMetadata {
  model_id: string;
  model_version: string;
  model_library_version: string;
  supported_horizons: ForecastHorizon[];
  provides_quantiles: boolean;
  provides_direction_probability: boolean;
  is_baseline: boolean;
  required_context_length: number;
  hardware: string;
}

export interface Forecast {
  forecast_id: string;
  market: string;
  generated_at: string;
  horizon: ForecastHorizon;
  status: ForecastStatus;
  steps: ForecastStep[];
  last_observed_value: number | null;
  expected_return_pct: number | null;
  direction: ForecastDirection | null;
  uncertainty_score: number | null;
  model: ForecastMetadata;
  input_data_timestamp: string | null;
  feature_version: string;
  inference_latency_ms: number | null;
  warnings: string[];
}

export interface GenerateForecastInput {
  market: string;
  exchange?: string;
  interval?: string;
  horizon?: ForecastHorizon;
  model_id?: string;
  context_candles?: number;
  as_of?: string;
}

export async function generateForecast(input: GenerateForecastInput): Promise<Forecast> {
  return request("/forecasting/forecast", { method: "POST", body: JSON.stringify(input) });
}

export interface RecentForecastRow {
  forecast_id: string;
  market: string;
  generated_at: string;
  horizon: ForecastHorizon;
  status: ForecastStatus;
  model_id: string;
  model_version: string;
  last_observed_value: number | null;
  expected_return_pct: number | null;
  direction: ForecastDirection | null;
  uncertainty_score: number | null;
  inference_latency_ms: number | null;
  steps: ForecastStep[];
  warnings: string[];
}

export async function getRecentForecasts(
  market: string,
  limit = 20
): Promise<RecentForecastRow[]> {
  return request(`/forecasting/forecasts/${encodeURIComponent(market)}?limit=${limit}`);
}

// --- Forward Testing / Paper Trading (Phase 11) --------------------------
//
// Talks to /api/v1/forward-testing/*. DEMO-ONLY, real-time paper trading
// through the existing Decision Pipeline -> Risk Engine -> Demo Execution
// stack — see docs/forward-testing.md. No endpoint here can enable live
// trading (mode is always "demo", enforced server-side).

export type ForwardTestSessionStatus =
  | "CREATED"
  | "RUNNING"
  | "PAUSED"
  | "STOPPED"
  | "COMPLETED"
  | "FAILED"
  | "HALTED";

export interface ForwardTestSessionHealth {
  status: ForwardTestSessionStatus;
  started_at: string | null;
  last_market_event_at: string | null;
  last_decision_at: string | null;
  last_reconciliation_at: string | null;
  last_metrics_at: string | null;
  last_error: string | null;
  last_error_at: string | null;
  consecutive_errors: number;
  decisions_evaluated: number;
  orders_placed: number;
  reconciliation_status: "NORMAL" | "WARNING" | "CRITICAL";
  drift_state: "NORMAL" | "WATCH" | "DEGRADED" | "HALTED";
}

export interface ForwardTestSession {
  id: string;
  name: string;
  status: ForwardTestSessionStatus;
  demo_account_id: string;
  markets: string[];
  timeframes: string[];
  strategy_ids: string[];
  starting_capital: string;
  drift_state: string;
  reconciliation_state: string;
  start_time: string | null;
  end_time: string | null;
  stop_reason: string | null;
  baseline_backtest_id: string | null;
  health: ForwardTestSessionHealth | null;
}

export interface CreateForwardTestSessionInput {
  name: string;
  demo_account_id?: string;
  starting_capital?: number;
  markets: string[];
  timeframes?: string[];
  strategy_ids: string[];
  use_forecast?: boolean;
  use_ai_advisory?: boolean;
  risk_profile?: "conservative" | "balanced" | "aggressive";
  baseline_backtest_id?: string;
}

export async function createForwardTestSession(
  input: CreateForwardTestSessionInput
): Promise<ForwardTestSession> {
  return request("/forward-testing/sessions", { method: "POST", body: JSON.stringify(input) });
}

export async function listForwardTestSessions(): Promise<{ sessions: ForwardTestSession[] }> {
  return request("/forward-testing/sessions");
}

export async function getForwardTestSession(sessionId: string): Promise<ForwardTestSession> {
  return request(`/forward-testing/sessions/${sessionId}`);
}

export async function startForwardTestSession(sessionId: string): Promise<ForwardTestSession> {
  return request(`/forward-testing/sessions/${sessionId}/start`, { method: "POST" });
}

export async function pauseForwardTestSession(
  sessionId: string
): Promise<{ status: ForwardTestSessionStatus }> {
  return request(`/forward-testing/sessions/${sessionId}/pause`, { method: "POST" });
}

export async function resumeForwardTestSession(
  sessionId: string
): Promise<{ status: ForwardTestSessionStatus }> {
  return request(`/forward-testing/sessions/${sessionId}/resume`, { method: "POST" });
}

export async function stopForwardTestSession(
  sessionId: string
): Promise<{ status: ForwardTestSessionStatus }> {
  return request(`/forward-testing/sessions/${sessionId}/stop`, { method: "POST" });
}

export interface ForwardTestDecisionRow {
  decision_id: string;
  market: string;
  timeframe: string | null;
  strategy_id: string;
  outcome: string;
  reason: string;
  regime: string | null;
  forecast_direction: string | null;
  llm_stance: string | null;
  risk_status: string | null;
  order_id: string | null;
  decision_at: string;
  execution_latency_ms: number | null;
}

export async function listForwardTestDecisions(
  sessionId: string,
  limit = 100
): Promise<{ decisions: ForwardTestDecisionRow[] }> {
  return request(`/forward-testing/sessions/${sessionId}/decisions?limit=${limit}`);
}

export interface ForwardTestMetricsRow {
  window: string;
  scope_type: string;
  scope_value: string | null;
  sample_size: number;
  insufficient_sample: boolean;
  metrics: Record<string, unknown>;
  computed_at: string;
}

export async function getForwardTestMetrics(
  sessionId: string
): Promise<{ metrics: ForwardTestMetricsRow[] }> {
  return request(`/forward-testing/sessions/${sessionId}/metrics`);
}

export interface ForwardTestReconciliationRun {
  status: "NORMAL" | "WARNING" | "CRITICAL";
  run_at: string;
  mismatches: Record<string, unknown>[];
}

export async function getForwardTestReconciliation(
  sessionId: string
): Promise<{ runs: ForwardTestReconciliationRun[] }> {
  return request(`/forward-testing/sessions/${sessionId}/reconciliation`);
}

export interface ForwardTestAlertRow {
  severity: "INFO" | "WARNING" | "CRITICAL";
  alert_type: string;
  message: string;
  created_at: string;
}

export async function getForwardTestAlerts(
  sessionId: string
): Promise<{ alerts: ForwardTestAlertRow[] }> {
  return request(`/forward-testing/sessions/${sessionId}/alerts`);
}

export interface ReadinessGateResult {
  gate_id: string;
  status: "PASS" | "WATCH" | "FAIL" | "INSUFFICIENT_EVIDENCE";
  source: string;
  source_id: string;
  configuration_version: string | null;
  calculation_method: string;
  detail: Record<string, unknown>;
  evaluated_at: string;
}

export async function getForwardTestReadiness(
  sessionId: string
): Promise<{ gates: ReadinessGateResult[] }> {
  return request(`/forward-testing/sessions/${sessionId}/readiness`);
}

// --- Research Lab (Phase 12 — Quantitative Research & Evaluation Laboratory) ---
// Historical/simulated results only — see docs/research-lab.md. Nothing here
// reflects a prediction or guarantee of future performance.

export interface ResearchWarningRow {
  category: string;
  severity: string;
  message: string;
  created_at?: string;
}

export interface ExperimentSummary {
  id: string;
  experiment_id: string;
  name: string;
  description: string;
  tags: string[];
  status: string;
  config_fingerprint: string;
  git_commit: string | null;
  software_version: string;
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
}

export async function listExperiments(): Promise<{ experiments: ExperimentSummary[] }> {
  return request("/research/experiments");
}

export interface ExperimentRunSummary {
  id: string;
  run_type: string;
  variant: string | null;
  window_index: number | null;
  status: string;
  final_capital: string | null;
  num_trades: number;
  metrics: Record<string, number | null>;
}

export interface ExperimentDetail {
  experiment: ExperimentSummary;
  config: Record<string, unknown>;
  runs: ExperimentRunSummary[];
  warnings: ResearchWarningRow[];
}

export async function getExperiment(experimentId: string): Promise<ExperimentDetail> {
  return request(`/research/experiments/${experimentId}`);
}

export async function runExperiment(
  config: Record<string, unknown>
): Promise<{
  experiment: ExperimentSummary;
  executive_summary: string;
  warnings: ResearchWarningRow[];
  variants_run: string[];
}> {
  return request("/research/experiments", { method: "POST", body: JSON.stringify(config) });
}

export interface RankingRow {
  rank: number;
  experiment_id: string;
  label: string;
  total_return_pct: string | null;
  sortino_ratio: string | null;
  max_drawdown_pct: string | null;
}

export async function compareExperiments(
  experimentIds: string[]
): Promise<{ criteria: string[]; ranking: RankingRow[] }> {
  return request("/research/compare", {
    method: "POST",
    body: JSON.stringify({ experiment_ids: experimentIds }),
  });
}

export interface MultipleTestingStats {
  experiment_count: number;
  distinct_strategy_count: number;
  distinct_market_count: number;
  distinct_configuration_count: number;
}

export async function getMultipleTestingStats(): Promise<MultipleTestingStats> {
  return request("/research/stats");
}

// --- Strategy Candidates (task spec §"Strategy Candidate"/"Human Approval") ---
// The only path from a research result to demo eligibility: Research ->
// Candidate -> Human Review -> Explicit Approval. Nothing here can start a
// bot, place an order, or auto-promote a candidate.

export type StrategyCandidateStatus =
  | "RESEARCH"
  | "CANDIDATE"
  | "REVIEW_REQUIRED"
  | "REJECTED"
  | "APPROVED_FOR_DEMO"
  | "DEPRECATED";

export interface StrategyCandidateSummary {
  id: string;
  experiment_id: string;
  name: string;
  status: StrategyCandidateStatus;
  reviewed_by: string | null;
  reviewed_at: string | null;
  review_notes: string;
  created_at: string;
  updated_at: string;
}

export async function listCandidates(
  status?: StrategyCandidateStatus
): Promise<{ candidates: StrategyCandidateSummary[] }> {
  const suffix = status ? `?status=${encodeURIComponent(status)}` : "";
  return request(`/research/candidates${suffix}`);
}

export async function createCandidate(
  experimentId: string,
  name: string
): Promise<StrategyCandidateSummary> {
  return request("/research/candidates", {
    method: "POST",
    body: JSON.stringify({ experiment_id: experimentId, name }),
  });
}

export async function transitionCandidate(
  candidateId: string,
  newStatus: StrategyCandidateStatus,
  notes = ""
): Promise<StrategyCandidateSummary> {
  return request(`/research/candidates/${candidateId}/transition`, {
    method: "POST",
    body: JSON.stringify({ status: newStatus, notes }),
  });
}

export async function approveCandidate(
  candidateId: string,
  justification: string
): Promise<StrategyCandidateSummary & { regression_warnings: ResearchWarningRow[] }> {
  return request(`/research/candidates/${candidateId}/approve`, {
    method: "POST",
    body: JSON.stringify({ justification }),
  });
}
