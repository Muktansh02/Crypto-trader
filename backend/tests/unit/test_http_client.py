from __future__ import annotations

import httpx
import pytest
import respx

from app.domain.errors import AuthenticationError, InvalidResponseError, RateLimitError
from app.services.http_client import AsyncHTTPClient


@pytest.mark.asyncio
@respx.mock
async def test_successful_get_returns_json():
    respx.get("https://example.test/ok").mock(
        return_value=httpx.Response(200, json={"hello": "world"})
    )
    client = AsyncHTTPClient("https://example.test", exchange="test", max_retries=0)
    try:
        result = await client.request("GET", "/ok")
    finally:
        await client.aclose()
    assert result == {"hello": "world"}
    assert client.metrics.requests_total == 1
    assert client.metrics.requests_failed == 0


@pytest.mark.asyncio
@respx.mock
async def test_401_maps_to_authentication_error():
    respx.get("https://example.test/private").mock(
        return_value=httpx.Response(401, json={"message": "bad key"})
    )
    client = AsyncHTTPClient("https://example.test", exchange="test", max_retries=0)
    try:
        with pytest.raises(AuthenticationError):
            await client.request("GET", "/private")
    finally:
        await client.aclose()


@pytest.mark.asyncio
@respx.mock
async def test_malformed_json_maps_to_invalid_response_error():
    respx.get("https://example.test/bad").mock(
        return_value=httpx.Response(200, content=b"not-json")
    )
    client = AsyncHTTPClient("https://example.test", exchange="test", max_retries=0)
    try:
        with pytest.raises(InvalidResponseError):
            await client.request("GET", "/bad")
    finally:
        await client.aclose()


@pytest.mark.asyncio
@respx.mock
async def test_429_raises_rate_limit_error_after_retries_exhausted():
    respx.get("https://example.test/limited").mock(
        return_value=httpx.Response(429, headers={"Retry-After": "0"}, json={})
    )
    client = AsyncHTTPClient("https://example.test", exchange="test", max_retries=1)
    try:
        with pytest.raises(RateLimitError):
            await client.request("GET", "/limited")
    finally:
        await client.aclose()
    assert client.metrics.retries_total >= 1


@pytest.mark.asyncio
@respx.mock
async def test_transient_500_is_retried_then_succeeds():
    route = respx.get("https://example.test/flaky")
    route.side_effect = [httpx.Response(500), httpx.Response(200, json={"ok": True})]
    client = AsyncHTTPClient("https://example.test", exchange="test", max_retries=2)
    try:
        result = await client.request("GET", "/flaky")
    finally:
        await client.aclose()
    assert result == {"ok": True}
    assert client.metrics.retries_total == 1


@pytest.mark.asyncio
@respx.mock
async def test_signed_request_sends_exact_bytes_as_content():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = request.content
        return httpx.Response(200, json={"ok": True})

    respx.post("https://example.test/signed").mock(side_effect=handler)
    client = AsyncHTTPClient("https://example.test", exchange="test", max_retries=0)
    body = b'{"timestamp":123}'
    try:
        await client.request(
            "POST", "/signed", content=body, headers={"Content-Type": "application/json"}
        )
    finally:
        await client.aclose()
    assert captured["body"] == body
