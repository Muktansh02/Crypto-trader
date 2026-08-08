from __future__ import annotations

import uuid

import pytest
from pydantic import ValidationError

from app.orchestrator.config import BotConfig, MarketConfig
from app.strategies.market_types import Timeframe


def _base_kwargs(**overrides) -> dict:
    kwargs = {
        "name": "Test Bot",
        "demo_account_id": uuid.uuid4(),
        "markets": (MarketConfig(market="BTC-USDT", timeframes=(Timeframe.H1,)),),
        "strategy_ids": ("trend-following",),
    }
    kwargs.update(overrides)
    return kwargs


def test_valid_config_constructs():
    config = BotConfig(**_base_kwargs())
    assert config.name == "Test Bot"
    assert len(config.enabled_markets()) == 1


def test_unknown_strategy_id_rejected():
    with pytest.raises(ValidationError, match="unknown strategy_id"):
        BotConfig(**_base_kwargs(strategy_ids=("not-a-real-strategy",)))


def test_empty_markets_rejected():
    with pytest.raises(ValidationError):
        BotConfig(**_base_kwargs(markets=()))


def test_too_many_enabled_markets_rejected():
    markets = tuple(
        MarketConfig(market=f"M{i}-USDT", timeframes=(Timeframe.H1,)) for i in range(10)
    )
    with pytest.raises(ValidationError, match="more than"):
        BotConfig(**_base_kwargs(markets=markets))


def test_poll_interval_bounds_enforced():
    with pytest.raises(ValidationError):
        BotConfig(**_base_kwargs(poll_interval_seconds=1.0))  # below the 5s floor


def test_disabled_market_excluded_from_enabled_markets():
    markets = (
        MarketConfig(market="BTC-USDT", timeframes=(Timeframe.H1,)),
        MarketConfig(market="ETH-USDT", timeframes=(Timeframe.H1,), enabled=False),
    )
    config = BotConfig(**_base_kwargs(markets=markets))
    assert [m.market for m in config.enabled_markets()] == ["BTC-USDT"]
