"""Integration tests for the orchestrator with mock LLM."""

from __future__ import annotations

import json
import os
import tempfile
from unittest.mock import AsyncMock, MagicMock

import pytest

from lovelace.config import Config, SandboxConfig, LLMConfig, BudgetConfig, GuardrailConfig


def make_mock_response(content: str, tool_calls=None, prompt_tokens=100, completion_tokens=50):
    msg = MagicMock()
    msg.content = content
    msg.tool_calls = tool_calls or []
    choice = MagicMock()
    choice.message = msg
    usage = MagicMock()
    usage.prompt_tokens = prompt_tokens
    usage.completion_tokens = completion_tokens
    response = MagicMock()
    response.choices = [choice]
    response.usage = usage
    return response


def make_tool_call(tc_id, name, arguments):
    tc = MagicMock()
    tc.id = tc_id
    tc.function = MagicMock()
    tc.function.name = name
    tc.function.arguments = json.dumps(arguments)
    return tc


@pytest.mark.asyncio
async def test_full_orchestrator_flow():
    """End-to-end: create task, run agent loop (mocked), verify DB state."""
    from lovelace.orchestrator.main import Orchestrator

    # Setup temp DB and workspace
    tmp_dir = tempfile.mkdtemp()
    db_path = os.path.join(tmp_dir, "test.db")
    workspace = os.path.join(tmp_dir, "workspace")

    config = Config(
        database_url=f"sqlite+aiosqlite:///{db_path}",
        sandbox=SandboxConfig(type="local", workspace=workspace),
        llm=LLMConfig(api_key="test-key", model="test-model"),
        budget=BudgetConfig(max_tokens_per_loop=100_000, max_tokens_per_task=10_000_000),
        guardrails=GuardrailConfig(),
    )

    orchestrator = Orchestrator(config)
    await orchestrator.start()

    # Mock the LLM client to return tool calls then a final response
    tc = make_tool_call("tc-1", "shell_exec", {"command": "echo 'hello from sandbox'"})
    resp1 = make_mock_response("", tool_calls=[tc])
    resp2 = make_mock_response("I ran the command. It said: hello from sandbox")

    mock_client = MagicMock()
    mock_client.chat = MagicMock()
    mock_client.chat.complete_async = AsyncMock(side_effect=[resp1, resp2])
    orchestrator._agent_loop._client = mock_client

    # Create and run task
    task_id = await orchestrator.create_task("Test end-to-end", trigger="manual")
    result = await orchestrator.run_task(task_id, "Run echo hello from sandbox")

    # Verify result
    assert result.status == "completed"
    assert "hello from sandbox" in result.final_message

    # Verify DB state
    from lovelace.db.models import tasks, messages, traces, events, budget_usage
    from sqlalchemy import select, func

    # Task should be completed
    task_row = await orchestrator.db.fetch_one(
        select(tasks).where(tasks.c.id == task_id)
    )
    assert task_row["status"] == "completed"
    assert task_row["completed_at"] is not None

    # Messages should be saved (user + assistant)
    msg_rows = await orchestrator.db.fetch_all(
        select(messages).where(messages.c.task_id == task_id).order_by(messages.c.created_at)
    )
    assert len(msg_rows) == 2
    assert msg_rows[0]["role"] == "user"
    assert msg_rows[1]["role"] == "assistant"

    # Traces should be logged
    trace_rows = await orchestrator.db.fetch_all(
        select(traces).where(traces.c.task_id == task_id)
    )
    assert len(trace_rows) == 2  # two turns

    # Budget usage should be recorded
    budget_rows = await orchestrator.db.fetch_all(
        select(budget_usage).where(budget_usage.c.task_id == task_id)
    )
    assert len(budget_rows) == 1
    assert budget_rows[0]["tokens_used"] == 300  # 150 + 150

    # Events should be logged
    event_rows = await orchestrator.db.fetch_all(
        select(events).order_by(events.c.created_at)
    )
    event_types = [e["event_type"] for e in event_rows]
    assert "task.created" in event_types
    assert "task.completed" in event_types

    # Task tokens_used should be updated
    task_row = await orchestrator.db.fetch_one(
        select(tasks).where(tasks.c.id == task_id)
    )
    assert task_row["tokens_used"] == 300

    await orchestrator.stop()


@pytest.mark.asyncio
async def test_orchestrator_budget_exhaustion():
    """Task should pause when loop budget is exhausted."""
    from lovelace.orchestrator.main import Orchestrator

    tmp_dir = tempfile.mkdtemp()
    db_path = os.path.join(tmp_dir, "test.db")
    workspace = os.path.join(tmp_dir, "workspace")

    config = Config(
        database_url=f"sqlite+aiosqlite:///{db_path}",
        sandbox=SandboxConfig(type="local", workspace=workspace),
        llm=LLMConfig(api_key="test-key", model="test-model"),
        budget=BudgetConfig(max_tokens_per_loop=50, max_tokens_per_task=10_000_000),
        guardrails=GuardrailConfig(),
    )

    orchestrator = Orchestrator(config)
    await orchestrator.start()

    # Mock: response uses more tokens than budget
    mock_client = MagicMock()
    mock_client.chat = MagicMock()
    mock_client.chat.complete_async = AsyncMock(
        return_value=make_mock_response("Hi", prompt_tokens=40, completion_tokens=30)
    )
    orchestrator._agent_loop._client = mock_client

    task_id = await orchestrator.create_task("Budget test")
    result = await orchestrator.run_task(task_id, "Hello")

    assert result.status == "budget_exhausted"

    from lovelace.db.models import tasks
    from sqlalchemy import select

    task_row = await orchestrator.db.fetch_one(
        select(tasks).where(tasks.c.id == task_id)
    )
    assert task_row["status"] == "paused"

    await orchestrator.stop()


@pytest.mark.asyncio
async def test_orchestrator_soul_injection():
    """System prompt should include soul + rules content."""
    from lovelace.orchestrator.main import Orchestrator

    tmp_dir = tempfile.mkdtemp()
    db_path = os.path.join(tmp_dir, "test.db")
    workspace = os.path.join(tmp_dir, "workspace")

    config = Config(
        database_url=f"sqlite+aiosqlite:///{db_path}",
        sandbox=SandboxConfig(type="local", workspace=workspace),
        llm=LLMConfig(api_key="test-key", model="test-model"),
        budget=BudgetConfig(),
        guardrails=GuardrailConfig(),
    )

    orchestrator = Orchestrator(config)
    await orchestrator.start()

    # Capture what gets sent to the LLM
    captured_messages = []

    async def capture_call(**kwargs):
        captured_messages.append(kwargs.get("messages", []))
        return make_mock_response("OK")

    mock_client = MagicMock()
    mock_client.chat = MagicMock()
    mock_client.chat.complete_async = AsyncMock(side_effect=capture_call)
    orchestrator._agent_loop._client = mock_client

    task_id = await orchestrator.create_task("Soul test")
    await orchestrator.run_task(task_id, "Hello")

    # Check system prompt
    assert len(captured_messages) > 0
    system_msg = captured_messages[0][0]
    assert system_msg["role"] == "system"
    assert "Lovelace" in system_msg["content"]
    assert "Hard Constraints" in system_msg["content"]

    await orchestrator.stop()
