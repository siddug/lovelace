"""Tests for the local sandbox."""

import pytest


@pytest.mark.asyncio
async def test_sandbox_start_stop(local_sandbox):
    assert await local_sandbox.is_alive()
    await local_sandbox.stop()
    assert not await local_sandbox.is_alive()


@pytest.mark.asyncio
async def test_sandbox_execute(local_sandbox):
    result = await local_sandbox.execute("echo hello")
    assert result.success
    assert result.stdout.strip() == "hello"


@pytest.mark.asyncio
async def test_sandbox_execute_failure(local_sandbox):
    result = await local_sandbox.execute("exit 42")
    assert not result.success
    assert result.exit_code == 42


@pytest.mark.asyncio
async def test_sandbox_execute_timeout(local_sandbox):
    result = await local_sandbox.execute("sleep 10", timeout=1)
    assert result.timed_out
    assert not result.success


@pytest.mark.asyncio
async def test_sandbox_write_read_file(local_sandbox):
    await local_sandbox.write_file("test.txt", "hello world")
    content = await local_sandbox.read_file("test.txt")
    assert content == "hello world"


@pytest.mark.asyncio
async def test_sandbox_write_nested_file(local_sandbox):
    await local_sandbox.write_file("subdir/nested/file.txt", "nested content")
    content = await local_sandbox.read_file("subdir/nested/file.txt")
    assert content == "nested content"


@pytest.mark.asyncio
async def test_sandbox_read_nonexistent(local_sandbox):
    with pytest.raises(FileNotFoundError):
        await local_sandbox.read_file("nonexistent.txt")


@pytest.mark.asyncio
async def test_sandbox_list_files(local_sandbox):
    await local_sandbox.write_file("a.txt", "a")
    await local_sandbox.write_file("b.txt", "b")
    files = await local_sandbox.list_files(local_sandbox.workspace)
    assert "a.txt" in files
    assert "b.txt" in files


@pytest.mark.asyncio
async def test_sandbox_list_empty_dir(local_sandbox):
    files = await local_sandbox.list_files("/nonexistent-dir-12345")
    assert files == []


@pytest.mark.asyncio
async def test_sandbox_execute_multiline(local_sandbox):
    result = await local_sandbox.execute("echo line1 && echo line2")
    assert result.success
    assert "line1" in result.stdout
    assert "line2" in result.stdout


@pytest.mark.asyncio
async def test_sandbox_execute_stderr(local_sandbox):
    result = await local_sandbox.execute("echo err >&2")
    assert "err" in result.stderr
