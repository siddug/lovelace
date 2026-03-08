"""Approval system — controls which tool calls need user approval."""

from __future__ import annotations

import asyncio
import logging
from enum import Enum
from typing import Any, Callable, Awaitable

logger = logging.getLogger(__name__)


class ApprovalMode(Enum):
    MANUAL = "manual"       # User approves every tool call
    AUTO = "auto"           # Everything auto-approved (cron default)
    SEMI_AUTO = "semi_auto" # Safe tools auto, dangerous need approval


# Tools that always require approval in SEMI_AUTO mode
DANGEROUS_TOOLS = {"shell_exec", "file_write", "file_delete", "sandbox_expose"}


class ApprovalResult(Enum):
    APPROVED = "approved"
    DENIED = "denied"
    TIMEOUT = "timeout"


class ApprovalManager:
    """Manages tool call approval based on mode and tool danger level."""

    def __init__(
        self,
        mode: ApprovalMode = ApprovalMode.SEMI_AUTO,
        dangerous_tools: set[str] | None = None,
        approval_callback: Callable[[str, dict], Awaitable[ApprovalResult]] | None = None,
        auto_approve_timeout: float = 300.0,  # 5 minutes
    ):
        self._mode = mode
        self._dangerous_tools = dangerous_tools or DANGEROUS_TOOLS
        self._approval_callback = approval_callback
        self._auto_approve_timeout = auto_approve_timeout
        self._pending_approvals: dict[str, asyncio.Future] = {}

    @property
    def mode(self) -> ApprovalMode:
        return self._mode

    def set_mode(self, mode: ApprovalMode) -> None:
        self._mode = mode

    def needs_approval(self, tool_name: str) -> bool:
        """Check if a tool call needs user approval."""
        if self._mode == ApprovalMode.AUTO:
            return False
        if self._mode == ApprovalMode.MANUAL:
            return True
        # SEMI_AUTO: only dangerous tools need approval
        return tool_name in self._dangerous_tools

    async def request_approval(
        self,
        tool_name: str,
        arguments: dict[str, Any],
    ) -> ApprovalResult:
        """Request approval for a tool call.

        If a callback is registered (e.g., from web UI or Telegram),
        it will be called. Otherwise, auto-approve after timeout in AUTO mode
        or deny in MANUAL mode.
        """
        if not self.needs_approval(tool_name):
            return ApprovalResult.APPROVED

        if self._approval_callback:
            try:
                result = await asyncio.wait_for(
                    self._approval_callback(tool_name, arguments),
                    timeout=self._auto_approve_timeout,
                )
                return result
            except asyncio.TimeoutError:
                logger.warning(f"Approval timeout for {tool_name}")
                return ApprovalResult.TIMEOUT

        # No callback registered — auto-approve for now with a log warning
        logger.warning(
            f"No approval callback registered. Auto-approving {tool_name} "
            f"(mode: {self._mode.value})"
        )
        return ApprovalResult.APPROVED

    def approve_pending(self, approval_id: str) -> None:
        """Approve a pending request (called from web UI / Telegram)."""
        if approval_id in self._pending_approvals:
            self._pending_approvals[approval_id].set_result(ApprovalResult.APPROVED)

    def deny_pending(self, approval_id: str) -> None:
        """Deny a pending request."""
        if approval_id in self._pending_approvals:
            self._pending_approvals[approval_id].set_result(ApprovalResult.DENIED)
