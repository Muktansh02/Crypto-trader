"""Structural boundary enforcement between the Forecasting layer and
execution/exchange-credential access.

Mirrors `app.strategies.security_guard`'s pattern (see its docstring for
the general rationale). The Forecasting layer's guarantee is:

  - `ForecastModel` (interface.py) exposes no method that places an order,
    modifies a balance, or reads exchange credentials — its only output is
    a `Forecast`, an inert Pydantic model with no side-effecting method.
  - `app/forecasting/` does not import `app.exchanges`, `app.execution`, or
    `app.services.credential_vault` anywhere. Verified statically by
    `assert_no_forbidden_imports`, used in
    `tests/security/test_forecasting_isolation.py` — the CRITICAL SAFETY
    TEST required by the task instructions ("Forecast model CANNOT place
    orders / access exchange credentials / modify balances / bypass the
    strategy layer / enable live trading").

`app.db`/`sqlalchemy` are deliberately NOT forbidden here (unlike the
Strategy Engine's stricter guard) — the forecasting layer legitimately
persists `Forecast` records (`storage.py`) for reproducibility/evaluation.
Persisting a forecast is not executing a trade.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path

FORBIDDEN_MODULE_PREFIXES: tuple[str, ...] = (
    "app.exchanges",
    "app.execution",
    "app.services.credential_vault",
    "app.services.account_sync_service",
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
