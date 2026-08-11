from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from enum import Enum


class GateStatus(str, Enum):
    PASS = "PASS"
    WATCH = "WATCH"
    FAIL = "FAIL"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"


@dataclass
class GateResult:
    """One gate's evaluation — every field is mandatory provenance (task
    spec "EVIDENCE PROVENANCE": "Every readiness evidence item must contain:
    source, source ID, timestamp, configuration/version, calculation
    method.")."""

    gate_id: str
    status: GateStatus
    source: str
    source_id: str
    calculation_method: str
    configuration_version: str | None = None
    detail: dict = field(default_factory=dict)
    evaluated_at: dt.datetime = field(default_factory=lambda: dt.datetime.now(dt.UTC))
