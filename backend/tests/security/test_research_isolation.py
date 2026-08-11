"""CRITICAL SAFETY TEST (task spec): the Research Lab package
(`app/research/`) must never reach a live exchange, a stored credential, or
the disabled live-execution path — mirrors the pattern already established
for `app.strategies`/`app.forecasting`/`app.ai_advisory`/`app.risk`
(`tests/security/test_no_live_execution.py` et al.)."""

from __future__ import annotations

from pathlib import Path

from app.core.config import get_settings
from app.research.security_guard import assert_no_forbidden_imports_in_research

RESEARCH_PACKAGE_DIR = Path(__file__).resolve().parents[2] / "app" / "research"


def test_research_package_has_no_forbidden_imports():
    violations = assert_no_forbidden_imports_in_research(RESEARCH_PACKAGE_DIR)
    assert violations == [], "\n".join(str(v) for v in violations)


def test_live_trading_is_hard_clamped_false():
    # Defense in depth, same assertion every other layer's security suite
    # makes — the research lab has its own additional runtime check in
    # app/research/runner.py::_assert_experiment_is_safe.
    settings = get_settings()
    assert settings.live_trading_enabled is False


def test_candidate_endpoints_require_authentication(monkeypatch, tmp_path):
    """Task spec §"Security": "Research endpoints must be authenticated
    where required." — the candidate-approval endpoints control the only
    path to demo eligibility, so they must be unreachable without auth."""
    import uuid

    from cryptography.fernet import Fernet
    from fastapi.testclient import TestClient

    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{tmp_path}/test.db")
    monkeypatch.setenv("JWT_SECRET_KEY", "test-secret")
    monkeypatch.setenv("CREDENTIAL_VAULT_MASTER_KEY", Fernet.generate_key().decode())
    get_settings.cache_clear()

    from app.main import create_app

    app = create_app()
    with TestClient(app) as client:
        fake_id = str(uuid.uuid4())
        assert client.get("/api/v1/research/candidates").status_code == 401
        assert (
            client.post(
                "/api/v1/research/candidates", json={"experiment_id": fake_id, "name": "x"}
            ).status_code
            == 401
        )
        assert (
            client.post(
                f"/api/v1/research/candidates/{fake_id}/approve", json={"justification": "x"}
            ).status_code
            == 401
        )
        assert (
            client.post(
                f"/api/v1/research/candidates/{fake_id}/transition",
                json={"status": "CANDIDATE"},
            ).status_code
            == 401
        )
        assert client.get("/api/v1/research/stats").status_code == 401
    get_settings.cache_clear()


def test_experiment_config_cannot_authorize_over_100pct_capital():
    import datetime as dt

    import pytest
    from pydantic import ValidationError

    from app.research.config import ExperimentConfig, RiskSpec, StrategySpec

    with pytest.raises(ValidationError):
        ExperimentConfig(
            experiment_id="x",
            name="x",
            market_universe=("BTC-USDT",),
            timeframe="1h",
            start=dt.datetime(2025, 1, 1, tzinfo=dt.UTC),
            end=dt.datetime(2025, 2, 1, tzinfo=dt.UTC),
            strategy=StrategySpec(strategy_id="baseline-no-trade"),
            risk=RiskSpec(max_capital_deployed_pct="150"),
        )


def test_candidate_workflow_has_no_forbidden_imports():
    """Task spec §"No Automatic Optimization Loop"/"Safety Test": the
    Strategy Candidate workflow must never import the orchestrator, forward
    testing runner, or anything that could start a bot/session — it only
    ever reads/writes `strategy_candidates`/`experiments` rows."""
    import ast

    from app.research.security_guard import FORBIDDEN_MODULE_PREFIXES

    forbidden = FORBIDDEN_MODULE_PREFIXES + (
        "app.orchestrator",
        "app.forward_testing",
        "app.decision_pipeline",
    )
    path = RESEARCH_PACKAGE_DIR / "candidates.py"
    tree = ast.parse(path.read_text(), filename=str(path))
    violations = []
    for node in ast.walk(tree):
        names: list[str] = []
        if isinstance(node, ast.Import):
            names.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.append(node.module)
        for name in names:
            if any(name == p or name.startswith(p + ".") for p in forbidden):
                violations.append(name)
    assert violations == []


def test_no_automatic_promotion_path_exists_in_source():
    """Static proof, not just a behavioral one (task spec CRITICAL TEST
    "NO-AUTOMATIC-PROMOTION"): the only string literal assignment of
    `APPROVED_FOR_DEMO` as a `status=` keyword argument anywhere in
    `app/research/` is inside `approve_candidate`, which requires an
    authenticated `User` and a non-empty justification."""
    import ast

    approved_assignments: list[tuple[str, int]] = []
    for path in sorted(RESEARCH_PACKAGE_DIR.rglob("*.py")):
        tree = ast.parse(path.read_text(), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                for kw in node.keywords:
                    if (
                        kw.arg == "status"
                        and isinstance(kw.value, ast.Constant)
                        and kw.value.value == "APPROVED_FOR_DEMO"
                    ):
                        approved_assignments.append((str(path.name), node.lineno))
    assert approved_assignments == [("candidates.py", _approve_candidate_call_lineno())]


def _approve_candidate_call_lineno() -> int:
    import ast

    path = RESEARCH_PACKAGE_DIR / "candidates.py"
    tree = ast.parse(path.read_text(), filename=str(path))
    approve_fn = next(
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "approve_candidate"
    )
    for node in ast.walk(approve_fn):
        if isinstance(node, ast.Call):
            for kw in node.keywords:
                if (
                    kw.arg == "status"
                    and isinstance(kw.value, ast.Constant)
                    and kw.value.value == "APPROVED_FOR_DEMO"
                ):
                    return node.lineno
    raise AssertionError("approve_candidate() no longer sets status=APPROVED_FOR_DEMO")


def test_experiment_runner_rejects_live_trading_and_oversized_capital():
    import datetime as dt

    import pytest

    from app.research.config import ExperimentConfig, StrategySpec
    from app.research.runner import ExperimentSecurityError, _assert_experiment_is_safe

    config = ExperimentConfig(
        experiment_id="x",
        name="x",
        market_universe=("BTC-USDT",),
        timeframe="1h",
        start=dt.datetime(2025, 1, 1, tzinfo=dt.UTC),
        end=dt.datetime(2025, 2, 1, tzinfo=dt.UTC),
        strategy=StrategySpec(strategy_id="baseline-no-trade"),
    )
    # a safe config passes without raising
    _assert_experiment_is_safe(config)

    # `ExperimentConfig` itself is frozen, but nested `RiskSpec` is not —
    # mutate it in place to simulate a theoretically-tampered config
    # reaching the runtime backstop. The structural guarantee (no such
    # value can be set via normal construction) is covered by the test
    # above; this proves the runtime assertion also independently holds as
    # defense in depth.
    tampered = config.model_copy()
    tampered.risk.max_capital_deployed_pct = 999
    with pytest.raises(ExperimentSecurityError):
        _assert_experiment_is_safe(tampered)
