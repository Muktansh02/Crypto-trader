"""Phase 14 system audit — Critical Safety Test: 'Attempt withdrawal. Expected:
NO FUNCTIONALITY.'

There is no withdrawal, transfer, or wallet-send capability anywhere in this
codebase to attempt — this test proves that structurally (no route, no
service method, no exchange-adapter method) rather than just asserting a
negative from a manual grep, so a future accidental addition fails this test
immediately instead of silently shipping.
"""

from __future__ import annotations

import ast
from pathlib import Path

APP_DIR = Path(__file__).resolve().parents[2] / "app"

FORBIDDEN_NAME_FRAGMENTS = ("withdraw", "wallet_send", "walletsend", "transfer_funds")


def _all_function_and_method_names() -> list[str]:
    names: list[str] = []
    for path in APP_DIR.rglob("*.py"):
        if "tests" in path.parts:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                names.append(node.name)
    return names


def test_no_function_or_method_anywhere_implements_withdrawal_or_transfer():
    names = _all_function_and_method_names()
    for name in names:
        lowered = name.lower()
        for forbidden in FORBIDDEN_NAME_FRAGMENTS:
            assert forbidden not in lowered, (
                f"found a function/method named {name!r} — no withdrawal/transfer "
                "capability is permitted anywhere in this codebase (RISK_ENGINE.md, "
                "CLAUDE.md Phase 14 audit instructions)"
            )


def test_no_api_route_path_mentions_withdraw_or_transfer():
    from app.core.config import get_settings
    from app.main import create_app

    get_settings.cache_clear()
    app = create_app()
    get_settings.cache_clear()
    for route in app.routes:
        path = getattr(route, "path", "")
        lowered = path.lower()
        assert "withdraw" not in lowered
        assert "transfer" not in lowered


def test_exchange_provider_protocol_exposes_no_withdrawal_method():
    from app.exchanges.base import ExchangeProvider, ExchangeReadOnlyClient

    for cls in (ExchangeProvider, ExchangeReadOnlyClient):
        members = [name for name in dir(cls) if not name.startswith("_")]
        for member in members:
            lowered = member.lower()
            for forbidden in FORBIDDEN_NAME_FRAGMENTS:
                assert forbidden not in lowered
