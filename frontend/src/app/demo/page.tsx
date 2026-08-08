"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { ApiError, DemoAccount, createDemoAccount, listDemoAccounts } from "@/lib/api";
import { fmtNumber } from "@/lib/format";
import { WidgetCard } from "@/components/WidgetCard";
import { StatusBadge } from "@/components/StatusBadge";

export default function DemoOverviewPage() {
  const [accounts, setAccounts] = useState<DemoAccount[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);

  const [name, setName] = useState("My Demo Account");
  const [baseCurrency, setBaseCurrency] = useState("INR");
  const [initialCapital, setInitialCapital] = useState("100000");
  const [maxPositionSizePct, setMaxPositionSizePct] = useState("20");
  const [maxOpenPositions, setMaxOpenPositions] = useState("10");

  async function refresh() {
    try {
      const { accounts } = await listDemoAccounts();
      setAccounts(accounts);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load demo accounts.");
    }
  }

  useEffect(() => {
    refresh();
  }, []);

  async function onCreate(e: React.FormEvent) {
    e.preventDefault();
    setCreating(true);
    setError(null);
    try {
      await createDemoAccount({
        name,
        base_currency: baseCurrency,
        initial_capital: initialCapital,
        max_position_size_pct: maxPositionSizePct,
        max_open_positions: Number(maxOpenPositions),
      });
      await refresh();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to create demo account.");
    } finally {
      setCreating(false);
    }
  }

  return (
    <div className="space-y-8">
      <div>
        <h1 className="text-xl font-semibold">Demo Trading — Overview</h1>
        <p className="text-sm text-slate-400 mt-1">
          Fully simulated paper trading. No real CoinDCX funds or orders are ever involved — see{" "}
          <span className="text-slate-300">CLAUDE.md §9</span> for the safety boundary.
        </p>
      </div>

      {error && (
        <div className="rounded border border-rose-800 bg-rose-950/50 px-4 py-2 text-sm text-rose-300">
          {error}
        </div>
      )}

      <section className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
        {accounts === null ? (
          <span className="text-slate-500 text-sm">Loading…</span>
        ) : accounts.length === 0 ? (
          <span className="text-slate-500 text-sm">No demo accounts yet — create one below.</span>
        ) : (
          accounts.map((account) => (
            <Link key={account.id} href={`/demo/${account.id}`}>
              <WidgetCard title={account.name}>
                <div className="space-y-1">
                  <div className="flex justify-between">
                    <span className="text-slate-400">Status</span>
                    <StatusBadge label={account.status} />
                  </div>
                  <div className="flex justify-between">
                    <span className="text-slate-400">Capital</span>
                    <span>
                      {fmtNumber(account.initial_capital)} {account.base_currency}
                    </span>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-slate-400">Max position</span>
                    <span>{fmtNumber(account.max_position_size_pct)}%</span>
                  </div>
                </div>
              </WidgetCard>
            </Link>
          ))
        )}
      </section>

      <section className="rounded-lg border border-slate-800 bg-slate-900/60 p-5">
        <h2 className="text-sm font-medium mb-4">Create demo account</h2>
        <form onSubmit={onCreate} className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          <div>
            <label className="block text-sm text-slate-400 mb-1">Name</label>
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              required
              className="w-full rounded border border-slate-700 bg-slate-950 px-3 py-2 text-sm"
            />
          </div>
          <div>
            <label className="block text-sm text-slate-400 mb-1">Base currency</label>
            <input
              value={baseCurrency}
              onChange={(e) => setBaseCurrency(e.target.value)}
              required
              className="w-full rounded border border-slate-700 bg-slate-950 px-3 py-2 text-sm"
            />
          </div>
          <div>
            <label className="block text-sm text-slate-400 mb-1">Initial capital</label>
            <input
              value={initialCapital}
              onChange={(e) => setInitialCapital(e.target.value)}
              required
              inputMode="decimal"
              className="w-full rounded border border-slate-700 bg-slate-950 px-3 py-2 text-sm"
            />
          </div>
          <div>
            <label className="block text-sm text-slate-400 mb-1">Max position size (%)</label>
            <input
              value={maxPositionSizePct}
              onChange={(e) => setMaxPositionSizePct(e.target.value)}
              inputMode="decimal"
              className="w-full rounded border border-slate-700 bg-slate-950 px-3 py-2 text-sm"
            />
          </div>
          <div>
            <label className="block text-sm text-slate-400 mb-1">Max open positions</label>
            <input
              value={maxOpenPositions}
              onChange={(e) => setMaxOpenPositions(e.target.value)}
              inputMode="numeric"
              className="w-full rounded border border-slate-700 bg-slate-950 px-3 py-2 text-sm"
            />
          </div>
          <div className="sm:col-span-2">
            <button
              type="submit"
              disabled={creating}
              className="rounded bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 px-4 py-2 text-sm font-medium"
            >
              Create demo account
            </button>
          </div>
        </form>
      </section>
    </div>
  );
}
