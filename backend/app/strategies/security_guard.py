"""Structural boundary enforcement between the Strategy Engine and
execution/persistence/exchange access.

This module has no runtime behavior of its own beyond a static-analysis
helper. The actual guarantee is architectural:

  - `IStrategy` (app/strategies/base.py) exposes exactly one decision method,
    `generate_signal(context, features) -> Signal`. `StrategyContext` is
    built only from `MarketDataWindow`, `PositionState`, and `StrategyConfig`
    — there is no field carrying an exchange adapter, DB session/engine, or
    API credential anywhere on that object graph.
  - The Strategy Engine package (`app/strategies/`, plus `app/domain/`) does
    not import any execution, persistence, or network client module. This is
    verified by `assert_no_forbidden_imports`, used in
    `tests/security/test_no_live_execution.py` — the CRITICAL SAFETY TEST
    required by CLAUDE.md's task instructions.

If a future phase adds `app/exchanges/`, `app/execution/`, or
`app/repositories/`, this list stays authoritative: those modules must never
be imported from `app/strategies/` or `app/domain/`.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path

FORBIDDEN_MODULE_PREFIXES: tuple[str, ...] = (
    "app.exchanges",
    "app.execution",
    "app.repositories",
    "app.db",
    # No strategy code should perform network I/O or hold a DB driver either.
    "sqlalchemy",
    "asyncpg",
    "psycopg",
    "httpx",
    "requests",
    "aiohttp",
    "websockets",
)


@dataclass(frozen=True)
class ImportViolation:
    file: Path
    imported_module: str
    line: int

    def __str__(self) -> str:
        return f"{self.file}:{self.line}: forbidden import of {self.imported_module!r}"


def assert_no_forbidden_imports(package_dir: Path) -> list[ImportViolation]:
    """Statically scans every .py file under `package_dir` for imports of a
    forbidden module (or submodule). Returns the list of violations found
    (empty means the boundary holds)."""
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
                if _is_forbidden(name):
                    violations.append(ImportViolation(path, name, lineno))
    return violations


def _is_forbidden(module_name: str) -> bool:
    return any(
        module_name == prefix or module_name.startswith(prefix + ".")
        for prefix in FORBIDDEN_MODULE_PREFIXES
    )
