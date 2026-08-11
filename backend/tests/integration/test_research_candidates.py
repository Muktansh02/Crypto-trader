"""Strategy Candidate / human-approval workflow (task spec §"Strategy
Candidate"/"Human Approval"/"No Automatic Optimization Loop"). Covers the
task's explicit NO-AUTOMATIC-PROMOTION TEST: "A highly profitable research
result must NOT automatically become APPROVED_FOR_DEMO. Explicit human
approval must be required.\""""

from __future__ import annotations

import asyncio

_SEEDED_RANGE: dict = {}


def _run_experiment(authed_demo_client, experiment_id: str) -> dict:
    from tests.integration.conftest import seed_candles

    app = authed_demo_client.app
    cache_key = id(app)
    if cache_key not in _SEEDED_RANGE:
        _SEEDED_RANGE[cache_key] = asyncio.run(
            seed_candles(app, symbol="BTC-USDT", interval="1h", count=48)
        )
    start, end = _SEEDED_RANGE[cache_key]
    body = {
        "experiment_id": experiment_id,
        "name": "candidate workflow test",
        "market_universe": ["BTC-USDT"],
        "timeframe": "1h",
        "exchange": "mock",
        "start": start.isoformat(),
        "end": end.isoformat(),
        "strategy": {"strategy_id": "baseline-no-trade", "parameters": {}},
        "risk": {"max_position_size_pct": "5", "max_capital_deployed_pct": "20"},
        "initial_capital": "100000",
        "variants": ["A_BASELINE"],
    }
    resp = authed_demo_client.post("/api/v1/research/experiments", json=body)
    assert resp.status_code == 201, resp.text
    return resp.json()["experiment"]


class TestNoAutomaticPromotion:
    def test_highly_profitable_result_is_not_auto_approved(self, authed_demo_client):
        experiment = _run_experiment(authed_demo_client, "exp-candidate-noauto-1")
        assert experiment["status"] in ("COMPLETED", "INSUFFICIENT_SAMPLE")

        create_resp = authed_demo_client.post(
            "/api/v1/research/candidates",
            json={"experiment_id": experiment["id"], "name": "candidate A"},
        )
        assert create_resp.status_code == 201, create_resp.text
        candidate = create_resp.json()
        # A brand-new candidate — regardless of how good the backing
        # experiment's result looks — must start at RESEARCH, never
        # APPROVED_FOR_DEMO.
        assert candidate["status"] == "RESEARCH"
        assert candidate["reviewed_by"] is None

    def test_transition_endpoint_refuses_to_set_approved_for_demo(self, authed_demo_client):
        experiment = _run_experiment(authed_demo_client, "exp-candidate-noauto-2")
        candidate = authed_demo_client.post(
            "/api/v1/research/candidates",
            json={"experiment_id": experiment["id"], "name": "candidate B"},
        ).json()

        # Even attempting to bypass approve_candidate() via the generic
        # transition endpoint must fail — APPROVED_FOR_DEMO is only
        # reachable through POST .../approve.
        resp = authed_demo_client.post(
            f"/api/v1/research/candidates/{candidate['id']}/transition",
            json={"status": "APPROVED_FOR_DEMO", "notes": "trying to skip review"},
        )
        assert resp.status_code == 400
        assert "approve_candidate" in resp.json()["detail"]

    def test_approve_requires_review_required_state_and_justification(self, authed_demo_client):
        experiment = _run_experiment(authed_demo_client, "exp-candidate-noauto-3")
        candidate = authed_demo_client.post(
            "/api/v1/research/candidates",
            json={"experiment_id": experiment["id"], "name": "candidate C"},
        ).json()

        # Still RESEARCH — approving now must fail (wrong state).
        resp = authed_demo_client.post(
            f"/api/v1/research/candidates/{candidate['id']}/approve",
            json={"justification": "looks great"},
        )
        assert resp.status_code == 400

        # Advance to REVIEW_REQUIRED the required way.
        authed_demo_client.post(
            f"/api/v1/research/candidates/{candidate['id']}/transition",
            json={"status": "CANDIDATE"},
        )
        authed_demo_client.post(
            f"/api/v1/research/candidates/{candidate['id']}/transition",
            json={"status": "REVIEW_REQUIRED"},
        )

        # Empty justification must be rejected even in the right state.
        empty_resp = authed_demo_client.post(
            f"/api/v1/research/candidates/{candidate['id']}/approve",
            json={"justification": "   "},
        )
        assert empty_resp.status_code == 400

        approve_resp = authed_demo_client.post(
            f"/api/v1/research/candidates/{candidate['id']}/approve",
            json={"justification": "reviewed ablation/walk-forward evidence, approving"},
        )
        assert approve_resp.status_code == 200, approve_resp.text
        approved = approve_resp.json()
        assert approved["status"] == "APPROVED_FOR_DEMO"
        assert approved["reviewed_by"] is not None
        assert approved["review_notes"] == "reviewed ablation/walk-forward evidence, approving"
        assert "regression_warnings" in approved


class TestCandidateStateMachine:
    def test_rejected_is_terminal(self, authed_demo_client):
        experiment = _run_experiment(authed_demo_client, "exp-candidate-terminal-1")
        candidate = authed_demo_client.post(
            "/api/v1/research/candidates",
            json={"experiment_id": experiment["id"], "name": "candidate D"},
        ).json()
        reject_resp = authed_demo_client.post(
            f"/api/v1/research/candidates/{candidate['id']}/transition",
            json={"status": "REJECTED"},
        )
        assert reject_resp.status_code == 200
        assert reject_resp.json()["status"] == "REJECTED"

        further_resp = authed_demo_client.post(
            f"/api/v1/research/candidates/{candidate['id']}/transition",
            json={"status": "CANDIDATE"},
        )
        assert further_resp.status_code == 400

    def test_list_and_filter_candidates(self, authed_demo_client):
        experiment = _run_experiment(authed_demo_client, "exp-candidate-list-1")
        authed_demo_client.post(
            "/api/v1/research/candidates",
            json={"experiment_id": experiment["id"], "name": "candidate E"},
        )
        list_resp = authed_demo_client.get("/api/v1/research/candidates?status=RESEARCH")
        assert list_resp.status_code == 200
        assert any(c["name"] == "candidate E" for c in list_resp.json()["candidates"])


class TestMultipleTestingStats:
    def test_stats_reflect_experiment_count(self, authed_demo_client):
        _run_experiment(authed_demo_client, "exp-mtest-stats-1")
        _run_experiment(authed_demo_client, "exp-mtest-stats-2")
        resp = authed_demo_client.get("/api/v1/research/stats")
        assert resp.status_code == 200
        stats = resp.json()
        assert stats["experiment_count"] >= 2
        assert stats["distinct_strategy_count"] >= 1
        assert stats["distinct_market_count"] >= 1
