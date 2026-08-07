"""CRITICAL SAFETY TESTS (CLAUDE.md task instructions, "Critical Safety Test").

Proves:
  1. A strategy cannot directly call a live exchange order endpoint — there
     is no exchange/execution/DB/network import anywhere in the Strategy
     Engine package.
  2. A signal cannot bypass the execution interface — `Signal` is inert data
     (a frozen Pydantic model) with no method that performs an action.
  3. A signal cannot modify the portfolio directly — `PositionState` is
     frozen; nothing in the strategy engine can construct an order or write
     to a portfolio/database.
  4. A strategy cannot access API credentials — `StrategyContext` and
     `StrategyConfig` carry no credential-shaped field, and the forbidden-
     import scan (goal 1) also covers any credential-store client.
"""

from __future__ import annotations

import dataclasses
import inspect
from pathlib import Path

from app.strategies.market_types import MarketDataWindow
from app.domain.position import PositionState
from app.domain.signal import Signal
from app.strategies.base import StrategyContext
from app.strategies.security_guard import assert_no_forbidden_imports

APP_STRATEGIES_DIR = Path(__file__).resolve().parents[2] / "app" / "strategies"
APP_DOMAIN_DIR = Path(__file__).resolve().parents[2] / "app" / "domain"

CREDENTIAL_KEYWORDS = ("api_key", "apikey", "secret", "token", "credential", "password")


def test_strategy_engine_package_has_no_forbidden_imports():
    violations = assert_no_forbidden_imports(APP_STRATEGIES_DIR)
    assert violations == [], "\n".join(str(v) for v in violations)


def test_domain_package_has_no_forbidden_imports():
    violations = assert_no_forbidden_imports(APP_DOMAIN_DIR)
    assert violations == [], "\n".join(str(v) for v in violations)


def test_signal_is_frozen_inert_data_with_no_action_methods():
    assert Signal.model_config.get("frozen") is True
    action_like_methods = [
        name
        for name, member in inspect.getmembers(Signal)
        if callable(member)
        and not name.startswith("_")
        and name
        not in {
            "model_copy",
            "model_dump",
            "model_dump_json",
            "model_validate",
            "model_validate_json",
            "model_json_schema",
            "model_construct",
            "model_fields_set",
            "model_post_init",
            "model_rebuild",
            "model_parametrized_name",
            "model_config",
            "construct",
            "copy",
            "dict",
            "json",
            "schema",
            "schema_json",
            "parse_obj",
            "parse_raw",
            "parse_file",
            "from_orm",
            "update_forward_refs",
            "validate",
            "is_expired",
            "fingerprint",
            "model_validate_strings",
        }
    ]
    assert action_like_methods == [], f"Signal exposes unexpected callables: {action_like_methods}"


def test_position_state_is_frozen_and_has_no_mutator_methods():
    assert PositionState.model_config.get("frozen") is True
    mutating_names = {"set", "update", "apply", "save", "commit", "write", "mutate"}
    members = {name for name, _ in inspect.getmembers(PositionState) if not name.startswith("_")}
    assert not (members & mutating_names)


def test_strategy_context_carries_no_exchange_adapter_or_db_or_credentials():
    fields = {f.name: f.type for f in dataclasses.fields(StrategyContext)}
    assert set(fields) == {"as_of", "primary_market", "windows", "position", "config"}
    for name in fields:
        assert not any(k in name.lower() for k in CREDENTIAL_KEYWORDS)


def test_strategy_config_parameters_are_plain_data_no_credential_fields():
    from app.strategies.base import StrategyConfig

    fields = {f.name for f in dataclasses.fields(StrategyConfig)}
    for name in fields:
        assert not any(k in name.lower() for k in CREDENTIAL_KEYWORDS)


def test_market_data_window_has_no_network_or_db_capability():
    fields = set(MarketDataWindow.model_fields)
    assert fields == {"market", "timeframe", "as_of", "candles"}


def test_istrategy_public_surface_is_limited_to_the_documented_lifecycle():
    from app.strategies.base import IStrategy

    expected = {
        "strategy_id",
        "strategy_version",
        "parameter_specs",
        "initialize",
        "calculate_features",
        "generate_signal",
        "on_market_data",
        "on_order_update",
        "on_position_update",
        "shutdown",
        "required_timeframes",
        "preferred_regimes",
        "min_history_candles",
        "config",
    }
    public_members = {name for name in dir(IStrategy) if not name.startswith("_")}
    unexpected = public_members - expected
    assert unexpected == set(), f"IStrategy exposes unexpected public surface: {unexpected}"
