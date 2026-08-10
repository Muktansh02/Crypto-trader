"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import {
  ApiError,
  ExperimentSummary,
  listExperiments,
  runExperiment,
} from "@/lib/api";
import { WidgetCard } from "@/components/WidgetCard";
import { StatusBadge } from "@/components/StatusBadge";

const EXAMPLE_CONFIG = `{
  "experiment_id": "exp-example-001",
  "name": "Example experiment",
  "market_universe": ["BTC-USDT"],
  "timeframe": "1h",
  "start": "2025-01-01T00:00:00Z",
  "end": "2025-06-01T00:00:00Z",
  "strategy": {"strategy_id": "trend-following", "parameters": {}},
  "variants": ["A_BASELINE", "B_STRATEGY"],
  "initial_capital": "100000"
}`;

export default function ResearchLabPage() {
  const [experiments, setExperiments] = useState<ExperimentSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [configText, setConfigText] = useState(EXAMPLE_CONFIG);
  const [running, setRunning] = useState(false);
  const [runError, setRunError] = useState<string | null>(null);
  const [lastSummary, setLastSummary] = useState<string | null>(null);

  async function refresh() {
    setLoading(true);
    setError(null);
    try {
      const result = await listExperiments();
      setExperiments(result.experiments);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load experiments.");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    refresh();
  }, []);

  async function onRun(e: React.FormEvent) {
    e.preventDefault();
    setRunning(true);
    setRunError(null);
    setLastSummary(null);
    try {
      const config = JSON.parse(configText);
      const result = await runExperiment(config);
      setLastSummary(
        `${result.experiment.experiment_id}: ${result.executive_summary} (${result.warnings.length} warning(s))`
      );
      await refresh();
    } catch (err) {
      if (err instanceof SyntaxError) {
        setRunError(`Invalid JSON config: ${err.message}`);
      } else {
        setRunError(err instanceof ApiError ? err.message : "Failed to run experiment.");
      }
    } finally {
      setRunning(false);
    }
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold mb-1">Research Lab</h1>
        <p className="text-sm text-slate-400">
          Simulated, historical performance only — nothing here predicts or guarantees future
          results. See <code>docs/research-lab.md</code> for methodology, walk-forward evaluation,
          ablation studies, and known limitations.
        </p>
      </div>

      <WidgetCard title="Run a new experiment">
        <form onSubmit={onRun} className="space-y-3">
          <p className="text-xs text-slate-400">
            Paste an experiment config (JSON — the same schema as{" "}
            <code>experiments/*.yaml</code> converted to JSON). Version-controlled example configs
            live in the repo&apos;s <code>experiments/</code> directory; this box is a convenience
            for ad-hoc runs, not a replacement for those files.
          </p>
          <textarea
            className="w-full h-48 rounded border border-slate-800 bg-slate-950 p-2 font-mono text-xs"
            value={configText}
            onChange={(e) => setConfigText(e.target.value)}
          />
          <button
            type="submit"
            disabled={running}
            className="rounded bg-emerald-700 px-3 py-1.5 text-sm font-medium disabled:opacity-50"
          >
            {running ? "Running…" : "Run experiment"}
          </button>
          {runError && <p className="text-sm text-rose-400">{runError}</p>}
          {lastSummary && <p className="text-sm text-emerald-300">{lastSummary}</p>}
        </form>
      </WidgetCard>

      <WidgetCard title="Experiments">
        {loading && <p className="text-slate-400 text-sm">Loading…</p>}
        {error && <p className="text-rose-400 text-sm">{error}</p>}
        {!loading && !error && experiments.length === 0 && (
          <p className="text-slate-400 text-sm">No experiments yet — run one above.</p>
        )}
        {experiments.length > 0 && (
          <table className="w-full text-sm">
            <thead>
              <tr className="text-left text-slate-400">
                <th className="py-1 pr-3">Experiment</th>
                <th className="py-1 pr-3">Status</th>
                <th className="py-1 pr-3">Tags</th>
                <th className="py-1 pr-3">Created</th>
              </tr>
            </thead>
            <tbody>
              {experiments.map((exp) => (
                <tr key={exp.id} className="border-t border-slate-800">
                  <td className="py-1.5 pr-3">
                    <Link href={`/research/${exp.id}`} className="text-emerald-300 hover:underline">
                      {exp.name}
                    </Link>
                    <div className="text-xs text-slate-500">{exp.experiment_id}</div>
                  </td>
                  <td className="py-1.5 pr-3">
                    <StatusBadge label={exp.status} />
                  </td>
                  <td className="py-1.5 pr-3 text-xs text-slate-400">{exp.tags.join(", ")}</td>
                  <td className="py-1.5 pr-3 text-xs text-slate-400">
                    {new Date(exp.created_at).toLocaleString()}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </WidgetCard>
    </div>
  );
}
