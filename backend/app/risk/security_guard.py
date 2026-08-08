"""Structural boundary enforcement for the Risk Engine (mirrors
`app/strategies/security_guard.py`; see docs/risk-engine.md Sec 11 /
SECURITY.md Sec 11b).

Three separate guarantees, each independently checked by
`tests/security/test_risk_bypass.py`:

  1. **No forbidden imports.** `app/risk/` never imports execution,
     persistence, or network modules -- it cannot place an order, write to a
     database, or reach the network, exactly like the Strategy Engine
     boundary. Reuses the same static scanner as the Strategy Engine so both
     boundaries are checked identically.
  2. **No credential-shaped fields.** `RiskDecisionContext` and
     `RiskConfiguration` are checked field-by-field against a
     credential-keyword blocklist -- an LLM/strategy/forecast source cannot
     smuggle an exchange credential through the Risk Engine's inputs.
  3. **Never increases risk.** `RiskDecision` cannot be constructed with
     `approved_* > requested_*` (see `app/domain/risk.py`) -- this is the
     Risk Engine's ABSOLUTE RULE, enforced on every construction, not just
     reviewed by convention.
"""

from __future__ import annotations

from pathlib import Path

from app.strategies.security_guard import ImportViolation, assert_no_forbidden_imports

CREDENTIAL_KEYWORDS: tuple[str, ...] = (
    "api_key",
    "apikey",
    "secret",
    "token",
    "credential",
    "password",
    "private_key",
)


def assert_no_forbidden_imports_in_risk_package(package_dir: Path) -> list[ImportViolation]:
    return assert_no_forbidden_imports(package_dir)


def find_credential_shaped_fields(model_cls: type) -> list[str]:
    """Returns field names on a Pydantic model or dataclass that look like
    they could carry a credential, so tests can assert the list is empty."""
    field_names: list[str] = []
    if hasattr(model_cls, "model_fields"):  # pydantic v2 BaseModel
        field_names = list(model_cls.model_fields.keys())
    elif hasattr(model_cls, "__dataclass_fields__"):
        field_names = list(model_cls.__dataclass_fields__.keys())
    else:
        raise TypeError(f"{model_cls} is neither a Pydantic model nor a dataclass")

    flagged = []
    for name in field_names:
        lowered = name.lower()
        if any(keyword in lowered for keyword in CREDENTIAL_KEYWORDS):
            flagged.append(name)
    return flagged
