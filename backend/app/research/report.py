"""Experiment report generation (task spec §"Performance Report"/
§"Reporting"). Exports JSON/CSV/HTML — no PDF (task spec: "if project
infrastructure already supports PDF generation"; it doesn't, and adding a
PDF toolchain for this alone would be exactly the kind of unnecessary
dependency `CLAUDE.md` warns against).

Language discipline (task spec §"Do Not Use Misleading Language"): every
template string below uses "historical performance"/"simulated
performance"/"observed result" — never "predicts", "guaranteed",
"will make money", or similar. If you add a new section, keep that rule.
"""

from __future__ import annotations

import csv
import io
import json
from dataclasses import asdict, is_dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from app.research.ablation import AblationResult
from app.research.attribution import ComponentContribution
from app.research.config import ExperimentConfig
from app.research.data_quality import DataQualityReport
from app.research.metrics_ext import ExtendedMetrics
from app.research.monte_carlo import MonteCarloResult
from app.research.sensitivity import SensitivityResult
from app.research.walk_forward import WalkForwardResult
from app.research.warnings_engine import ResearchWarning

_FORBIDDEN_PHRASES = (
    "predicts the market",
    "guaranteed profit",
    "highest profitability",
    "safe profit",
    "will make money",
)


def _json_default(obj: Any) -> Any:
    if isinstance(obj, Decimal):
        return str(obj)
    if isinstance(obj, datetime):
        return obj.isoformat()
    if is_dataclass(obj) and not isinstance(obj, type):
        return asdict(obj)
    if hasattr(obj, "value"):  # Enum
        return obj.value
    return str(obj)


class ExperimentReport:
    """A fully-assembled report for one experiment — executive summary,
    dataset, configuration, methods/assumptions, results, risk, drawdown,
    regime/ablation/robustness/sensitivity/statistical sections, and
    limitations/conclusion (task spec §"Performance Report")."""

    def __init__(
        self,
        *,
        config: ExperimentConfig,
        data_quality: DataQualityReport,
        primary_metrics: ExtendedMetrics,
        ablation: AblationResult | None = None,
        attribution: list[ComponentContribution] | None = None,
        walk_forward: WalkForwardResult | None = None,
        sensitivity: SensitivityResult | None = None,
        monte_carlo: MonteCarloResult | None = None,
        warnings: list[ResearchWarning] | None = None,
        git_commit: str | None = None,
        status: str = "COMPLETED",
    ) -> None:
        self.config = config
        self.data_quality = data_quality
        self.primary_metrics = primary_metrics
        self.ablation = ablation
        self.attribution = attribution or []
        self.walk_forward = walk_forward
        self.sensitivity = sensitivity
        self.monte_carlo = monte_carlo
        self.warnings = warnings or []
        self.git_commit = git_commit
        self.status = status

    def executive_summary(self) -> str:
        core = self.primary_metrics.core
        ret = (
            f"{core.total_return_pct:.2f}%" if core.total_return_pct is not None else "unavailable"
        )
        sharpe = f"{core.sharpe_ratio:.3f}" if core.sharpe_ratio is not None else "unavailable"
        dd = f"{core.max_drawdown_pct:.2f}%" if core.max_drawdown_pct is not None else "unavailable"
        return (
            f"Experiment '{self.config.name}' ({self.config.experiment_id}) observed a simulated "
            f"total return of {ret} over {core.num_trades} trade(s) on "
            f"{', '.join(self.config.market_universe)} "
            f"({self.config.start.date()} → {self.config.end.date()}), historical Sharpe ratio "
            f"{sharpe}, historical maximum drawdown {dd}. This is an observed result over one "
            "specific historical window and simulated execution model — it is not a prediction "
            "or guarantee of future performance."
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "software_version": self.config.software_version,
            "git_commit": self.git_commit,
            "executive_summary": self.executive_summary(),
            "configuration": json.loads(self.config.model_dump_json()),
            "dataset": {
                "exchange": self.data_quality.exchange,
                "symbol": self.data_quality.symbol,
                "interval": self.data_quality.interval,
                "candle_count": self.data_quality.candle_count,
                "coverage_pct": str(self.data_quality.coverage_pct),
                "gap_count": len(self.data_quality.gaps),
                "duplicate_count": self.data_quality.duplicate_count,
                "notes": self.data_quality.notes,
            },
            "results": _to_jsonable(self.primary_metrics),
            "ablation": _to_jsonable(self.ablation) if self.ablation else None,
            "attribution": [_to_jsonable(a) for a in self.attribution],
            "walk_forward": _to_jsonable(self.walk_forward) if self.walk_forward else None,
            "sensitivity": _to_jsonable(self.sensitivity) if self.sensitivity else None,
            "monte_carlo": _to_jsonable(self.monte_carlo) if self.monte_carlo else None,
            "warnings": [
                {"category": w.category.value, "severity": w.severity.value, "message": w.message}
                for w in self.warnings
            ],
            "limitations": [
                "Simulated execution against historical OHLCV — real order-book depth was not "
                "recorded historically; liquidity is modeled via a documented synthetic-volume "
                "approximation (see ARCHITECTURE.md/ADR-017).",
                "Fee schedule is a documented placeholder, not a verified exchange rate (ADR-016).",
                "No delisted/inactive-market tracking exists — survivorship bias applies to every "
                "experiment on this platform, not only this one.",
                "Statistical tests (Monte Carlo, bootstrap) describe uncertainty in the observed "
                "historical sample; they are not a guarantee of future performance.",
            ],
            "conclusion": (
                "This report presents simulated, historical performance under the stated "
                "assumptions. It does not constitute a prediction of future returns."
            ),
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), default=_json_default, indent=2)

    def to_csv(self) -> str:
        """A flat summary row per variant (if ablation was run) or a single
        row for the primary result — CSV is a summary export, not a full
        dump of every nested structure (use JSON for that)."""
        buf = io.StringIO()
        fieldnames = [
            "experiment_id",
            "variant",
            "total_return_pct",
            "sharpe_ratio",
            "sortino_ratio",
            "calmar_ratio",
            "max_drawdown_pct",
            "win_rate",
            "profit_factor",
            "num_trades",
        ]
        writer = csv.DictWriter(buf, fieldnames=fieldnames)
        writer.writeheader()
        if self.ablation is not None:
            for variant, result in self.ablation.results.items():
                writer.writerow(
                    _metrics_csv_row(self.config.experiment_id, variant.value, result.metrics)
                )
        else:
            writer.writerow(
                _metrics_csv_row(self.config.experiment_id, "primary", self.primary_metrics)
            )
        return buf.getvalue()

    def to_html(self) -> str:
        warnings_html = "".join(
            f'<li class="warning-{w.severity.value.lower()}"><strong>{w.category.value}</strong>: {w.message}</li>'
            for w in self.warnings
        )
        core = self.primary_metrics.core
        return f"""<!doctype html>
<html><head><meta charset="utf-8"><title>Research Report — {self.config.name}</title>
<style>
body {{ font-family: -apple-system, sans-serif; max-width: 900px; margin: 2rem auto; color: #1a1a1a; }}
h1, h2 {{ border-bottom: 1px solid #ddd; padding-bottom: 0.3rem; }}
.warning-critical {{ color: #b00020; }}
.warning-warning {{ color: #9a6700; }}
.warning-info {{ color: #555; }}
table {{ border-collapse: collapse; width: 100%; }}
td, th {{ border: 1px solid #ddd; padding: 0.4rem 0.6rem; text-align: left; }}
.disclaimer {{ background: #fff8e1; padding: 1rem; border-left: 4px solid #f2a600; margin: 1rem 0; }}
</style></head>
<body>
<h1>Research Report: {self.config.name}</h1>
<p><em>{self.config.experiment_id} &middot; status: {self.status} &middot; software {self.config.software_version}</em></p>
<div class="disclaimer">This report presents simulated, historical backtest results under the stated
assumptions. It is not a prediction, forecast, or guarantee of future trading performance.</div>
<h2>Executive Summary</h2>
<p>{self.executive_summary()}</p>
<h2>Results</h2>
<table>
<tr><th>Metric</th><th>Value</th></tr>
<tr><td>Total return</td><td>{core.total_return_pct}</td></tr>
<tr><td>Sharpe ratio</td><td>{core.sharpe_ratio}</td></tr>
<tr><td>Sortino ratio</td><td>{core.sortino_ratio}</td></tr>
<tr><td>Calmar ratio</td><td>{core.calmar_ratio}</td></tr>
<tr><td>Max drawdown</td><td>{core.max_drawdown_pct}</td></tr>
<tr><td>Win rate</td><td>{core.win_rate}</td></tr>
<tr><td>Profit factor</td><td>{core.profit_factor}</td></tr>
<tr><td>Trades</td><td>{core.num_trades}</td></tr>
</table>
<h2>Warnings</h2>
<ul>{warnings_html or "<li>None.</li>"}</ul>
<h2>Limitations</h2>
<ul>{"".join(f"<li>{item}</li>" for item in self.to_dict()["limitations"])}</ul>
</body></html>"""


def _metrics_csv_row(experiment_id: str, variant: str, metrics: ExtendedMetrics) -> dict[str, Any]:
    core = metrics.core
    return {
        "experiment_id": experiment_id,
        "variant": variant,
        "total_return_pct": core.total_return_pct,
        "sharpe_ratio": core.sharpe_ratio,
        "sortino_ratio": core.sortino_ratio,
        "calmar_ratio": core.calmar_ratio,
        "max_drawdown_pct": core.max_drawdown_pct,
        "win_rate": core.win_rate,
        "profit_factor": core.profit_factor,
        "num_trades": core.num_trades,
    }


def _to_jsonable(obj: Any) -> Any:
    """Recursively converts dataclasses/enums/Decimals into JSON-safe
    structures — `dict[Enum, X]` (as `AblationResult.results` is) needs its
    keys stringified explicitly since `json.dumps` cannot key on an Enum by
    default in all cases used here."""
    if isinstance(obj, dict):
        return {
            (k.value if hasattr(k, "value") else str(k)): _to_jsonable(v) for k, v in obj.items()
        }
    if isinstance(obj, list | tuple):
        return [_to_jsonable(v) for v in obj]
    if isinstance(obj, Decimal):
        return str(obj)
    if isinstance(obj, datetime):
        return obj.isoformat()
    if is_dataclass(obj) and not isinstance(obj, type):
        return {k: _to_jsonable(v) for k, v in asdict(obj).items()}
    if hasattr(obj, "value") and hasattr(obj, "name"):  # Enum
        return obj.value
    return obj


def assert_no_misleading_language(text: str) -> None:
    """Regression guard (task spec §"Do Not Use Misleading Language") —
    used by tests, not called from the report-generation path itself
    (raising mid-report would be worse than never generating one)."""
    lowered = text.lower()
    for phrase in _FORBIDDEN_PHRASES:
        if phrase in lowered:
            raise ValueError(f"forbidden phrase found in report text: {phrase!r}")
