"""Tests for the event bus."""

from __future__ import annotations

import pytest

from lovelace.orchestrator.events import EventBus, Event


@pytest.mark.asyncio
async def test_event_subscribe_and_emit():
    """Handlers receive emitted events."""
    bus = EventBus()
    received = []

    async def handler(event: Event):
        received.append(event)

    bus.subscribe("test.event", handler)
    await bus.emit("test.event", {"key": "value"})

    assert len(received) == 1
    assert received[0].type == "test.event"
    assert received[0].payload == {"key": "value"}


@pytest.mark.asyncio
async def test_event_wildcard_matching():
    """Wildcard subscriptions (task.*) should match task.created etc."""
    bus = EventBus()
    received = []

    async def handler(event: Event):
        received.append(event.type)

    bus.subscribe("task.*", handler)
    await bus.emit("task.created", {})
    await bus.emit("task.completed", {})
    await bus.emit("other.event", {})

    assert "task.created" in received
    assert "task.completed" in received
    assert "other.event" not in received


@pytest.mark.asyncio
async def test_event_global_handler():
    """Global handlers receive all events."""
    bus = EventBus()
    received = []

    async def handler(event: Event):
        received.append(event.type)

    bus.subscribe_all(handler)
    await bus.emit("a", {})
    await bus.emit("b.c", {})

    assert len(received) == 2


@pytest.mark.asyncio
async def test_event_unsubscribe():
    """Unsubscribed handlers should not receive events."""
    bus = EventBus()
    received = []

    async def handler(event: Event):
        received.append(event)

    bus.subscribe("test", handler)
    await bus.emit("test", {})
    assert len(received) == 1

    bus.unsubscribe("test", handler)
    await bus.emit("test", {})
    assert len(received) == 1  # no new events


@pytest.mark.asyncio
async def test_event_handler_error_isolation():
    """One handler's error should not affect others."""
    bus = EventBus()
    received = []

    async def bad_handler(event: Event):
        raise ValueError("boom")

    async def good_handler(event: Event):
        received.append(event)

    bus.subscribe("test", bad_handler)
    bus.subscribe("test", good_handler)
    await bus.emit("test", {})

    # Good handler should still have received the event
    assert len(received) == 1
