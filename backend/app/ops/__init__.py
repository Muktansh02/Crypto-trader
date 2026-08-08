"""Production infrastructure & reliability (DECISIONS.md ADR-032).

Generic, reusable operational primitives — operational-state gate, DB-backed
heartbeat, supervised-restart watchdog, and an alerting abstraction — built
for the system that actually exists today (the FastAPI app, Demo Trading,
Risk Engine, AI Advisory, Forecasting) and ready to supervise a future
Decision Pipeline bot loop once one exists. See `docs/operations-runbook.md`.
"""
