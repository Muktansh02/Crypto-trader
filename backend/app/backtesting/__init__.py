"""Market Replay + Backtesting Foundation (repo ROADMAP.md Phase 7).

`replay.py` is the shared deterministic clock-driven engine: it replays a
single market's historical candles bar-by-bar, evaluating every open demo
order against each bar using the exact same `DemoExecutionEngine` used for
live demo trading (task spec CORE PRINCIPLE — one engine, multiple callers).
`runner.py` wraps it for unattended, fast-as-possible backtest runs;
`metrics.py` computes the standard performance-analytics suite from the
resulting equity curve + trade journal.
"""
