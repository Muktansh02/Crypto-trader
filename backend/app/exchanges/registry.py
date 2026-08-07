"""Adapter factory/registry — resolves the active `ExchangeProvider` by name
from configuration. Adding a new exchange means registering it here; no other
module changes. See ARCHITECTURE.md §5 / DECISIONS.md ADR-005.
"""

from __future__ import annotations

from collections.abc import Callable

from app.exchanges.base import ExchangeProvider

_REGISTRY: dict[str, Callable[..., ExchangeProvider]] = {}


def register_provider(name: str, factory: Callable[..., ExchangeProvider]) -> None:
    _REGISTRY[name.lower()] = factory


def create_provider(name: str, **kwargs) -> ExchangeProvider:
    key = name.lower()
    if key not in _REGISTRY:
        raise KeyError(
            f"no exchange provider registered for '{name}'. " f"registered: {sorted(_REGISTRY)}"
        )
    return _REGISTRY[key](**kwargs)


def available_providers() -> list[str]:
    return sorted(_REGISTRY)


def _register_builtin_providers() -> None:
    # Imported lazily to avoid import cycles (coindcx/mock providers import
    # from this package's siblings, not from registry itself).
    from app.exchanges.coindcx.provider import CoinDCXProvider
    from app.exchanges.mock.provider import MockExchangeProvider

    register_provider("coindcx", CoinDCXProvider)
    register_provider("mock", MockExchangeProvider)


_register_builtin_providers()
