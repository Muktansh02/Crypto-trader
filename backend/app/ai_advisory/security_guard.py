"""Structural boundary enforcement for the AI Advisory / LLM layer.

Mirrors `app/strategies/security_guard.py`'s approach (static import scan +
object-graph inspection) but with a different forbidden list: unlike the
Strategy Engine, this package IS expected to perform network I/O (calling
the configured LLM provider) — `httpx` is not forbidden here. What remains
forbidden, structurally, is exactly what the task's "CRITICAL SECURITY
TESTS" require: this package must never be able to reach an exchange,
place/modify an order, touch persistence, or read credentials it wasn't
explicitly handed (and it is never handed exchange credentials — see
`evidence.py`'s `PortfolioEvidence`/`RiskContextEvidence`, which carry no
credential-shaped field).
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
    "sqlalchemy",
    "asyncpg",
    "psycopg",
)

#: Field-name substrings that must never appear anywhere on evidence/decision
#: object graphs — mirrors `app/strategies/security_guard.py`'s credential
#: blocklist so exchange secrets can never reach a prompt.
CREDENTIAL_KEYWORD_BLOCKLIST: tuple[str, ...] = (
    "api_key",
    "apikey",
    "api_secret",
    "secret",
    "token",
    "credential",
    "password",
    "private_key",
    "withdrawal",
)

#: Fields that legitimately contain "token" as an LLM cost-tracking count
#: (input/output/total tokens), not an auth/session token — excluded from
#: the blocklist by exact name rather than loosening the substring match.
_SAFE_TOKEN_COUNT_FIELDS: frozenset[str] = frozenset(
    {"input_tokens", "output_tokens", "total_tokens"}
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


def _is_forbidden(module_name: str) -> bool:
    return any(
        module_name == prefix or module_name.startswith(prefix + ".")
        for prefix in FORBIDDEN_MODULE_PREFIXES
    )


def find_credential_shaped_fields(model_cls: type) -> list[str]:
    """Inspects a Pydantic model's field names for anything credential-shaped.
    Used by `tests/security/test_ai_advisory_boundary.py` against every
    evidence/decision model to prove no exchange secret can ever reach a
    prompt through this package's own types."""
    fields = getattr(model_cls, "model_fields", None)
    if fields is None:
        return []
    hits = []
    for name in fields:
        if name in _SAFE_TOKEN_COUNT_FIELDS:
            continue
        lowered = name.lower()
        if any(bad in lowered for bad in CREDENTIAL_KEYWORD_BLOCKLIST):
            hits.append(name)
    return hits
