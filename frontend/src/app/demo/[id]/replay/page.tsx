"use client";

import { useEffect, useState } from "react";
import { useParams } from "next/navigation";
import {
  ApiError,
  ReplaySession,
  advanceReplaySession,
  createReplaySession,
  listReplaySessions,
  pauseReplaySession,
  setReplaySpeed,
} from "@/lib/api";
import { StatusBadge } from "@/components/StatusBadge";
import { WidgetCard } from "@/components/WidgetCard";

const SPEEDS = ["paused", "1x", "2x", "5x", "10x", "50x", "100x", "max"];

export default function ReplayPage() {
  const params = useParams<{ id: string }>();
  const accountId = params.id;

  const [sessions, setSessions] = useState<ReplaySession[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const [symbol, setSymbol] = useState("BTC-INR");
  const [interval, setInterval_] = useState("1h");
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [creating, setCreating] = useState(false);

  async function refresh() {
    try {
      const { sessions } = await listReplaySessions();
      setSessions(sessions.filter((s) => s.demo_account_id === accountId));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load replay sessions.");
    }
  }

  useEffect(() => {
    refresh();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [accountId]);

  async function onCreate(e: React.FormEvent) {
    e.preventDefault();
    setCreating(true);
    setError(null);
    try {
      await createReplaySession({
        demo_account_id: accountId,
        symbol,
        interval,
        start: new Date(start).toISOString(),
        end: new Date(end).toISOString(),
      });
      await refresh();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to create replay session.");
    } finally {
      setCreating(false);
    }
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold">Market Replay</h1>
        <p className="text-sm text-slate-400 mt-1">
          Replays stored historical candles through the exact same Demo Execution Engine used for
          live paper trading — deterministic regardless of speed. Fills apply directly to this
          demo account.
        </p>
      </div>

      {error && (
        <div className="rounded border border-rose-800 bg-rose-950/50 px-4 py-2 text-sm text-rose-300">
          {error}
        </div>
      )}

      <section className="rounded-lg border border-slate-800 bg-slate-900/60 p-5">
        <h2 className="text-sm font-medium mb-4">New replay session</h2>
        <form onSubmit={onCreate} className="grid grid-cols-2 sm:grid-cols-4 gap-4">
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
          <div className="col-span-2 sm:col-span-4">
            <button
              type="submit"
              disabled={creating}
              className="rounded bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 px-4 py-2 text-sm font-medium"
            >
              Create session
            </button>
          </div>
        </form>
      </section>

      <section className="space-y-4">
        {sessions === null ? (
          <span className="text-slate-500 text-sm">Loading…</span>
        ) : sessions.length === 0 ? (
          <span className="text-slate-500 text-sm">No replay sessions for this account yet.</span>
        ) : (
          sessions.map((s) => <ReplaySessionCard key={s.id} session={s} onChanged={refresh} />)
        )}
      </section>
    </div>
  );
}

function ReplaySessionCard({ session, onChanged }: { session: ReplaySession; onChanged: () => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function onAdvance() {
    setBusy(true);
    setError(null);
    try {
      await advanceReplaySession(session.id);
      onChanged();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to advance replay.");
    } finally {
      setBusy(false);
    }
  }

  async function onPause() {
    setBusy(true);
    try {
      await pauseReplaySession(session.id);
      onChanged();
    } finally {
      setBusy(false);
    }
  }

  async function onSpeedChange(speed: string) {
    setBusy(true);
    try {
      await setReplaySpeed(session.id, speed);
      onChanged();
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="rounded-lg border border-slate-800 bg-slate-900/60 p-4 space-y-3">
      <div className="flex items-center justify-between">
        <div className="text-sm font-medium">
          {session.symbol} · {session.interval}
        </div>
        <StatusBadge label={session.status} />
      </div>
      {error && <div className="text-xs text-rose-400">{error}</div>}
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
        <WidgetCard title="Progress">
          {session.cursor_index} bars processed
        </WidgetCard>
        <WidgetCard title="Speed">
          <select
            value={session.speed}
            onChange={(e) => onSpeedChange(e.target.value)}
            disabled={busy}
            className="w-full rounded border border-slate-700 bg-slate-950 px-2 py-1 text-xs"
          >
            {SPEEDS.map((sp) => (
              <option key={sp} value={sp}>
                {sp}
              </option>
            ))}
          </select>
        </WidgetCard>
        <WidgetCard title="Window">
          {new Date(session.start_time).toLocaleDateString()} →{" "}
          {new Date(session.end_time).toLocaleDateString()}
        </WidgetCard>
        <WidgetCard title="Controls">
          <div className="flex gap-2">
            <button
              onClick={onAdvance}
              disabled={busy || session.status === "completed"}
              className="rounded bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 px-2 py-1 text-xs"
            >
              Advance
            </button>
            <button
              onClick={onPause}
              disabled={busy || session.status === "completed"}
              className="rounded border border-slate-700 hover:bg-slate-800 disabled:opacity-50 px-2 py-1 text-xs"
            >
              Pause
            </button>
          </div>
        </WidgetCard>
      </div>
    </div>
  );
}
