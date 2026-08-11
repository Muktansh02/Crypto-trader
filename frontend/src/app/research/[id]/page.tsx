"use client";

import { useEffect, useState } from "react";
import { useParams } from "next/navigation";
import { ApiError, ExperimentDetail, createCandidate, getExperiment } from "@/lib/api";
import { WidgetCard } from "@/components/WidgetCard";
import { StatusBadge } from "@/components/StatusBadge";

function severityTone(severity: string): string {
  if (severity === "CRITICAL") return "text-rose-400";
  if (severity === "WARNING") return "text-amber-400";
  return "text-slate-400";
}

export default function ExperimentDetailPage() {
  const params = useParams<{ id: string }>();
  const [detail, setDetail] = useState<ExperimentDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [candidateStatus, setCandidateStatus] = useState<string | null>(null);

  useEffect(() => {
    async function load() {
      setLoading(true);
      setError(null);
      try {
        const result = await getExperiment(params.id);
        setDetail(result);
      } catch (err) {
        setError(err instanceof ApiError ? err.message : "Failed to load experiment.");
      } finally {
        setLoading(false);
      }
    }
    load();
  }, [params.id]);

  if (loading) return <p className="text-slate-400 text-sm">Loading…</p>;
  if (error) return <p className="text-rose-400 text-sm">{error}</p>;
  if (!detail) return null;

  const { experiment, runs, warnings, config } = detail;

  async function onCreateCandidate() {
    setCandidateStatus(null);
    try {
      const candidate = await createCandidate(experiment.id, experiment.name);
      setCandidateStatus(
        `Created candidate "${candidate.name}" (status ${candidate.status}) — review it on the Research Lab dashboard before it can be approved for demo use.`
      );
    } catch (err) {
      setCandidateStatus(err instanceof ApiError ? err.message : "Failed to create candidate.");
    }
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold">{experiment.name}</h1>
        <p className="text-xs text-slate-500">{experiment.experiment_id}</p>
        <div className="mt-2 flex gap-2 items-center">
          <StatusBadge label={experiment.status} />
          <span className="text-xs text-slate-500">
            software {experiment.software_version}
            {experiment.git_commit ? ` · commit ${experiment.git_commit.slice(0, 8)}` : ""}
          </span>
          {experiment.status === "COMPLETED" && (
            <button
              onClick={onCreateCandidate}
              className="ml-auto rounded bg-emerald-700 px-2 py-1 text-xs font-medium"
            >
              Mark as candidate
            </button>
          )}
        </div>
        {candidateStatus && <p className="mt-2 text-xs text-slate-400">{candidateStatus}</p>}
      </div>

      <WidgetCard title="Research warnings">
        {warnings.length === 0 && <p className="text-sm text-slate-400">None.</p>}
        {warnings.length > 0 && (
          <ul className="space-y-1 text-sm">
            {warnings.map((w, i) => (
              <li key={i} className={severityTone(w.severity)}>
                <span className="font-medium">{w.category}</span>: {w.message}
              </li>
            ))}
          </ul>
        )}
      </WidgetCard>

      <WidgetCard title="Ablation / walk-forward runs">
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-slate-400">
              <th className="py-1 pr-3">Type</th>
              <th className="py-1 pr-3">Variant</th>
              <th className="py-1 pr-3">Trades</th>
              <th className="py-1 pr-3">Return %</th>
              <th className="py-1 pr-3">Sharpe</th>
              <th className="py-1 pr-3">Max DD %</th>
            </tr>
          </thead>
          <tbody>
            {runs.map((run) => (
              <tr key={run.id} className="border-t border-slate-800">
                <td className="py-1.5 pr-3">{run.run_type}</td>
                <td className="py-1.5 pr-3">{run.variant ?? "—"}</td>
                <td className="py-1.5 pr-3">{run.num_trades}</td>
                <td className="py-1.5 pr-3">{run.metrics.total_return_pct?.toFixed(2) ?? "—"}</td>
                <td className="py-1.5 pr-3">{run.metrics.sharpe_ratio?.toFixed(3) ?? "—"}</td>
                <td className="py-1.5 pr-3">{run.metrics.max_drawdown_pct?.toFixed(2) ?? "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="mt-2 text-xs text-slate-500">
          Historical/simulated results only — not a prediction of future performance.
        </p>
      </WidgetCard>

      <WidgetCard title="Configuration">
        <pre className="max-h-96 overflow-auto text-xs bg-slate-950 p-2 rounded">
          {JSON.stringify(config, null, 2)}
        </pre>
      </WidgetCard>
    </div>
  );
}
