"""Tests for self-serve tools (skill install, pip install, self update, health report)."""

from __future__ import annotations

import json
import os
import tempfile
from unittest.mock import AsyncMock, MagicMock

import pytest

from lovelace.config import Config, SandboxConfig, LLMConfig, BudgetConfig, GuardrailConfig


@pytest.fixture
async def orchestrator():
    """Create a test orchestrator."""
    from lovelace.orchestrator.main import Orchestrator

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

    orch = Orchestrator(config)

    # Override skills dir to temp
    from pathlib import Path
    from lovelace.brain.skills import SkillManager
    orch.skill_manager = SkillManager(skills_dir=Path(tempfile.mkdtemp()) / "skills")

    await orch.start()

    # Mock LLM
    mock_client = MagicMock()
    mock_client.chat = MagicMock()

    msg = MagicMock()
    msg.content = "Done."
    msg.tool_calls = []
    choice = MagicMock()
    choice.message = msg
    usage = MagicMock()
    usage.prompt_tokens = 50
    usage.completion_tokens = 50
    response = MagicMock()
    response.choices = [choice]
    response.usage = usage

    mock_client.chat.complete_async = AsyncMock(return_value=response)
    orch._agent_loop._client = mock_client

    yield orch
    await orch.stop()


@pytest.mark.asyncio
async def test_skill_install_tool(orchestrator):
    """Agent can install a skill that registers a tool."""
    tool = orchestrator._tools.get("skill_install")
    assert tool is not None

    code = '''
from lovelace.tools.registry import Tool, ToolParameter

async def hello(name: str = "world") -> str:
    return f"Hello, {name}!"

def register(registry):
    registry.register(Tool(
        name="hello",
        description="Say hello",
        parameters=[ToolParameter(name="name", type="string", description="Name", required=False)],
        execute=hello,
    ))
'''
    result = await tool.execute(name="greeting", code=code)
    data = json.loads(result)
    assert data["status"] == "installed"
    assert data["tools_registered"] >= 1

    # The hello tool should now be available
    hello_tool = orchestrator._tools.get("hello")
    assert hello_tool is not None
    assert await hello_tool.execute(name="Test") == "Hello, Test!"


@pytest.mark.asyncio
async def test_skill_list_tool(orchestrator):
    """Agent can list installed skills."""
    tool = orchestrator._tools.get("skill_list")
    result = await tool.execute()
    data = json.loads(result)
    assert isinstance(data, list)


@pytest.mark.asyncio
async def test_skill_remove_tool(orchestrator):
    """Agent can remove a skill."""
    # Install first
    install = orchestrator._tools.get("skill_install")
    await install.execute(name="temp_skill", code="def register(r): pass")

    remove = orchestrator._tools.get("skill_remove")
    result = await remove.execute(name="temp_skill")
    data = json.loads(result)
    assert data["status"] == "removed"


@pytest.mark.asyncio
async def test_health_report_tool(orchestrator):
    """Agent can get its own health report."""
    tool = orchestrator._tools.get("health_report")
    assert tool is not None

    result = await tool.execute()
    data = json.loads(result)
    assert "overall_score" in data
    assert "entropy" in data
    assert "defect_rate" in data


@pytest.mark.asyncio
async def test_self_update_tool(orchestrator):
    """Agent can deploy self-updates."""
    # Override versions dir
    import tempfile as tf
    from pathlib import Path
    orchestrator.self_update._versions_dir = Path(tf.mkdtemp()) / "versions"

    tool = orchestrator._tools.get("self_update")
    assert tool is not None

    result = await tool.execute(
        code="print('improved agent')",
        description="Test improvement",
    )
    data = json.loads(result)
    assert data["status"] == "deployed"
    assert data["version"] == 1


@pytest.mark.asyncio
async def test_all_self_serve_tools_registered(orchestrator):
    """All self-serve tools should be registered."""
    expected = {"skill_install", "skill_list", "skill_remove", "pip_install", "self_update", "health_report"}
    registered = {t.name for t in orchestrator._tools.all()}
    assert expected.issubset(registered)


@pytest.mark.asyncio
async def test_dangerous_tools_include_self_serve(orchestrator):
    """Self-serve tools that modify state should be marked dangerous."""
    dangerous = orchestrator._tools.dangerous_tool_names()
    assert "skill_install" in dangerous
    assert "pip_install" in dangerous
    assert "self_update" in dangerous
    assert "health_report" not in dangerous  # read-only
