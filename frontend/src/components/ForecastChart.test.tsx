import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { ForecastChart } from "./ForecastChart";
import { Forecast, ForecastMetadata } from "@/lib/api";

const metadata: ForecastMetadata = {
  model_id: "baseline-naive",
  model_version: "1.0.0",
  model_library_version: "n/a",
  supported_horizons: ["1h"],
  provides_quantiles: false,
  provides_direction_probability: false,
  is_baseline: true,
  required_context_length: 1,
  hardware: "cpu",
};

function successForecast(overrides: Partial<Forecast> = {}): Forecast {
  return {
    forecast_id: "f1",
    market: "BTC-USDT",
    generated_at: "2026-01-01T00:00:00Z",
    horizon: "1h",
    status: "success",
    steps: [
      {
        step_index: 0,
        target_time: "2026-01-01T01:00:00Z",
        predicted_value: 105,
        interval: { quantile_low: 0.1, quantile_high: 0.9, lower: 100, upper: 110, is_model_native: true },
      },
      {
        step_index: 1,
        target_time: "2026-01-01T02:00:00Z",
        predicted_value: 108,
        interval: { quantile_low: 0.1, quantile_high: 0.9, lower: 101, upper: 115, is_model_native: true },
      },
    ],
    last_observed_value: 100,
    expected_return_pct: 8.0,
    direction: "up",
    uncertainty_score: 0.1,
    model: metadata,
    input_data_timestamp: "2026-01-01T00:00:00Z",
    feature_version: "v1",
    inference_latency_ms: 1.2,
    warnings: [],
    ...overrides,
  };
}

describe("ForecastChart", () => {
  it("shows a fallback message for a non-success forecast", () => {
    render(
      <ForecastChart
        forecast={successForecast({ status: "rejected_data_quality", steps: [] })}
      />
    );
    expect(screen.getByText(/No chartable prediction/)).toBeTruthy();
  });

  it("renders the prediction disclaimer for a successful forecast", () => {
    render(<ForecastChart forecast={successForecast()} />);
    expect(screen.getByText(/PREDICTION/)).toBeTruthy();
    expect(screen.getByText("current")).toBeTruthy();
  });

  it("flags when the model has no native prediction interval", () => {
    const forecast = successForecast({
      steps: [
        {
          step_index: 0,
          target_time: "2026-01-01T01:00:00Z",
          predicted_value: 105,
          interval: null,
        },
      ],
    });
    render(<ForecastChart forecast={forecast} />);
    expect(screen.getByText(/no native prediction interval/)).toBeTruthy();
  });

  it("does not show the no-interval warning when the model provides one", () => {
    render(<ForecastChart forecast={successForecast()} />);
    expect(screen.queryByText(/no native prediction interval/)).toBeNull();
  });
});
