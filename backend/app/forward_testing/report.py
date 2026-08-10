"""Forward-test report generation (task spec "FORWARD-TEST REPORT" /
"EXPORT"). JSON and CSV always available (no extra infrastructure needed);
a minimal, self-contained HTML report; PDF is explicitly out of scope —
this repo has no PDF-rendering infrastructure and the task spec only
requires PDF "if existing infrastructure supports it", which it doesn't
(verified: no PDF library anywhere in `backend/pyproject.toml`)."""

from __future__ import annotations

import csv
import html
import io
import json
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.db import demo_repository as demo_repo
from app.db import forward_test_repository as ft_repo
from app.db.models import ForwardTestSession


async def build_report_data(session: AsyncSession, *, session_row: ForwardTestSession) -> dict:
    decisions = await ft_repo.list_decisions(session, session_id=session_row.id, limit=5000)
    metrics = await ft_repo.latest_metrics_snapshots(session, session_id=session_row.id)
    reconciliation = await ft_repo.list_reconciliation_runs(
        session, session_id=session_row.id, limit=50
    )
    alerts = await ft_repo.list_alerts(session, session_id=session_row.id, limit=200)
    trades = await demo_repo.list_demo_trades(session, session_row.demo_account_id, limit=5000)
    readiness = await ft_repo.latest_readiness_evidence(
        session, subject_type="forward_test_session", subject_id=session_row.id
    )

    return {
        "summary": {
            "id": str(session_row.id),
            "name": session_row.name,
            "status": session_row.status,
            "start_time": _iso(session_row.start_time),
            "end_time": _iso(session_row.end_time),
            "drift_state": session_row.drift_state,
            "reconciliation_state": session_row.reconciliation_state,
        },
        "configuration": session_row.config_snapshot,
        "performance": [
            {
                "window": m.window,
                "scope_type": m.scope_type,
                "scope_value": m.scope_value,
                "sample_size": m.sample_size,
                "insufficient_sample": m.insufficient_sample,
                "metrics": m.metrics,
            }
            for m in metrics
        ],
        "risk": {"configuration_snapshot": session_row.risk_configuration_snapshot},
        "execution": {
            "trade_count": len(trades),
            "total_fees": str(sum((t.fees for t in trades), Decimal(0))),
        },
        "decisions": [
            {
                "decision_id": d.decision_id,
                "market": d.market,
                "strategy_id": d.strategy_id,
                "outcome": d.outcome,
                "reason": d.reason,
                "decision_at": _iso(d.decision_at),
            }
            for d in decisions
        ],
        "reconciliation": [
            {"status": r.status, "run_at": _iso(r.run_at), "mismatches": r.mismatches}
            for r in reconciliation
        ],
        "alerts": [
            {"severity": a.severity, "alert_type": a.alert_type, "message": a.message}
            for a in alerts
        ],
        "readiness_evidence": [
            {
                "gate_id": r.gate_id,
                "status": r.status,
                "source": r.source,
                "calculation_method": r.calculation_method,
            }
            for r in readiness
        ],
        "limitations": [
            "Forward-test results reflect a single, limited-duration run — no profitability "
            "or live-readiness claim should be inferred from this report alone.",
            "Metrics marked insufficient_sample=true are not statistically reliable.",
            "Readiness evidence for gates with no data returns INSUFFICIENT_EVIDENCE, "
            "never a fabricated PASS.",
        ],
    }


def to_json(data: dict) -> str:
    return json.dumps(data, indent=2, default=str)


def to_csv(data: dict) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["decision_id", "market", "strategy_id", "outcome", "reason", "decision_at"])
    for d in data["decisions"]:
        writer.writerow(
            [
                d["decision_id"],
                d["market"],
                d["strategy_id"],
                d["outcome"],
                d["reason"],
                d["decision_at"],
            ]
        )
    return buf.getvalue()


def to_html(data: dict) -> str:
    summary = data["summary"]
    rows = "".join(
        f"<tr><td>{html.escape(str(d['decision_at']))}</td><td>{html.escape(d['market'])}</td>"
        f"<td>{html.escape(d['strategy_id'])}</td><td>{html.escape(d['outcome'])}</td>"
        f"<td>{html.escape(d['reason'])}</td></tr>"
        for d in data["decisions"][:500]
    )
    limitations = "".join(f"<li>{html.escape(item)}</li>" for item in data["limitations"])
    title = html.escape(summary["name"])
    return f"""<!doctype html>
<html><head><meta charset="utf-8"><title>Forward Test Report — {title}</title></head>
<body>
<h1>Forward Test Report: {title}</h1>
<p>Status: {html.escape(summary['status'])} | Drift: {html.escape(summary['drift_state'])} |
Reconciliation: {html.escape(summary['reconciliation_state'])}</p>
<h2>Decisions ({len(data['decisions'])} total, showing up to 500)</h2>
<table border="1" cellpadding="4">
<tr><th>Decision At</th><th>Market</th><th>Strategy</th><th>Outcome</th><th>Reason</th></tr>
{rows}
</table>
<h2>Limitations</h2>
<ul>{limitations}</ul>
</body></html>"""


def _iso(value) -> str | None:
    return value.isoformat() if value is not None else None
