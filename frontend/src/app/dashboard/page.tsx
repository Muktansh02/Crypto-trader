"use client";

import { useEffect, useState } from "react";
import {
  ApiError,
  ExchangeBalance,
  ExchangeStatusResponse,
  Market,
  getAccountBalances,
  getExchangeStatus,
  getMarkets,
} from "@/lib/api";
import { StatusBadge } from "@/components/StatusBadge";
import { WidgetCard } from "@/components/WidgetCard";

export default function DashboardPage() {
  const [status, setStatus] = useState<ExchangeStatusResponse | null>(null);
  const [balances, setBalances] = useState<ExchangeBalance[] | null>(null);
  const [markets, setMarkets] = useState<Market[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    (async () => {
      try {
        const s = await getExchangeStatus();
        setStatus(s);
      } catch (err) {
        setError(err instanceof ApiError ? err.message : "Failed to load status.");
      }
      try {
        const b = await getAccountBalances();
        setBalances(b.balances);
      } catch {
        setBalances(null); // no account connected yet — not a page-level error
      }
      try {
        const m = await getMarkets();
        setMarkets(m.markets);
      } catch {
        setMarkets(null);
      }
    })();
  }, []);

  const connection = status?.connection;
  const nonZeroBalances = (balances ?? []).filter((b) => Number(b.available) > 0 || Number(b.locked) > 0);

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold">Dashboard</h1>
        <p className="text-sm text-slate-400 mt-1">
          Read-only overview. No trading controls are available in this phase.
        </p>
      </div>

      {error && (
        <div className="rounded border border-rose-800 bg-rose-950/50 px-4 py-2 text-sm text-rose-300">
          {error}
        </div>
      )}

      <section className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <WidgetCard title="Exchange Status">
          <StatusBadge label={connection ? String(connection.authenticated) : "unknown"} />
        </WidgetCard>

        <WidgetCard title="API Status">
          <StatusBadge label={connection?.rest_state ?? "unknown"} />
        </WidgetCard>

        <WidgetCard title="WebSocket Status">
          <StatusBadge label={connection?.websocket_state ?? "unknown"} />
        </WidgetCard>

        <WidgetCard title="Market Data Status">
          {status && status.market_data_health.length > 0 ? (
            <StatusBadge
              label={status.market_data_health.every((h) => h.quality === "live") ? "live" : "degraded"}
            />
          ) : (
            <span className="text-slate-500">No active streams</span>
          )}
        </WidgetCard>

        <WidgetCard title="Account Sync Status">
          <StatusBadge label={connection?.authenticated ? "synced" : "not connected"} />
        </WidgetCard>

        <WidgetCard title="Last Sync">
          {connection?.last_successful_sync ? (
            new Date(connection.last_successful_sync).toLocaleString()
          ) : (
            <span className="text-slate-500">Never</span>
          )}
        </WidgetCard>

        <WidgetCard title="Available Balance">
          {balances ? (
            nonZeroBalances.length > 0 ? (
              <ul className="space-y-0.5">
                {nonZeroBalances.map((b) => (
                  <li key={b.currency}>
                    {b.currency}: {b.available}
                  </li>
                ))}
              </ul>
            ) : (
              <span className="text-slate-500">No balances</span>
            )
          ) : (
            <span className="text-slate-500">Connect an account to view</span>
          )}
        </WidgetCard>

        <WidgetCard title="Locked Balance">
          {balances ? (
            <ul className="space-y-0.5">
              {nonZeroBalances.map((b) => (
                <li key={b.currency}>
                  {b.currency}: {b.locked}
                </li>
              ))}
            </ul>
          ) : (
            <span className="text-slate-500">Connect an account to view</span>
          )}
        </WidgetCard>
      </section>

      <WidgetCard title="Connected Markets">
        {markets && markets.length > 0 ? (
          <div className="flex flex-wrap gap-2">
            {markets.slice(0, 40).map((m) => (
              <span
                key={m.symbol}
                className="rounded border border-slate-700 bg-slate-950 px-2 py-1 text-xs"
              >
                {m.symbol}
              </span>
            ))}
            {markets.length > 40 && (
              <span className="text-xs text-slate-500">+{markets.length - 40} more</span>
            )}
          </div>
        ) : (
          <span className="text-slate-500">No market data loaded</span>
        )}
      </WidgetCard>
    </div>
  );
}
