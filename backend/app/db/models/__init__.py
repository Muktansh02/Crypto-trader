"""SQLAlchemy ORM models, grouped by bounded context.

Every model module is imported here so that a single ``import app.db.models``
(or ``import app.db.base``) registers the full metadata — required for
Alembic autogenerate to see every table.
"""

from app.db.models.ai import AIAnalysis, ForecastResult
from app.db.models.analytics import PerformanceMetric, TestRun
from app.db.models.audit import AuditLog
from app.db.models.base import Base
from app.db.models.exchange import ApiCredential, ExchangeAccount
from app.db.models.identity import DashboardPreference, Role, User, UserRole
from app.db.models.journal import TradeJournalEntry
from app.db.models.market import Coin, Market
from app.db.models.market_data import Candle, OrderBookSnapshot
from app.db.models.notification import Notification
from app.db.models.portfolio import Portfolio, PortfolioAsset
from app.db.models.risk import RiskProfile, RiskRule
from app.db.models.session import ExecutionLog, TradingSession
from app.db.models.strategy import Strategy, StrategyParameter
from app.db.models.system import FeatureFlag, SystemSetting
from app.db.models.trading import Order, Position, Trade
from app.db.models.wallet import Wallet
from app.db.models.watchlist import Favorite, MarketAlert, Watchlist, WatchlistItem

__all__ = [
    "AIAnalysis",
    "ApiCredential",
    "AuditLog",
    "Base",
    "Candle",
    "Coin",
    "DashboardPreference",
    "ExchangeAccount",
    "ExecutionLog",
    "Favorite",
    "FeatureFlag",
    "ForecastResult",
    "Market",
    "MarketAlert",
    "Notification",
    "Order",
    "OrderBookSnapshot",
    "PerformanceMetric",
    "Portfolio",
    "PortfolioAsset",
    "Position",
    "RiskProfile",
    "RiskRule",
    "Role",
    "Strategy",
    "StrategyParameter",
    "SystemSetting",
    "TestRun",
    "Trade",
    "TradeJournalEntry",
    "TradingSession",
    "User",
    "UserRole",
    "Wallet",
    "Watchlist",
    "WatchlistItem",
]
