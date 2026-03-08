"""Shared test fixtures."""

from __future__ import annotations

import asyncio
import os
import tempfile
from pathlib import Path

import pytest
import pytest_asyncio

# Override home directory for tests
TEST_HOME = tempfile.mkdtemp(prefix="lovelace-test-")
os.environ["LOVELACE_HOME"] = TEST_HOME


@pytest.fixture(scope="session")
def event_loop():
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()


@pytest_asyncio.fixture
async def db():
    from lovelace.db.database import Database

    db_path = Path(TEST_HOME) / "test.db"
    db_path.unlink(missing_ok=True)
    database = Database(f"sqlite+aiosqlite:///{db_path}")
    await database.connect()
    await database.create_tables()
    yield database
    await database.disconnect()
    db_path.unlink(missing_ok=True)


@pytest_asyncio.fixture
async def local_sandbox():
    from lovelace.sandbox.local import LocalSandbox

    workspace = tempfile.mkdtemp(prefix="lovelace-sandbox-")
    sandbox = LocalSandbox(workspace=workspace)
    await sandbox.start()
    yield sandbox
    await sandbox.stop()
