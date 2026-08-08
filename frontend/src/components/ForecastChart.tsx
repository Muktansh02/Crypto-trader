import { Forecast } from "@/lib/api";

/**
 * Renders a forecast as: the last observed price (solid reference point),
 * the predicted path (dashed — a deliberate visual cue that this is a
 * prediction, not a measurement), and the prediction-interval band as a
 * translucent shaded region when the model provides one.
 *
 * "Do not visually imply certainty" (task instructions): the shaded band
 * only appears when `interval.is_model_native` is true, and the predicted
 * line is always dashed, never drawn as if it were realized price history.
 */
export function ForecastChart({ forecast }: { forecast: Forecast }) {
  const width = 640;
  const height = 220;
  const padding = { top: 16, right: 16, bottom: 28, left: 64 };
  const plotWidth = width - padding.left - padding.right;
  const plotHeight = height - padding.top - padding.bottom;

  if (forecast.status !== "success" || forecast.steps.length === 0) {
    return (
      <div className="rounded border border-slate-800 bg-slate-950/40 p-6 text-center text-sm text-slate-500">
        No chartable prediction — status: {forecast.status}
      </div>
    );
  }

  const hasNativeInterval = forecast.steps.every((s) => s.interval?.is_model_native);
  const anchor = forecast.last_observed_value ?? forecast.steps[0]?.predicted_value ?? 0;

  const values = [
    anchor,
    ...forecast.steps.map((s) => s.predicted_value),
    ...forecast.steps.flatMap((s) => (s.interval ? [s.interval.lower, s.interval.upper] : [])),
  ];
  const minV = Math.min(...values);
  const maxV = Math.max(...values);
  const spread = maxV - minV || Math.abs(maxV) * 0.01 || 1;
  const yFor = (v: number) => padding.top + plotHeight * (1 - (v - minV + spread * 0.1) / (spread * 1.2));
  const xFor = (i: number) => padding.left + (plotWidth * i) / forecast.steps.length;

  const anchorX = padding.left;
  const anchorY = yFor(anchor);
  const linePoints = [
    `${anchorX},${anchorY}`,
    ...forecast.steps.map((s, i) => `${xFor(i + 1)},${yFor(s.predicted_value)}`),
  ].join(" ");

  const bandPoints = hasNativeInterval
    ? [
        `${anchorX},${anchorY}`,
        ...forecast.steps.map((s, i) => `${xFor(i + 1)},${yFor(s.interval!.upper)}`),
        ...[...forecast.steps]
          .map((s, i) => `${xFor(i + 1)},${yFor(s.interval!.lower)}`)
          .reverse(),
        `${anchorX},${anchorY}`,
      ].join(" ")
    : null;

  return (
    <div>
      <svg viewBox={`0 0 ${width} ${height}`} className="w-full h-auto">
        {/* y-axis gridlines/labels */}
        {[minV, (minV + maxV) / 2, maxV].map((v, i) => (
          <g key={i}>
            <line
              x1={padding.left}
              x2={width - padding.right}
              y1={yFor(v)}
              y2={yFor(v)}
              stroke="#1e293b"
              strokeWidth={1}
            />
            <text x={4} y={yFor(v) + 4} fill="#64748b" fontSize={10}>
              {v.toLocaleString(undefined, { maximumFractionDigits: 2 })}
            </text>
          </g>
        ))}

        {bandPoints && (
          <polygon points={bandPoints} fill="#6366f1" fillOpacity={0.15} stroke="none" />
        )}

        {/* reference: last observed price */}
        <circle cx={anchorX} cy={anchorY} r={4} fill="#e2e8f0" />
        <text x={anchorX + 6} y={anchorY - 8} fill="#e2e8f0" fontSize={10}>
          current
        </text>

        {/* predicted path — dashed, never solid, to avoid implying certainty */}
        <polyline
          points={linePoints}
          fill="none"
          stroke="#818cf8"
          strokeWidth={2}
          strokeDasharray="6 4"
        />
        {forecast.steps.map((s, i) => (
          <circle key={i} cx={xFor(i + 1)} cy={yFor(s.predicted_value)} r={2.5} fill="#818cf8" />
        ))}
      </svg>
      <div className="flex items-center justify-between mt-1 text-[11px] text-slate-500">
        <span>PREDICTION — dashed line and shaded band are model output, not realized price</span>
        {!hasNativeInterval && (
          <span className="text-amber-400">no native prediction interval for this model</span>
        )}
      </div>
    </div>
  );
}
