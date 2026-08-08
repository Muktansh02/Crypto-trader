"use client";

import { useEffect, useState } from "react";
import {
  ApiError,
  Forecast,
  ForecastHorizon,
  ListForecastModelsResponse,
  RecentForecastRow,
  generateForecast,
  getRecentForecasts,
  listForecastModels,
} from "@/lib/api";
import { fmtNumber } from "@/lib/format";
import { WidgetCard } from "@/components/WidgetCard";
import { StatusBadge } from "@/components/StatusBadge";
import { ForecastChart } from "@/components/ForecastChart";

const HORIZONS: ForecastHorizon[] = ["5m", "15m", "30m", "1h", "4h", "1d"];

function directionLabel(direction: string | null): string {
  if (direction === "up") return "▲ UP";
  if (direction === "down") return "▼ DOWN";
  if (direction === "flat") return "→ FLAT";
  return "—";
}

export default function ForecastingPage() {
  const [models, setModels] = useState<ListForecastModelsResponse | null>(null);
  const [market, setMarket] = useState("BTC-USDT");
  const [exchange, setExchange] = useState("coindcx");
  const [interval, setInterval_] = useState("1h");
  const [horizon, setHorizon] = useState<ForecastHorizon>("1h");
  const [modelId, setModelId] = useState<string>("");

  const [forecast, setForecast] = useState<Forecast | null>(null);
  const [recent, setRecent] = useState<RecentForecastRow[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function refreshModels() {
    try {
      const result = await listForecastModels();
      setModels(result);
      if (!modelId && result.available_model_ids.length > 0) {
        setModelId(
          result.available_model_ids.find((id) => id.startsWith("baseline-")) ??
            result.available_model_ids[0] ??
            ""
        );
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load models.");
    }
  }

  async function refreshRecent() {
    try {
      const rows = await getRecentForecasts(market, 10);
      setRecent(rows);
    } catch {
      // best-effort — recent-forecasts panel is not critical path
    }
  }

  useEffect(() => {
    refreshModels();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    refreshRecent();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [market]);

  async function onGenerate(e: React.FormEvent) {
    e.preventDefault();
    setLoading(true);
    setError(null);
    try {
      const result = await generateForecast({
        market,
        exchange,
        interval,
        horizon,
        model_id: modelId || undefined,
      });
      setForecast(result);
      await refreshModels();
      await refreshRecent();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to generate forecast.");
      setForecast(null);
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="space-y-8">
      <div>
        <h1 className="text-xl font-semibold">Forecasting</h1>
        <p className="text-sm text-slate-400 mt-1">
          Pre-trained time-series forecasts — an INFORMATION SOURCE for the Strategy Engine, never
          a trade trigger. See{" "}
          <span className="text-slate-300">docs/model-selection.md</span> for the selected model
          and its documented limitations. Predictions are not guarantees.
        </p>
      </div>

      {error && (
        <div className="rounded border border-rose-800 bg-rose-950/50 px-4 py-2 text-sm text-rose-300">
          {error}
        </div>
      )}

      <section className="rounded-lg border border-slate-800 bg-slate-900/60 p-5">
        <h2 className="text-sm font-medium text-slate-300 mb-4">Generate Forecast</h2>
        <form onSubmit={onGenerate} className="grid grid-cols-2 md:grid-cols-5 gap-4">
          <div>
            <label className="block text-xs text-slate-400 mb-1">Market</label>
            <input
              value={market}
              onChange={(e) => setMarket(e.target.value)}
              className="w-full rounded border border-slate-700 bg-slate-950 px-3 py-2 text-sm"
            />
          </div>
          <div>
            <label className="block text-xs text-slate-400 mb-1">Exchange</label>
            <input
              value={exchange}
              onChange={(e) => setExchange(e.target.value)}
              className="w-full rounded border border-slate-700 bg-slate-950 px-3 py-2 text-sm"
            />
          </div>
          <div>
            <label className="block text-xs text-slate-400 mb-1">Candle interval</label>
            <input
              value={interval}
              onChange={(e) => setInterval_(e.target.value)}
              className="w-full rounded border border-slate-700 bg-slate-950 px-3 py-2 text-sm"
            />
          </div>
          <div>
            <label className="block text-xs text-slate-400 mb-1">Horizon</label>
            <select
              value={horizon}
              onChange={(e) => setHorizon(e.target.value as ForecastHorizon)}
              className="w-full rounded border border-slate-700 bg-slate-950 px-3 py-2 text-sm"
            >
              {HORIZONS.map((h) => (
                <option key={h} value={h}>
                  {h}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="block text-xs text-slate-400 mb-1">Model</label>
            <select
              value={modelId}
              onChange={(e) => setModelId(e.target.value)}
              className="w-full rounded border border-slate-700 bg-slate-950 px-3 py-2 text-sm"
            >
              {(models?.available_model_ids ?? []).map((id) => (
                <option key={id} value={id}>
                  {id}
                </option>
              ))}
            </select>
          </div>
          <div className="col-span-2 md:col-span-5">
            <button
              type="submit"
              disabled={loading}
              className="rounded bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 px-4 py-2 text-sm font-medium"
            >
              {loading ? "Generating…" : "Generate Forecast"}
            </button>
          </div>
        </form>
      </section>

      {forecast && (
        <section className="space-y-4">
          <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
            <WidgetCard title="Current Price">
              {fmtNumber(forecast.last_observed_value, 2)}
            </WidgetCard>
            <WidgetCard title="Direction">{directionLabel(forecast.direction)}</WidgetCard>
            <WidgetCard title="Expected Return">
              {forecast.expected_return_pct !== null
                ? `${forecast.expected_return_pct.toFixed(3)}%`
                : "—"}
            </WidgetCard>
            <WidgetCard title="Uncertainty (dispersion, not confidence)">
              {forecast.uncertainty_score !== null
                ? forecast.uncertainty_score.toFixed(4)
                : "n/a — model has no native interval"}
            </WidgetCard>
          </div>

          <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
            <WidgetCard title="Model">{forecast.model.model_id}</WidgetCard>
            <WidgetCard title="Model Version">{forecast.model.model_version}</WidgetCard>
            <WidgetCard title="Inference Latency">
              {forecast.inference_latency_ms !== null
                ? `${forecast.inference_latency_ms.toFixed(1)} ms`
                : "—"}
            </WidgetCard>
            <WidgetCard title="Status">
              <StatusBadge label={forecast.status} />
            </WidgetCard>
          </div>

          {forecast.warnings.length > 0 && (
            <div className="rounded border border-amber-800 bg-amber-950/40 px-4 py-2 text-xs text-amber-300">
              {forecast.warnings.join("; ")}
            </div>
          )}

          <div className="rounded-lg border border-slate-800 bg-slate-900/60 p-5">
            <h2 className="text-sm font-medium text-slate-300 mb-3">
              Forecast Path — PREDICTION, not a guarantee
            </h2>
            <ForecastChart forecast={forecast} />
          </div>

          <div className="rounded-lg border border-slate-800 bg-slate-900/60 p-5 overflow-x-auto">
            <h2 className="text-sm font-medium text-slate-300 mb-3">Predicted Steps</h2>
            <table className="w-full text-xs">
              <thead className="text-slate-500">
                <tr>
                  <th className="text-left py-1">Step</th>
                  <th className="text-left py-1">Target Time</th>
                  <th className="text-right py-1">Predicted</th>
                  <th className="text-right py-1">Interval (10th–90th)</th>
                </tr>
              </thead>
              <tbody>
                {forecast.steps.map((s) => (
                  <tr key={s.step_index} className="border-t border-slate-800">
                    <td className="py-1">{s.step_index + 1}</td>
                    <td className="py-1 text-slate-400">
                      {new Date(s.target_time).toLocaleString()}
                    </td>
                    <td className="py-1 text-right">{fmtNumber(s.predicted_value, 4)}</td>
                    <td className="py-1 text-right text-slate-400">
                      {s.interval
                        ? `${fmtNumber(s.interval.lower, 4)} – ${fmtNumber(s.interval.upper, 4)}${
                            s.interval.is_model_native ? "" : " (heuristic)"
                          }`
                        : "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      <section className="rounded-lg border border-slate-800 bg-slate-900/60 p-5">
        <h2 className="text-sm font-medium text-slate-300 mb-3">Model Health</h2>
        <table className="w-full text-xs">
          <thead className="text-slate-500">
            <tr>
              <th className="text-left py-1">Model</th>
              <th className="text-left py-1">Loaded</th>
              <th className="text-left py-1">Healthy</th>
              <th className="text-right py-1">Forecasts</th>
              <th className="text-right py-1">Failures</th>
              <th className="text-right py-1">Last Latency</th>
            </tr>
          </thead>
          <tbody>
            {Object.values(models?.health ?? {}).map((h) => (
              <tr key={h.model_id} className="border-t border-slate-800">
                <td className="py-1">{h.model_id}</td>
                <td className="py-1">
                  <StatusBadge label={h.loaded ? "true" : "false"} />
                </td>
                <td className="py-1">
                  <StatusBadge label={h.healthy ? "true" : "false"} />
                </td>
                <td className="py-1 text-right">{h.forecast_count}</td>
                <td className="py-1 text-right">{h.failed_forecast_count}</td>
                <td className="py-1 text-right">
                  {h.last_inference_latency_ms !== null
                    ? `${h.last_inference_latency_ms.toFixed(1)} ms`
                    : "—"}
                </td>
              </tr>
            ))}
            {Object.keys(models?.health ?? {}).length === 0 && (
              <tr>
                <td colSpan={6} className="py-3 text-center text-slate-500">
                  No model has run yet — health appears after the first forecast.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </section>

      <section className="rounded-lg border border-slate-800 bg-slate-900/60 p-5">
        <h2 className="text-sm font-medium text-slate-300 mb-3">Recent Forecasts — {market}</h2>
        <table className="w-full text-xs">
          <thead className="text-slate-500">
            <tr>
              <th className="text-left py-1">Generated</th>
              <th className="text-left py-1">Model</th>
              <th className="text-left py-1">Horizon</th>
              <th className="text-left py-1">Direction</th>
              <th className="text-right py-1">Expected Return</th>
              <th className="text-left py-1">Status</th>
            </tr>
          </thead>
          <tbody>
            {recent.map((row) => (
              <tr key={row.forecast_id} className="border-t border-slate-800">
                <td className="py-1 text-slate-400">
                  {new Date(row.generated_at).toLocaleString()}
                </td>
                <td className="py-1">{row.model_id}</td>
                <td className="py-1">{row.horizon}</td>
                <td className="py-1">{directionLabel(row.direction)}</td>
                <td className="py-1 text-right">
                  {row.expected_return_pct !== null ? `${row.expected_return_pct.toFixed(3)}%` : "—"}
                </td>
                <td className="py-1">
                  <StatusBadge label={row.status} />
                </td>
              </tr>
            ))}
            {recent.length === 0 && (
              <tr>
                <td colSpan={6} className="py-3 text-center text-slate-500">
                  No forecasts generated for this market yet.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </section>
    </div>
  );
}
