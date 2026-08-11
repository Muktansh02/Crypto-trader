"""Strategy Candidate workflow (task spec §"Strategy Candidate"/"Human
Approval"/"Research -> Demo"/"No Automatic Optimization Loop").

The *only* permitted path from a research result to something that could
ever be used for demo trading is:

    Research result -> Candidate -> Human Review -> Explicit Approval ->
    Versioned demo configuration

Nothing in this module ever sets `status = APPROVED_FOR_DEMO` on its own —
`approve_candidate` is the single call site that can, and it always requires
an authenticated `User` (the reviewer) and a non-empty justification. This
module never starts/stops a `ForwardTestSession` or `TradingOrchestrator`
bot, places an order, or writes to any table this package doesn't already
own — see `tests/security/test_research_isolation.py`."""

from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.db import research_repository as research_repo
from app.db.models import StrategyCandidate, User
from app.research.warnings_engine import ResearchWarning, check_regression

# CANDIDATE.status state machine (task spec §"Experiment States" analogue
# for candidates). Keys: current status: allowed next statuses.
_ALLOWED_TRANSITIONS: dict[str, tuple[str, ...]] = {
    "RESEARCH": ("CANDIDATE", "REJECTED"),
    "CANDIDATE": ("REVIEW_REQUIRED", "REJECTED"),
    "REVIEW_REQUIRED": ("REJECTED", "APPROVED_FOR_DEMO"),
    "APPROVED_FOR_DEMO": ("DEPRECATED",),
    "REJECTED": (),
    "DEPRECATED": (),
}


class CandidateTransitionError(Exception):
    """Raised on an invalid state transition or a missing required field
    (e.g. approval without a reviewer/justification)."""


class CandidateNotFoundError(Exception):
    pass


async def _get_owned_candidate(
    session: AsyncSession, user: User, candidate_id: uuid.UUID
) -> StrategyCandidate:
    row = await research_repo.get_candidate(session, candidate_id)
    if row is None or row.user_id != user.id:
        raise CandidateNotFoundError(f"strategy candidate {candidate_id} not found")
    return row


async def create_candidate(
    session: AsyncSession, user: User, *, experiment_id: uuid.UUID, name: str
) -> StrategyCandidate:
    """Task spec §"Strategy Candidate": "represents a configuration that may
    be evaluated further. It must NOT automatically become active." Starts
    in `RESEARCH` — an experimenter marking a result worth tracking, not an
    approval of any kind."""
    experiment = await research_repo.get_experiment(session, experiment_id)
    if experiment is None or experiment.user_id != user.id:
        raise CandidateNotFoundError(f"experiment {experiment_id} not found")

    warnings = await research_repo.list_warnings(session, experiment.id)
    runs = await research_repo.list_runs(session, experiment.id)
    metrics_by_run: dict[str, dict] = {}
    for run in runs:
        rows = await research_repo.list_run_metrics(session, run.id)
        metrics_by_run[str(run.id)] = {m.name: m.value for m in rows if m.is_available}

    evidence_summary = {
        "experiment_status": experiment.status,
        "warnings": [
            {"category": w.category, "severity": w.severity, "message": w.message} for w in warnings
        ],
        "runs": [
            {"run_id": run_id, "metrics": metrics} for run_id, metrics in metrics_by_run.items()
        ],
    }

    row = await research_repo.create_candidate(
        session,
        experiment_id=experiment.id,
        user_id=user.id,
        name=name,
        config_snapshot=dict(experiment.config),
        evidence_summary=evidence_summary,
    )
    await session.commit()
    return row


async def transition_candidate(
    session: AsyncSession,
    user: User,
    *,
    candidate_id: uuid.UUID,
    new_status: str,
    notes: str = "",
) -> StrategyCandidate:
    """Non-approval transitions (task spec states `RESEARCH`/`CANDIDATE`/
    `REVIEW_REQUIRED`/`REJECTED`/`DEPRECATED`). `APPROVED_FOR_DEMO` is
    deliberately NOT reachable through this function — use
    `approve_candidate`, which enforces the extra requirements task spec
    §"Human Approval" describes."""
    if new_status == "APPROVED_FOR_DEMO":
        raise CandidateTransitionError(
            "APPROVED_FOR_DEMO must go through approve_candidate(), not transition_candidate()"
        )
    row = await _get_owned_candidate(session, user, candidate_id)
    allowed = _ALLOWED_TRANSITIONS.get(row.status, ())
    if new_status not in allowed:
        raise CandidateTransitionError(
            f"cannot transition candidate from {row.status} to {new_status} "
            f"(allowed: {allowed or 'none — terminal state'})"
        )
    await research_repo.transition_candidate(
        session, row, status=new_status, review_notes=notes or None
    )
    await session.commit()
    return row


async def approve_candidate(
    session: AsyncSession,
    user: User,
    *,
    candidate_id: uuid.UUID,
    justification: str,
) -> tuple[StrategyCandidate, list[ResearchWarning]]:
    """Task spec §"Human Approval": "A research result may be marked
    APPROVED_FOR_DEMO only after explicit human approval." `user` (the
    caller's authenticated identity, from the API layer's
    `Depends(get_current_user)`) is recorded as the reviewer — there is no
    code path that sets this status without one. A highly profitable result
    is never enough on its own: `justification` must be non-empty, and any
    REGRESSION finding against the strategy's previous approved version is
    computed and returned (never silently blocking, per task spec "Do not
    automatically reject" — the human reviewer sees it and can still
    approve)."""
    if not justification.strip():
        raise CandidateTransitionError(
            "approving a candidate for demo requires a non-empty justification"
        )
    row = await _get_owned_candidate(session, user, candidate_id)
    if row.status != "REVIEW_REQUIRED":
        raise CandidateTransitionError(
            f"candidate must be in REVIEW_REQUIRED to be approved (currently {row.status})"
        )

    experiment = await research_repo.get_experiment(session, row.experiment_id)
    regression_warnings: list[ResearchWarning] = []
    if experiment is not None and experiment.strategy_id:
        previous = await research_repo.latest_approved_candidate_for_strategy(
            session, strategy_id=experiment.strategy_id
        )
        if previous is not None and previous.id != row.id:
            candidate_return = _first_metric(row.evidence_summary, "total_return_pct")
            previous_return = _first_metric(previous.evidence_summary, "total_return_pct")
            regression_warnings = check_regression(
                candidate_return_pct=_as_decimal(candidate_return),
                previous_return_pct=_as_decimal(previous_return),
            )

    await research_repo.transition_candidate(
        session,
        row,
        status="APPROVED_FOR_DEMO",
        reviewed_by=user.id,
        review_notes=justification,
    )
    await session.commit()
    return row, regression_warnings


def _first_metric(evidence_summary: dict, name: str) -> float | None:
    for run in evidence_summary.get("runs", []):
        value = run.get("metrics", {}).get(name)
        if value is not None:
            return value
    return None


def _as_decimal(value: float | None):
    from decimal import Decimal

    return Decimal(str(value)) if value is not None else None
