"""Soul management — loading, injection, versioning."""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import TYPE_CHECKING

from lovelace.config import SOUL_DIR, DEFAULT_SOUL, DEFAULT_RULES

if TYPE_CHECKING:
    from lovelace.db.database import Database


SOUL_FILE = SOUL_DIR / "SOUL.md"
RULES_FILE = SOUL_DIR / "RULES.md"


class SoulManager:
    def __init__(self, db: Database):
        self._db = db

    def ensure_defaults(self) -> None:
        """Write default soul files if they don't exist."""
        SOUL_DIR.mkdir(parents=True, exist_ok=True)
        if not SOUL_FILE.exists():
            SOUL_FILE.write_text(DEFAULT_SOUL)
        if not RULES_FILE.exists():
            RULES_FILE.write_text(DEFAULT_RULES)

    def load_soul(self) -> str:
        """Load SOUL.md content."""
        if SOUL_FILE.exists():
            return SOUL_FILE.read_text()
        return DEFAULT_SOUL

    def load_rules(self) -> str:
        """Load RULES.md content."""
        if RULES_FILE.exists():
            return RULES_FILE.read_text()
        return DEFAULT_RULES

    def get_system_prompt(self) -> str:
        """Assemble the full system prompt from soul + rules."""
        soul = self.load_soul()
        rules = self.load_rules()
        return f"{soul}\n\n---\n\n{rules}"

    async def save_version(self, file_name: str, content: str) -> int:
        """Save a new version of a soul file to DB. Returns version number."""
        from lovelace.db.models import soul_versions
        from sqlalchemy import select, func

        # Get current max version
        query = select(func.max(soul_versions.c.version)).where(
            soul_versions.c.file_name == file_name
        )
        result = await self._db.fetch_one(query)
        current_version = (result.get("max_1") or 0) if result else 0
        new_version = current_version + 1

        await self._db.execute(
            soul_versions.insert().values(
                id=str(uuid.uuid4()),
                file_name=file_name,
                content=content,
                version=new_version,
            )
        )
        return new_version

    async def update_soul(self, content: str) -> int:
        """Update SOUL.md — write to disk and save version."""
        SOUL_FILE.write_text(content)
        return await self.save_version("SOUL.md", content)

    async def update_rules(self, content: str) -> int:
        """Update RULES.md — write to disk and save version."""
        RULES_FILE.write_text(content)
        return await self.save_version("RULES.md", content)

    async def rollback(self, file_name: str, version: int) -> str | None:
        """Rollback a soul file to a specific version."""
        from lovelace.db.models import soul_versions
        from sqlalchemy import select

        row = await self._db.fetch_one(
            select(soul_versions).where(
                soul_versions.c.file_name == file_name,
                soul_versions.c.version == version,
            )
        )
        if not row:
            return None

        content = row["content"]
        target = SOUL_FILE if file_name == "SOUL.md" else RULES_FILE
        target.write_text(content)
        return content
