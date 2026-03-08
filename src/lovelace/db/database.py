"""Swappable async database layer."""

from __future__ import annotations

from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from lovelace.db.models import metadata


class Database:
    """Async database wrapper. Works with SQLite (aiosqlite) and PostgreSQL (asyncpg)."""

    def __init__(self, url: str):
        self._url = url
        self._engine: AsyncEngine | None = None

    @property
    def engine(self) -> AsyncEngine:
        if self._engine is None:
            raise RuntimeError("Database not initialized. Call connect() first.")
        return self._engine

    async def connect(self) -> None:
        self._engine = create_async_engine(self._url, echo=False)

    async def disconnect(self) -> None:
        if self._engine:
            await self._engine.dispose()
            self._engine = None

    async def create_tables(self) -> None:
        async with self.engine.begin() as conn:
            await conn.run_sync(metadata.create_all)

    async def execute(self, query: Any, params: dict | None = None) -> Any:
        async with self.engine.begin() as conn:
            if isinstance(query, str):
                result = await conn.execute(text(query), params or {})
            else:
                result = await conn.execute(query, params or {})
            return result

    async def fetch_one(self, query: Any, params: dict | None = None) -> dict | None:
        async with self.engine.connect() as conn:
            if isinstance(query, str):
                result = await conn.execute(text(query), params or {})
            else:
                result = await conn.execute(query, params or {})
            row = result.fetchone()
            return dict(row._mapping) if row else None

    async def fetch_all(self, query: Any, params: dict | None = None) -> list[dict]:
        async with self.engine.connect() as conn:
            if isinstance(query, str):
                result = await conn.execute(text(query), params or {})
            else:
                result = await conn.execute(query, params or {})
            return [dict(row._mapping) for row in result.fetchall()]
