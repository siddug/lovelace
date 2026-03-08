"""Tests for the self-update manager."""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest

from lovelace.brain.self_update import SelfUpdateManager, CANARY_WINDOW
from lovelace.orchestrator.events import EventBus


@pytest.mark.asyncio
async def test_deploy_update(db):
    """Deploy a new version and verify DB + files."""
    versions_dir = Path(tempfile.mkdtemp()) / "versions"
    mgr = SelfUpdateManager(db, versions_dir=versions_dir)

    result = await mgr.deploy_update(
        new_code="print('hello v1')",
        description="Initial version",
    )

    assert result.version == 1
    assert result.status == "deployed"
    assert (versions_dir / "v1" / "agent_loop.py").exists()
    assert (versions_dir / "v1" / "agent_loop.py").read_text() == "print('hello v1')"


@pytest.mark.asyncio
async def test_deploy_creates_diff(db):
    """Second deployment should produce a diff."""
    versions_dir = Path(tempfile.mkdtemp()) / "versions"
    mgr = SelfUpdateManager(db, versions_dir=versions_dir)

    await mgr.deploy_update("print('v1')", "Version 1")
    result = await mgr.deploy_update("print('v2')", "Version 2")

    assert result.version == 2
    assert "v1" in result.diff or "v2" in result.diff


@pytest.mark.asyncio
async def test_canary_success_promotes(db):
    """Successful canary runs should promote version to active."""
    versions_dir = Path(tempfile.mkdtemp()) / "versions"
    mgr = SelfUpdateManager(db, versions_dir=versions_dir)

    await mgr.deploy_update("print('v1')", "Test version")

    # Record successful canary runs
    for _ in range(CANARY_WINDOW):
        reason = await mgr.record_canary_run(success=True)
        assert reason is None

    # Check version is now active
    versions = await mgr.list_versions()
    assert versions[0]["status"] == "active"


@pytest.mark.asyncio
async def test_canary_failure_triggers_rollback(db):
    """Failed canary run should trigger auto-rollback."""
    versions_dir = Path(tempfile.mkdtemp()) / "versions"
    mgr = SelfUpdateManager(db, versions_dir=versions_dir)

    await mgr.deploy_update("print('bad code')", "Buggy version")

    reason = await mgr.record_canary_run(success=False)
    assert reason is not None
    assert "failure" in reason.lower()

    versions = await mgr.list_versions()
    assert versions[0]["status"] == "rolled_back"
    assert versions[0]["rollback_reason"] is not None


@pytest.mark.asyncio
async def test_no_canary_version_is_noop(db):
    """record_canary_run with no canary version should be a no-op."""
    versions_dir = Path(tempfile.mkdtemp()) / "versions"
    mgr = SelfUpdateManager(db, versions_dir=versions_dir)

    reason = await mgr.record_canary_run(success=True)
    assert reason is None


@pytest.mark.asyncio
async def test_rollback_with_events(db):
    """Rollback should emit event."""
    versions_dir = Path(tempfile.mkdtemp()) / "versions"
    bus = EventBus()
    received = []

    async def handler(event):
        received.append(event.type)

    bus.subscribe_all(handler)
    mgr = SelfUpdateManager(db, event_bus=bus, versions_dir=versions_dir)

    await mgr.deploy_update("print('v1')", "Test version")
    await mgr.rollback(1, "Test rollback")

    assert "agent.updated" in received
    assert "agent.rolled_back" in received


@pytest.mark.asyncio
async def test_get_current_version(db):
    """Current version should track the latest active version."""
    versions_dir = Path(tempfile.mkdtemp()) / "versions"
    mgr = SelfUpdateManager(db, versions_dir=versions_dir)

    assert await mgr.get_current_version() == 0

    await mgr.deploy_update("v1", "first")
    # Still canary, not active
    assert await mgr.get_current_version() == 0

    # Promote by completing canary
    for _ in range(CANARY_WINDOW):
        await mgr.record_canary_run(success=True)

    assert await mgr.get_current_version() == 1
