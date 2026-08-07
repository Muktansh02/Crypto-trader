# Model Selection — Phase 8 (`ROADMAP.md`) / "Phase 7" (external task spec) Forecasting Layer

This document records the research behind, and justification for, the pre-trained
time-series forecasting model selected for the platform's forecasting layer. Per
the task instructions: **no model is trained from scratch here** — only pre-trained,
zero-shot-capable models were evaluated.

Research performed via live web search on 2026-08-07 (this repository's network
egress policy blocks `docs.coindcx.com`/`coindcx.com`, but general web/GitHub/
PyPI/Hugging Face access was available for this research).

---

## 1. Models Considered

| Model | Publisher | Architecture | Params (smallest usable) | License | Status (as of 2026-08-07) |
|---|---|---|---|---|---|
| **Chronos-Bolt** | Amazon Science / AutoGluon | T5 encoder-decoder, direct multi-step (patch-based) | 9M (tiny) – 205M (base) | Apache-2.0 | Actively maintained; `chronos-forecasting` PyPI package at v2.3.1 (July 2026) |
| Chronos (original T5) | Amazon Science | T5 encoder-decoder, autoregressive | 8M – 710M | Apache-2.0 | Superseded in practice by Chronos-Bolt/Chronos-2 for production use (250x slower on CPU per Amazon's own benchmarks) |
| Chronos-2 | Amazon Science | Encoder-only, univariate + multivariate + covariates | 28M – 120M | Apache-2.0 | Newest (released Oct 2025), broader capability (multivariate/covariates) but less battle-tested for pure CPU latency than Bolt |
| TimesFM | Google Research | Decoder-only transformer | ~200M (2.5) | Apache-2.0 (per repo `LICENSE`) | Actively maintained (`timesfm` PyPI, 2.5 release with LoRA fine-tuning support as of April 2026); "not an officially supported Google product" per its own README |
| Lag-Llama | time-series-foundation-models (academic/open-source collective) | Decoder-only, LLaMA-style, autoregressive | ~2.5M–200M variants | Apache-2.0 | Last major fix found in research dated mid-2024; materially less active development cadence than Chronos or TimesFM |
| TimeGPT | Nixtla | Proprietary, API-hosted | N/A (not self-hostable) | Commercial (paid API) | Excluded outright — the task spec requires the default system not depend on a paid API; see §5 |
| Statistical baselines (naive, drift, moving average, SES) | N/A (implemented directly) | N/A | N/A | N/A | Not a candidate "the model" — required *alongside* whatever model is selected, as the comparison baseline (§7) |

## 2. Evaluation Against the Task's Criteria

- **Forecasting suitability / crypto applicability**: All four foundation models (Chronos-Bolt, Chronos-2, TimesFM, Lag-Llama) are general-purpose, zero-shot time-series forecasters trained on broad corpora (not crypto-specific) — none has a crypto-specific edge over another on this axis. Crypto price series are non-stationary and heavy-tailed; all four handle arbitrary input series without assuming a domain, so this doesn't differentiate them.
- **Inference speed / expected latency**: Chronos-Bolt is the standout — Amazon's own benchmarks report Chronos-Bolt is up to 250x faster and 20x more memory-efficient than the original autoregressive Chronos models, with Chronos-Bolt (Base) beating the accuracy of the (larger, slower) original Chronos (Large) while being 600x faster. This directly serves the task's "avoid unnecessary expensive inference" and "prefer incremental inference for live/forward testing" requirements.
- **Memory usage / CPU-only operation**: Chronos-Bolt's direct multi-step (non-autoregressive) decoding is specifically what makes it fast *and* light on CPU — no KV-cache growth across an autoregressive decode loop. The smallest usable size (`chronos-bolt-tiny`, 9M params; `chronos-bolt-small`, 48M params selected here) runs comfortably on CPU without a GPU.
- **License / open-source availability**: Chronos-Bolt, Chronos-2, TimesFM, and Lag-Llama are all Apache-2.0 — no licensing blocker for any of them.
- **Model maintenance**: Chronos-Bolt/Chronos-2 (Amazon Science, with the AutoGluon integration team actively shipping releases through 2026) and TimesFM (Google Research, 2.5 release with LoRA support in April 2026) are both clearly active. Lag-Llama's most recent significant fix found in this research is from mid-2024 — noticeably less active, which weighs against it given the task's explicit "model maintenance" criterion.
- **Python compatibility / deployment complexity**: `pip install chronos-forecasting` (Python ≥3.10, this repo runs 3.11) is a single package; TimesFM is comparably simple (`pip install timesfm[torch]`). Both are materially simpler to deploy than Lag-Llama, which requires cloning the repo and installing from source per its own documentation.
- **Historical-data requirements**: All four are zero-shot foundation models — none requires task-specific training data, only a context window of recent candles at inference time (exactly what "no training, pre-trained inference only" requires).
- **Ability to run without expensive infrastructure / local or cloud-hosted / no per-request API cost**: All four run locally with no per-call API cost, satisfying the task's "default system must NOT require paid AI/ML APIs" requirement. TimeGPT is the only candidate that fails this outright (Nixtla-hosted, paid) and was excluded for that reason alone.
- **Zero-shot / pre-trained inference**: All four support pure zero-shot inference — no fine-tuning is used or required here (see §8, Optional Calibration, for the one thing this platform *does* apply post-hoc, which is not fine-tuning).
- **Prediction-interval support**: Chronos-Bolt and Chronos-2 both expose a first-class `quantile_levels` parameter returning genuine quantile forecasts (not just a point estimate) — directly matching the task's requirement to distinguish "prediction interval" from "point prediction" (see §3 of the forecasting architecture, `backend/app/forecasting/`). TimesFM and Lag-Llama also support probabilistic/quantile output but with a less mature, less consistently documented API surface as of this research.

## 3. Selected Model

**`amazon/chronos-bolt-small`** (48M parameters), via the `chronos-forecasting` PyPI package (v2.3.1, Apache-2.0), run on **CPU** (no GPU dependency; `device_map="cpu"` in the platform's adapter).

**Why this specific size**: `chronos-bolt-tiny` (9M) and `chronos-bolt-mini` (21M) trade meaningfully more accuracy for speed than needed at this platform's inference volume (single-symbol, on-demand/periodic forecasts, not high-frequency); `chronos-bolt-base` (205M) is materially heavier for a marginal accuracy gain that hasn't been validated as worth it for this use case (see §7, Incremental Value Test — the model must earn its complexity, not be assumed to). `small` (48M) is the documented middle ground AutoGluon itself recommends as a general-purpose default.

**Why Chronos-Bolt over Chronos-2**: Chronos-2 is newer and supports multivariate/covariate-informed forecasting the platform doesn't currently need (Phase 8 forecasts BTC-style OHLCV series univariately); Chronos-Bolt's CPU-speed benchmarks are the most concretely documented of any candidate, and its API is simpler for the univariate case this platform actually has. Re-evaluate Chronos-2 if/when the forecasting layer grows a genuine need for covariates (e.g., feeding in order-book imbalance or funding-rate as an exogenous input).

**Why not TimesFM**: A closely comparable second choice — also Apache-2.0, also actively maintained, also zero-shot. Chronos-Bolt was preferred primarily on the strength of its concretely benchmarked CPU speed advantage and Amazon's explicit engineering framing (Chronos-Bolt exists specifically to be the fast/CPU-friendly member of the Chronos family) — TimesFM's public benchmarks in this research were less specifically CPU-latency-focused. The adapter architecture (`ForecastModel` interface, §4 below) is designed so TimesFM (or Chronos-2) can be swapped in later without touching the Strategy Engine, backtesting, or dashboard — see §4/§9.

**Why not Lag-Llama**: Weaker maintenance signal (most recent significant fix found dates to mid-2024, versus Chronos-2's October 2025 release and TimesFM's April 2026 release), and its purely autoregressive decoding is slower on CPU than Chronos-Bolt's direct multi-step approach — the same latency argument that ruled out plain Chronos.

**Why not TimeGPT**: Paid, API-hosted only — excluded per the task's explicit "the default system must NOT require paid AI/ML APIs" requirement (§5, Cost Control).

## 4. Model Adapter

The rest of the application depends only on `backend/app/forecasting/interface.py`'s `ForecastModel` protocol, never on `chronos`/`torch` directly. `backend/app/forecasting/chronos_model.py` implements `ChronosBoltForecastModel(ForecastModel)`. Swapping to TimesFM or Chronos-2 later means writing one new adapter class and changing the registry's default — no other module changes. See `ARCHITECTURE.md` and `backend/app/forecasting/interface.py`'s docstring for the full method contract (`initialize`, `validate_input`, `prepare_input`, `forecast`, `estimate_uncertainty`, `health_check`, `metadata`, `shutdown`).

## 5. Cost Control

No paid API is used or required. `chronos-forecasting` + a CPU-only PyTorch wheel are the only new dependencies; both are pulled from public PyPI at build time, no license key or account required.

## 6. Hardware / Deployment

- Runs on CPU; no GPU required or assumed. `device_map="cpu"` is hardcoded in the adapter's default configuration (overridable via `FORECASTING_DEVICE` if a GPU is later available).
- Model weights (~48M params, roughly 190MB in fp32, smaller in the bf16/fp16 the pipeline defaults to) are downloaded once from Hugging Face Hub on first use and cached locally (`HF_HOME`/`~/.cache/huggingface` by default) — no re-download per inference.
- Actual measured inference latency, initialization time, and memory usage for this deployment are recorded in `TESTING.md` §"Forecasting Performance" once the adapter's performance tests are run (see `backend/tests/unit/test_forecasting_performance.py` if present).

## 7. Baselines

Per the task's explicit requirement ("a forecasting model must never be evaluated in isolation"), the following are implemented directly in `backend/app/forecasting/baselines.py` (no extra dependency — plain Python/pure-function implementations for full determinism and reproducibility):

- **Naive (last-value)**: forecast = last observed close, repeated across the horizon.
- **Drift**: naive plus a linear extrapolation of the average historical change per step.
- **Moving average**: forecast = mean of the last N closes.
- **Simple exponential smoothing (SES)**: exponentially-weighted average of history, single smoothing parameter.

Chronos-Bolt is only considered to add value where it demonstrably beats these baselines on the metrics in §"Forecast Evaluation"/"Trading-Relevant Evaluation" below — see `backend/app/forecasting/evaluation.py` and its test coverage for the comparison harness, and `TASKS.md`/`PROJECT_CONTEXT.md` for the actual measured comparison results from this session's own historical-data experiments.

## 8. Optional Calibration

The adapter exposes an optional, disabled-by-default calibration hook (`backend/app/forecasting/calibration.py`) that can rescale predicted quantiles against realized outcomes if the raw model's stated quantiles turn out to be poorly calibrated for crypto's volatility regime. This is **not** fine-tuning — no model weights change; it only adjusts how raw quantile outputs map to reported prediction intervals, fit strictly on past (never future, never test-window) data. Left disabled by default until a calibration dataset large enough to fit responsibly is available.

## 9. Known Limitations

- Chronos-Bolt (like all the foundation models evaluated) was pre-trained on a broad corpus of time series, not specifically on crypto markets — no claim is made that it captures crypto-specific microstructure (funding rates, exchange-specific liquidity dynamics, etc.).
- Zero-shot forecasts carry no guarantee of profitability or even of beating the naive baseline on any given market/regime — see the Incremental Value Test results (`PROJECT_CONTEXT.md`) for what was actually measured in this session, not an assumed result.
- CPU inference, while fast for Chronos-Bolt relative to the original Chronos, is still slower than GPU inference; if forecast volume grows substantially (many symbols, many horizons, sub-second cadence), GPU deployment or a smaller model size (`bolt-tiny`/`bolt-mini`) should be reconsidered.
- The adapter targets `chronos-forecasting==2.3.1`; pin bumps should be re-verified against this document before being treated as a drop-in change (API surface has shifted across major Chronos versions, e.g. Chronos-1 → Chronos-Bolt → Chronos-2 all have different pipeline classes).

## 10. Sources

- [amazon-science/chronos-forecasting (GitHub)](https://github.com/amazon-science/chronos-forecasting)
- [chronos-forecasting (PyPI)](https://pypi.org/project/chronos-forecasting/)
- [amazon/chronos-2 (Hugging Face)](https://huggingface.co/amazon/chronos-2)
- [autogluon/chronos-bolt-small (Hugging Face)](https://huggingface.co/autogluon/chronos-bolt-small)
- [Fast and accurate zero-shot forecasting with Chronos-Bolt and AutoGluon (AWS ML Blog)](https://aws.amazon.com/blogs/machine-learning/fast-and-accurate-zero-shot-forecasting-with-chronos-bolt-and-autogluon/)
- [Introducing Chronos-2: From univariate to universal forecasting (Amazon Science)](https://www.amazon.science/blog/introducing-chronos-2-from-univariate-to-universal-forecasting)
- [Forecasting with Chronos-2 (AutoGluon docs)](https://auto.gluon.ai/stable/tutorials/timeseries/forecasting-chronos.html)
- [google-research/timesfm (GitHub)](https://github.com/google-research/timesfm/)
- [time-series-foundation-models/lag-llama (GitHub)](https://github.com/time-series-foundation-models/lag-llama)
