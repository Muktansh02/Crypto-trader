"""Reusable async HTTP client shared by all exchange REST adapters.

Provides: connection pooling (httpx), timeouts, retries with exponential
backoff + jitter, per-request IDs (for log correlation), typed error mapping,
response validation hook, a circuit breaker, and graceful shutdown.
"""

from __future__ import annotations

import asyncio
import random
import uuid
from collections.abc import Callable
from typing import Any

import httpx

from app.core.logging import get_logger
from app.domain.errors import ExchangeError, InvalidResponseError, NetworkError
from app.domain.errors import RateLimitError as ExchangeRateLimitError
from app.domain.errors import TimeoutError as ExchangeTimeoutError
from app.services.circuit_breaker import CircuitBreaker
from app.services.rate_limiter import TokenBucketRateLimiter

logger = get_logger(__name__)

RETRYABLE_STATUS_CODES = {500, 502, 503, 504}


class HTTPClientMetrics:
    def __init__(self):
        self.requests_total = 0
        self.requests_failed = 0
        self.retries_total = 0
        self.latencies_ms: list[float] = []

    def record(self, latency_ms: float, failed: bool) -> None:
        self.requests_total += 1
        if failed:
            self.requests_failed += 1
        self.latencies_ms.append(latency_ms)
        if len(self.latencies_ms) > 1000:
            self.latencies_ms = self.latencies_ms[-1000:]

    def as_dict(self) -> dict:
        sorted_lat = sorted(self.latencies_ms)
        p50 = sorted_lat[len(sorted_lat) // 2] if sorted_lat else None
        p99 = sorted_lat[int(len(sorted_lat) * 0.99)] if sorted_lat else None
        return {
            "requests_total": self.requests_total,
            "requests_failed": self.requests_failed,
            "retries_total": self.retries_total,
            "latency_p50_ms": p50,
            "latency_p99_ms": p99,
        }


class AsyncHTTPClient:
    def __init__(
        self,
        base_url: str,
        *,
        exchange: str,
        timeout_seconds: float = 10.0,
        max_retries: int = 3,
        rate_limiter: TokenBucketRateLimiter | None = None,
        circuit_breaker: CircuitBreaker | None = None,
    ):
        self._exchange = exchange
        self._max_retries = max_retries
        self._rate_limiter = rate_limiter
        self._circuit_breaker = circuit_breaker or CircuitBreaker()
        self.metrics = HTTPClientMetrics()
        self._client = httpx.AsyncClient(
            base_url=base_url,
            timeout=httpx.Timeout(timeout_seconds),
            limits=httpx.Limits(max_connections=50, max_keepalive_connections=20),
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def __aenter__(self) -> AsyncHTTPClient:
        return self

    async def __aexit__(self, *exc) -> None:
        await self.aclose()

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        content: bytes | None = None,
        headers: dict[str, str] | None = None,
        validate: Callable[[Any], None] | None = None,
    ) -> Any:
        request_id = str(uuid.uuid4())
        req_headers = dict(headers or {})
        req_headers.setdefault("X-Request-Id", request_id)

        attempt = 0
        last_error: ExchangeError | None = None

        while attempt <= self._max_retries:
            attempt += 1
            self._circuit_breaker.before_request(self._exchange, path)
            if self._rate_limiter is not None:
                await self._rate_limiter.acquire()

            start = asyncio.get_event_loop().time()
            try:
                if content is not None:
                    # Pre-serialized bytes (e.g. an HMAC-signed request body) must be
                    # sent byte-for-byte as signed — never re-serialized via `json=`,
                    # which can reorder keys/whitespace and invalidate the signature.
                    response = await self._client.request(
                        method, path, params=params, content=content, headers=req_headers
                    )
                else:
                    response = await self._client.request(
                        method, path, params=params, json=json_body, headers=req_headers
                    )
            except httpx.TimeoutException as exc:
                last_error = ExchangeTimeoutError(
                    f"request timed out: {method} {path}",
                    exchange=self._exchange,
                    details={"request_id": request_id, "attempt": attempt},
                )
                self._on_failure(start, exc)
            except httpx.HTTPError as exc:
                last_error = NetworkError(
                    f"network error: {method} {path}: {exc}",
                    exchange=self._exchange,
                    details={"request_id": request_id, "attempt": attempt},
                )
                self._on_failure(start, exc)
            else:
                latency_ms = (asyncio.get_event_loop().time() - start) * 1000
                if response.status_code == 429:
                    retry_after = _parse_retry_after(response.headers.get("Retry-After"))
                    if self._rate_limiter is not None and retry_after is not None:
                        self._rate_limiter.note_retry_after(retry_after)
                    self.metrics.record(latency_ms, failed=True)
                    self._circuit_breaker.on_failure()
                    last_error = ExchangeRateLimitError(
                        f"rate limited: {method} {path}",
                        exchange=self._exchange,
                        retry_after_seconds=retry_after,
                        details={"request_id": request_id},
                    )
                    if attempt <= self._max_retries:
                        await asyncio.sleep(retry_after or _backoff_delay(attempt))
                        self.metrics.retries_total += 1
                        continue
                    raise last_error
                if response.status_code in RETRYABLE_STATUS_CODES:
                    self.metrics.record(latency_ms, failed=True)
                    self._circuit_breaker.on_failure()
                    last_error = NetworkError(
                        f"server error {response.status_code}: {method} {path}",
                        exchange=self._exchange,
                        details={"request_id": request_id, "status_code": response.status_code},
                    )
                    if attempt <= self._max_retries:
                        await asyncio.sleep(_backoff_delay(attempt))
                        self.metrics.retries_total += 1
                        continue
                    raise last_error

                self.metrics.record(latency_ms, failed=response.is_error)
                self._circuit_breaker.on_success()

                try:
                    body = response.json() if response.content else None
                except ValueError as exc:
                    raise InvalidResponseError(
                        f"non-JSON response from {method} {path}",
                        exchange=self._exchange,
                        details={"request_id": request_id},
                    ) from exc

                if response.is_error:
                    from app.domain.errors import AuthenticationError

                    error_cls = (
                        AuthenticationError
                        if response.status_code in (401, 403)
                        else InvalidResponseError
                    )
                    raise error_cls(
                        f"exchange returned {response.status_code} for {method} {path}",
                        exchange=self._exchange,
                        details={"request_id": request_id, "status_code": response.status_code},
                    )

                if validate is not None:
                    validate(body)

                logger.debug(
                    "http_request_ok",
                    exchange=self._exchange,
                    method=method,
                    path=path,
                    request_id=request_id,
                    latency_ms=round(latency_ms, 1),
                    attempt=attempt,
                )
                return body

            if attempt <= self._max_retries:
                await asyncio.sleep(_backoff_delay(attempt))
                self.metrics.retries_total += 1
                continue
            raise last_error

        assert last_error is not None
        raise last_error

    def _on_failure(self, start: float, exc: Exception) -> None:
        latency_ms = (asyncio.get_event_loop().time() - start) * 1000
        self.metrics.record(latency_ms, failed=True)
        self._circuit_breaker.on_failure()
        logger.warning("http_request_failed", exchange=self._exchange, error=str(exc))


def _backoff_delay(attempt: int, base: float = 0.5, cap: float = 8.0) -> float:
    delay = min(cap, base * (2 ** (attempt - 1)))
    return delay * (0.5 + random.random() / 2)  # jitter in [0.5x, 1.0x]


def _parse_retry_after(value: str | None) -> float | None:
    if not value:
        return None
    try:
        return float(value)
    except ValueError:
        return None
