"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import {
  ApiError,
  ExperimentSummary,
  MultipleTestingStats,
  StrategyCandidateSummary,
  approveCandidate,
  getMultipleTestingStats,
  listCandidates,
  listExperiments,
  runExperiment,
  transitionCandidate,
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

  const [candidates, setCandidates] = useState<StrategyCandidateSummary[]>([]);
  const [stats, setStats] = useState<MultipleTestingStats | null>(null);
  const [candidateError, setCandidateError] = useState<string | null>(null);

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

  async function refreshCandidates() {
    try {
      const [candidateResult, statsResult] = await Promise.all([
        listCandidates(),
        getMultipleTestingStats(),
      ]);
      setCandidates(candidateResult.candidates);
      setStats(statsResult);
    } catch (err) {
      setCandidateError(err instanceof ApiError ? err.message : "Failed to load candidates.");
    }
  }

  useEffect(() => {
    refresh();
    refreshCandidates();
  }, []);

  async function onCandidateAction(candidate: StrategyCandidateSummary, action: string) {
    setCandidateError(null);
    try {
      if (action === "APPROVED_FOR_DEMO") {
        const justification = window.prompt(
          "Justification for approving this candidate for demo (required):"
        );
        if (!justification) return;
        await approveCandidate(candidate.id, justification);
      } else {
        await transitionCandidate(candidate.id, action as StrategyCandidateSummary["status"]);
      }
      await refreshCandidates();
    } catch (err) {
      setCandidateError(err instanceof ApiError ? err.message : "Action failed.");
    }
  }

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

      <WidgetCard title="Strategy Candidates">
        <p className="text-xs text-slate-400 mb-2">
          The only path from a research result to demo eligibility: Research → Candidate → Human
          Review → Explicit Approval. Nothing here can start a bot, place an order, or
          auto-promote a candidate — see <code>docs/research-lab.md</code>.
        </p>
        {stats && (
          <p className="text-xs text-slate-500 mb-3">
            {stats.experiment_count} experiment(s) tested across {stats.distinct_strategy_count}{" "}
            strategy(ies), {stats.distinct_market_count} market(s),{" "}
            {stats.distinct_configuration_count} distinct configuration(s)
            {stats.experiment_count >= 5 && (
              <span className="text-amber-400">
                {" "}
                — MULTIPLE TESTING RISK: a winning result among this many trials may be chance,
                not skill.
              </span>
            )}
          </p>
        )}
        {candidateError && <p className="text-sm text-rose-400 mb-2">{candidateError}</p>}
        {candidates.length === 0 && (
          <p className="text-slate-400 text-sm">
            No candidates yet — create one from a completed experiment&apos;s detail page.
          </p>
        )}
        {candidates.length > 0 && (
          <table className="w-full text-sm">
            <thead>
              <tr className="text-left text-slate-400">
                <th className="py-1 pr-3">Candidate</th>
                <th className="py-1 pr-3">Status</th>
                <th className="py-1 pr-3">Reviewed</th>
                <th className="py-1 pr-3">Actions</th>
              </tr>
            </thead>
            <tbody>
              {candidates.map((c) => (
                <tr key={c.id} className="border-t border-slate-800">
                  <td className="py-1.5 pr-3">{c.name}</td>
                  <td className="py-1.5 pr-3">
                    <StatusBadge label={c.status} />
                  </td>
                  <td className="py-1.5 pr-3 text-xs text-slate-400">
                    {c.reviewed_at ? new Date(c.reviewed_at).toLocaleString() : "—"}
                  </td>
                  <td className="py-1.5 pr-3 space-x-2 text-xs">
                    {c.status === "RESEARCH" && (
                      <button
                        className="text-emerald-300 hover:underline"
                        onClick={() => onCandidateAction(c, "CANDIDATE")}
                      >
                        Mark candidate
                      </button>
                    )}
                    {c.status === "CANDIDATE" && (
                      <button
                        className="text-emerald-300 hover:underline"
                        onClick={() => onCandidateAction(c, "REVIEW_REQUIRED")}
                      >
                        Request review
                      </button>
                    )}
                    {c.status === "REVIEW_REQUIRED" && (
                      <>
                        <button
                          className="text-emerald-300 hover:underline"
                          onClick={() => onCandidateAction(c, "APPROVED_FOR_DEMO")}
                        >
                          Approve for demo
                        </button>
                        <button
                          className="text-rose-400 hover:underline"
                          onClick={() => onCandidateAction(c, "REJECTED")}
                        >
                          Reject
                        </button>
                      </>
                    )}
                    {c.status === "APPROVED_FOR_DEMO" && (
                      <button
                        className="text-slate-400 hover:underline"
                        onClick={() => onCandidateAction(c, "DEPRECATED")}
                      >
                        Deprecate
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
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
