"""Tests for the agent loop with a mock LLM."""

from __future__ import annotations

import json
import pytest
from unittest.mock import AsyncMock, MagicMock

from lovelace.brain.agent_loop import MistralAgentLoop
from lovelace.tools.registry import ToolRegistry, Tool, ToolParameter


def make_mock_response(content: str, tool_calls=None, prompt_tokens=100, completion_tokens=50):
    """Create a mock Mistral API response."""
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


def make_tool_call(tc_id: str, name: str, arguments: dict):
    """Create a mock tool call object."""
    tc = MagicMock()
    tc.id = tc_id
    tc.function = MagicMock()
    tc.function.name = name
    tc.function.arguments = json.dumps(arguments)
    return tc


@pytest.mark.asyncio
async def test_agent_loop_simple_response():
    """Agent returns a direct text response (no tool calls)."""
    loop = MistralAgentLoop(api_key="test-key", model="test-model")

    # Mock the client
    mock_client = MagicMock()
    mock_client.chat = MagicMock()
    mock_client.chat.complete_async = AsyncMock(
        return_value=make_mock_response("Hello! I am Lovelace.")
    )
    loop._client = mock_client

    tools = ToolRegistry()
    result = await loop.run(
        task_id="test-task",
        system_prompt="You are Lovelace.",
        messages=[{"role": "user", "content": "Hi"}],
        tools=tools,
        budget_remaining=100_000,
    )

    assert result.status == "completed"
    assert result.final_message == "Hello! I am Lovelace."
    assert result.total_tokens == 150
    assert len(result.turns) == 1


@pytest.mark.asyncio
async def test_agent_loop_with_tool_call():
    """Agent makes a tool call then returns a response."""
    loop = MistralAgentLoop(api_key="test-key", model="test-model")

    # First response: tool call
    tool_call = make_tool_call("tc-1", "echo_tool", {"text": "world"})
    resp1 = make_mock_response("", tool_calls=[tool_call])

    # Second response: final text
    resp2 = make_mock_response("I echoed: world")

    mock_client = MagicMock()
    mock_client.chat = MagicMock()
    mock_client.chat.complete_async = AsyncMock(side_effect=[resp1, resp2])
    loop._client = mock_client

    # Create a simple tool
    async def echo(text: str) -> str:
        return f"Echo: {text}"

    tools = ToolRegistry()
    tools.register(Tool(
        name="echo_tool",
        description="Echoes text",
        parameters=[ToolParameter(name="text", type="string", description="Text to echo")],
        execute=echo,
    ))

    result = await loop.run(
        task_id="test-task",
        system_prompt="You are Lovelace.",
        messages=[{"role": "user", "content": "Echo world"}],
        tools=tools,
        budget_remaining=100_000,
    )

    assert result.status == "completed"
    assert result.final_message == "I echoed: world"
    assert result.total_tokens == 300
    assert len(result.turns) == 2
    assert len(result.turns[0].tool_calls) == 1
    assert result.turns[0].tool_calls[0]["name"] == "echo_tool"


@pytest.mark.asyncio
async def test_agent_loop_budget_exhaustion():
    """Agent should stop when budget is exhausted."""
    loop = MistralAgentLoop(api_key="test-key", model="test-model")

    mock_client = MagicMock()
    mock_client.chat = MagicMock()
    # Response uses 150 tokens, but budget is only 100
    mock_client.chat.complete_async = AsyncMock(
        return_value=make_mock_response("Hi", prompt_tokens=80, completion_tokens=70)
    )
    loop._client = mock_client

    tools = ToolRegistry()
    result = await loop.run(
        task_id="test-task",
        system_prompt="You are Lovelace.",
        messages=[{"role": "user", "content": "Hi"}],
        tools=tools,
        budget_remaining=100,  # very small budget
    )

    assert result.status == "budget_exhausted"


@pytest.mark.asyncio
async def test_agent_loop_error_handling():
    """Agent should handle LLM errors gracefully."""
    loop = MistralAgentLoop(api_key="test-key", model="test-model")

    mock_client = MagicMock()
    mock_client.chat = MagicMock()
    mock_client.chat.complete_async = AsyncMock(side_effect=Exception("API error"))
    loop._client = mock_client

    tools = ToolRegistry()
    result = await loop.run(
        task_id="test-task",
        system_prompt="You are Lovelace.",
        messages=[{"role": "user", "content": "Hi"}],
        tools=tools,
        budget_remaining=100_000,
    )

    assert result.status == "error"
    assert "API error" in result.final_message


@pytest.mark.asyncio
async def test_agent_loop_max_steps():
    """Agent should stop at max_steps."""
    loop = MistralAgentLoop(api_key="test-key", model="test-model", max_steps=2)

    # Always return a tool call — never finishes naturally
    tool_call = make_tool_call("tc-1", "echo_tool", {"text": "loop"})

    mock_client = MagicMock()
    mock_client.chat = MagicMock()
    mock_client.chat.complete_async = AsyncMock(
        return_value=make_mock_response("", tool_calls=[tool_call])
    )
    loop._client = mock_client

    async def echo(text: str) -> str:
        return f"Echo: {text}"

    tools = ToolRegistry()
    tools.register(Tool(
        name="echo_tool",
        description="Echoes text",
        parameters=[ToolParameter(name="text", type="string", description="Text")],
        execute=echo,
    ))

    result = await loop.run(
        task_id="test-task",
        system_prompt="You are Lovelace.",
        messages=[{"role": "user", "content": "Loop forever"}],
        tools=tools,
        budget_remaining=1_000_000,
    )

    assert result.status == "max_steps"
    assert len(result.turns) == 2


@pytest.mark.asyncio
async def test_agent_loop_unknown_tool():
    """Agent should handle calls to unknown tools gracefully."""
    loop = MistralAgentLoop(api_key="test-key", model="test-model")

    # First call: unknown tool
    tool_call = make_tool_call("tc-1", "nonexistent_tool", {})
    resp1 = make_mock_response("", tool_calls=[tool_call])
    # Second call: final response
    resp2 = make_mock_response("Done")

    mock_client = MagicMock()
    mock_client.chat = MagicMock()
    mock_client.chat.complete_async = AsyncMock(side_effect=[resp1, resp2])
    loop._client = mock_client

    tools = ToolRegistry()
    result = await loop.run(
        task_id="test-task",
        system_prompt="You are Lovelace.",
        messages=[{"role": "user", "content": "Use a fake tool"}],
        tools=tools,
        budget_remaining=100_000,
    )

    assert result.status == "completed"
    assert result.final_message == "Done"
