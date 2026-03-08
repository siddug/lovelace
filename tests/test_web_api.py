"""Tests for the REST API endpoints."""

from __future__ import annotations

import json
import os
import tempfile
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import AsyncClient, ASGITransport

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


@pytest.fixture
async def app_client():
    """Create a test client with a real orchestrator backed by temp DB."""
    from lovelace.orchestrator.main import Orchestrator
    from lovelace.web.app import create_app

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

    # Mock LLM client
    mock_client = MagicMock()
    mock_client.chat = MagicMock()
    mock_client.chat.complete_async = AsyncMock(
        return_value=make_mock_response("I completed the task.")
    )
    orchestrator._agent_loop._client = mock_client

    app = create_app(orchestrator=orchestrator)
    transport = ASGITransport(app=app)

    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client

    await orchestrator.stop()


@pytest.mark.asyncio
async def test_health_endpoint(app_client):
    resp = await app_client.get("/api/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"


@pytest.mark.asyncio
async def test_create_and_list_tasks(app_client):
    # Create task
    resp = await app_client.post("/api/tasks", json={"title": "Test task", "message": "Hello"})
    assert resp.status_code == 200
    task_id = resp.json()["task_id"]
    assert task_id

    # List tasks
    resp = await app_client.get("/api/tasks")
    assert resp.status_code == 200
    tasks = resp.json()
    assert any(t["id"] == task_id for t in tasks)


@pytest.mark.asyncio
async def test_get_task_detail(app_client):
    resp = await app_client.post("/api/tasks", json={"title": "Detail test"})
    task_id = resp.json()["task_id"]

    resp = await app_client.get(f"/api/tasks/{task_id}")
    assert resp.status_code == 200
    assert resp.json()["title"] == "Detail test"


@pytest.mark.asyncio
async def test_task_not_found(app_client):
    resp = await app_client.get("/api/tasks/nonexistent-id")
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_task_messages(app_client):
    resp = await app_client.post("/api/tasks", json={"title": "Msg test", "message": "Hello agent"})
    task_id = resp.json()["task_id"]

    # Add another message
    resp = await app_client.post(f"/api/tasks/{task_id}/messages", json={"content": "Follow up"})
    assert resp.status_code == 200

    # Get messages
    resp = await app_client.get(f"/api/tasks/{task_id}/messages")
    assert resp.status_code == 200
    msgs = resp.json()
    assert len(msgs) == 2


@pytest.mark.asyncio
async def test_run_task(app_client):
    resp = await app_client.post("/api/tasks", json={"title": "Run test"})
    task_id = resp.json()["task_id"]

    resp = await app_client.post(f"/api/tasks/{task_id}/run", json={"message": "Do something"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "completed"
    assert data["final_message"] == "I completed the task."


@pytest.mark.asyncio
async def test_long_term_memory_api(app_client):
    # Get (initially empty)
    resp = await app_client.get("/api/memory/long-term")
    assert resp.status_code == 200
    assert resp.json()["content"] == ""

    # Update
    resp = await app_client.put("/api/memory/long-term", json={"content": "Remember this."})
    assert resp.status_code == 200
    assert resp.json()["version"] == 1

    # Get again
    resp = await app_client.get("/api/memory/long-term")
    assert resp.json()["content"] == "Remember this."


@pytest.mark.asyncio
async def test_episodes_api(app_client):
    resp = await app_client.get("/api/memory/episodes")
    assert resp.status_code == 200
    assert resp.json() == []


@pytest.mark.asyncio
async def test_soul_api(app_client):
    resp = await app_client.get("/api/soul")
    assert resp.status_code == 200
    data = resp.json()
    assert "soul" in data
    assert "rules" in data
    assert "system_prompt" in data
    assert len(data["soul"]) > 0


@pytest.mark.asyncio
async def test_metrics_budget_api(app_client):
    resp = await app_client.get("/api/metrics/budget")
    assert resp.status_code == 200
    data = resp.json()
    assert "total_tokens_used" in data
    assert "total_loops" in data


@pytest.mark.asyncio
async def test_events_api(app_client):
    resp = await app_client.get("/api/events")
    assert resp.status_code == 200
    events = resp.json()
    # Orchestrator start event should be logged
    assert any(e["event_type"] == "orchestrator.started" for e in events)


@pytest.mark.asyncio
async def test_dashboard_page(app_client):
    resp = await app_client.get("/")
    assert resp.status_code == 200
    assert "Lovelace" in resp.text


@pytest.mark.asyncio
async def test_tasks_page(app_client):
    resp = await app_client.get("/tasks")
    assert resp.status_code == 200
    assert "Tasks" in resp.text


@pytest.mark.asyncio
async def test_filter_tasks_by_status(app_client):
    # Create tasks
    await app_client.post("/api/tasks", json={"title": "Task A"})
    resp = await app_client.post("/api/tasks", json={"title": "Task B"})
    task_id = resp.json()["task_id"]

    # Run one to completion
    await app_client.post(f"/api/tasks/{task_id}/run", json={"message": "Complete this"})

    # Filter by completed
    resp = await app_client.get("/api/tasks?status=completed")
    completed = resp.json()
    assert all(t["status"] == "completed" for t in completed)

    # Filter by pending
    resp = await app_client.get("/api/tasks?status=pending")
    pending = resp.json()
    assert all(t["status"] == "pending" for t in pending)
