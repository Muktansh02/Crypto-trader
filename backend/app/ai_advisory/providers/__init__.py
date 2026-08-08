"""LLM provider adapters.

`LLMProvider` (see `base.py`) is the single interface the rest of
`app/ai_advisory` depends on. Concrete adapters (`OpenRouterProvider`,
`MockLLMProvider`) are swappable without touching evidence building, prompt
construction, validation, caching, budgeting, or the decision engine — per
the task's "Do NOT hard-code one provider throughout the codebase."
"""

from __future__ import annotations
