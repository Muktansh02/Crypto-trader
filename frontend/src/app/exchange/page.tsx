"use client";

import { useCallback, useEffect, useState } from "react";
import {
  ApiError,
  ExchangeStatusResponse,
  connectExchange,
  disconnectExchange,
  getExchangeStatus,
  verifyExchange,
} from "@/lib/api";
import { StatusBadge } from "@/components/StatusBadge";
import { WidgetCard } from "@/components/WidgetCard";

export default function ExchangeConnectionPage() {
  const [status, setStatus] = useState<ExchangeStatusResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [apiKey, setApiKey] = useState("");
  const [apiSecret, setApiSecret] = useState("");
  const [maskedKey, setMaskedKey] = useState<string | null>(null);
  const [connecting, setConnecting] = useState(false);

  const refresh = useCallback(async () => {
    setLoading(true);
    try {
      const s = await getExchangeStatus();
      setStatus(s);
      setError(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load connection status.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  async function onConnect(e: React.FormEvent) {
    e.preventDefault();
    setConnecting(true);
    setNotice(null);
    setError(null);
    try {
      const result = await connectExchange(apiKey, apiSecret);
      // Secrets are cleared immediately from local state — never re-displayed.
      setApiKey("");
      setApiSecret("");
      setMaskedKey(result.masked_api_key);
      setNotice("Connected successfully.");
      await refresh();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to connect.");
    } finally {
      setConnecting(false);
    }
  }

  async function onVerify() {
    setNotice(null);
    setError(null);
    try {
      await verifyExchange();
      setNotice("Credentials verified successfully.");
      await refresh();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Verification failed.");
    }
  }

  async function onDisconnect() {
    setNotice(null);
    setError(null);
    try {
      await disconnectExchange();
      setMaskedKey(null);
      setNotice("Disconnected.");
      await refresh();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to disconnect.");
    }
  }

  const connection = status?.connection;

  return (
    <div className="space-y-8">
      <div>
        <h1 className="text-xl font-semibold">CoinDCX Connection</h1>
        <p className="text-sm text-slate-400 mt-1">
          Read-only account connectivity. Live trading is disabled in this phase
          (live_trading_enabled = {String(status?.live_trading_enabled ?? false)}).
        </p>
      </div>

      {error && <div className="rounded border border-rose-800 bg-rose-950/50 px-4 py-2 text-sm text-rose-300">{error}</div>}
      {notice && <div className="rounded border border-emerald-800 bg-emerald-950/50 px-4 py-2 text-sm text-emerald-300">{notice}</div>}

      <section className="grid grid-cols-1 sm:grid-cols-2 gap-4">
        <WidgetCard title="Connection Status">
          {loading ? (
            <span className="text-slate-500">Loading…</span>
          ) : connection ? (
            <div className="space-y-1">
              <div>
                Authenticated: <StatusBadge label={String(connection.authenticated)} />
              </div>
              <div>
                REST: <StatusBadge label={connection.rest_state} />
              </div>
              <div>
                WebSocket: <StatusBadge label={connection.websocket_state} />
              </div>
            </div>
          ) : (
            <span className="text-slate-500">Unavailable</span>
          )}
        </WidgetCard>

        <WidgetCard title="Last Successful Sync">
          {connection?.last_successful_sync ? (
            new Date(connection.last_successful_sync).toLocaleString()
          ) : (
            <span className="text-slate-500">Never synced</span>
          )}
        </WidgetCard>

        <WidgetCard title="Last Connection Error">
          {connection?.last_error ? (
            <span className="text-rose-300">{connection.last_error}</span>
          ) : (
            <span className="text-slate-500">None</span>
          )}
        </WidgetCard>

        <WidgetCard title="Market Data Health">
          {status && status.market_data_health.length > 0 ? (
            <ul className="space-y-1">
              {status.market_data_health.map((h) => (
                <li key={`${h.exchange}-${h.symbol}-${h.stream}`} className="flex justify-between">
                  <span>
                    {h.symbol} · {h.stream}
                  </span>
                  <StatusBadge label={h.quality} />
                </li>
              ))}
            </ul>
          ) : (
            <span className="text-slate-500">No streams active yet</span>
          )}
        </WidgetCard>
      </section>

      <section className="rounded-lg border border-slate-800 bg-slate-900/60 p-5">
        <h2 className="text-sm font-medium mb-4">Connect / Manage Account</h2>

        <form onSubmit={onConnect} className="grid grid-cols-1 sm:grid-cols-2 gap-4 mb-4">
          <div>
            <label className="block text-sm text-slate-400 mb-1" htmlFor="apiKey">
              CoinDCX API Key
            </label>
            <input
              id="apiKey"
              type="password"
              autoComplete="off"
              value={apiKey}
              onChange={(e) => setApiKey(e.target.value)}
              className="w-full rounded border border-slate-700 bg-slate-950 px-3 py-2 text-sm"
              required
            />
          </div>
          <div>
            <label className="block text-sm text-slate-400 mb-1" htmlFor="apiSecret">
              CoinDCX API Secret
            </label>
            <input
              id="apiSecret"
              type="password"
              autoComplete="off"
              value={apiSecret}
              onChange={(e) => setApiSecret(e.target.value)}
              className="w-full rounded border border-slate-700 bg-slate-950 px-3 py-2 text-sm"
              required
            />
          </div>
          <div className="sm:col-span-2 flex items-center gap-3">
            <button
              type="submit"
              disabled={connecting}
              className="rounded bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 px-4 py-2 text-sm font-medium"
            >
              Connect
            </button>
            <button
              type="button"
              onClick={onVerify}
              className="rounded border border-slate-700 hover:bg-slate-800 px-4 py-2 text-sm font-medium"
            >
              Verify credentials
            </button>
            <button
              type="button"
              onClick={onDisconnect}
              className="rounded border border-rose-800 text-rose-300 hover:bg-rose-950/50 px-4 py-2 text-sm font-medium"
            >
              Disconnect
            </button>
          </div>
        </form>

        {maskedKey && (
          <p className="text-xs text-slate-500">
            Connected with key <span className="font-mono">{maskedKey}</span> — the full key/secret
            are never shown again after submission.
          </p>
        )}
        <p className="text-xs text-slate-600 mt-2">
          Your API secret is sent once, encrypted at rest, and never returned by any API response.
          Create your CoinDCX key with trading permissions disabled if you only intend to use
          this platform for read-only connectivity in this phase.
        </p>
      </section>
    </div>
  );
}
