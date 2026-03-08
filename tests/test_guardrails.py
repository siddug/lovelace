"""Tests for guardrails and circuit breaker."""

from __future__ import annotations

import time
import pytest

from lovelace.brain.guardrails import (
    Guardrails, GuardrailConfig, GuardrailVerdict, CircuitBreaker,
)
from lovelace.brain.agent_loop import Turn


def test_guardrails_rate_limit():
    """Should break when too many tool calls per minute."""
    config = GuardrailConfig(max_tool_calls_per_minute=5, max_consecutive_errors=3)
    gr = Guardrails(config)

    for _ in range(5):
        result = gr.record_tool_call()
    assert result in (GuardrailVerdict.PROCEED, GuardrailVerdict.WARN)

    # 6th call should break
    result = gr.record_tool_call()
    assert result == GuardrailVerdict.BREAK


def test_guardrails_warn_threshold():
    """Should warn at 80% of rate limit."""
    config = GuardrailConfig(max_tool_calls_per_minute=10, max_consecutive_errors=3)
    gr = Guardrails(config)

    # 8 calls = 80% of 10
    for _ in range(8):
        result = gr.record_tool_call()

    # At 80%+, should warn
    result = gr.record_tool_call()
    assert result == GuardrailVerdict.WARN


def test_guardrails_consecutive_errors():
    """Should break after N consecutive errors."""
    config = GuardrailConfig(max_tool_calls_per_minute=100, max_consecutive_errors=3)
    gr = Guardrails(config)

    assert gr.record_error() == GuardrailVerdict.PROCEED
    assert gr.record_error() == GuardrailVerdict.PROCEED
    assert gr.record_error() == GuardrailVerdict.BREAK


def test_guardrails_error_reset_on_success():
    """Success should reset the consecutive error counter."""
    config = GuardrailConfig(max_tool_calls_per_minute=100, max_consecutive_errors=3)
    gr = Guardrails(config)

    gr.record_error()
    gr.record_error()
    gr.record_success()
    # Counter reset, so two more errors shouldn't break
    assert gr.record_error() == GuardrailVerdict.PROCEED
    assert gr.record_error() == GuardrailVerdict.PROCEED


def test_guardrails_reset():
    """Reset should clear all counters."""
    config = GuardrailConfig(max_tool_calls_per_minute=5, max_consecutive_errors=3)
    gr = Guardrails(config)

    for _ in range(5):
        gr.record_tool_call()
    gr.record_error()
    gr.record_error()

    gr.reset()

    assert gr.record_tool_call() == GuardrailVerdict.PROCEED
    assert gr.record_error() == GuardrailVerdict.PROCEED


def test_circuit_breaker_repetitive_pattern():
    """Should detect when agent is stuck in a loop."""
    cb = CircuitBreaker(window_size=3)

    # 3 turns all calling the same tool
    turns = [
        Turn(turn_number=i, input_tokens=100, output_tokens=50,
             tool_calls=[{"name": "shell_exec"}], duration_ms=100)
        for i in range(3)
    ]

    assert cb.evaluate(turns) == GuardrailVerdict.BREAK


def test_circuit_breaker_no_pattern():
    """Should not trigger when tool patterns vary."""
    cb = CircuitBreaker(window_size=3)

    turns = [
        Turn(turn_number=1, input_tokens=100, output_tokens=50,
             tool_calls=[{"name": "shell_exec"}], duration_ms=100),
        Turn(turn_number=2, input_tokens=100, output_tokens=50,
             tool_calls=[{"name": "file_read"}], duration_ms=100),
        Turn(turn_number=3, input_tokens=100, output_tokens=50,
             tool_calls=[{"name": "shell_exec"}], duration_ms=100),
    ]

    assert cb.evaluate(turns) == GuardrailVerdict.PROCEED


def test_circuit_breaker_all_errors():
    """Should break when all recent turns had errors."""
    cb = CircuitBreaker(window_size=3)

    turns = [
        Turn(turn_number=i, input_tokens=100, output_tokens=50,
             tool_calls=[{"name": f"tool_{i}"}], duration_ms=100, error="fail")
        for i in range(3)
    ]

    assert cb.evaluate(turns) == GuardrailVerdict.BREAK


def test_circuit_breaker_not_enough_turns():
    """Should not trigger with fewer turns than window size."""
    cb = CircuitBreaker(window_size=5)

    turns = [
        Turn(turn_number=1, input_tokens=100, output_tokens=50,
             tool_calls=[{"name": "shell_exec"}], duration_ms=100),
    ]

    assert cb.evaluate(turns) == GuardrailVerdict.PROCEED
