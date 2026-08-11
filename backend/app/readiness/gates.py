"""Gate definitions (task spec "READINESS GATES": forward test, sample
size, risk violations, operational reliability, recovery, execution
reliability, model health, drift, performance stability, regime coverage,
cost). Every gate is a pure function over `ForwardTestEvidence` — no gate
ever returns PASS when the evidence it needs doesn't exist; it returns
`INSUFFICIENT_EVIDENCE` instead (task spec "Do NOT default missing evidence
to PASS")."""

from __future__ import annotations

from app.forward_testing.models import EXECUTED_OUTCOMES
from app.readiness.evidence_provider import ForwardTestEvidence
from app.readiness.models import GateResult, GateStatus

_SOURCE = "forward_test_session"
_CONFIG_VERSION = "readiness-gates-v1"


def _result(
    gate_id: str, status: GateStatus, *, session_id, method: str, detail: dict
) -> GateResult:
    return GateResult(
        gate_id=gate_id,
        status=status,
        source=_SOURCE,
        source_id=str(session_id),
        calculation_method=method,
        configuration_version=_CONFIG_VERSION,
        detail=detail,
    )


def gate_forward_test(evidence: ForwardTestEvidence) -> GateResult:
    row = evidence.session
    has_run = row.start_time is not None
    if not has_run:
        return _result(
            "forward_test",
            GateStatus.INSUFFICIENT_EVIDENCE,
            session_id=row.id,
            method="session.start_time is null — session has never started",
            detail={},
        )
    status = GateStatus.PASS if len(evidence.decisions) > 0 else GateStatus.INSUFFICIENT_EVIDENCE
    return _result(
        "forward_test",
        status,
        session_id=row.id,
        method="PASS iff session has started and produced at least one decision record",
        detail={"start_time": str(row.start_time), "decision_count": len(evidence.decisions)},
    )


def gate_sample_size(evidence: ForwardTestEvidence, *, minimum_sample_size: int) -> GateResult:
    n = len(evidence.trades)
    if n == 0:
        status = GateStatus.INSUFFICIENT_EVIDENCE
    elif n < minimum_sample_size:
        status = GateStatus.WATCH
    else:
        status = GateStatus.PASS
    return _result(
        "sample_size",
        status,
        session_id=evidence.session.id,
        method=f"trade_count vs configured minimum_sample_size={minimum_sample_size}",
        detail={"trade_count": n, "minimum_sample_size": minimum_sample_size},
    )


def gate_risk_violations(evidence: ForwardTestEvidence) -> GateResult:
    if not evidence.decisions:
        return _result(
            "risk_violations",
            GateStatus.INSUFFICIENT_EVIDENCE,
            session_id=evidence.session.id,
            method="no decisions recorded yet",
            detail={},
        )
    reject_count = sum(1 for d in evidence.decisions if d.outcome == "RISK_REJECT")
    total = len(evidence.decisions)
    reject_rate = reject_count / total
    critical_reconciliations = sum(
        1 for r in evidence.reconciliation_runs if r.status == "CRITICAL"
    )
    if critical_reconciliations > 0 or evidence.session.reconciliation_state == "CRITICAL":
        status = GateStatus.FAIL
    elif reject_rate > 0.5:
        status = GateStatus.WATCH
    else:
        status = GateStatus.PASS
    return _result(
        "risk_violations",
        status,
        session_id=evidence.session.id,
        method=(
            "FAIL if any reconciliation run was CRITICAL; WATCH if risk-reject rate > 50%; "
            "else PASS"
        ),
        detail={
            "risk_reject_count": reject_count,
            "risk_reject_rate": reject_rate,
            "critical_reconciliations": critical_reconciliations,
        },
    )


def gate_operational_reliability(evidence: ForwardTestEvidence) -> GateResult:
    if not evidence.decisions:
        return _result(
            "operational_reliability",
            GateStatus.INSUFFICIENT_EVIDENCE,
            session_id=evidence.session.id,
            method="no decisions recorded yet",
            detail={},
        )
    total = len(evidence.decisions)
    stale_count = sum(1 for d in evidence.decisions if d.outcome == "STALE_MARKET_DATA")
    disconnect_events = sum(
        1 for e in evidence.market_data_events if e.event_type in ("DISCONNECT", "GAP")
    )
    stale_rate = stale_count / total
    if stale_rate > 0.25 or disconnect_events > 5:
        status = GateStatus.FAIL
    elif stale_rate > 0.05 or disconnect_events > 0:
        status = GateStatus.WATCH
    else:
        status = GateStatus.PASS
    return _result(
        "operational_reliability",
        status,
        session_id=evidence.session.id,
        method="based on stale-market-data rate and market-data gap/disconnect event count",
        detail={"stale_rate": stale_rate, "disconnect_events": disconnect_events},
    )


def gate_recovery(evidence: ForwardTestEvidence) -> GateResult:
    recovery_alerts = [a for a in evidence.alerts if a.alert_type == "session_recovered"]
    if not recovery_alerts:
        return _result(
            "recovery",
            GateStatus.INSUFFICIENT_EVIDENCE,
            session_id=evidence.session.id,
            method="no restart/recovery has occurred yet for this session",
            detail={},
        )
    critical_after_recovery = any(r.status == "CRITICAL" for r in evidence.reconciliation_runs)
    status = GateStatus.FAIL if critical_after_recovery else GateStatus.PASS
    return _result(
        "recovery",
        status,
        session_id=evidence.session.id,
        method="PASS if at least one recovery occurred and no CRITICAL reconciliation followed",
        detail={"recovery_count": len(recovery_alerts)},
    )


def gate_execution_reliability(evidence: ForwardTestEvidence) -> GateResult:
    executed = [d for d in evidence.decisions if d.outcome in {o.value for o in EXECUTED_OUTCOMES}]
    failed = [d for d in evidence.decisions if d.outcome == "EXECUTION_FAILED"]
    attempted = len(executed) + len(failed)
    if attempted == 0:
        return _result(
            "execution_reliability",
            GateStatus.INSUFFICIENT_EVIDENCE,
            session_id=evidence.session.id,
            method="no execution attempts recorded yet",
            detail={},
        )
    failure_rate = len(failed) / attempted
    if failure_rate > 0.10:
        status = GateStatus.FAIL
    elif failure_rate > 0.02:
        status = GateStatus.WATCH
    else:
        status = GateStatus.PASS
    return _result(
        "execution_reliability",
        status,
        session_id=evidence.session.id,
        method="execution failure rate = EXECUTION_FAILED / (EXECUTED + EXECUTION_FAILED)",
        detail={"attempted": attempted, "failed": len(failed), "failure_rate": failure_rate},
    )


def gate_model_health(evidence: ForwardTestEvidence) -> GateResult:
    row = evidence.session
    if not row.use_forecast and not row.use_ai_advisory:
        return _result(
            "model_health",
            GateStatus.INSUFFICIENT_EVIDENCE,
            session_id=row.id,
            method="forecast and AI advisory both disabled for this session — no model to assess",
            detail={},
        )
    _excluded = ("NO_TRADE", "STALE_MARKET_DATA")
    directional = [d for d in evidence.decisions if d.outcome not in _excluded]
    if not directional:
        return _result(
            "model_health",
            GateStatus.INSUFFICIENT_EVIDENCE,
            session_id=row.id,
            method="no directional decisions recorded yet",
            detail={},
        )
    forecast_present = sum(1 for d in directional if d.forecast_direction is not None)
    llm_present = sum(1 for d in directional if d.llm_stance is not None)
    forecast_rate = forecast_present / len(directional) if row.use_forecast else None
    llm_rate = llm_present / len(directional) if row.use_ai_advisory else None
    checks = [r for r in (forecast_rate, llm_rate) if r is not None]
    avg_rate = sum(checks) / len(checks) if checks else 0.0
    if avg_rate >= 0.8:
        status = GateStatus.PASS
    elif avg_rate >= 0.5:
        status = GateStatus.WATCH
    else:
        status = GateStatus.FAIL
    return _result(
        "model_health",
        status,
        session_id=row.id,
        method="share of directional decisions carrying a forecast/LLM opinion when enabled",
        detail={"forecast_rate": forecast_rate, "llm_rate": llm_rate},
    )


def gate_drift(evidence: ForwardTestEvidence) -> GateResult:
    mapping = {
        "NORMAL": GateStatus.PASS,
        "WATCH": GateStatus.WATCH,
        "DEGRADED": GateStatus.FAIL,
        "HALTED": GateStatus.FAIL,
    }
    status = mapping.get(evidence.session.drift_state, GateStatus.INSUFFICIENT_EVIDENCE)
    return _result(
        "drift",
        status,
        session_id=evidence.session.id,
        method="direct mapping from ForwardTestSession.drift_state",
        detail={"drift_state": evidence.session.drift_state},
    )


def gate_performance_stability(
    evidence: ForwardTestEvidence, *, minimum_sample_size: int
) -> GateResult:
    windows = {s.window: s for s in evidence.metrics_snapshots if s.scope_type == "session"}
    usable = {w: s for w, s in windows.items() if w != "all" and not s.insufficient_sample}
    if len(usable) < 2:
        return _result(
            "performance_stability",
            GateStatus.INSUFFICIENT_EVIDENCE,
            session_id=evidence.session.id,
            method="fewer than 2 rolling windows have sufficient sample size to compare",
            detail={"windows_available": list(windows.keys())},
        )
    win_rates: list[float] = [
        rate for s in usable.values() if (rate := s.metrics.get("win_rate")) is not None
    ]
    if len(win_rates) < 2:
        return _result(
            "performance_stability",
            GateStatus.INSUFFICIENT_EVIDENCE,
            session_id=evidence.session.id,
            method="fewer than 2 windows have a computable win_rate",
            detail={},
        )
    spread = max(win_rates) - min(win_rates)
    if spread <= 15.0:
        status = GateStatus.PASS
    elif spread <= 30.0:
        status = GateStatus.WATCH
    else:
        status = GateStatus.FAIL
    return _result(
        "performance_stability",
        status,
        session_id=evidence.session.id,
        method="win_rate spread (percentage points) across 24h/7d/30d rolling windows",
        detail={"win_rate_spread_pp": spread, "windows_compared": list(usable.keys())},
    )


def gate_regime_coverage(evidence: ForwardTestEvidence) -> GateResult:
    regime_snapshots = [s for s in evidence.metrics_snapshots if s.scope_type == "regime"]
    if not regime_snapshots:
        return _result(
            "regime_coverage",
            GateStatus.INSUFFICIENT_EVIDENCE,
            session_id=evidence.session.id,
            method="no regime-scoped decision data recorded yet",
            detail={},
        )
    regimes_seen = {s.scope_value for s in regime_snapshots}
    covered = regimes_seen - {"UNKNOWN"}
    status = GateStatus.PASS if len(covered) >= 2 else GateStatus.WATCH
    return _result(
        "regime_coverage",
        status,
        session_id=evidence.session.id,
        method="PASS iff decisions were observed under >=2 distinct known market regimes",
        detail={"regimes_seen": sorted(regimes_seen)},
    )


def gate_research_validation(evidence: ForwardTestEvidence) -> GateResult:
    """Task spec §"Readiness Integration": the Research Lab provides
    ablation/baseline/walk-forward/robustness evidence to this Readiness
    Engine. `INSUFFICIENT_EVIDENCE` when no completed experiment backs this
    session's strategy — never a fabricated PASS. `FAIL` when a backing
    experiment carries a CRITICAL research warning (overfitting, fragile
    parameter region, poor out-of-sample performance, ...); otherwise
    `PASS`. This gate is read-only research evidence — it cannot itself
    change any session/order/candidate state."""
    if not evidence.research_experiments:
        return _result(
            "research_validation",
            GateStatus.INSUFFICIENT_EVIDENCE,
            session_id=evidence.session.id,
            method="no completed Research Lab experiment found for this session's strategy_ids",
            detail={"strategy_ids": evidence.session.strategy_ids},
        )
    status = GateStatus.FAIL if evidence.research_critical_warning_count > 0 else GateStatus.PASS
    return _result(
        "research_validation",
        status,
        session_id=evidence.session.id,
        method=(
            "FAIL if any backing completed experiment carries a CRITICAL research warning "
            "(overfitting/fragile-parameter-region/poor-out-of-sample-performance/...); else PASS"
        ),
        detail={
            "backing_experiment_count": len(evidence.research_experiments),
            "critical_warning_count": evidence.research_critical_warning_count,
            "experiment_ids": [e.experiment_id for e in evidence.research_experiments],
        },
    )


def gate_cost(evidence: ForwardTestEvidence) -> GateResult:
    """No LLM cost/spend is currently persisted per session (`BudgetGuard`
    is in-process, per-`LLMIntelligenceEngine`-instance only — see
    docs/forward-testing.md §"Known Limitations") — always
    INSUFFICIENT_EVIDENCE rather than fabricating a cost figure this
    codebase doesn't actually track durably yet."""
    return _result(
        "cost",
        GateStatus.INSUFFICIENT_EVIDENCE,
        session_id=evidence.session.id,
        method=(
            "LLM cost is not yet persisted per forward-test session "
            "(in-process BudgetGuard only)"
        ),
        detail={},
    )


ALL_GATE_IDS: tuple[str, ...] = (
    "forward_test",
    "sample_size",
    "risk_violations",
    "operational_reliability",
    "recovery",
    "execution_reliability",
    "model_health",
    "drift",
    "performance_stability",
    "regime_coverage",
    "cost",
    "research_validation",
)
