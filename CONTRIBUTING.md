# CONTRIBUTING.md — Contribution Guide

This project is developed under strict process discipline because it will eventually execute real financial trades. These rules apply to every contributor, human or AI.

---

## 1. Before You Start

1. Read `CLAUDE.md`, then `PROJECT_CONTEXT.md`, then `TASKS.md`.
2. Check `DECISIONS.md` — don't re-litigate a settled architectural decision without recording a new ADR that supersedes it.
3. Check `ROADMAP.md` for phase dependencies — don't start a phase whose dependencies aren't done (e.g., don't build Live Trading before the Risk Engine exists).
4. Understand the scope of what you were asked to do, and stay inside it. Don't refactor unrelated code, rename things "while you're in there," or restructure folders as a side effect.

## 2. Non-Negotiable Rules (from project charter)

- Never rewrite existing code unless necessary — analyse the existing repository before making changes.
- Never delete files unless instructed.
- Always preserve backwards compatibility.
- Never duplicate code — extract/reuse shared modules instead.
- Every feature ships with logging, tests, and documentation. No exceptions.
- No hardcoded secrets, ever, including in tests, docs examples, or scratch scripts — use placeholders like `<YOUR_API_KEY>`.
- No trade-execution shortcuts: nothing but the Execution Engine calls an exchange adapter's order-placement method, and it only accepts Risk-Engine-approved decisions (`ARCHITECTURE.md` §9–11).

## 3. Branching & Commits

- Run `pre-commit install` once after cloning (`.pre-commit-config.yaml` at repo root runs black/isort/ruff on `backend/` and eslint/prettier on `frontend/` on every commit).
- Work on a feature/task branch; don't commit directly to the main integration branch unless explicitly instructed.
- Commit messages: clear, descriptive, focused on *why* the change was made. Conventional-commit prefixes (`feat:`, `fix:`, `docs:`, `refactor:`, `test:`, `chore:`) are encouraged.
- Keep commits scoped — one logical change per commit where practical, rather than one giant end-of-task commit.
- Never force-push over shared history, amend published commits, or skip hooks (`--no-verify`) without explicit user instruction.

## 4. The Definition of Done

A task is not complete until all of the following are true:
1. Code implements exactly what was asked, respecting the architecture in `ARCHITECTURE.md`.
2. Tests exist and pass (`TESTING.md`) — unit at minimum, integration/E2E where the change warrants it.
3. The build/lint/type-check passes locally and in CI.
4. Structured logging is present for the new behavior (`CLAUDE.md` §4).
5. Documentation is updated in the same change: at minimum `CHANGELOG.md`, plus whichever of `PROJECT_CONTEXT.md`, `ARCHITECTURE.md`, `DATABASE.md`, `API_REFERENCE.md`, `RISK_ENGINE.md`, `SECURITY.md`, `TASKS.md` are affected.
6. The change is committed with a meaningful message.

## 5. Code Review Expectations

- Every change should be reviewable in isolation — clear diff, no unrelated churn.
- Reviewers (human or the `code-review` skill) check: correctness, architecture-layer boundaries respected (`ARCHITECTURE.md` §4), no exchange-specific leakage outside adapters, risk-path integrity untouched or correctly extended, tests present and meaningful (not tautological), docs updated.
- Anything touching `risk/`, `decision_pipeline/`, `execution/`, or exchange credential handling warrants extra scrutiny given the financial/security stakes.

## 6. Adding a New Exchange (Future Work Example)

Because this is the architecture's core extensibility promise, follow this pattern precisely:
1. Implement `IExchangeAdapter` fully in a new `exchanges/<exchange_name>/` package.
2. Translate all exchange-native payloads to the shared domain models — no new fields leak into shared models just for one exchange's convenience; if the shared model is genuinely insufficient, that's a `DECISIONS.md`-worthy design discussion first.
3. Register the adapter in the factory/registry.
4. Add exchange-specific configuration schema, following existing naming conventions (`<EXCHANGE_NAME>_*` env vars).
5. Add integration tests against that exchange's sandbox/testnet or recorded fixtures.
6. Update `ARCHITECTURE.md` §5, `API_REFERENCE.md`, and `CHANGELOG.md`. Zero changes should be needed in `strategies/`, `risk/`, `decision_pipeline/`, `execution/` core logic, or `backtesting/`.

## 7. Documentation Standards

- Root-level `.md` files are the source of truth — keep them accurate, not aspirational. If reality diverges from a doc, fix the doc in the same commit.
- Code comments: none by default; only when the *why* isn't obvious from the code itself (a non-obvious constraint, a workaround, a subtle invariant). Never restate what the code already says.
- Docstrings on public interfaces (especially `IExchangeAdapter`, `IStrategy`, `ForecastingService`, Risk Engine rules) should explain contract and invariants, not implementation.

## 8. Getting Help / Raising Issues

- Architectural ambiguity → propose an ADR in `DECISIONS.md` or ask before implementing.
- Security concerns → see `SECURITY.md` §11.
- Scope ambiguity → ask rather than guess, especially near anything touching real funds, credentials, or the Risk Engine.
