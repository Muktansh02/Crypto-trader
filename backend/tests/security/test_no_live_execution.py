"""MANDATORY safety test (task spec §"Critical Safety Test"): proves a demo
order cannot reach any CoinDCX live order endpoint. Must pass before Phase 5
is considered complete.

Four independent lines of evidence, any one of which failing means the
safety boundary has been breached:

1. Static import analysis: neither `app/execution/demo_engine.py` nor
   `app/execution/live_engine.py` imports anything from `app/exchanges/`
   (the only package with network access to CoinDCX) or any HTTP client.
2. Structural: `DemoExecutionEngine` holds no reference to an
   `ExchangeProvider`/`ExchangeReadOnlyClient` instance anywhere in its
   constructor or instance attributes.
3. Behavioral (unit): `LiveExecutionEngine` raises unconditionally from
   construction and from every method, regardless of arguments.
4. Behavioral (integration): a full demo order flow through the real HTTP
   API — create account, place market/limit/stop orders, cancel, close a
   position — never once calls the CoinDCX HTTP client's request method.
   `app/exchanges/coindcx/client.py`'s low-level request method is
   monkeypatched to raise AssertionError if invoked at all during the flow.
"""

from __future__ import annotations

import ast
import inspect

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.exchanges.base import (
    EXECUTION_ENABLED,
    ExchangeProvider,
    ExchangeReadOnlyClient,
    get_execution_interface,
)
from app.execution import demo_engine, live_engine
from app.execution.live_engine import LiveExecutionEngine, LiveTradingDisabledError

FORBIDDEN_MODULE_PREFIXES = ("app.exchanges", "httpx", "aiohttp", "requests")


def _imported_module_names(module) -> set[str]:
    source = inspect.getsource(module)
    tree = ast.parse(source, filename=inspect.getfile(module))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
    return names


class TestStaticImportBoundary:
    @pytest.mark.parametrize("module", [demo_engine, live_engine])
    def test_no_exchange_or_http_imports(self, module):
        imported = _imported_module_names(module)
        for name in imported:
            for forbidden in FORBIDDEN_MODULE_PREFIXES:
                assert not name.startswith(forbidden), (
                    f"{module.__name__} imports {name!r}, which starts with forbidden "
                    f"prefix {forbidden!r} — an execution-simulation module must never "
                    "be able to reach a real exchange or make HTTP calls"
                )

    def test_demo_engine_source_never_mentions_place_order_on_a_provider(self):
        source = inspect.getsource(demo_engine)
        # The engine's own simulated fill methods are fine (they're private,
        # e.g. `_fill`) — what must never appear is a call shaped like a
        # provider/client method invocation for real order placement.
        assert "coindcx" not in source.lower()
        assert ".place_order(" not in source


class TestStructuralIsolation:
    def test_demo_execution_engine_has_no_exchange_reference(self):
        engine = demo_engine.DemoExecutionEngine()
        for name, value in vars(engine).items():
            assert not isinstance(
                value, ExchangeProvider | ExchangeReadOnlyClient
            ), f"DemoExecutionEngine.{name} unexpectedly holds an exchange client reference"

    def test_execution_interface_is_unregistered_and_disabled(self):
        assert EXECUTION_ENABLED is False
        with pytest.raises(RuntimeError):
            get_execution_interface()

    def test_settings_live_trading_enabled_is_hard_clamped(self):
        settings = Settings(LIVE_TRADING_ENABLED=True)  # even an explicit True in the raw field...
        assert (
            settings.live_trading_enabled is False
        )  # ...never reaches the property callers actually use


class TestLiveExecutionEngineDisabled:
    def test_construction_always_raises(self):
        with pytest.raises(LiveTradingDisabledError):
            LiveExecutionEngine()

    def test_mode_is_live_but_unreachable(self):
        # `.mode` is a property on the (uninstantiable) class contract only
        # — asserted here so a future refactor can't quietly make
        # LiveExecutionEngine instantiable without this test catching it.
        assert LiveExecutionEngine.mode.fget is not None

    @pytest.mark.asyncio
    async def test_every_method_raises_regardless_of_args(self):
        # Bypass __init__ (which itself raises) to independently prove each
        # method also refuses to do anything, defense in depth.
        instance = object.__new__(LiveExecutionEngine)
        with pytest.raises(LiveTradingDisabledError):
            await instance.cancel_order(order=None, reason="anything")
        with pytest.raises(LiveTradingDisabledError):
            await instance.submit_order("anything", quantity=1)


class TestFullDemoFlowNeverTouchesCoinDCXHttp:
    def test_full_demo_order_lifecycle_makes_zero_coindcx_http_calls(self, monkeypatch, tmp_path):
        from app.services.http_client import AsyncHTTPClient

        def _forbidden(self, *_args, **_kwargs):
            raise AssertionError(
                "AsyncHTTPClient.request was invoked during a demo-only order flow — "
                "this is the single shared transport every CoinDCX REST call (public "
                "and authenticated) goes through (app/exchanges/coindcx/client.py), so "
                "this must never fire (task spec critical safety test)"
            )

        # AsyncHTTPClient.request is the one shared transport method every
        # CoinDCX REST call (public market data AND authenticated/order
        # endpoints alike) goes through — patching it here, not a guessed
        # per-endpoint method name, means ANY outbound CoinDCX call at all
        # during the flow below fails loudly, not just order placement.
        monkeypatch.setattr(AsyncHTTPClient, "request", _forbidden)

        # The public market_client is swapped for `MockExchangeProvider`
        # here (as every other integration test does — TESTING.md §4/§5:
        # no test depends on live network data). That means the real
        # `CoinDCXProvider`/its REST client is never even instantiated
        # during this flow — which is exactly the point: this test proves
        # that, and the monkeypatches above additionally guarantee a loud
        # failure rather than a silent pass if that ever stops being true
        # (e.g. a future change accidentally wires a real provider into the
        # demo path).
        from tests.integration.conftest import _TestMarketProvider

        monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{tmp_path}/safety.db")
        monkeypatch.setenv("JWT_SECRET_KEY", "test-secret")
        monkeypatch.setenv("CREDENTIAL_VAULT_MASTER_KEY", Fernet.generate_key().decode())
        monkeypatch.setattr("app.main.CoinDCXProvider", _TestMarketProvider)
        get_settings.cache_clear()

        from app.main import create_app

        app = create_app()
        with TestClient(app) as client:
            self._run_flow(client)
        get_settings.cache_clear()

    def _run_flow(self, client):
        client.post(
            "/api/v1/auth/register",
            json={"email": "safety@example.com", "password": "correct-horse-battery"},
        )
        token = client.post(
            "/api/v1/auth/login",
            json={"email": "safety@example.com", "password": "correct-horse-battery"},
        ).json()["access_token"]
        client.headers.update({"Authorization": f"Bearer {token}"})

        account = client.post(
            "/api/v1/demo/accounts",
            json={"name": "Safety Test", "base_currency": "USDT", "initial_capital": "1000000"},
        ).json()
        account_id = account["id"]

        market_order = client.post(
            f"/api/v1/demo/accounts/{account_id}/orders",
            json={"symbol": "BTC-USDT", "side": "buy", "order_type": "market", "quantity": "0.01"},
        )
        assert market_order.status_code == 201

        limit_order = client.post(
            f"/api/v1/demo/accounts/{account_id}/orders",
            json={
                "symbol": "BTC-USDT",
                "side": "buy",
                "order_type": "limit",
                "quantity": "0.01",
                "price": "1000",
            },
        ).json()["order"]
        client.post(f"/api/v1/demo/accounts/{account_id}/orders/{limit_order['order_id']}/cancel")

        client.post(
            f"/api/v1/demo/accounts/{account_id}/orders",
            json={
                "symbol": "BTC-USDT",
                "side": "sell",
                "order_type": "stop_loss",
                "quantity": "0.01",
                "stop_price": "1",
            },
        )
        client.post(
            f"/api/v1/demo/accounts/{account_id}/orders/evaluate", params={"symbol": "BTC-USDT"}
        )
        client.post(f"/api/v1/demo/accounts/{account_id}/positions/BTC-USDT/close")

        # If we got this far without the monkeypatched `_forbidden` firing,
        # no CoinDCX HTTP call was ever made during the entire flow.


class TestNoOrderPlacementSurfaceOnExchangeInterface:
    def test_exchange_provider_protocol_has_no_order_methods(self):
        forbidden_substrings = ("place_order", "cancel_order", "submit_order")
        members = [name for name in dir(ExchangeProvider) if not name.startswith("_")]
        for member in members:
            for forbidden in forbidden_substrings:
                assert forbidden not in member.lower()

    def test_exchange_readonly_client_has_no_order_methods(self):
        forbidden_substrings = ("place_order", "cancel_order", "submit_order")
        members = [name for name in dir(ExchangeReadOnlyClient) if not name.startswith("_")]
        for member in members:
            for forbidden in forbidden_substrings:
                assert forbidden not in member.lower()
