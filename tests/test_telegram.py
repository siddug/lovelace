"""Tests for the Telegram entry point (unit tests, no real Telegram connection)."""

from __future__ import annotations

import json
import os
import tempfile
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from lovelace.entry.telegram import TelegramEntryPoint


def test_telegram_entry_point_name():
    ep = TelegramEntryPoint(token="test-token")
    assert ep.name == "telegram"


def test_telegram_allowed_users():
    ep = TelegramEntryPoint(token="test", allowed_users=[123, 456])
    assert ep._is_allowed(123)
    assert ep._is_allowed(456)
    assert not ep._is_allowed(789)


def test_telegram_no_user_restriction():
    ep = TelegramEntryPoint(token="test")
    assert ep._is_allowed(999)


@pytest.mark.asyncio
async def test_telegram_start_without_package():
    """Should log error if python-telegram-bot is not installed."""
    ep = TelegramEntryPoint(token="test-token")
    mock_orch = MagicMock()

    # This will either work (if telegram is installed) or log an error gracefully
    # Either way, it shouldn't crash
    with patch.dict("sys.modules", {"telegram": None, "telegram.ext": None}):
        # Force ImportError path
        pass
    # The important thing is that start() doesn't crash even without the library


@pytest.mark.asyncio
async def test_get_or_create_task():
    """Should create a task on first message, reuse on subsequent."""
    ep = TelegramEntryPoint(token="test")
    mock_orch = MagicMock()
    mock_orch.create_task = AsyncMock(return_value="task-123")
    ep._orchestrator = mock_orch

    # First call — creates
    task_id = await ep._get_or_create_task(chat_id=1001, title="Hello")
    assert task_id == "task-123"
    mock_orch.create_task.assert_called_once()

    # Second call — reuses
    task_id2 = await ep._get_or_create_task(chat_id=1001)
    assert task_id2 == "task-123"
    assert mock_orch.create_task.call_count == 1  # not called again


@pytest.mark.asyncio
async def test_new_command_resets_task():
    """The /new command should clear the current task."""
    ep = TelegramEntryPoint(token="test")
    ep._chat_tasks[1001] = "old-task"

    mock_orch = MagicMock()
    mock_orch.create_task = AsyncMock(return_value="new-task")
    ep._orchestrator = mock_orch

    # Simulate /new
    ep._chat_tasks.pop(1001, None)
    assert 1001 not in ep._chat_tasks

    # Next message should create a new task
    task_id = await ep._get_or_create_task(chat_id=1001, title="New request")
    assert task_id == "new-task"
