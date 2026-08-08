# LLM Model Selection

Status: **implemented default, revisit periodically.** This document records the research and rationale behind the default `FAST_MODEL`/`DEEP_MODEL` configured in `backend/app/ai_advisory/config.py`. Model catalogs and pricing change frequently — these defaults are configuration, not load-bearing logic, and are expected to be re-verified rather than trusted indefinitely. See `docs/llm-architecture.md` §7 for how the routing architecture uses these.

---

## 1. Provider

**OpenRouter** (`https://openrouter.ai`), an OpenAI-compatible API gateway aggregating many model providers behind one API surface and one API key. Chosen because:
- It lets `LLM_PROVIDER=openrouter` swap the underlying model without touching any code, satisfying the task's "do not hard-code one provider" requirement.
- It supports OpenAI-style structured outputs (`response_format: {"type": "json_schema", "json_schema": {..., "strict": true}}`), which `app/ai_advisory/providers/openrouter.py` relies on for the strict-schema requirement in `docs/llm-architecture.md` §4.
- Pay-per-token pricing with per-model rate cards, which fits the project's minimal-cost mandate better than a flat subscription.

The provider abstraction (`LLMProvider` protocol) makes adding a direct Anthropic or OpenAI adapter later a matter of one new file in `app/ai_advisory/providers/`, registered in `providers/factory.py` — no change to evidence building, prompting, validation, caching, or the decision engine.

## 2. Research method and date

Model availability and pricing were checked via web search on **2026-08-08** (this document's authoring date) against OpenRouter's own pricing/model pages and third-party OpenRouter pricing trackers, since this repository's training-data knowledge cutoff (January 2026) predates several model releases relevant here (e.g. the Claude 5 family, GPT-5.1). Prices found at research time (USD per 1M tokens, input/output):

| Model | Input | Output | Notes |
|---|---|---|---|
| `anthropic/claude-haiku-4.5` | $1.00 | $5.00 | Cheapest current-generation Anthropic model with strong structured-output reliability |
| `openai/gpt-5.1` | $1.25 | $10.00 | Comparable cost tier, alternative structured-output-capable model |
| `anthropic/claude-sonnet-5` | $2.00 | $10.00 | Mid-tier reasoning, still economical enough for periodic deep analysis |
| `anthropic/claude-opus-5` | ~$5.00 | ~$25.00 | Frontier reasoning tier — deliberately *not* selected as a default given the "must not need to be the largest available model" requirement |

(Also noted at research time: OpenRouter exposes several zero-cost `:free` model IDs, but these carry hard rate limits — 20 req/min, 200 req/day, per one tracker — that make them unsuitable as a default for a system with its own trigger-driven call pattern and no built-in coordination with an external free-tier quota. Not selected as a default; a future cost-vs-value experiment (`docs/llm-architecture.md` §16) could evaluate them for the `REALTIME_LIGHT` mode specifically.)

## 3. Selection criteria (from the task) and how each default scores

| Criterion | `FAST_MODEL` (`anthropic/claude-haiku-4.5`) | `DEEP_MODEL` (`anthropic/claude-sonnet-5`) |
|---|---|---|
| Reasoning quality | Good for evidence-evaluation-style tasks (not novel research) | Stronger multi-source synthesis, appropriate for `PERIODIC_DEEP`/`TRADE_SETUP` |
| Structured JSON reliability | Anthropic's current-generation models support OpenRouter's `json_schema`/`strict` structured outputs | Same family, same structured-output support |
| Latency | Low — sized for `REALTIME_LIGHT`'s frequent, cheap checks | Moderate — acceptable for less-frequent, higher-stakes calls |
| Cost | Cheapest current-generation option found (§2) | ~2x `FAST_MODEL` but still well under the frontier tier |
| Context window | Ample for the compact evidence packets this system sends (`docs/llm-architecture.md` §3 — no candle dumps) | Same |
| API availability | Available via OpenRouter at research time | Available via OpenRouter at research time |
| Model stability | Current-generation, actively served | Current-generation, actively served |
| Numerical/structured-evidence analysis | Adequate — the system pre-computes all indicators (`docs/strategy-engine.md`); the model only evaluates already-computed summaries, never raw series | Same, with more headroom for synthesizing multiple conflicting sources |
| Cost efficiency | Selected specifically as the frequent-call tier | Selected specifically as the infrequent-call tier |

## 4. Routing decision

`config.py::DEFAULT_MODE_ROLE` maps each `AnalysisMode` to a `ModelRole`:

| `AnalysisMode` | `ModelRole` | Rationale |
|---|---|---|
| `REALTIME_LIGHT` | `FAST` | Frequent, low-stakes — must stay cheap even with the trigger system's cooldown |
| `TRADE_SETUP` | `DEEP` | Triggered by a real strategy signal or conflict — worth the extra reasoning quality |
| `PERIODIC_DEEP` | `DEEP` | Explicitly a broader, less-frequent synthesis — infrequency budgets the extra cost |
| `POST_TRADE` | `FAST` | Research/explanatory, not decision-critical, and can run for every closed trade without ballooning cost |

Both model ids are plain configuration (`LLM_FAST_MODEL`/`LLM_DEEP_MODEL` env vars, see `config.py`) — nothing in `prompts.py`, `validator.py`, `engine.py`, or the API layer references a literal model name. Changing the default, or letting an operator override it per-deployment, requires no code change.

## 5. Cost table used for budget tracking

`app/ai_advisory/cost.py` keeps a small, explicit USD-per-1M-token table (the figures in §2) used to estimate spend for the budget guard and cost-tracking audit fields. An unrecognized/new model id falls back to a deliberately pessimistic default price rather than assuming it's cheap — an unknown model must never silently bypass the budget guard. **This table will drift from real pricing over time** — it is not fetched live from OpenRouter, since a network dependency in the cost-estimation hot path would itself be a reliability/cost risk. Revisit it whenever `docs/llm-model-selection.md` is next updated.

## 6. What was deliberately not chosen as default, and why

- **The largest/frontier model as a single default for everything** — directly contradicted by the task ("The model must NOT need to be the largest available model") and by the project's minimal-cost mandate.
- **A single model for all four analysis modes** — would either overpay for `REALTIME_LIGHT`'s frequent calls or underpower `TRADE_SETUP`/`PERIODIC_DEEP`'s synthesis needs; the two-tier routing exists specifically to avoid this tradeoff.
- **OpenRouter's free-tier models as the default** — rate limits too restrictive for a system that may need to serve multiple markets' trigger-driven calls reliably; flagged in §2 as a possible future experiment, not ruled out permanently.

## 7. Revisiting this document

Because model catalogs and pricing change faster than this codebase's release cadence, whoever next touches `app/ai_advisory/config.py`'s defaults should: re-run the same research method (§2) with the current date, update the table in §2, and record what changed and why in a new dated note here rather than silently editing history.
