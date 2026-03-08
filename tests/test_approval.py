"""Tests for the approval system."""

from __future__ import annotations

import pytest

from lovelace.orchestrator.approval import (
    ApprovalManager, ApprovalMode, ApprovalResult, DANGEROUS_TOOLS,
)


def test_auto_mode_approves_everything():
    """AUTO mode should approve all tools."""
    mgr = ApprovalManager(mode=ApprovalMode.AUTO)
    assert not mgr.needs_approval("shell_exec")
    assert not mgr.needs_approval("file_read")


def test_manual_mode_requires_all():
    """MANUAL mode should require approval for all tools."""
    mgr = ApprovalManager(mode=ApprovalMode.MANUAL)
    assert mgr.needs_approval("shell_exec")
    assert mgr.needs_approval("file_read")


def test_semi_auto_mode():
    """SEMI_AUTO approves safe tools, requires approval for dangerous ones."""
    mgr = ApprovalManager(mode=ApprovalMode.SEMI_AUTO)
    assert mgr.needs_approval("shell_exec")
    assert mgr.needs_approval("file_write")
    assert not mgr.needs_approval("file_read")
    assert not mgr.needs_approval("tasks_list")


@pytest.mark.asyncio
async def test_approval_auto_approves_safe_tool():
    """Safe tools should be auto-approved in SEMI_AUTO mode."""
    mgr = ApprovalManager(mode=ApprovalMode.SEMI_AUTO)
    result = await mgr.request_approval("file_read", {"path": "/tmp/test"})
    assert result == ApprovalResult.APPROVED


@pytest.mark.asyncio
async def test_approval_with_callback():
    """Custom callback should be used for approval decisions."""
    async def deny_all(tool_name: str, args: dict) -> ApprovalResult:
        return ApprovalResult.DENIED

    mgr = ApprovalManager(
        mode=ApprovalMode.SEMI_AUTO,
        approval_callback=deny_all,
    )

    result = await mgr.request_approval("shell_exec", {"command": "rm -rf /"})
    assert result == ApprovalResult.DENIED


@pytest.mark.asyncio
async def test_approval_no_callback_auto_approves():
    """Without callback, dangerous tools get auto-approved with warning."""
    mgr = ApprovalManager(mode=ApprovalMode.SEMI_AUTO)
    result = await mgr.request_approval("shell_exec", {"command": "ls"})
    assert result == ApprovalResult.APPROVED


def test_set_mode():
    """Mode should be changeable."""
    mgr = ApprovalManager(mode=ApprovalMode.MANUAL)
    assert mgr.mode == ApprovalMode.MANUAL
    mgr.set_mode(ApprovalMode.AUTO)
    assert mgr.mode == ApprovalMode.AUTO


def test_custom_dangerous_tools():
    """Custom dangerous tool set should override defaults."""
    mgr = ApprovalManager(
        mode=ApprovalMode.SEMI_AUTO,
        dangerous_tools={"my_special_tool"},
    )
    assert mgr.needs_approval("my_special_tool")
    assert not mgr.needs_approval("shell_exec")  # not in custom set
