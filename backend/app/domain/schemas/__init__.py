"""Pydantic domain schemas — validation, serialization, and type safety at
the API boundary (CLAUDE.md §4). One `*Create` (write-path validation) and
`*Read` (`from_attributes=True` ORM serialization) pair per entity, grouped
into modules mirroring `app.db.models`.
"""

from app.domain.schemas.ai import (
    AIAnalysisCreate,
    AIAnalysisRead,
    ForecastResultCreate,
    ForecastResultRead,
)
from app.domain.schemas.analytics import (
    PerformanceMetricCreate,
    PerformanceMetricRead,
    TestRunCreate,
    TestRunRead,
)
from app.domain.schemas.audit import AuditLogCreate, AuditLogRead
from app.domain.schemas.exchange import (
    ApiCredentialCreate,
    ApiCredentialRead,
    ExchangeAccountCreate,
    ExchangeAccountRead,
)
from app.domain.schemas.identity import (
    DashboardPreferenceCreate,
    DashboardPreferenceRead,
    RoleRead,
    UserCreate,
    UserRead,
)
from app.domain.schemas.journal import TradeJournalEntryCreate, TradeJournalEntryRead
from app.domain.schemas.market import CoinCreate, CoinRead, MarketCreate, MarketRead
from app.domain.schemas.market_data import (
    CandleCreate,
    CandleRead,
    OrderBookSnapshotCreate,
    OrderBookSnapshotRead,
)
from app.domain.schemas.notification import NotificationCreate, NotificationRead
from app.domain.schemas.portfolio import (
    PortfolioAssetCreate,
    PortfolioAssetRead,
    PortfolioCreate,
    PortfolioRead,
)
from app.domain.schemas.risk import RiskProfileCreate, RiskProfileRead, RiskRuleCreate, RiskRuleRead
from app.domain.schemas.session import (
    ExecutionLogCreate,
    ExecutionLogRead,
    TradingSessionCreate,
    TradingSessionRead,
)
from app.domain.schemas.strategy import (
    StrategyCreate,
    StrategyParameterCreate,
    StrategyParameterRead,
    StrategyRead,
)
from app.domain.schemas.system import (
    FeatureFlagCreate,
    FeatureFlagRead,
    SystemSettingCreate,
    SystemSettingRead,
)
from app.domain.schemas.trading import OrderCreate, OrderRead, PositionRead, TradeCreate, TradeRead
from app.domain.schemas.wallet import WalletCreate, WalletRead
from app.domain.schemas.watchlist import (
    FavoriteCreate,
    FavoriteRead,
    MarketAlertCreate,
    MarketAlertRead,
    WatchlistCreate,
    WatchlistItemCreate,
    WatchlistItemRead,
    WatchlistRead,
)

__all__ = [
    "AIAnalysisCreate",
    "AIAnalysisRead",
    "ApiCredentialCreate",
    "ApiCredentialRead",
    "AuditLogCreate",
    "AuditLogRead",
    "CandleCreate",
    "CandleRead",
    "CoinCreate",
    "CoinRead",
    "DashboardPreferenceCreate",
    "DashboardPreferenceRead",
    "ExchangeAccountCreate",
    "ExchangeAccountRead",
    "ExecutionLogCreate",
    "ExecutionLogRead",
    "FavoriteCreate",
    "FavoriteRead",
    "FeatureFlagCreate",
    "FeatureFlagRead",
    "ForecastResultCreate",
    "ForecastResultRead",
    "MarketAlertCreate",
    "MarketAlertRead",
    "MarketCreate",
    "MarketRead",
    "NotificationCreate",
    "NotificationRead",
    "OrderBookSnapshotCreate",
    "OrderBookSnapshotRead",
    "OrderCreate",
    "OrderRead",
    "PerformanceMetricCreate",
    "PerformanceMetricRead",
    "PortfolioAssetCreate",
    "PortfolioAssetRead",
    "PortfolioCreate",
    "PortfolioRead",
    "PositionRead",
    "RiskProfileCreate",
    "RiskProfileRead",
    "RiskRuleCreate",
    "RiskRuleRead",
    "RoleRead",
    "StrategyCreate",
    "StrategyParameterCreate",
    "StrategyParameterRead",
    "StrategyRead",
    "SystemSettingCreate",
    "SystemSettingRead",
    "TestRunCreate",
    "TestRunRead",
    "TradeCreate",
    "TradeJournalEntryCreate",
    "TradeJournalEntryRead",
    "TradeRead",
    "TradingSessionCreate",
    "TradingSessionRead",
    "UserCreate",
    "UserRead",
    "WalletCreate",
    "WalletRead",
    "WatchlistCreate",
    "WatchlistItemCreate",
    "WatchlistItemRead",
    "WatchlistRead",
]
