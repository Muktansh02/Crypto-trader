"use client";

import { useEffect, useState } from "react";
import {
  ApiError,
  BacktestDetail,
  BacktestSummary,
  getBacktest,
  listBacktests,
  runBacktest,
} from "@/lib/api";
import { StatusBadge } from "@/components/StatusBadge";
import { WidgetCard } from "@/components/WidgetCard";

export default function BacktestsPage() {
  const [backtests, setBacktests] = useState<BacktestSummary[] | null>(null);
  const [selected, setSelected] = useState<BacktestDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [running, setRunning] = useState(false);

  const [symbol, setSymbol] = useState("BTC-INR");
  const [interval, setInterval_] = useState("1h");
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [initialCapital, setInitialCapital] = useState("100000");

  async function refresh() {
    try {
      const { backtests } = await listBacktests();
      setBacktests(backtests);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load backtests.");
    }
  }

  useEffect(() => {
    refresh();
  }, []);

  async function onRun(e: React.FormEvent) {
    e.preventDefault();
    setRunning(true);
    setError(null);
    try {
      await runBacktest({
        symbol,
        interval,
        start: new Date(start).toISOString(),
        end: new Date(end).toISOString(),
        initial_capital: initialCapital,
      });
      await refresh();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to run backtest.");
    } finally {
      setRunning(false);
    }
  }

  async function onView(id: string) {
    setError(null);
    try {
      setSelected(await getBacktest(id));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load backtest detail.");
    }
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold">Backtesting</h1>
        <p className="text-sm text-slate-400 mt-1">
          Replays stored historical candles through the same execution engine as Demo Trading —
          no strategy is wired in yet (repo Phase 4), so a backtest here validates the
          execution/portfolio/metrics machinery against historical data with zero trades unless
          orders are placed manually via the API.
        </p>
      </div>

      {error && (
        <div className="rounded border border-rose-800 bg-rose-950/50 px-4 py-2 text-sm text-rose-300">
          {error}
        </div>
      )}

      <section className="rounded-lg border border-slate-800 bg-slate-900/60 p-5">
        <h2 className="text-sm font-medium mb-4">Run a backtest</h2>
        <form onSubmit={onRun} className="grid grid-cols-2 sm:grid-cols-5 gap-4">
          <div>
            <label className="block text-xs text-slate-400 mb-1">Symbol</label>
            <input
              value={symbol}
              onChange={(e) => setSymbol(e.target.value)}
              className="w-full rounded border border-slate-700 bg-slate-950 px-3 py-2 text-sm"
            />
          </div>
          <div>
            <label className="block text-xs text-slate-400 mb-1">Interval</label>
            <select
              value={interval}
              onChange={(e) => setInterval_(e.target.value)}
              className="w-full rounded border border-slate-700 bg-slate-950 px-3 py-2 text-sm"
            >
              {["1m", "5m", "15m", "30m", "1h", "4h", "1d"].map((iv) => (
                <option key={iv} value={iv}>
                  {iv}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="block text-xs text-slate-400 mb-1">Start</label>
            <input
              type="datetime-local"
              value={start}
              onChange={(e) => setStart(e.target.value)}
              required
              className="w-full rounded border border-slate-700 bg-slate-950 px-3 py-2 text-sm"
            />
          </div>
          <div>
            <label className="block text-xs text-slate-400 mb-1">End</label>
            <input
              type="datetime-local"
              value={end}
              onChange={(e) => setEnd(e.target.value)}
              required
              className="w-full rounded border border-slate-700 bg-slate-950 px-3 py-2 text-sm"
            />
          </div>
          <div>
            <label className="block text-xs text-slate-400 mb-1">Initial capital</label>
            <input
              value={initialCapital}
              onChange={(e) => setInitialCapital(e.target.value)}
              inputMode="decimal"
              className="w-full rounded border border-slate-700 bg-slate-950 px-3 py-2 text-sm"
            />
          </div>
          <div className="col-span-2 sm:col-span-5">
            <button
              type="submit"
              disabled={running}
              className="rounded bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 px-4 py-2 text-sm font-medium"
            >
              Run backtest
            </button>
          </div>
        </form>
      </section>

      <section className="rounded-lg border border-slate-800 bg-slate-900/60 overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="text-slate-400 text-xs uppercase">
            <tr>
              <th className="text-left px-4 py-2">Symbol</th>
              <th className="text-left px-4 py-2">Status</th>
              <th className="text-right px-4 py-2">Return %</th>
              <th className="text-right px-4 py-2">Max DD %</th>
              <th className="text-right px-4 py-2">Trades</th>
              <th className="px-4 py-2"></th>
            </tr>
          </thead>
          <tbody>
            {!backtests || backtests.length === 0 ? (
              <tr>
                <td colSpan={6} className="px-4 py-4 text-slate-500 text-center">
                  No backtests yet.
                </td>
              </tr>
            ) : (
              backtests.map((b) => (
                <tr key={b.id} className="border-t border-slate-800">
                  <td className="px-4 py-2">
                    {b.symbol} · {b.interval}
                  </td>
                  <td className="px-4 py-2">
                    <StatusBadge label={b.status} />
                  </td>
                  <td className="px-4 py-2 text-right">{b.total_return_pct ?? "—"}</td>
                  <td className="px-4 py-2 text-right">{b.max_drawdown_pct ?? "—"}</td>
                  <td className="px-4 py-2 text-right">{b.num_trades}</td>
                  <td className="px-4 py-2 text-right">
                    <button
                      onClick={() => onView(b.id)}
                      className="rounded border border-slate-700 hover:bg-slate-800 px-2 py-1 text-xs"
                    >
                      View
                    </button>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </section>

      {selected && (
        <section className="space-y-4">
          <h2 className="text-sm font-medium">
            Backtest detail — {selected.backtest.symbol} ({selected.backtest.interval})
          </h2>
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-4">
            <WidgetCard title="Final Capital">{selected.backtest.final_capital ?? "—"}</WidgetCard>
            <WidgetCard title="Sharpe">{selected.backtest.sharpe_ratio ?? "unavailable"}</WidgetCard>
            <WidgetCard title="Sortino">{selected.backtest.sortino_ratio ?? "unavailable"}</WidgetCard>
            <WidgetCard title="Win Rate">{selected.backtest.win_rate ?? "unavailable"}</WidgetCard>
          </div>
          {selected.backtest.warnings.length > 0 && (
            <div className="rounded border border-amber-800 bg-amber-950/40 px-4 py-2 text-xs text-amber-300">
              <div className="font-medium mb-1">Metric availability notes</div>
              <ul className="list-disc list-inside space-y-0.5">
                {selected.backtest.warnings.map((w, i) => (
                  <li key={i}>{w}</li>
                ))}
              </ul>
            </div>
          )}
          <div className="text-xs text-slate-500">
            Reproducibility: dataset {selected.backtest.dataset_version}, software{" "}
            {selected.backtest.software_version}
          </div>
        </section>
      )}
    </div>
  );
}
