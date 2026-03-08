"""Tests for the context engine."""

from __future__ import annotations

import pytest

from lovelace.brain.context_engine import ContextEngine, CHARS_PER_TOKEN
from lovelace.brain.memory import MemoryManager
from lovelace.brain.soul import SoulManager


@pytest.mark.asyncio
async def test_assemble_includes_system_prompt(db):
    """Assembled context should start with system prompt."""
    soul = SoulManager(db)
    soul.ensure_defaults()
    memory = MemoryManager(db)
    engine = ContextEngine(soul, memory, db)

    messages = [{"role": "user", "content": "Hello"}]
    result = await engine.assemble("task-1", messages, "mistral-large-latest")

    assert result[0]["role"] == "system"
    assert "Lovelace" in result[0]["content"]
    assert result[1]["role"] == "user"
    assert result[1]["content"] == "Hello"


@pytest.mark.asyncio
async def test_assemble_includes_long_term_memory(db):
    """Assembled context should include long-term memory."""
    soul = SoulManager(db)
    soul.ensure_defaults()
    memory = MemoryManager(db)
    await memory.update_long_term("User likes Python and hates Java.")

    engine = ContextEngine(soul, memory, db)
    messages = [{"role": "user", "content": "Hello"}]
    result = await engine.assemble("task-1", messages, "mistral-large-latest")

    system_content = result[0]["content"]
    assert "Long-term Memory" in system_content
    assert "Python" in system_content


@pytest.mark.asyncio
async def test_token_estimation():
    """Token estimation should be roughly chars / 4."""
    engine = ContextEngine.__new__(ContextEngine)
    assert engine.estimate_tokens("a" * 100) == 25
    assert engine.estimate_tokens("") == 1  # minimum 1


@pytest.mark.asyncio
async def test_prune_when_over_threshold(db):
    """Messages should be pruned when exceeding 40% of model context."""
    soul = SoulManager(db)
    soul.ensure_defaults()
    memory = MemoryManager(db)
    engine = ContextEngine(soul, memory, db)

    # Create messages that exceed the threshold
    # mistral-small-latest has 32K limit, 40% = 12,800 tokens = ~51,200 chars
    big_content = "x" * 60_000  # ~15,000 tokens, well over threshold
    messages = [
        {"role": "user", "content": "Start"},
        {"role": "assistant", "content": big_content},
        {"role": "user", "content": "Continue"},
        {"role": "assistant", "content": "Recent response"},
    ]

    pruned = await engine.maybe_prune(messages, "mistral-small-latest", "system prompt")

    # Should have fewer messages than original
    assert len(pruned) < len(messages)
    # Should keep the most recent messages
    assert pruned[-1]["content"] == "Recent response"
    # Should have a summary message prepended
    assert "Context summary" in pruned[0]["content"]


@pytest.mark.asyncio
async def test_no_prune_when_under_threshold(db):
    """Messages should not be pruned when under 40% of model context."""
    soul = SoulManager(db)
    soul.ensure_defaults()
    memory = MemoryManager(db)
    engine = ContextEngine(soul, memory, db)

    messages = [
        {"role": "user", "content": "Hello"},
        {"role": "assistant", "content": "Hi there!"},
    ]

    pruned = await engine.maybe_prune(messages, "mistral-large-latest", "system")

    assert len(pruned) == len(messages)
    assert pruned == messages
