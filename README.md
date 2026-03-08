# Lovelace

A long-living autonomous AI agent that runs continuously, manages its own tasks, improves itself, and communicates through pluggable entry points — all from a single `lovelace start` command.

## What It Does

Lovelace is not a chatbot. It's a persistent agent that:

- **Runs continuously** with heartbeat monitoring and graceful shutdown
- **Executes tasks** in sandboxed environments (local or Docker)
- **Manages its own memory** across three tiers: working, episodic, and long-term
- **Improves itself** by installing skills, deploying code updates with canary testing, and managing packages
- **Monitors its own health** with entropy, throughput, defect rate, drift detection, and 5 other industrial engineering metrics
- **Connects to users** through Telegram (voice, images, documents), web dashboard, REST API, or CLI
- **Enforces safety** with approval workflows, rate limiting, circuit breakers, and token budgets

After initial setup, the user never needs to run another command. The agent can bootstrap new capabilities (like Telegram integration) entirely on its own.

## Quick Start

```bash
# Install
pip install -e .

# Initialize (creates ~/.lovelace/ with config, soul, database)
lovelace init

# Set your Mistral API key
export MISTRAL_API_KEY="your-key-here"

# Start and chat
lovelace chat "Hello, Lovelace!"
```

## Usage

### CLI Commands

```bash
lovelace init                  # Initialize config, soul files, database
lovelace start                 # Start the orchestrator (foreground)
lovelace chat "do something"   # Send a one-shot message
lovelace chat "continue" -t ID # Continue an existing task
lovelace status                # Show heartbeat and task counts
lovelace stop                  # Stop a running instance
lovelace web                   # Start web dashboard + API on :8080
lovelace telegram --token BOT  # Start with Telegram bot entry point
lovelace soul show             # View current soul configuration
```

### Web Dashboard

```bash
lovelace web --host 0.0.0.0 --port 8080
```

Opens a dark-themed dashboard (HTMX + Tailwind, no build step) with pages for:

- **Dashboard** — live stats, recent tasks, event log (auto-refreshing)
- **Tasks** — create, filter, inspect, run tasks
- **Memory** — edit long-term memory, search episodic memory
- **Soul** — edit SOUL.md and RULES.md, preview system prompt
- **Cron** — manage scheduled tasks
- **Metrics** — budget overview, health metrics, per-task token usage

### REST API

30+ endpoints under `/api/`:

```
GET/POST  /api/tasks                  Task CRUD
POST      /api/tasks/{id}/run         Run a task
GET/PUT   /api/memory/long-term       Long-term memory
GET       /api/memory/episodes        Episodic memory
GET/PUT   /api/soul                   Soul configuration
GET/POST  /api/cron                   Scheduled jobs
GET       /api/metrics/budget         Budget summary
GET       /api/health/report          Full health report
GET       /api/events                 Event audit log
GET       /api/versions               Agent version history
GET       /api/skills                 Installed skills
```

## Architecture

```
User
 |
 v
[Entry Points]  CLI / Telegram / Web API
 |
 v
[Orchestrator]  Thin coordinator — budget, approval, routing
 |
 +---> [Brain]
 |      |-- Agent Loop (Mistral API, swappable)
 |      |-- Context Engine (assembly + pruning)
 |      |-- Memory (working / episodic / long-term)
 |      |-- Soul (personality + rules, versioned)
 |      |-- Guardrails (rate limit + circuit breaker)
 |      |-- Health Monitor (8 metrics + composite score)
 |      |-- Self-Update (canary deploy + auto-rollback)
 |      +-- Skills (dynamic Python module loading)
 |
 +---> [Sandbox]  Local or Docker execution environment
 |
 +---> [Tools]  16 built-in + dynamic skills
 |
 +---> [Database]  SQLAlchemy async (SQLite / PostgreSQL)
 |
 +---> [Event Bus]  Async pub/sub with DB audit logging
```

### Key Subsystems

**Orchestrator** (`src/lovelace/orchestrator/`) — Coordinates everything. Manages task lifecycle, enforces budgets (100K tokens/loop, 10M/task), routes approval requests, emits events, tracks heartbeat.

**Brain** (`src/lovelace/brain/`) — All reasoning and intelligence. The agent loop calls the LLM, executes tools, and respects guardrails. The context engine assembles prompts with memory and prunes at 40% of context window. Memory persists across tasks and restarts.

**Sandbox** (`src/lovelace/sandbox/`) — Execution isolation. Local mode for development (no Docker needed), Docker mode for production with CPU/memory limits and network control.

**Tools** (`src/lovelace/tools/`) — 16 built-in tools the agent can call:

| Tool | Purpose | Dangerous |
|------|---------|-----------|
| `shell_exec` | Run shell commands | Yes |
| `file_read` | Read files | No |
| `file_write` | Write files | Yes |
| `file_list` | List directory | No |
| `tasks_list` | List tasks | No |
| `tasks_get` | Get task details | No |
| `tasks_create` | Spawn sub-tasks | No |
| `tasks_send` | Message other tasks | No |
| `skill_install` | Install custom skills | Yes |
| `skill_list` | List skills | No |
| `skill_remove` | Remove skills | No |
| `pip_install` | Install Python packages | Yes |
| `self_update` | Deploy agent code updates | Yes |
| `health_report` | Get health metrics | No |
| `entry_point_start` | Start Telegram/etc | Yes |
| `entry_point_list` | List entry points | No |

Dangerous tools require approval in `semi_auto` mode (default).

## Configuration

Config lives at `~/.lovelace/config.toml`:

```toml
[llm]
provider = "mistral"
model = "mistral-large-latest"
api_key = ""  # or set MISTRAL_API_KEY env var

[sandbox]
type = "local"  # "local" for dev, "docker" for isolation

[budget]
max_tokens_per_loop = 100_000
max_tokens_per_task = 10_000_000

[guardrails]
max_tool_calls_per_minute = 10
max_consecutive_errors = 3
```

Environment variables:
- `MISTRAL_API_KEY` — Mistral API key (overrides config)
- `LOVELACE_HOME` — Home directory (default: `~/.lovelace`)
- `LOVELACE_DATABASE_URL` — Database URL (default: SQLite in LOVELACE_HOME)

## Self-Improvement

Lovelace can improve itself at runtime:

**Skills** — The agent can write Python modules that register new tools. Skills are saved to `~/.lovelace/skills/` and auto-loaded on restart.

**Self-Update** — The agent can deploy code changes. Each update enters a 3-run canary window. If a canary run fails or causes a budget spike (>3x baseline), the update auto-rolls back.

**Package Management** — The agent can install Python packages via pip to extend its capabilities.

**Entry Points** — The agent can start new message sources (like Telegram) at runtime. Configs persist to DB and auto-restore on reboot.

## Health Monitoring

Eight industrial engineering metrics computed over configurable time windows:

| Metric | What It Measures |
|--------|-----------------|
| Entropy | Shannon entropy of task outcomes (consistency) |
| Throughput | Tasks completed per hour |
| Cycle Time | Average time from creation to completion |
| Defect Rate | Percentage of failed/paused tasks |
| Utilization | Active processing time vs wall clock |
| Rework Rate | Tasks requiring multiple runs |
| Budget Burn Rate | Token spend velocity |
| Drift Score | Jensen-Shannon divergence of tool-call distributions |

Combined into a 0-100 composite score. Snapshots saved to DB for trend tracking.

## Database

14 tables tracking all agent state:

`tasks`, `messages`, `memory_long_term`, `memory_episodic`, `soul_versions`, `cron_jobs`, `traces`, `metrics`, `heartbeat`, `budget_usage`, `budget_limits`, `health_snapshots`, `agent_versions`, `events`

Default: SQLite (zero config). Supports PostgreSQL for production (`pip install lovelace-agent[postgres]`).

## Development

```bash
# Install with dev dependencies
pip install -e ".[dev]"

# Run tests (124 tests)
pytest tests/ -v

# Lint
ruff check src/

# Run with test config
LOVELACE_HOME=/tmp/lovelace-dev lovelace init
LOVELACE_HOME=/tmp/lovelace-dev MISTRAL_API_KEY=key lovelace chat "hello"
```

## Project Structure

```
src/lovelace/
  brain/           Agent reasoning, memory, health, self-improvement
  orchestrator/    Coordination, approval, budget, events, heartbeat
  tools/           Tool registry and implementations
  sandbox/         Execution environments (local, Docker)
  db/              Database layer and schema
  web/             FastAPI REST API and HTMX dashboard
  entry/           Pluggable message sources (Telegram)
  traces/          Audit logging
  cli.py           Typer CLI
  config.py        Configuration management
```

## License

MIT
