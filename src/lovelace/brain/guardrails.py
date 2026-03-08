"""Guardrails and circuit breaker — prevents runaway agent loops."""

from __future__ import annotations

import logging
import time
from collections import deque
from dataclasses import dataclass, field
from enum import Enum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from lovelace.brain.agent_loop import Turn

logger = logging.getLogger(__name__)


class GuardrailVerdict(Enum):
    PROCEED = "proceed"
    WARN = "warn"
    BREAK = "break"


@dataclass
class GuardrailConfig:
    max_tool_calls_per_minute: int = 10
    max_consecutive_errors: int = 3


class Guardrails:
    """Rate limiting and error detection for the agent loop."""

    def __init__(self, config: GuardrailConfig):
        self._config = config
        self._tool_call_times: deque[float] = deque()
        self._consecutive_errors: int = 0

    def record_tool_call(self) -> GuardrailVerdict:
        """Record a tool call and check rate limit."""
        now = time.monotonic()
        self._tool_call_times.append(now)

        # Remove entries older than 60s
        cutoff = now - 60
        while self._tool_call_times and self._tool_call_times[0] < cutoff:
            self._tool_call_times.popleft()

        calls_in_window = len(self._tool_call_times)
        if calls_in_window > self._config.max_tool_calls_per_minute:
            logger.warning(
                f"Rate limit exceeded: {calls_in_window} tool calls in last 60s "
                f"(limit: {self._config.max_tool_calls_per_minute})"
            )
            return GuardrailVerdict.BREAK

        if calls_in_window > self._config.max_tool_calls_per_minute * 0.8:
            return GuardrailVerdict.WARN

        return GuardrailVerdict.PROCEED

    def record_error(self) -> GuardrailVerdict:
        """Record an error and check consecutive error threshold."""
        self._consecutive_errors += 1
        if self._consecutive_errors >= self._config.max_consecutive_errors:
            logger.warning(
                f"Circuit break: {self._consecutive_errors} consecutive errors"
            )
            return GuardrailVerdict.BREAK
        return GuardrailVerdict.PROCEED

    def record_success(self) -> None:
        """Reset consecutive error counter on success."""
        self._consecutive_errors = 0

    def reset(self) -> None:
        """Reset all counters."""
        self._tool_call_times.clear()
        self._consecutive_errors = 0


class CircuitBreaker:
    """Evaluates if the agent is stuck in a loop.

    Simple heuristic: if the last N turns have the same tool call pattern,
    the agent is likely stuck. A full implementation would use a smaller LLM.
    """

    def __init__(self, window_size: int = 5):
        self._window_size = window_size

    def evaluate(self, turns: list[Turn]) -> GuardrailVerdict:
        """Check if recent turns show a repetitive pattern."""
        if len(turns) < self._window_size:
            return GuardrailVerdict.PROCEED

        recent = turns[-self._window_size :]

        # Check if all recent turns call the same tool(s)
        tool_patterns = []
        for turn in recent:
            names = tuple(sorted(tc.get("name", "") for tc in turn.tool_calls))
            tool_patterns.append(names)

        # If all patterns are identical and non-empty, likely stuck
        if tool_patterns and all(p == tool_patterns[0] for p in tool_patterns):
            if tool_patterns[0]:  # has tool calls
                logger.warning(
                    f"Circuit breaker: repetitive pattern detected "
                    f"({tool_patterns[0]} repeated {self._window_size} times)"
                )
                return GuardrailVerdict.BREAK

        # Check if all recent turns had errors
        error_count = sum(1 for t in recent if t.error)
        if error_count == len(recent):
            logger.warning("Circuit breaker: all recent turns had errors")
            return GuardrailVerdict.BREAK

        return GuardrailVerdict.PROCEED
