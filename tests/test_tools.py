"""Tests for tools executing in the sandbox."""

import pytest

from lovelace.tools.shell import create_shell_exec_tool
from lovelace.tools.files import create_file_read_tool, create_file_write_tool, create_file_list_tool
from lovelace.tools.registry import ToolRegistry


@pytest.mark.asyncio
async def test_shell_exec_tool(local_sandbox):
    tool = create_shell_exec_tool(local_sandbox)
    result = await tool.execute(command="echo 'hello from tool'")
    assert "hello from tool" in result
    assert "[exit code: 0]" in result


@pytest.mark.asyncio
async def test_shell_exec_tool_failure(local_sandbox):
    tool = create_shell_exec_tool(local_sandbox)
    result = await tool.execute(command="ls /nonexistent-path-xyz")
    assert "[exit code:" in result
    assert "0]" not in result or "STDERR" in result


@pytest.mark.asyncio
async def test_file_write_and_read(local_sandbox):
    write_tool = create_file_write_tool(local_sandbox)
    read_tool = create_file_read_tool(local_sandbox)

    result = await write_tool.execute(path="test_tool.txt", content="tool content here")
    assert "Successfully wrote" in result

    content = await read_tool.execute(path="test_tool.txt")
    assert content == "tool content here"


@pytest.mark.asyncio
async def test_file_read_nonexistent(local_sandbox):
    read_tool = create_file_read_tool(local_sandbox)
    result = await read_tool.execute(path="does_not_exist.txt")
    assert "Error" in result


@pytest.mark.asyncio
async def test_file_list_tool(local_sandbox):
    write_tool = create_file_write_tool(local_sandbox)
    list_tool = create_file_list_tool(local_sandbox)

    await write_tool.execute(path="list_a.txt", content="a")
    await write_tool.execute(path="list_b.txt", content="b")

    result = await list_tool.execute(path=local_sandbox.workspace)
    assert "list_a.txt" in result
    assert "list_b.txt" in result


@pytest.mark.asyncio
async def test_tool_registry():
    from lovelace.sandbox.local import LocalSandbox

    sandbox = LocalSandbox()
    await sandbox.start()

    registry = ToolRegistry()
    registry.register(create_shell_exec_tool(sandbox))
    registry.register(create_file_read_tool(sandbox))
    registry.register(create_file_write_tool(sandbox))
    registry.register(create_file_list_tool(sandbox))

    assert len(registry.all()) == 4
    assert registry.get("shell_exec") is not None
    assert registry.get("nonexistent") is None

    schemas = registry.to_llm_schemas()
    assert len(schemas) == 4
    assert all(s["type"] == "function" for s in schemas)

    dangerous = registry.dangerous_tool_names()
    assert "shell_exec" in dangerous
    assert "file_write" in dangerous
    assert "file_read" not in dangerous

    await sandbox.stop()
