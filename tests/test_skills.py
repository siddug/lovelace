"""Tests for the skill system."""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest

from lovelace.brain.skills import SkillManager
from lovelace.tools.registry import ToolRegistry


def test_save_and_list_skills():
    """Save a skill and list it."""
    skills_dir = Path(tempfile.mkdtemp()) / "skills"
    mgr = SkillManager(skills_dir=skills_dir)

    mgr.save_skill("hello", "# hello skill\ndef register(registry): pass")
    skills = mgr.list_skills()

    assert len(skills) == 1
    assert skills[0]["name"] == "hello"
    assert skills[0]["loaded"] is False


def test_load_and_register_skill():
    """Load a skill that registers a tool."""
    skills_dir = Path(tempfile.mkdtemp()) / "skills"
    mgr = SkillManager(skills_dir=skills_dir)

    code = '''
from lovelace.tools.registry import Tool, ToolParameter

async def greet(name: str) -> str:
    return f"Hello, {name}!"

def register(registry):
    registry.register(Tool(
        name="greet",
        description="Greet someone",
        parameters=[ToolParameter(name="name", type="string", description="Name to greet")],
        execute=greet,
    ))
'''
    mgr.save_skill("greeter", code)
    assert mgr.load_skill("greeter")

    registry = ToolRegistry()
    count = mgr.register_skills(registry)

    assert count == 1
    assert registry.get("greet") is not None


def test_load_nonexistent_skill():
    """Loading a nonexistent skill should return False."""
    skills_dir = Path(tempfile.mkdtemp()) / "skills"
    mgr = SkillManager(skills_dir=skills_dir)

    assert mgr.load_skill("nonexistent") is False


def test_remove_skill():
    """Remove a skill file."""
    skills_dir = Path(tempfile.mkdtemp()) / "skills"
    mgr = SkillManager(skills_dir=skills_dir)

    mgr.save_skill("temp", "def register(r): pass")
    assert len(mgr.list_skills()) == 1

    assert mgr.remove_skill("temp") is True
    assert len(mgr.list_skills()) == 0

    assert mgr.remove_skill("nonexistent") is False


def test_load_all():
    """Load all skills in directory."""
    skills_dir = Path(tempfile.mkdtemp()) / "skills"
    mgr = SkillManager(skills_dir=skills_dir)

    mgr.save_skill("a", "def register(r): pass")
    mgr.save_skill("b", "def register(r): pass")
    mgr.save_skill("_private", "def register(r): pass")  # underscore-prefixed, skipped

    loaded = mgr.load_all()
    assert loaded == 2  # _private skipped


def test_bad_skill_load():
    """A skill with syntax errors should fail gracefully."""
    skills_dir = Path(tempfile.mkdtemp()) / "skills"
    mgr = SkillManager(skills_dir=skills_dir)

    mgr.save_skill("bad", "def register(r:\n  invalid syntax here")
    assert mgr.load_skill("bad") is False
