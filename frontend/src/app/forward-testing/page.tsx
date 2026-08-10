"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import {
  ApiError,
  ForwardTestSession,
  createForwardTestSession,
  listForwardTestSessions,
} from "@/lib/api";
import { WidgetCard } from "@/components/WidgetCard";
import { StatusBadge } from "@/components/StatusBadge";

const KNOWN_STRATEGY_IDS = ["trend-following", "momentum", "mean-reversion", "breakout", "dca"];

export default function ForwardTestingOverviewPage() {
  const [sessions, setSessions] = useState<ForwardTestSession[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);

  const [name, setName] = useState("My Forward Test");
  const [markets, setMarkets] = useState("BTC-USDT");
  const [strategyIds, setStrategyIds] = useState<string[]>(["trend-following"]);
  const [startingCapital, setStartingCapital] = useState("100000");
  const [riskProfile, setRiskProfile] = useState<"conservative" | "balanced" | "aggressive">(
    "conservative"
  );
  const [useForecast, setUseForecast] = useState(false);
  const [useAiAdvisory, setUseAiAdvisory] = useState(false);

  async function refresh() {
    try {
      const { sessions } = await listForwardTestSessions();
      setSessions(sessions);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load forward-test sessions.");
    }
  }

  useEffect(() => {
    refresh();
  }, []);

  function toggleStrategy(id: string) {
    setStrategyIds((prev) =>
      prev.includes(id) ? prev.filter((s) => s !== id) : [...prev, id]
    );
  }

  async function onCreate(e: React.FormEvent) {
    e.preventDefault();
    setCreating(true);
    setError(null);
    try {
      await createForwardTestSession({
        name,
        markets: markets
          .split(",")
          .map((m) => m.trim())
          .filter(Boolean),
        strategy_ids: strategyIds,
        starting_capital: Number(startingCapital),
        risk_profile: riskProfile,
        use_forecast: useForecast,
        use_ai_advisory: useAiAdvisory,
      });
      await refresh();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to create forward-test session.");
    } finally {
      setCreating(false);
    }
  }

  return (
    <div className="space-y-8">
      <div>
        <h1 className="text-xl font-semibold">Forward Testing — Overview</h1>
        <p className="text-sm text-slate-400 mt-1">
          Real-time paper trading through the real Decision Pipeline → Risk Engine → Demo
          Execution stack. DEMO-ONLY — no real order is ever placed; see{" "}
          <span className="text-slate-300">SECURITY.md §11d</span>.
        </p>
      </div>

      {error && (
        <div className="rounded border border-rose-800 bg-rose-950/50 px-4 py-2 text-sm text-rose-300">
          {error}
        </div>
      )}

      <WidgetCard title="New forward-test session">
        <form onSubmit={onCreate} className="grid grid-cols-2 gap-4">
          <label className="flex flex-col gap-1 text-xs text-slate-400">
            Name
            <input
              className="rounded border border-slate-700 bg-slate-950 px-2 py-1.5 text-slate-100"
              value={name}
              onChange={(e) => setName(e.target.value)}
              required
            />
          </label>
          <label className="flex flex-col gap-1 text-xs text-slate-400">
            Markets (comma-separated)
            <input
              className="rounded border border-slate-700 bg-slate-950 px-2 py-1.5 text-slate-100"
              value={markets}
              onChange={(e) => setMarkets(e.target.value)}
              required
            />
          </label>
          <label className="flex flex-col gap-1 text-xs text-slate-400">
            Starting capital
            <input
              className="rounded border border-slate-700 bg-slate-950 px-2 py-1.5 text-slate-100"
              value={startingCapital}
              onChange={(e) => setStartingCapital(e.target.value)}
              inputMode="decimal"
            />
          </label>
          <label className="flex flex-col gap-1 text-xs text-slate-400">
            Risk profile
            <select
              className="rounded border border-slate-700 bg-slate-950 px-2 py-1.5 text-slate-100"
              value={riskProfile}
              onChange={(e) =>
                setRiskProfile(e.target.value as "conservative" | "balanced" | "aggressive")
              }
            >
              <option value="conservative">Conservative</option>
              <option value="balanced">Balanced</option>
              <option value="aggressive">Aggressive</option>
            </select>
          </label>

          <div className="col-span-2 flex flex-col gap-1 text-xs text-slate-400">
            Strategies
            <div className="flex flex-wrap gap-3">
              {KNOWN_STRATEGY_IDS.map((id) => (
                <label key={id} className="flex items-center gap-1.5 text-slate-300">
                  <input
                    type="checkbox"
                    checked={strategyIds.includes(id)}
                    onChange={() => toggleStrategy(id)}
                  />
                  {id}
                </label>
              ))}
            </div>
          </div>

          <div className="col-span-2 flex gap-6 text-xs text-slate-400">
            <label className="flex items-center gap-1.5 text-slate-300">
              <input
                type="checkbox"
                checked={useForecast}
                onChange={(e) => setUseForecast(e.target.checked)}
              />
              Use forecasting
            </label>
            <label className="flex items-center gap-1.5 text-slate-300">
              <input
                type="checkbox"
                checked={useAiAdvisory}
                onChange={(e) => setUseAiAdvisory(e.target.checked)}
              />
              Use AI advisory (mocked unless a provider key is configured server-side)
            </label>
          </div>

          <div className="col-span-2">
            <button
              type="submit"
              disabled={creating || strategyIds.length === 0}
              className="rounded bg-emerald-700 hover:bg-emerald-600 disabled:opacity-50 px-4 py-2 text-sm font-medium"
            >
              {creating ? "Creating…" : "Create session"}
            </button>
          </div>
        </form>
      </WidgetCard>

      <div>
        <h2 className="text-sm font-medium text-slate-300 mb-3">Sessions</h2>
        {sessions === null ? (
          <p className="text-sm text-slate-500">Loading…</p>
        ) : sessions.length === 0 ? (
          <p className="text-sm text-slate-500">No forward-test sessions yet.</p>
        ) : (
          <div className="grid gap-3">
            {sessions.map((s) => (
              <Link
                key={s.id}
                href={`/forward-testing/${s.id}`}
                className="rounded-lg border border-slate-800 bg-slate-900/60 p-4 hover:border-slate-600 transition-colors flex items-center justify-between"
              >
                <div>
                  <div className="font-medium">{s.name}</div>
                  <div className="text-xs text-slate-500 mt-0.5">
                    {s.markets.join(", ")} · {s.strategy_ids.join(", ")}
                  </div>
                </div>
                <div className="flex items-center gap-2">
                  <StatusBadge label={s.reconciliation_state} />
                  <StatusBadge label={s.drift_state} />
                  <StatusBadge label={s.status} />
                </div>
              </Link>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
