# Live Readiness

**This file did not exist anywhere in this repository before the session
that built the Research Lab / Strategy Validation work (external task label
"Phase 12"). The Readiness Engine itself (`backend/app/readiness/`) was
built in an earlier session (Forward Testing, `ROADMAP.md` Phase 11) whose
task brief assumed a `ReadinessEngine` and this document already existed —
see `DECISIONS.md` ADR-034 for that discrepancy. This file exists to close
the doc-naming gap with a short index rather than duplicating the
authoritative sections below.**

## Where the real design lives

- `docs/forward-testing.md` §"Readiness Engine" (or search that file for
  `readiness`) — the Readiness Engine's own design: 11 original gates
  (`forward_test`/`sample_size`/`risk_violations`/`operational_reliability`/
  `recovery`/`execution_reliability`/`model_health`/`drift`/
  `performance_stability`/`regime_coverage`/`cost`), each `PASS`/`WATCH`/
  `FAIL`/`INSUFFICIENT_EVIDENCE` with mandatory provenance (source, source
  ID, timestamp, configuration version, calculation method) — **never** a
  fabricated `PASS` when the underlying evidence doesn't exist.
- `docs/research-lab.md` §20 — the 12th gate, `research_validation`, added
  this session (Phase 12): reads completed Research Lab experiments for a
  forward-test session's strategy and reports whether they carry any
  `CRITICAL` research warning.
- `backend/app/readiness/gates.py` — every gate is a pure function over
  `ForwardTestEvidence` (`backend/app/readiness/evidence_provider.py`); read
  the docstrings directly for the exact PASS/WATCH/FAIL thresholds.
- `backend/app/readiness/engine.py::ReadinessEngine.evaluate()` — runs all
  12 gates and persists each result as an append-only `readiness_evidence`
  row (`DATABASE.md` §3.4).

## What "readiness" does *not* mean here

There is no automated Live-eligibility promotion-policy workflow anywhere in
this codebase. `ReadinessEngine.evaluate()` produces gate-by-gate evidence
for a human to read (via `GET /api/v1/forward-testing/sessions/{id}/readiness`
or the `/forward-testing/[id]` dashboard's Readiness tab) — nothing consumes
that evidence to automatically flag a strategy "Live-eligible," start a bot,
or approve a `StrategyCandidate`. The only path from research/forward-test
evidence toward demo use is the explicit human-approval workflow in
`docs/research-lab.md` §19 (`StrategyCandidate.status = APPROVED_FOR_DEMO`),
which itself does not read Readiness Engine output automatically either —
approval requires a human to have reviewed whatever evidence they consider
relevant, including but not limited to the readiness gates.

## Related documents

- `docs/forward-testing.md` — Readiness Engine's own design doc
  (authoritative), Forward Testing Runner.
- `docs/research-lab.md` §19–§20 — `StrategyCandidate` human-approval
  workflow, `research_validation` gate.
- `DECISIONS.md` ADR-034 (Readiness Engine built despite no prior
  `ReadinessEngine`/doc existing), ADR-038 (this session's reconciliation
  and the `research_validation` gate addition).
