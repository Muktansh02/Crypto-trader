"""Structural DEMO-ONLY boundary for `app/forward_testing/` — mirrors
`app/orchestrator/`'s own guard (`docs/autonomous-demo.md` §5 item 4)
rather than the stricter Strategy-Engine-style guard, since this package
legitimately needs `app.db`/SQLAlchemy (session persistence) and an
`ExchangeReadOnlyClient` (real-time market data) — the thing it must never
touch is a *live* execution/order-placement path.

Used by `tests/security/test_forward_testing_demo_only.py` — the task
spec's "LIVE SAFETY" search list (`LIVE_TRADING_ENABLED`, `withdraw`,
`withdrawal`, `transfer`, `wallet-send`, `live order`) plus the structural
import check below.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path

FORBIDDEN_MODULE_PREFIXES: tuple[str, ...] = (
    "app.execution.live_engine",
    "app.exchanges.coindcx",
)

FORBIDDEN_SUBSTRINGS_IN_MODULE_NAME: tuple[str, ...] = ("coindcx",)

# Text patterns that must never appear in this package's source at all —
# task spec "LIVE SAFETY" search list.
FORBIDDEN_TEXT_PATTERNS: tuple[str, ...] = (
    "withdraw",
    "withdrawal",
    "wallet-send",
    "wallet_send",
)


@dataclass(frozen=True)
class ImportViolation:
    file: Path
    imported_module: str
    line: int

    def __str__(self) -> str:
        return f"{self.file}:{self.line}: forbidden import of {self.imported_module!r}"


def assert_no_forbidden_imports(package_dir: Path) -> list[ImportViolation]:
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


def find_forbidden_text(package_dir: Path) -> list[tuple[Path, str]]:
    hits: list[tuple[Path, str]] = []
    for path in sorted(package_dir.rglob("*.py")):
        if path.name == "security_guard.py":
            continue  # this file legitimately spells out the forbidden patterns themselves
        text_lower = path.read_text().lower()
        for pattern in FORBIDDEN_TEXT_PATTERNS:
            if pattern in text_lower:
                hits.append((path, pattern))
    return hits


def _is_forbidden(module_name: str) -> bool:
    if any(
        module_name == prefix or module_name.startswith(prefix + ".")
        for prefix in FORBIDDEN_MODULE_PREFIXES
    ):
        return True
    return any(sub in module_name for sub in FORBIDDEN_SUBSTRINGS_IN_MODULE_NAME)
