type Tone = "good" | "bad" | "warn" | "neutral";

const TONE_CLASSES: Record<Tone, string> = {
  good: "bg-emerald-900/60 text-emerald-300 border-emerald-700",
  bad: "bg-rose-900/60 text-rose-300 border-rose-700",
  warn: "bg-amber-900/60 text-amber-300 border-amber-700",
  neutral: "bg-slate-800 text-slate-300 border-slate-700",
};

function toneFor(value: string): Tone {
  const v = value.toLowerCase();
  if (["connected", "live", "active", "true", "verified"].includes(v)) return "good";
  if (["disconnected", "invalid", "false", "error"].includes(v)) return "bad";
  if (["stale", "reconnecting", "backoff", "degraded"].includes(v)) return "warn";
  return "neutral";
}

export function StatusBadge({ label }: { label: string }) {
  const tone = toneFor(label);
  return (
    <span className={`inline-block rounded-full border px-2.5 py-0.5 text-xs font-medium ${TONE_CLASSES[tone]}`}>
      {label}
    </span>
  );
}
