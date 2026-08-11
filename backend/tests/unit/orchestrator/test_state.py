from __future__ import annotations

import pytest

from app.orchestrator.state import BotState, InvalidBotStateTransition, can_transition, transition


def test_stopped_to_running_requires_starting_first():
    assert can_transition(BotState.STOPPED, BotState.STARTING)
    assert not can_transition(BotState.STOPPED, BotState.RUNNING)


def test_running_can_reach_every_active_control_state():
    for target in (
        BotState.PAUSED,
        BotState.DEGRADED,
        BotState.HALTED,
        BotState.ERROR,
        BotState.SHUTTING_DOWN,
    ):
        assert can_transition(BotState.RUNNING, target)


def test_halted_requires_explicit_reset_via_stopped_or_shutting_down():
    assert can_transition(BotState.HALTED, BotState.STOPPED)
    assert can_transition(BotState.HALTED, BotState.SHUTTING_DOWN)
    assert not can_transition(BotState.HALTED, BotState.RUNNING)


def test_invalid_transition_raises():
    with pytest.raises(InvalidBotStateTransition):
        transition(BotState.STOPPED, BotState.PAUSED)


def test_valid_transition_returns_target():
    assert transition(BotState.STOPPED, BotState.STARTING) == BotState.STARTING
