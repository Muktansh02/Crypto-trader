"""Minimal Readiness Engine consuming real `ForwardTestSession` evidence.

Not part of the original codebase (verified — no `ReadinessEngine` exists
anywhere on any branch of this repo as of this session; see `DECISIONS.md`
for the ADR documenting this discrepancy from the task brief's assumption).
Built here specifically because Forward Testing's whole purpose is to
generate evidence for it — see docs/forward-testing.md §"Readiness
Integration".

Every gate either evaluates real, persisted evidence or returns
`INSUFFICIENT_EVIDENCE` — never a fabricated PASS (task spec "Do NOT
default missing evidence to PASS")."""
