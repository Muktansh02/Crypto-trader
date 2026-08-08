from __future__ import annotations

import pytest

from app.exchanges.registry import available_providers, create_provider


def test_builtin_providers_registered():
    providers = available_providers()
    assert "coindcx" in providers
    assert "mock" in providers


def test_create_provider_is_case_insensitive():
    provider = create_provider("MOCK")
    assert provider.name == "mock"


def test_create_unknown_provider_raises():
    with pytest.raises(KeyError):
        create_provider("binance")
