"""`ForecastModel` — the generic adapter interface every forecasting model
implementation must satisfy.

CRITICAL BOUNDARY (CLAUDE.md task instructions): nothing outside this
package may depend on a specific model's library (`chronos`, `torch`, ...)
directly — only on this interface and the types in `schema.py`. Swapping
`ChronosBoltForecastModel` for a future `TimesFMForecastModel` must not
require changing the Strategy Engine, Risk Engine, Execution Engine,
dashboard, or database (see docs/model-selection.md §4/§9).

A `ForecastModel` implementation MUST NOT import anything from
`app.exchanges`, `app.execution`, `app.services.credential_vault`, or any
HTTP client — see `tests/security/test_forecasting_isolation.py`, which
proves this statically.
"""

from __future__ import annotations

from abc import ABC, abstractmethod

from app.forecasting.schema import Forecast, ForecastHorizon, ForecastMetadata
from app.strategies.market_types import MarketDataWindow


class ForecastValidationError(Exception):
    """Raised by `validate_input`/`prepare_input` when the input market data
    window fails a data-quality or look-ahead check. Never silently
    downgraded to a forecast — see `input_pipeline.py`."""


class ForecastModel(ABC):
    """Generic pre-trained forecasting model adapter.

    Lifecycle: `initialize()` once (lazy, via `registry.py`), then any
    number of `validate_input()` -> `prepare_input()` -> `forecast()` ->
    `estimate_uncertainty()` calls, `health_check()`/`metadata()` any time,
    `shutdown()` at most once.
    """

    @abstractmethod
    def initialize(self) -> None:
        """Load model weights / warm up. Idempotent — safe to call more than
        once. Must not raise for a merely-slow download; raise only for a
        genuine failure (see `health_check()` for reporting a degraded but
        non-fatal state)."""

    @abstractmethod
    def validate_input(self, window: MarketDataWindow, horizon: ForecastHorizon) -> None:
        """Raise `ForecastValidationError` if `window` is unsuitable for this
        model (insufficient history, unsupported horizon, stale data, wrong
        timeframe). Must NOT raise for a look-ahead violation — that's
        structurally impossible to construct a `MarketDataWindow` for in the
        first place (see `app.strategies.market_types.MarketDataWindow`)."""

    @abstractmethod
    def prepare_input(self, window: MarketDataWindow) -> object:
        """Transform a validated `MarketDataWindow` into whatever
        model-native input shape `forecast()` expects. Returns an opaque
        object — callers must not inspect its shape."""

    @abstractmethod
    def forecast(
        self, prepared_input: object, *, market: str, horizon: ForecastHorizon
    ) -> Forecast:
        """Run inference and return a standardized `Forecast`. Must not
        mutate `prepared_input`. Must record `inference_latency_ms` and
        `model` metadata on the returned `Forecast`."""

    @abstractmethod
    def estimate_uncertainty(self, prepared_input: object, horizon: ForecastHorizon) -> bool:
        """Whether this model can produce a genuine, model-native prediction
        interval for the given horizon (used by `forecast()` internally and
        exposed for callers that want to check before requesting quantiles).
        Returns False for models without native quantile support — such
        models must never fabricate a statistically-meaningful interval."""

    @abstractmethod
    def health_check(self) -> dict[str, object]:
        """Current adapter health: at minimum `{"loaded": bool, "healthy":
        bool}`, plus any model-specific detail (see `health.py`'s
        `ModelHealthTracker` for the fuller schema consumers should expect
        once wired through the registry)."""

    @abstractmethod
    def metadata(self) -> ForecastMetadata:
        """Static capability/version metadata — does not require the model
        to be loaded."""

    @abstractmethod
    def shutdown(self) -> None:
        """Release any held resources (model weights, inference session).
        Idempotent."""
