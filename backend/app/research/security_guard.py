"""Structural boundary enforcement for the Research Lab package.

Unlike the Strategy/Forecasting/AI-Advisory layers, the Research Lab
*legitimately* needs `app.db`/`sqlalchemy` (experiment persistence),
`app.execution`/`app.backtesting` (it drives the same simulated execution
engine backtests already use), and `app.risk`/`app.ai_advisory` (it exercises
the full Risk Engine and LLM Advisory layer in ablation studies). What it
must never do is reach a *live* exchange or credential — reused verbatim
from `app.strategies.security_guard`'s scanner, scoped to a narrower list.
"""

from __future__ import annotations

from pathlib import Path

from app.strategies.security_guard import ImportViolation

__all__ = [
    "ImportViolation",
    "FORBIDDEN_MODULE_PREFIXES",
    "assert_no_forbidden_imports_in_research",
]

FORBIDDEN_MODULE_PREFIXES: tuple[str, ...] = (
    "app.exchanges",
    "app.services.credential_vault",
    "app.services.account_sync_service",
    "app.execution.live_engine",
)


def assert_no_forbidden_imports_in_research(package_dir: Path) -> list[ImportViolation]:
    """Statically scans `package_dir` (normally `app/research/`) for an
    import of a forbidden module. Returns the list of violations (empty
    means the boundary holds). Deliberately reimplements the scan with this
    package's own (narrower) prefix list rather than reusing
    `app.strategies.security_guard.assert_no_forbidden_imports` directly,
    since that function hardcodes the *stricter* Strategy Engine list."""
    import ast

    violations: list[ImportViolation] = []
    for path in sorted(package_dir.rglob("*.py")):
        tree = ast.parse(path.read_text(), filename=str(path))
        for node in ast.walk(tree):
            names_and_lines: list[tuple[str, int]] = []
            if isinstance(node, ast.Import):
                names_and_lines.extend((alias.name, node.lineno) for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                names_and_lines.append((node.module, node.lineno))
            for name, lineno in names_and_lines:
                if any(
                    name == prefix or name.startswith(prefix + ".")
                    for prefix in FORBIDDEN_MODULE_PREFIXES
                ):
                    violations.append(ImportViolation(path, name, lineno))
    return violations
