"use client";

import { useCallback, useEffect, useState } from "react";
import { useParams } from "next/navigation";
import {
  ApiError,
  ForwardTestAlertRow,
  ForwardTestDecisionRow,
  ForwardTestMetricsRow,
  ForwardTestReconciliationRun,
  ForwardTestSession,
  ReadinessGateResult,
  getForwardTestAlerts,
  getForwardTestMetrics,
  getForwardTestReadiness,
  getForwardTestReconciliation,
  getForwardTestSession,
  listForwardTestDecisions,
  pauseForwardTestSession,
  resumeForwardTestSession,
  startForwardTestSession,
  stopForwardTestSession,
} from "@/lib/api";
import { fmtNumber } from "@/lib/format";
import { StatusBadge } from "@/components/StatusBadge";
import { WidgetCard } from "@/components/WidgetCard";

type Tab = "overview" | "decisions" | "metrics" | "reconciliation" | "alerts" | "readiness";

const TABS: { id: Tab; label: string }[] = [
  { id: "overview", label: "Overview" },
  { id: "decisions", label: "Decisions" },
  { id: "metrics", label: "Metrics" },
  { id: "reconciliation", label: "Reconciliation" },
  { id: "alerts", label: "Alerts" },
  { id: "readiness", label: "Readiness" },
];

export default function ForwardTestSessionPage() {
  const params = useParams<{ id: string }>();
  const sessionId = params.id;

  const [tab, setTab] = useState<Tab>("overview");
  const [session, setSession] = useState<ForwardTestSession | null>(null);
  const [decisions, setDecisions] = useState<ForwardTestDecisionRow[] | null>(null);
  const [metrics, setMetrics] = useState<ForwardTestMetricsRow[] | null>(null);
  const [reconciliation, setReconciliation] = useState<ForwardTestReconciliationRun[] | null>(
    null
  );
  const [alerts, setAlerts] = useState<ForwardTestAlertRow[] | null>(null);
  const [readiness, setReadiness] = useState<ReadinessGateResult[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const refreshSession = useCallback(async () => {
    try {
      setSession(await getForwardTestSession(sessionId));
      setError(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load session.");
    }
  }, [sessionId]);

  useEffect(() => {
    refreshSession();
    const interval = setInterval(refreshSession, 10_000);
    return () => clearInterval(interval);
  }, [refreshSession]);

  useEffect(() => {
    async function loadTab() {
      try {
        if (tab === "decisions") {
          setDecisions((await listForwardTestDecisions(sessionId)).decisions);
        } else if (tab === "metrics") {
          setMetrics((await getForwardTestMetrics(sessionId)).metrics);
        } else if (tab === "reconciliation") {
          setReconciliation((await getForwardTestReconciliation(sessionId)).runs);
        } else if (tab === "alerts") {
          setAlerts((await getForwardTestAlerts(sessionId)).alerts);
        } else if (tab === "readiness") {
          setReadiness((await getForwardTestReadiness(sessionId)).gates);
        }
      } catch (err) {
        setError(err instanceof ApiError ? err.message : "Failed to load data.");
      }
    }
    loadTab();
  }, [tab, sessionId]);

  async function withBusy(fn: () => Promise<unknown>) {
    setBusy(true);
    setError(null);
    try {
      await fn();
      await refreshSession();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Action failed.");
    } finally {
      setBusy(false);
    }
  }

  if (!session) {
    return <p className="text-sm text-slate-500">{error ?? "Loading…"}</p>;
  }

  const health = session.health;

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-semibold">{session.name}</h1>
          <p className="text-sm text-slate-400 mt-1">
            {session.markets.join(", ")} · {session.strategy_ids.join(", ")} · starting capital{" "}
            {fmtNumber(session.starting_capital)}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <StatusBadge label={session.reconciliation_state} />
          <StatusBadge label={session.drift_state} />
          <StatusBadge label={session.status} />
        </div>
      </div>

      {error && (
        <div className="rounded border border-rose-800 bg-rose-950/50 px-4 py-2 text-sm text-rose-300">
          {error}
        </div>
      )}

      <div className="flex gap-2">
        {session.status === "CREATED" && (
          <button
            disabled={busy}
            onClick={() => withBusy(() => startForwardTestSession(sessionId))}
            className="rounded bg-emerald-700 hover:bg-emerald-600 disabled:opacity-50 px-3 py-1.5 text-sm"
          >
            Start
          </button>
        )}
        {session.status === "RUNNING" && (
          <button
            disabled={busy}
            onClick={() => withBusy(() => pauseForwardTestSession(sessionId))}
            className="rounded border border-slate-700 hover:bg-slate-800 disabled:opacity-50 px-3 py-1.5 text-sm"
          >
            Pause
          </button>
        )}
        {session.status === "PAUSED" && (
          <button
            disabled={busy}
            onClick={() => withBusy(() => resumeForwardTestSession(sessionId))}
            className="rounded border border-slate-700 hover:bg-slate-800 disabled:opacity-50 px-3 py-1.5 text-sm"
          >
            Resume
          </button>
        )}
        {(session.status === "RUNNING" || session.status === "PAUSED") && (
          <button
            disabled={busy}
            onClick={() => withBusy(() => stopForwardTestSession(sessionId))}
            className="rounded border border-rose-800 text-rose-300 hover:bg-rose-950/50 disabled:opacity-50 px-3 py-1.5 text-sm"
          >
            Stop
          </button>
        )}
      </div>

      <nav className="flex gap-2 border-b border-slate-800 text-sm">
        {TABS.map((t) => (
          <button
            key={t.id}
            onClick={() => setTab(t.id)}
            className={`px-3 py-2 border-b-2 -mb-px ${
              tab === t.id
                ? "border-emerald-500 text-white"
                : "border-transparent text-slate-400 hover:text-slate-200"
            }`}
          >
            {t.label}
          </button>
        ))}
      </nav>

      {tab === "overview" && health && (
        <div className="grid grid-cols-2 md:grid-cols-3 gap-4">
          <WidgetCard title="Decisions evaluated">{health.decisions_evaluated}</WidgetCard>
          <WidgetCard title="Orders placed">{health.orders_placed}</WidgetCard>
          <WidgetCard title="Consecutive errors">{health.consecutive_errors}</WidgetCard>
          <WidgetCard title="Last decision">{health.last_decision_at ?? "—"}</WidgetCard>
          <WidgetCard title="Last reconciliation">
            {health.last_reconciliation_at ?? "—"}
          </WidgetCard>
          <WidgetCard title="Last metrics refresh">{health.last_metrics_at ?? "—"}</WidgetCard>
          {health.last_error && (
            <div className="col-span-full rounded border border-amber-800 bg-amber-950/40 px-4 py-2 text-sm text-amber-300">
              Last error: {health.last_error}
            </div>
          )}
          {session.stop_reason && (
            <div className="col-span-full rounded border border-slate-800 bg-slate-900/60 px-4 py-2 text-sm text-slate-300">
              Stop reason: {session.stop_reason}
            </div>
          )}
        </div>
      )}

      {tab === "decisions" && (
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="text-left text-slate-400 border-b border-slate-800">
              <tr>
                <th className="py-2 pr-4">Time</th>
                <th className="py-2 pr-4">Market</th>
                <th className="py-2 pr-4">Strategy</th>
                <th className="py-2 pr-4">Outcome</th>
                <th className="py-2 pr-4">Reason</th>
              </tr>
            </thead>
            <tbody>
              {decisions?.map((d) => (
                <tr key={d.decision_id} className="border-b border-slate-900">
                  <td className="py-2 pr-4 text-slate-400">{d.decision_at}</td>
                  <td className="py-2 pr-4">{d.market}</td>
                  <td className="py-2 pr-4">{d.strategy_id}</td>
                  <td className="py-2 pr-4">
                    <StatusBadge label={d.outcome} />
                  </td>
                  <td className="py-2 pr-4 text-slate-400">{d.reason}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {decisions?.length === 0 && (
            <p className="text-sm text-slate-500 mt-4">No decisions recorded yet.</p>
          )}
        </div>
      )}

      {tab === "metrics" && (
        <div className="grid gap-3">
          {metrics?.map((m, i) => (
            <WidgetCard
              key={i}
              title={`${m.scope_type}${m.scope_value ? `: ${m.scope_value}` : ""} — ${m.window}`}
            >
              {m.insufficient_sample ? (
                <p className="text-amber-400">
                  INSUFFICIENT_SAMPLE ({m.sample_size} trade(s)) — metrics not statistically
                  reliable yet.
                </p>
              ) : (
                <div className="grid grid-cols-3 gap-2 text-xs">
                  {Object.entries(m.metrics)
                    .filter(([k]) => k !== "warnings")
                    .map(([k, v]) => (
                      <div key={k}>
                        <span className="text-slate-500">{k}:</span>{" "}
                        <span>{v === null ? "—" : String(v)}</span>
                      </div>
                    ))}
                </div>
              )}
            </WidgetCard>
          ))}
          {metrics?.length === 0 && (
            <p className="text-sm text-slate-500">No metrics computed yet.</p>
          )}
        </div>
      )}

      {tab === "reconciliation" && (
        <div className="grid gap-2">
          {reconciliation?.map((r, i) => (
            <div
              key={i}
              className="rounded border border-slate-800 bg-slate-900/60 px-4 py-2 text-sm flex items-center justify-between"
            >
              <span className="text-slate-400">{r.run_at}</span>
              <StatusBadge label={r.status} />
            </div>
          ))}
          {reconciliation?.length === 0 && (
            <p className="text-sm text-slate-500">No reconciliation runs yet.</p>
          )}
        </div>
      )}

      {tab === "alerts" && (
        <div className="grid gap-2">
          {alerts?.map((a, i) => (
            <div key={i} className="rounded border border-slate-800 bg-slate-900/60 px-4 py-2 text-sm">
              <div className="flex items-center justify-between">
                <StatusBadge label={a.severity} />
                <span className="text-slate-500">{a.created_at}</span>
              </div>
              <p className="mt-1 text-slate-300">{a.message}</p>
            </div>
          ))}
          {alerts?.length === 0 && <p className="text-sm text-slate-500">No alerts yet.</p>}
        </div>
      )}

      {tab === "readiness" && (
        <div className="grid gap-2">
          <p className="text-xs text-slate-500">
            Evidence-based gates for the existing Readiness Engine — a gate never defaults to PASS
            when it lacks real evidence.
          </p>
          {readiness?.map((g) => (
            <div key={g.gate_id} className="rounded border border-slate-800 bg-slate-900/60 px-4 py-2 text-sm">
              <div className="flex items-center justify-between">
                <span className="font-medium">{g.gate_id}</span>
                <StatusBadge label={g.status} />
              </div>
              <p className="mt-1 text-slate-400 text-xs">{g.calculation_method}</p>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
