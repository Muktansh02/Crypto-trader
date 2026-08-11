"""Top-level experiment orchestration (task spec §"Experiment Registry"/
§"CLI"/§"Reporting"). This is the one place that: loads already-ingested
candles, runs the data-quality gate, executes whatever the config enables
(ablation / walk-forward / sensitivity / Monte Carlo / bootstrap), collects
warnings, persists everything, and assembles the final report. Both the API
layer (`app/api/v1/research_routes.py`) and the CLI (`cli.py`) call this —
neither duplicates this logic.

The heavy synchronous compute (backtests, LLM replay calls) runs inside
`asyncio.to_thread` at the API boundary (mirrors `ForecastingService`'s own
pattern, `DECISIONS.md` ADR-029) so it never blocks the FastAPI event loop;
`ResearchService.run_experiment` is itself `async def` for that reason, but
everything it calls into (`_execute_synchronously`) is plain synchronous
Python."""

from __future__ import annotations

import asyncio
import json
import subprocess
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.db import repository as market_repo
from app.db import research_repository as research_repo
from app.db.models import Experiment, User
from app.research.ablation import AblationResult, run_ablation
from app.research.attribution import ComponentContribution, compute_component_attribution
from app.research.bootstrap import BootstrapResult, run_bootstrap
from app.research.config import ExperimentConfig, config_fingerprint
from app.research.data_quality import (
    DataQualityReport,
    build_data_quality_report,
    dataset_version_from_report,
)
from app.research.metrics_ext import ExtendedMetrics, compute_extended_metrics
from app.research.monte_carlo import MonteCarloResult, run_monte_carlo
from app.research.overfitting import TrainValTestResult, run_train_validation_test
from app.research.report import ExperimentReport
from app.research.sensitivity import SensitivityResult, run_sensitivity
from app.research.walk_forward import WalkForwardResult, run_walk_forward
from app.research.warnings_engine import (
    ResearchWarning,
    WarningCategory,
    WarningSeverity,
    collect_all_warnings,
)

logger = get_logger(__name__)


def _git_commit() -> str | None:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True, timeout=5, check=False
        )
        return out.stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


@dataclass
class ExperimentRunOutcome:
    experiment: Experiment
    report: ExperimentReport
    ablation: AblationResult
    attribution: list[ComponentContribution]
    walk_forward: WalkForwardResult | None
    sensitivity: SensitivityResult | None
    monte_carlo: MonteCarloResult | None
    bootstrap: BootstrapResult | None
    warnings: list[ResearchWarning]
    train_val_test: TrainValTestResult | None = None


class ExperimentSecurityError(Exception):
    """Raised when a config attempts something Experiment Security (task
    spec §"Experiment Security") forbids — see `config.py::ExperimentConfig`
    for the structural guarantees; this is the runtime backstop."""


def _assert_experiment_is_safe(config: ExperimentConfig) -> None:
    from app.core.config import get_settings

    settings = get_settings()
    if settings.live_trading_enabled:  # pragma: no cover - defensive, structurally impossible today
        raise ExperimentSecurityError("live trading must never be enabled for a research run")
    if config.risk.max_capital_deployed_pct > 100:
        raise ExperimentSecurityError("experiment config cannot authorize >100% capital deployment")


def _execute_synchronously(
    config: ExperimentConfig,
    candles: list,
    *,
    experiment_count_this_session: int,
) -> tuple[
    AblationResult,
    list[ComponentContribution],
    WalkForwardResult | None,
    SensitivityResult | None,
    MonteCarloResult | None,
    BootstrapResult | None,
    list[ResearchWarning],
    ExtendedMetrics,
    DataQualityReport,
    TrainValTestResult | None,
]:
    _assert_experiment_is_safe(config)

    data_quality = build_data_quality_report(
        candles,
        exchange=config.exchange,
        symbol=config.market_universe[0],
        interval=config.timeframe,
        requested_start=config.start,
        requested_end=config.end,
    )

    ablation = run_ablation(config, candles)
    attribution = compute_component_attribution(ablation)

    primary_variant = config.variants[-1]
    primary_result = ablation.get(primary_variant)
    primary_metrics = (
        primary_result.metrics
        if primary_result is not None
        else compute_extended_metrics(
            equity_curve=[], trades=[], initial_capital=config.initial_capital
        )
    )

    walk_forward = (
        run_walk_forward(config, primary_variant, candles) if config.walk_forward.enabled else None
    )
    sensitivity = (
        run_sensitivity(config, primary_variant, candles) if config.sensitivity.enabled else None
    )
    train_val_test = (
        run_train_validation_test(config, primary_variant, candles)
        if config.overfitting_check.enabled
        else None
    )

    # Reuse the primary variant's already-computed trades from the ablation
    # run above rather than re-running the same backtest a second time.
    raw_trades = primary_result.trades if primary_result is not None else []

    monte_carlo = (
        run_monte_carlo(
            raw_trades,
            initial_capital=config.initial_capital,
            num_simulations=config.monte_carlo.num_simulations,
            seed=config.random_seed,
        )
        if config.monte_carlo.enabled
        else None
    )
    bootstrap = (
        run_bootstrap(raw_trades, seed=config.random_seed) if config.monte_carlo.enabled else None
    )

    evaluation_days = (config.end - config.start).total_seconds() / 86400
    # Known limitation (documented, not silently assumed): `TradeJournalEntry`
    # doesn't carry a regime label from this pipeline today (DemoExecutionEngine
    # constructs trade-journal rows internally at fill/close time, independent
    # of the regime `app.strategies.regime.detect_regime` computed per bar), so
    # per-trade regime diversity cannot be measured yet — conservatively
    # reported as a single observed regime rather than fabricating a count.
    regimes_observed = 1

    warnings = collect_all_warnings(
        config=config,
        data_quality=data_quality,
        ablation=ablation,
        walk_forward=walk_forward,
        sensitivity=sensitivity,
        num_trades=len(raw_trades),
        evaluation_days=evaluation_days,
        regimes_observed=regimes_observed,
        parameter_count=len(config.strategy.parameters),
        experiment_count_this_session=experiment_count_this_session,
        train_val_test=train_val_test,
        attribution=attribution,
    )

    return (
        ablation,
        attribution,
        walk_forward,
        sensitivity,
        monte_carlo,
        bootstrap,
        warnings,
        primary_metrics,
        data_quality,
        train_val_test,
    )


class ResearchService:
    async def run_experiment(
        self, session: AsyncSession, user: User, config: ExperimentConfig
    ) -> ExperimentRunOutcome:
        _assert_experiment_is_safe(config)

        candles = await market_repo.get_candles(
            session,
            exchange=config.exchange,
            symbol=config.market_universe[0],
            interval=config.timeframe.value,
            start=config.start,
            end=config.end,
        )

        session_count = await research_repo.count_experiments(session, user.id) + 1

        (
            ablation,
            attribution,
            walk_forward,
            sensitivity,
            monte_carlo,
            bootstrap,
            warnings,
            primary_metrics,
            data_quality,
            train_val_test,
        ) = await asyncio.to_thread(
            _execute_synchronously, config, candles, experiment_count_this_session=session_count
        )

        dataset_info = dataset_version_from_report(data_quality)
        dataset_row = await research_repo.create_dataset_version(
            session,
            version=dataset_info.version,
            exchange=dataset_info.exchange,
            symbol=dataset_info.symbol,
            interval=dataset_info.interval,
            start_time=dataset_info.start,
            end_time=dataset_info.end,
            candle_count=dataset_info.candle_count,
            coverage_pct=dataset_info.coverage_pct,
            gap_count=dataset_info.gap_count,
            duplicate_count=dataset_info.duplicate_count,
            source=dataset_info.source,
            cleaning_method=dataset_info.cleaning_method,
            timezone=dataset_info.timezone,
        )
        await session.flush()

        git_commit = _git_commit()
        experiment_row = await research_repo.create_experiment(
            session,
            user_id=user.id,
            experiment_id=config.experiment_id,
            name=config.name,
            description=config.description,
            tags=list(config.tags),
            config=json.loads(config.model_dump_json()),
            config_fingerprint=config_fingerprint(config),
            dataset_version_id=dataset_row.id,
            git_commit=git_commit,
            software_version=config.software_version,
            strategy_id=config.strategy.strategy_id,
        )
        await session.flush()

        for variant, variant_result in ablation.results.items():
            run_row = await research_repo.create_run(
                session,
                experiment_id=experiment_row.id,
                run_type="ablation_variant",
                variant=variant.value,
            )
            await session.flush()
            await research_repo.finalize_run(
                session,
                run_row,
                status="completed",
                final_capital=variant_result.final_capital,
                num_trades=variant_result.num_trades,
            )
            await research_repo.record_metrics(
                session,
                run_row.id,
                {
                    "total_return_pct": (
                        _dec_to_float(variant_result.metrics.core.total_return_pct),
                        "%",
                    ),
                    "sharpe_ratio": (_dec_to_float(variant_result.metrics.core.sharpe_ratio), None),
                    "sortino_ratio": (
                        _dec_to_float(variant_result.metrics.core.sortino_ratio),
                        None,
                    ),
                    "calmar_ratio": (_dec_to_float(variant_result.metrics.core.calmar_ratio), None),
                    "max_drawdown_pct": (
                        _dec_to_float(variant_result.metrics.core.max_drawdown_pct),
                        "%",
                    ),
                    "win_rate": (_dec_to_float(variant_result.metrics.core.win_rate), "%"),
                    "profit_factor": (
                        _dec_to_float(variant_result.metrics.core.profit_factor),
                        None,
                    ),
                    "llm_cost_usd": (variant_result.llm_cost_usd, "USD"),
                },
            )

        status = "COMPLETED"
        if any(
            w.category is WarningCategory.INSUFFICIENT_SAMPLE
            and w.severity is WarningSeverity.CRITICAL
            for w in warnings
        ):
            status = "INSUFFICIENT_SAMPLE"
        await research_repo.finalize_experiment(session, experiment_row, status=status)
        await research_repo.record_warnings(session, experiment_row.id, None, warnings)

        report = ExperimentReport(
            config=config,
            data_quality=data_quality,
            primary_metrics=primary_metrics,
            ablation=ablation,
            attribution=attribution,
            walk_forward=walk_forward,
            sensitivity=sensitivity,
            monte_carlo=monte_carlo,
            warnings=warnings,
            git_commit=git_commit,
            status=status,
        )
        await research_repo.save_artifact(
            session,
            experiment_id=experiment_row.id,
            run_id=None,
            artifact_type="report_json",
            content=report.to_json(),
        )
        await session.commit()

        logger.info(
            "research_experiment_completed",
            experiment_id=config.experiment_id,
            status=status,
            variants=[v.value for v in ablation.results],
            num_warnings=len(warnings),
        )

        return ExperimentRunOutcome(
            experiment=experiment_row,
            report=report,
            ablation=ablation,
            attribution=attribution,
            walk_forward=walk_forward,
            sensitivity=sensitivity,
            monte_carlo=monte_carlo,
            bootstrap=bootstrap,
            warnings=warnings,
            train_val_test=train_val_test,
        )


def _dec_to_float(value) -> float | None:
    return float(value) if value is not None else None
