"""Research Lab CLI (task spec §"CLI"). Every command takes an
`experiments/*.yaml` config path — nothing is hardcoded in Python (task
spec §"Experiment Config"). Run via:

    python -m app.research.cli <command> [args...]

Commands: run-backtest, run-walk-forward, run-experiment, compare-experiments,
generate-report, analyze-forward-test, run-sensitivity, run-monte-carlo.

DB-backed commands (`run-experiment`, `compare-experiments`, `generate-report`)
need `--user-email` for an already-registered user (`POST /api/v1/auth/register`)
— the CLI does not create accounts. The lighter analysis commands
(`run-backtest`, `run-walk-forward`, `run-sensitivity`, `run-monte-carlo`,
`analyze-forward-test`) still read candles from the DB but don't persist an
`Experiment` row, so they need no user."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from decimal import Decimal

from sqlalchemy import select

from app.core.config import get_settings
from app.db import repository as market_repo
from app.db.base import make_engine, make_session_factory
from app.db.models import User
from app.research.bootstrap import run_bootstrap
from app.research.config import ExperimentConfig, ExperimentVariant, load_experiment_config
from app.research.drift import compare_backtest_to_forward, pull_real_forward_metrics
from app.research.execute import run_variant_backtest
from app.research.metrics_ext import compute_extended_metrics
from app.research.monte_carlo import run_monte_carlo
from app.research.ranking import DEFAULT_RANKING_CRITERIA, rank_experiments
from app.research.sensitivity import run_sensitivity
from app.research.walk_forward import run_walk_forward


def _print(obj) -> None:
    print(json.dumps(obj, indent=2, default=str))


async def _load_candles(config: ExperimentConfig):
    settings = get_settings()
    engine = make_engine(settings)
    session_factory = make_session_factory(engine, settings)
    async with session_factory() as session:
        candles = await market_repo.get_candles(
            session,
            exchange=config.exchange,
            symbol=config.market_universe[0],
            interval=config.timeframe.value,
            start=config.start,
            end=config.end,
        )
    await engine.dispose()
    return candles


def cmd_run_backtest(args: argparse.Namespace) -> None:
    loaded = load_experiment_config(args.config)
    config = loaded.config
    variant = ExperimentVariant(args.variant) if args.variant else config.variants[-1]
    candles = asyncio.run(_load_candles(config))
    if not candles:
        _print({"status": "no_data", "message": "no stored candles for the requested period"})
        return
    result = run_variant_backtest(config, variant, candles)
    metrics = compute_extended_metrics(
        equity_curve=result.equity_curve,
        trades=result.trades,
        initial_capital=config.initial_capital,
        total_fees=sum((t.fees for t in result.trades), Decimal(0)),
        total_slippage=sum((t.slippage for t in result.trades), Decimal(0)),
    )
    _print(
        {
            "variant": variant.value,
            "status": result.status,
            "final_capital": str(result.final_capital) if result.final_capital else None,
            "num_trades": len(result.trades),
            "metrics": _core_metrics_dict(metrics),
            "warnings": result.warnings,
        }
    )


def cmd_run_walk_forward(args: argparse.Namespace) -> None:
    loaded = load_experiment_config(args.config)
    config = loaded.config
    variant = ExperimentVariant(args.variant) if args.variant else config.variants[-1]
    candles = asyncio.run(_load_candles(config))
    wf = run_walk_forward(config, variant, candles)
    _print(
        {
            "variant": variant.value,
            "num_windows": len(wf.windows),
            "is_consistent": wf.is_consistent,
            "windows": [
                {
                    "index": w.window.index,
                    "test_start": w.window.test_start.isoformat(),
                    "test_end": w.window.test_end.isoformat(),
                    "num_trades": w.num_trades,
                    "total_return_pct": _dec_str(w.metrics.core.total_return_pct),
                }
                for w in wf.windows
            ],
        }
    )


def cmd_run_sensitivity(args: argparse.Namespace) -> None:
    loaded = load_experiment_config(args.config)
    config = loaded.config
    variant = ExperimentVariant(args.variant) if args.variant else config.variants[-1]
    candles = asyncio.run(_load_candles(config))
    result = run_sensitivity(config, variant, candles)
    _print(
        {
            "parameter": result.parameter,
            "high_overfitting_risk": result.high_overfitting_risk,
            "notes": result.notes,
            "points": [
                {
                    "value": p.parameter_value,
                    "total_return_pct": _dec_str(p.total_return_pct),
                    "sharpe_ratio": _dec_str(p.sharpe_ratio),
                    "num_trades": p.num_trades,
                }
                for p in result.points
            ],
        }
    )


def cmd_run_monte_carlo(args: argparse.Namespace) -> None:
    loaded = load_experiment_config(args.config)
    config = loaded.config
    variant = ExperimentVariant(args.variant) if args.variant else config.variants[-1]
    candles = asyncio.run(_load_candles(config))
    bt_result = run_variant_backtest(config, variant, candles)
    mc = run_monte_carlo(
        bt_result.trades,
        initial_capital=config.initial_capital,
        num_simulations=args.num_simulations or config.monte_carlo.num_simulations,
        seed=config.random_seed,
    )
    bs = run_bootstrap(bt_result.trades, seed=config.random_seed)
    _print(
        {
            "monte_carlo": {
                "num_simulations": mc.num_simulations,
                "max_drawdown_pct_p50": _dec_str(mc.max_drawdown_pct_p50),
                "max_drawdown_pct_p95": _dec_str(mc.max_drawdown_pct_p95),
                "risk_of_ruin_pct": _dec_str(mc.risk_of_ruin_pct),
                "warnings": mc.warnings,
            },
            "bootstrap": {
                "mean_return_ci": (
                    [bs.mean_return.ci_low, bs.mean_return.ci_high] if bs.mean_return else None
                ),
                "win_rate_ci": [bs.win_rate.ci_low, bs.win_rate.ci_high] if bs.win_rate else None,
                "warnings": bs.warnings,
            },
        }
    )


def cmd_analyze_forward_test(args: argparse.Namespace) -> None:
    loaded = load_experiment_config(args.config)
    config = loaded.config
    variant = ExperimentVariant(args.variant) if args.variant else config.variants[-1]
    candles = asyncio.run(_load_candles(config))

    bt_result = run_variant_backtest(config, variant, candles)
    bt_metrics = compute_extended_metrics(
        equity_curve=bt_result.equity_curve,
        trades=bt_result.trades,
        initial_capital=config.initial_capital,
    )
    wf = run_walk_forward(config, variant, candles) if config.walk_forward.enabled else None

    async def _resolve_real_forward() -> tuple:
        from app.core.config import get_settings

        settings = get_settings()
        engine = make_engine(settings)
        session_factory = make_session_factory(engine, settings)
        async with session_factory() as session:
            return await pull_real_forward_metrics(session, strategy_id=config.strategy.strategy_id)

    real_return_pct, forward_session_id = asyncio.run(_resolve_real_forward())
    drift = compare_backtest_to_forward(
        bt_metrics,
        wf,
        real_forward_return_pct=real_return_pct,
        forward_test_session_id=forward_session_id,
    )
    _print(
        {
            "is_proxy_forward_test": drift.is_proxy,
            "forward_test_session_id": (
                str(drift.forward_test_session_id) if drift.forward_test_session_id else None
            ),
            "note": (
                "real forward-test evidence used"
                if not drift.is_proxy
                else "no completed real ForwardTestSession found for this strategy — 'forward' "
                "here is the most recent walk-forward out-of-sample window, a documented proxy"
            ),
            "backtest_return_pct": _dec_str(bt_metrics.core.total_return_pct),
            "forward_return_pct": (
                _dec_str(real_return_pct)
                if real_return_pct is not None
                else (
                    _dec_str(drift.forward_proxy_metrics.core.total_return_pct)
                    if drift.forward_proxy_metrics
                    else None
                )
            ),
            "warnings": [
                {"category": w.category.value, "message": w.message} for w in drift.warnings
            ],
        }
    )


def cmd_run_experiment(args: argparse.Namespace) -> None:
    from app.research.runner import ResearchService

    loaded = load_experiment_config(args.config)
    config = loaded.config

    async def _run():
        settings = get_settings()
        engine = make_engine(settings)
        session_factory = make_session_factory(engine, settings)
        async with session_factory() as session:
            result = await session.execute(select(User).where(User.email == args.user_email))
            user = result.scalar_one_or_none()
            if user is None:
                await engine.dispose()
                raise SystemExit(
                    f"no such user {args.user_email!r} — register via "
                    "POST /api/v1/auth/register first"
                )
            outcome = await ResearchService().run_experiment(session, user, config)
        await engine.dispose()
        return outcome

    outcome = asyncio.run(_run())
    _print(
        {
            "experiment_id": config.experiment_id,
            "status": outcome.experiment.status,
            "executive_summary": outcome.report.executive_summary(),
            "num_warnings": len(outcome.warnings),
            "variants_run": [v.value for v in outcome.ablation.results],
        }
    )


def cmd_generate_report(args: argparse.Namespace) -> None:
    async def _run():
        settings = get_settings()
        engine = make_engine(settings)
        session_factory = make_session_factory(engine, settings)
        from app.db import research_repository as research_repo

        async with session_factory() as session:
            row = await research_repo.get_experiment_by_experiment_id(session, args.experiment_id)
            if row is None:
                raise SystemExit(f"no such experiment {args.experiment_id!r}")
            artifact = await research_repo.get_latest_artifact(session, row.id, "report_json")
        await engine.dispose()
        return artifact

    artifact = asyncio.run(_run())
    if artifact is None:
        raise SystemExit("no stored report_json artifact for this experiment")
    data = json.loads(artifact.content)
    if args.format == "json":
        output = json.dumps(data, indent=2)
    elif args.format == "csv":
        import csv
        import io

        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["experiment_id", "status", "executive_summary"])
        writer.writerow([args.experiment_id, data.get("status"), data.get("executive_summary")])
        output = buf.getvalue()
    else:
        output = (
            f"<html><body><h1>{data.get('configuration', {}).get('name', args.experiment_id)}</h1>"
            f"<p>{data.get('executive_summary', '')}</p></body></html>"
        )
    if args.output:
        with open(args.output, "w") as f:
            f.write(output)
        print(f"wrote {args.output}")
    else:
        print(output)


def cmd_compare_experiments(args: argparse.Namespace) -> None:
    async def _run():
        settings = get_settings()
        engine = make_engine(settings)
        session_factory = make_session_factory(engine, settings)
        from app.backtesting.metrics import PerformanceMetrics
        from app.db import research_repository as research_repo
        from app.research.metrics_ext import ExtendedMetrics

        entries = []
        async with session_factory() as session:
            for eid in args.experiment_ids:
                row = await research_repo.get_experiment_by_experiment_id(session, eid)
                if row is None:
                    continue
                runs = await research_repo.list_runs(session, row.id)
                if not runs:
                    continue
                metrics_rows = await research_repo.list_run_metrics(session, runs[-1].id)
                values = {m.name: m.value for m in metrics_rows if m.is_available}
                core = PerformanceMetrics(
                    total_return_pct=_to_dec(values.get("total_return_pct")),
                    sharpe_ratio=_to_dec(values.get("sharpe_ratio")),
                    sortino_ratio=_to_dec(values.get("sortino_ratio")),
                    max_drawdown_pct=_to_dec(values.get("max_drawdown_pct")),
                    profit_factor=_to_dec(values.get("profit_factor")),
                    num_trades=runs[-1].num_trades,
                )
                entries.append((row.experiment_id, row.name, ExtendedMetrics(core=core)))
        await engine.dispose()
        return entries

    entries = asyncio.run(_run())
    ranking = rank_experiments(entries, criteria=DEFAULT_RANKING_CRITERIA)
    _print(
        {
            "criteria": list(ranking.criteria),
            "ranking": [
                {"rank": e.rank, "experiment_id": e.experiment_id, "label": e.label}
                for e in ranking.ranked
            ],
        }
    )


def _core_metrics_dict(extended) -> dict:
    core = extended.core
    return {
        "total_return_pct": _dec_str(core.total_return_pct),
        "sharpe_ratio": _dec_str(core.sharpe_ratio),
        "sortino_ratio": _dec_str(core.sortino_ratio),
        "calmar_ratio": _dec_str(core.calmar_ratio),
        "max_drawdown_pct": _dec_str(core.max_drawdown_pct),
        "win_rate": _dec_str(core.win_rate),
        "profit_factor": _dec_str(core.profit_factor),
        "num_trades": core.num_trades,
    }


def _dec_str(value) -> str | None:
    return str(value) if value is not None else None


def _to_dec(value: float | None) -> Decimal | None:
    return Decimal(str(value)) if value is not None else None


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.research.cli", description="Research Lab CLI"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("run-backtest", help="Run one variant's backtest over an experiment config")
    p.add_argument("config")
    p.add_argument("--variant", default=None)
    p.set_defaults(func=cmd_run_backtest)

    p = sub.add_parser("run-walk-forward", help="Run walk-forward evaluation")
    p.add_argument("config")
    p.add_argument("--variant", default=None)
    p.set_defaults(func=cmd_run_walk_forward)

    p = sub.add_parser("run-sensitivity", help="Run parameter sensitivity sweep")
    p.add_argument("config")
    p.add_argument("--variant", default=None)
    p.set_defaults(func=cmd_run_sensitivity)

    p = sub.add_parser(
        "run-monte-carlo", help="Run Monte Carlo + bootstrap over a backtest's trades"
    )
    p.add_argument("config")
    p.add_argument("--variant", default=None)
    p.add_argument("--num-simulations", type=int, default=None)
    p.set_defaults(func=cmd_run_monte_carlo)

    p = sub.add_parser(
        "analyze-forward-test", help="Compare backtest vs. walk-forward-proxy forward test"
    )
    p.add_argument("config")
    p.add_argument("--variant", default=None)
    p.set_defaults(func=cmd_analyze_forward_test)

    p = sub.add_parser("run-experiment", help="Run and persist a full experiment (DB-backed)")
    p.add_argument("config")
    p.add_argument("--user-email", required=True)
    p.set_defaults(func=cmd_run_experiment)

    p = sub.add_parser("generate-report", help="Export a stored experiment's report")
    p.add_argument("experiment_id")
    p.add_argument("--format", choices=["json", "csv", "html"], default="json")
    p.add_argument("--output", default=None)
    p.set_defaults(func=cmd_generate_report)

    p = sub.add_parser("compare-experiments", help="Rank multiple already-run experiments")
    p.add_argument("experiment_ids", nargs="+")
    p.set_defaults(func=cmd_compare_experiments)

    return parser


def main(argv: list[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main(sys.argv[1:])
