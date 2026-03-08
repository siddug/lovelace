"""Skill system — agent creates and installs custom skills."""

from __future__ import annotations

import importlib.util
import logging
from pathlib import Path
from typing import Any, TYPE_CHECKING

from lovelace.tools.registry import Tool, ToolParameter

if TYPE_CHECKING:
    from lovelace.tools.registry import ToolRegistry

logger = logging.getLogger(__name__)


class SkillManager:
    """Manages custom skills that the agent creates.

    Skills are Python files in ~/.lovelace/skills/ that define tools.
    Each skill module must have a `register(registry)` function.
    """

    def __init__(self, skills_dir: Path | None = None):
        self._skills_dir = skills_dir or Path.home() / ".lovelace" / "skills"
        self._loaded: dict[str, Any] = {}

    def ensure_dir(self) -> None:
        self._skills_dir.mkdir(parents=True, exist_ok=True)

    def list_skills(self) -> list[dict]:
        """List available skill files."""
        self.ensure_dir()
        skills = []
        for path in sorted(self._skills_dir.glob("*.py")):
            if path.name.startswith("_"):
                continue
            skills.append({
                "name": path.stem,
                "path": str(path),
                "loaded": path.stem in self._loaded,
            })
        return skills

    def load_skill(self, name: str) -> bool:
        """Load a skill module by name. Returns True if successful."""
        path = self._skills_dir / f"{name}.py"
        if not path.exists():
            logger.error(f"Skill not found: {path}")
            return False

        try:
            spec = importlib.util.spec_from_file_location(f"lovelace_skill_{name}", path)
            if spec is None or spec.loader is None:
                logger.error(f"Cannot load skill spec: {path}")
                return False

            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            self._loaded[name] = module
            logger.info(f"Loaded skill: {name}")
            return True
        except Exception as e:
            logger.error(f"Failed to load skill {name}: {e}")
            return False

    def register_skills(self, registry: ToolRegistry) -> int:
        """Register all loaded skills' tools into a tool registry.

        Each skill module should have a `register(registry)` function
        that calls `registry.register(Tool(...))`.

        Returns the number of tools registered.
        """
        count = 0
        for name, module in self._loaded.items():
            if hasattr(module, "register"):
                try:
                    before = len(registry.all())
                    module.register(registry)
                    added = len(registry.all()) - before
                    count += added
                    logger.info(f"Skill '{name}' registered {added} tools")
                except Exception as e:
                    logger.error(f"Failed to register skill '{name}': {e}")
        return count

    def load_all(self) -> int:
        """Load all skill files. Returns count of successfully loaded skills."""
        self.ensure_dir()
        loaded = 0
        for path in sorted(self._skills_dir.glob("*.py")):
            if path.name.startswith("_"):
                continue
            if self.load_skill(path.stem):
                loaded += 1
        return loaded

    def save_skill(self, name: str, code: str) -> Path:
        """Save a new skill file (created by agent). Returns the file path."""
        self.ensure_dir()
        path = self._skills_dir / f"{name}.py"
        path.write_text(code)
        logger.info(f"Saved skill: {path}")
        return path

    def remove_skill(self, name: str) -> bool:
        """Remove a skill file."""
        path = self._skills_dir / f"{name}.py"
        if path.exists():
            path.unlink()
            self._loaded.pop(name, None)
            logger.info(f"Removed skill: {name}")
            return True
        return False
