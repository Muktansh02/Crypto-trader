"""Repository layer — the only place outside `app.db` that imports SQLAlchemy
ORM models. Services depend on these interfaces, never on `app.db.models`
or a raw `AsyncSession` directly (CLAUDE.md §4).
"""

from app.repositories.ai import AIAnalysisRepository, ForecastResultRepository
from app.repositories.analytics import PerformanceMetricRepository, TestRunRepository
from app.repositories.audit import AuditLogRepository
from app.repositories.exchange import ApiCredentialRepository, ExchangeAccountRepository
from app.repositories.identity import (
    DashboardPreferenceRepository,
    RoleRepository,
    UserRepository,
    UserRoleRepository,
)
from app.repositories.journal import TradeJournalEntryRepository
from app.repositories.market import CoinRepository, MarketRepository
from app.repositories.market_data import CandleRepository, OrderBookSnapshotRepository
from app.repositories.notification import NotificationRepository
from app.repositories.portfolio import PortfolioAssetRepository, PortfolioRepository
from app.repositories.risk import RiskProfileRepository, RiskRuleRepository
from app.repositories.session import ExecutionLogRepository, TradingSessionRepository
from app.repositories.strategy import StrategyParameterRepository, StrategyRepository
from app.repositories.system import FeatureFlagRepository, SystemSettingRepository
from app.repositories.trading import OrderRepository, PositionRepository, TradeRepository
from app.repositories.wallet import WalletRepository
from app.repositories.watchlist import (
    FavoriteRepository,
    MarketAlertRepository,
    WatchlistItemRepository,
    WatchlistRepository,
)

__all__ = [
    "AIAnalysisRepository",
    "ApiCredentialRepository",
    "AuditLogRepository",
    "CandleRepository",
    "CoinRepository",
    "DashboardPreferenceRepository",
    "ExchangeAccountRepository",
    "ExecutionLogRepository",
    "FavoriteRepository",
    "FeatureFlagRepository",
    "ForecastResultRepository",
    "MarketAlertRepository",
    "MarketRepository",
    "NotificationRepository",
    "OrderBookSnapshotRepository",
    "OrderRepository",
    "PerformanceMetricRepository",
    "PortfolioAssetRepository",
    "PortfolioRepository",
    "PositionRepository",
    "RiskProfileRepository",
    "RiskRuleRepository",
    "RoleRepository",
    "StrategyParameterRepository",
    "StrategyRepository",
    "SystemSettingRepository",
    "TestRunRepository",
    "TradeJournalEntryRepository",
    "TradeRepository",
    "TradingSessionRepository",
    "UserRepository",
    "UserRoleRepository",
    "WalletRepository",
    "WatchlistItemRepository",
    "WatchlistRepository",
]
