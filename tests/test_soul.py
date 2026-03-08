"""Tests for the soul management system."""

import pytest

from lovelace.brain.soul import SoulManager
from lovelace.config import SOUL_DIR


@pytest.mark.asyncio
async def test_soul_ensure_defaults(db):
    SOUL_DIR.mkdir(parents=True, exist_ok=True)
    mgr = SoulManager(db)
    mgr.ensure_defaults()

    soul_file = SOUL_DIR / "SOUL.md"
    rules_file = SOUL_DIR / "RULES.md"
    assert soul_file.exists()
    assert rules_file.exists()
    assert "Lovelace" in soul_file.read_text()
    assert "Hard Constraints" in rules_file.read_text()


@pytest.mark.asyncio
async def test_soul_system_prompt(db):
    SOUL_DIR.mkdir(parents=True, exist_ok=True)
    mgr = SoulManager(db)
    mgr.ensure_defaults()

    prompt = mgr.get_system_prompt()
    assert "Lovelace" in prompt
    assert "Hard Constraints" in prompt
    assert "---" in prompt  # separator between soul and rules


@pytest.mark.asyncio
async def test_soul_versioning(db):
    SOUL_DIR.mkdir(parents=True, exist_ok=True)
    mgr = SoulManager(db)
    mgr.ensure_defaults()

    v1 = await mgr.update_soul("Soul version 1")
    assert v1 == 1

    v2 = await mgr.update_soul("Soul version 2")
    assert v2 == 2

    # Current file should have v2
    assert (SOUL_DIR / "SOUL.md").read_text() == "Soul version 2"


@pytest.mark.asyncio
async def test_soul_rollback(db):
    SOUL_DIR.mkdir(parents=True, exist_ok=True)
    mgr = SoulManager(db)
    mgr.ensure_defaults()

    await mgr.update_soul("Original soul")
    await mgr.update_soul("Updated soul")

    # Rollback to v1
    content = await mgr.rollback("SOUL.md", 1)
    assert content == "Original soul"
    assert (SOUL_DIR / "SOUL.md").read_text() == "Original soul"


@pytest.mark.asyncio
async def test_soul_rollback_nonexistent(db):
    mgr = SoulManager(db)
    content = await mgr.rollback("SOUL.md", 999)
    assert content is None
