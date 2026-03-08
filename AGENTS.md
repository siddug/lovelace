# AGENTS.md

Instructions for AI agents working on the Lovelace codebase.

## Project Overview

Lovelace is a long-living autonomous AI agent system. Pure Python, CLI-installable, async throughout. The agent runs continuously, executes tasks in sandboxes, manages its own memory, and can improve itself at runtime.

**Tech stack:** Python 3.12+, Typer, FastAPI, SQLAlchemy Core (async), Mistral API, APScheduler, HTMX + Tailwind (no build step).

## Repository Layout

```
src/lovelace/
  brain/              # Agent intelligence
    agent_loop.py     # LLM reasoning loop (Mistral API, swappable via Protocol)
    context_engine.py # Context assembly + token-based pruning (40% threshold)
    guardrails.py     # Rate limiting, consecutive error detection, circuit breaker
    health.py         # 8 industrial engineering metrics + composite score
    memory.py         # Three-tier: working (per-task), episodic (summaries), long-term (versioned)
    self_update.py    # Code deployment with 3-run canary + auto-rollback
    skills.py         # Dynamic Python module loading from ~/.lovelace/skills/
    soul.py           # Personality (SOUL.md) + rules (RULES.md), versioned

  orchestrator/       # Coordination layer
    main.py           # Central Orchestrator class — wires everything together
    approval.py       # Manual/Auto/Semi-auto approval for dangerous tools
    budget.py         # Per-loop (100K) and per-task (10M) token enforcement
    cron.py           # APScheduler-based scheduled tasks
    events.py         # Async pub/sub event bus with wildcard matching
    heartbeat.py      # PID tracking, liveness, graceful shutdown

  tools/              # Agent capabilities
    registry.py       # Tool + ToolParameter + ToolRegistry (converts to LLM schemas)
    shell.py          # Shell execution in sandbox
    files.py          # File read/write/list in sandbox
    tasks.py          # Sub-task creation and cross-task messaging
    self_serve.py     # Skill install, pip install, self-update, health, entry points

  sandbox/            # Execution environments
    protocol.py       # Sandbox Protocol + ExecutionResult dataclass
    local.py          # Direct host execution (dev mode, no isolation)
    docker.py         # Docker container with CPU/memory limits

  db/                 # Persistence
    database.py       # Async SQLAlchemy wrapper (connect, execute, fetch_one, fetch_all)
    models.py         # 14 SQLAlchemy Core tables (no ORM)

  web/                # HTTP interface
    app.py            # FastAPI factory + Jinja2 templates + static files
    api.py            # 30+ REST endpoints under /api/

  entry/              # Pluggable message sources
    protocol.py       # EntryPoint Protocol (start, stop, name)
    telegram.py       # Telegram bot (text, voice, images, documents)

  traces/
    logger.py         # TraceLogger — logs turns, events, metrics to DB

  cli.py              # Typer CLI (init, start, chat, status, stop, web, telegram, soul)
  config.py           # Config dataclasses, TOML loading, env var overrides

tests/                # 124 tests, pytest-asyncio
```

## Key Architectural Decisions

### Async everywhere
All I/O is async. The database, sandbox, agent loop, event bus, and entry points all use `async/await`. Use `asyncio.run()` only at CLI entry points.

### Protocol-based interfaces
`Sandbox`, `AgentLoop`, and `EntryPoint` are defined as `@runtime_checkable` Protocols. This allows swapping implementations (e.g., LocalSandbox vs DockerSandbox) without inheritance.

### SQLAlchemy Core, not ORM
Tables are defined with `sqlalchemy.Table` and `MetaData`. Queries use `select()`, `insert()`, `update()` — no mapped classes. This keeps the DB layer thin and explicit.

### Factory functions for tools
Tools are created via `create_*_tool(dependency)` functions that close over their dependencies (sandbox, db, orchestrator). This avoids global state and makes testing easy.

### Context engine pruning
The context engine prunes conversation history when it exceeds 40% of the model's context window. It summarizes removed messages and prepends the summary. Model limits are hardcoded in `MODEL_CONTEXT_LIMITS`.

### Canary deployments
Self-updates enter a 3-run canary window. The orchestrator records each run's success/failure. After 3 successes, the version is promoted to "active". On failure or budget spike (>3x baseline), it auto-rolls back.

### Event-driven audit trail
Every `event_bus.emit()` call writes to the `events` table via TraceLogger. Events use dot-notation types (e.g., `task.started`, `orchestrator.stopping`). Wildcards match with `fnmatch`.

## Conventions

### Code style
- `ruff` for linting, line length 100
- Type hints everywhere, `from __future__ import annotations` in every file
- Dataclasses for data structures, not Pydantic (except in web layer where FastAPI needs it)
- `logger = logging.getLogger(__name__)` at module level

### Testing
- `pytest` with `pytest-asyncio`, `asyncio_mode = "auto"` in pyproject.toml
- Tests create temp directories and in-memory SQLite DBs — no shared state
- Mock the LLM client (`MagicMock` + `AsyncMock`) for unit tests
- Use real API calls only for explicit integration tests

### Database
- All table definitions in `src/lovelace/db/models.py`
- Use `db.execute()` for writes, `db.fetch_one()` / `db.fetch_all()` for reads
- Results from fetch are dicts (via `._mapping`)
- Always import table objects inside functions to avoid circular imports:
  ```python
  async def my_function(db):
      from lovelace.db.models import tasks
      rows = await db.fetch_all(select(tasks).where(...))
  ```

### Tools
- Every tool is a `Tool` dataclass with `name`, `description`, `parameters`, `execute`, `dangerous`
- `execute` is an async function that takes keyword arguments and returns a string
- Dangerous tools (shell_exec, file_write, pip_install, skill_install, self_update, entry_point_start) require approval in semi_auto mode
- Tool results are truncated to 2000 chars in the agent loop

### Error handling
- Tools return error strings rather than raising exceptions (the agent sees the error and can react)
- The agent loop catches LLM call failures and returns `AgentResult` with `status="error"`
- Guardrails record errors and can trigger circuit break after consecutive failures

## How Things Connect

```
CLI/Telegram/Web
      |
      v
  Orchestrator.run_task(task_id, message)
      |
      +-- add_message(task_id, "user", message)
      +-- get_task_messages(task_id)
      +-- context_engine.assemble(task_id, messages, model)
      |     +-- soul.get_system_prompt()
      |     +-- memory.get_long_term()
      |     +-- memory.get_recent_episodes()
      |     +-- maybe_prune(messages, model)
      |
      +-- agent_loop.run(task_id, system_prompt, messages, tools, budget, guardrails, approval)
      |     +-- LLM call (Mistral API)
      |     +-- tool execution loop:
      |           +-- guardrails.record_tool_call()
      |           +-- approval_manager.request_approval()
      |           +-- tool.execute(**args)
      |           +-- circuit_breaker.evaluate(turns)
      |
      +-- budget.record_usage(task_id, loop_id, tokens, model)
      +-- trace_logger.log_turn(...)
      +-- add_message(task_id, "assistant", response)
      +-- memory.save_episode(task_id, summary)  # on completion
      +-- self_update.record_canary_run(success)
```

## Common Tasks

### Adding a new tool
1. Create a `create_my_tool(dependency)` function that returns a `Tool`
2. Register it in `Orchestrator.start()`: `self._tools.register(create_my_tool(dep))`
3. Mark `dangerous=True` if it modifies state
4. Add tests

### Adding a new entry point
1. Create a class implementing the `EntryPoint` protocol (`start`, `stop`, `name`)
2. Add it to `entry/` directory
3. Add a case in `create_entry_point_tool` in `self_serve.py` for agent-driven setup
4. Add restore logic in `Orchestrator._restore_entry_points()`

### Adding a new database table
1. Define the table in `db/models.py` using `sqlalchemy.Table`
2. It auto-creates on `db.create_tables()` (uses `metadata.create_all`)
3. Import the table inside functions that use it

### Swapping the LLM provider
1. Implement the `AgentLoop` protocol
2. The protocol requires: `async run(task_id, system_prompt, messages, tools, budget, guardrails, circuit_breaker, approval_manager) -> AgentResult`
3. Update `Orchestrator.start()` to instantiate your loop instead of `MistralAgentLoop`

### Running tests
```bash
pytest tests/ -v              # All 124 tests
pytest tests/test_agent_loop.py -v  # Specific module
pytest -k "test_skill"        # Pattern match
```

## Gotchas

- **Circular imports**: DB model tables are imported inside functions, not at module level. Follow this pattern.
- **String vs Path**: `SkillManager` and `SelfUpdateManager` expect `Path` objects for directories, not strings. Use `Path(dir) / "subdir"`.
- **Token estimation**: `ContextEngine.estimate_tokens()` uses `len(text) / 4` — a rough heuristic, not tiktoken.
- **SQLite timestamps**: Two records created in the same event loop tick can get identical timestamps. Don't rely on ordering by `created_at` alone for tests.
- **Approval in tests**: Without an approval callback, semi_auto mode auto-approves everything with a log warning. Set mode to `AUTO` in tests or provide a mock callback.
- **Tool result truncation**: The agent loop truncates tool results to 2000 chars in the trace record, but the full result is sent to the LLM.
- **Event bus errors**: Handler exceptions are caught and logged — they don't propagate to the emitter. This is intentional for isolation.
