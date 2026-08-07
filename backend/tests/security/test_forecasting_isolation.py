"""CRITICAL SAFETY TESTS (task instructions, "Critical Safety Test" —
Phase 8/"Phase 7" Forecasting).

Proves:
  1. The forecasting model CANNOT place orders — no
     `app.exchanges`/`app.execution` import anywhere in `app.forecasting`.
  2. The forecasting model CANNOT access exchange credentials — no
     `app.services.credential_vault`/`app.services.account_sync_service`
     import, and `Forecast`/`ForecastFilter`/`ForecastModel` carry no
     credential-shaped field.
  3. The forecasting model CANNOT modify balances — `Forecast` is frozen,
     inert data with no action method; nothing in `app.forecasting`
     constructs an order, a wallet mutation, or a DB write to any
     execution/portfolio table (only its own `forecasts`/
     `forecast_evaluations` tables via `storage.py`).
  4. The forecasting model CANNOT bypass the strategy/signal layer —
     `ForecastAwareStrategy` (the only place a forecast can influence a
     trading decision) can only downgrade an existing strategy signal to
     HOLD; it has no code path that upgrades HOLD to BUY/SELL or
     originates a signal itself.
  5. The forecasting model CANNOT enable live trading — no forecasting
     module ever reads or writes `Settings.LIVE_TRADING_ENABLED`/
     `live_trading_enabled`.
"""

from __future__ import annotations

import inspect
from pathlib import Path

from app.forecasting.filter import ForecastFilter
from app.forecasting.schema import Forecast, ForecastMetadata
from app.forecasting.security_guard import assert_no_forbidden_imports

APP_FORECASTING_DIR = Path(__file__).resolve().parents[2] / "app" / "forecasting"

CREDENTIAL_KEYWORDS = ("api_key", "apikey", "secret", "token", "credential", "password")
LIVE_TRADING_KEYWORDS = ("live_trading_enabled", "LIVE_TRADING_ENABLED")


def test_forecasting_package_has_no_forbidden_imports():
    violations = assert_no_forbidden_imports(APP_FORECASTING_DIR)
    assert violations == [], "\n".join(str(v) for v in violations)


def test_forecast_is_frozen_inert_data_with_no_action_methods():
    assert Forecast.model_config.get("frozen") is True
    action_like_methods = [
        name
        for name, member in inspect.getmembers(Forecast)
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
            "model_fields",
            "model_fields_set",
            "model_extra",
            "model_parametrized_name",
            "model_post_init",
            "model_rebuild",
            "construct",
            "copy",
            "dict",
            "json",
            "parse_obj",
            "parse_raw",
            "parse_file",
            "from_orm",
            "schema",
            "schema_json",
            "update_forward_refs",
            "validate",
            "model_validate_strings",
        }
    ]
    assert action_like_methods == [], (
        f"Forecast exposes unexpected callable(s) beyond inert pydantic "
        f"machinery: {action_like_methods}"
    )


def test_forecast_and_metadata_have_no_credential_shaped_fields():
    for model_cls in (Forecast, ForecastMetadata):
        for field_name in model_cls.model_fields:
            lowered = field_name.lower()
            assert not any(
                kw in lowered for kw in CREDENTIAL_KEYWORDS
            ), f"{model_cls.__name__}.{field_name} looks credential-shaped"


def test_forecast_filter_has_no_order_placement_method():
    action_like = [
        name
        for name, member in inspect.getmembers(ForecastFilter)
        if callable(member) and not name.startswith("_") and name not in {"evaluate"}
    ]
    assert action_like == [], f"ForecastFilter exposes unexpected callable(s): {action_like}"


def test_no_forecasting_module_references_live_trading_flag():
    """The forecasting layer must have no code path that reads or sets
    `Settings.live_trading_enabled`/`LIVE_TRADING_ENABLED` — it has no
    business ever touching that flag in either direction."""
    for path in sorted(APP_FORECASTING_DIR.rglob("*.py")):
        text = path.read_text()
        for keyword in LIVE_TRADING_KEYWORDS:
            assert keyword not in text, f"{path} references {keyword!r}"


def test_forecast_aware_strategy_cannot_upgrade_hold_to_a_trade():
    """Static proof, not just behavioral: every `action=...`/`"action":
    ...` value `ForecastAwareStrategy.generate_signal` ever *constructs*
    (as opposed to merely comparing against) must be `SignalAction.HOLD` —
    the wrapped strategy (`self._inner.generate_signal`) is the only
    permitted source of a BUY/SELL/CLOSE-bearing `Signal`; this method may
    only pass that signal through unchanged or downgrade it to HOLD."""
    import ast
    import textwrap

    from app.forecasting.trading_evaluation import ForecastAwareStrategy

    source = textwrap.dedent(inspect.getsource(ForecastAwareStrategy.generate_signal))
    tree = ast.parse(source)
    constructed_actions: list[str] = []

    class _Visitor(ast.NodeVisitor):
        def visit_keyword(self, node: ast.keyword) -> None:  # action=SignalAction.X
            if node.arg == "action" and isinstance(node.value, ast.Attribute):
                constructed_actions.append(node.value.attr)
            self.generic_visit(node)

        def visit_Dict(self, node: ast.Dict) -> None:  # {"action": SignalAction.X}
            for key, value in zip(node.keys, node.values, strict=False):
                if (
                    isinstance(key, ast.Constant)
                    and key.value == "action"
                    and isinstance(value, ast.Attribute)
                ):
                    constructed_actions.append(value.attr)
            self.generic_visit(node)

    _Visitor().visit(tree)

    assert constructed_actions, "expected at least one constructed action to inspect"
    assert set(constructed_actions) == {
        "HOLD"
    }, f"generate_signal constructs non-HOLD action(s): {constructed_actions}"
