# LOVELACE: Long-Living Agent System — Architecture Plan

## Research Sources & Key Takeaways

### 1. Hourglass (siddug/hourglass)
- AI agent orchestration platform: Next.js frontend + Fastify backend
- Kanban board for task visualization, file browser/preview, session management
- SQLite DB, WebSocket streaming, multi-LLM support (Anthropic + Mistral)
- **Takeaway**: Clean UI for managing agent sessions, task scheduling, file visibility

### 2. BTW A1 (btw-so/btw ft-writing-machine)
- Task-based agent architecture: every interaction = "agentic task" with persistent message history
- **Sandbox separation**: Agent loop (logic/agent.js) handles LLM reasoning; sandbox execution (logic/sandboxTools.js) runs code on Hetzner VMs (Ubuntu, 2 vCPU, 4GB RAM) via SSH
- 30 tool-call limit (MAX_STEPS), context pruning at 40 messages via summarization
- Cron via "chain scheduling" — each completed run schedules next + failsafe 60s poller
- Manual approval in interactive mode, auto-approve in scheduled runs
- User extensions load from sandbox: ~/.a1/skills/, ~/.a1/tools/
- **Takeaway**: Clean separation of brain (reasoning) from hands (execution sandbox), approval modes, tool-call limits

### 3. OpenClaw (openclaw/openclaw)
- 196K stars, gold standard for personal AI assistants
- **Soul system**: SOUL.md injected as prompt context — declarative personality/instructions
- **Memory**: Session-based with pruning and /compact for summarization
- **Event system**: signal/ for events, hooks/ for lifecycle
- **Cron + heartbeat**: Dedicated cron/ system, wakeups
- **Multi-agent**: Isolated agents with workspaces, per-agent sessions, AGENTS.md config
- **Skills**: ClawHub registry — bundled, managed, workspace skills
- **20+ messaging channels**: WhatsApp, Telegram, Slack, Discord, Signal, etc.
- **Context management**: Session pruning, compaction, per-session model + thinking levels
- **Security**: Pairing-based DM access, openclaw doctor for audits
- **Takeaway**: Soul/memory/cron/event architecture is the reference design

### 4. lynaghk/vibe
- ~1200 lines of Rust using Apple Virtualization Framework
- Boots Linux VMs in ~10s on M1, VirtioFS for fast file sharing
- Copy-on-write disk images (20 GiB default, 2.5 GiB actual)
- Mounts: working directory + package caches + LLM credentials (configurable)
- --script and --send for automated command execution
- **Takeaway**: Lightweight fast local VMs for sandboxing. For Linux: use Docker/QEMU/KVM

### 5. Koyeb
- Serverless container platform with Firecracker microVMs on bare metal
- Docker containers, Git-driven deploys, autoscaling, scale-to-zero
- **Not ideal for sandbox runtime**: no Docker-in-Docker, no SSH, cold-start latency
- Better alternatives: E2B (purpose-built AI sandboxes), Modal, Fly.io
- **Takeaway**: Good for hosting the brain service, not for execution sandbox

---

## High-Level Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                      ENTRY POINTS                           │
│  CLI  │  Web App  │  Telegram  │  API  │  Cron  │  Events  │
└───────┴─────┬─────┴───────────┴───────┴────────┴──────────┘
              │
              ▼
┌─────────────────────────────────────────────────────────────┐
│               ORCHESTRATOR (Host Process)                    │
│  Message Router │ Event Queue │ Trigger Dispatcher           │
│  Heartbeat Monitor │ Budget Manager │ Health Monitor         │
└─────────────────────────┬───────────────────────────────────┘
              │
              ▼
┌─────────────────────────────────────────────────────────────┐
│              BRAIN SANDBOX (Isolated Container/VM)           │
│  ┌──────────┐ ┌──────────┐ ┌──────────┐ ┌───────────────┐  │
│  │  Soul     │ │  Memory  │ │  Context │ │  Agent Loop   │  │
│  │  Manager  │ │  Manager │ │  Engine  │ │  (Swappable)  │  │
│  └──────────┘ └──────────┘ └──────────┘ └───────────────┘  │
│  ┌──────────┐ ┌──────────┐ ┌──────────┐ ┌───────────────┐  │
│  │  Task    │ │  Cron    │ │  Trace   │ │  Guardrails   │  │
│  │  Manager │ │  Manager │ │  Logger  │ │  & Limits     │  │
│  └──────────┘ └──────────┘ └──────────┘ └───────────────┘  │
│  No file system — only LLM APIs + DB access + sandbox API   │
└─────────────────────────┬───────────────────────────────────┘
              │ (API over unix socket / HTTP)
              ▼
┌─────────────────────────────────────────────────────────────┐
│              EXECUTION SANDBOX (Isolated Container/VM)       │
│  File System │ MCP Servers │ Skills │ Tool Execution         │
│  Browser │ Code Runner │ File Exposure (secure)              │
└─────────────────────────────────────────────────────────────┘
              │
              ▼
┌─────────────────────────────────────────────────────────────┐
│                    DATA LAYER (Swappable)                    │
│  SQLite (local) ←→ PostgreSQL (remote)                      │
│  Traces │ Memory │ Tasks │ Sessions │ Metrics │ Budgets      │
└─────────────────────────────────────────────────────────────┘
```

**Key change from v1**: Both the brain AND execution run in sandboxes locally.
The orchestrator is a thin host process that manages sandbox lifecycles, budget
enforcement, and routing. It has no LLM access itself — it just coordinates.

---

## Component Specifications

### 1. Soul Management
*Pattern: OpenClaw SOUL.md + AGENTS.md*

```
~/.lovelace/soul/
├── SOUL.md          # Identity, personality, values, communication style
├── RULES.md         # Hard constraints, do's and don'ts
└── SKILLS.md        # Available skill descriptions for context
```

- SOUL.md injected into every system prompt as preamble
- Versioned in DB — every edit creates new version with timestamp
- Agent can propose edits to its own soul (self-evolution) but requires human approval
- Rollback: `lovelace soul rollback --version <n>`

### 2. Memory Management
*Pattern: OpenClaw session pruning + Mission Control MEMORY.md + WORKING.md*

Three tiers:
- **Working Memory**: Current task context. Auto-pruned via summarization at 40 messages
- **Episodic Memory**: Completed task summaries in DB. Embedding-searchable
- **Long-term Memory**: Stable facts, preferences, patterns. Agent-writable, human-editable, versioned

```python
class MemoryManager:
    async def get_working_context(self, task_id: str) -> str
    async def compact_working_memory(self, task_id: str) -> str
    async def search_episodic(self, query: str, top_k: int = 5) -> list[Episode]
    async def get_long_term(self) -> str
    async def update_long_term(self, content: str, requires_approval: bool = True)
```

Embeddings: Mistral Embeddings API (same vendor as LLM), local sentence-transformers fallback.

### 3. Task Management
*Pattern: BTW agentic_tasks + Hourglass kanban*

```python
@dataclass
class Task:
    id: str
    title: str
    status: Literal["pending", "in_progress", "completed", "failed", "paused"]
    trigger: Literal["manual", "cron", "event", "api"]
    messages: list[Message]      # full conversation history (JSONB)
    parent_task_id: str | None   # sub-tasks
    approval_mode: Literal["manual", "auto", "semi_auto"]
    budget_max_tokens: int = 10_000_000  # 10M default, overridable per task
    tokens_used: int = 0                  # running total across all loops
    created_at: datetime
    completed_at: datetime | None
    metadata: dict
```

- Fundamental unit of work — every interaction creates or resumes a task
- Agent can create sub-tasks and query other tasks' status/results
- Kanban view in web app: pending → in_progress → completed → failed

### 4. Cron Management
*Pattern: BTW chain scheduling + failsafe poller*

```python
@dataclass
class CronJob:
    id: str
    expression: str        # cron expression
    timezone: str
    task_template: dict    # template for task creation on trigger
    enabled: bool
    last_run: datetime
    next_run: datetime
    approval_mode: str     # "auto" by default for cron
```

- Chain scheduling: on completion, schedule next run
- Failsafe poller: every 60s check for missed runs
- Cron runs auto-approve tool calls by default

### 5. Main Agentic Loop (Swappable)
*Pattern: BTW agent.js + OpenClaw Pi agent*

```python
class AgentLoop(Protocol):
    async def run(self, task: Task, tools: list[Tool], context: str) -> AgentResult

class MistralAgentLoop(AgentLoop):
    """Initial implementation — Mistral API"""
    model: str = "mistral-large-latest"
    max_steps: int = 30

class AnthropicAgentLoop(AgentLoop): ...   # Future
class OpenAIAgentLoop(AgentLoop): ...      # Future
```

- Interface-based: start with Mistral, swap later
- Tool-call loop: LLM → tool call → execute → result → LLM → ... until done or limit
- MAX_STEPS = 30 (configurable per task)

### 6. Context Engine
*Pattern: BTW transformContext + OpenClaw session compaction*

Pruning triggers at **40% of the model's max context window**, not a fixed message count.
This adapts automatically when swapping models (e.g., 32K model prunes at 12.8K tokens,
128K model prunes at 51.2K tokens).

```python
# Model context limits (tokens)
MODEL_CONTEXT_LIMITS = {
    "mistral-large-latest": 128_000,
    "mistral-small-latest": 32_000,
    "claude-sonnet-4-20250514": 200_000,
    "gpt-4o": 128_000,
}

class ContextEngine:
    prune_threshold: float = 0.40  # prune when context hits 40% of model max

    async def assemble(self, task: Task, model: str) -> list[Message]:
        # 1. System prompt = SOUL.md + RULES.md
        # 2. Long-term memory summary
        # 3. Working memory (task messages)
        # 4. Available tools description
        # 5. Related task summaries (if agent requested cross-task context)

    async def maybe_prune(self, messages: list[Message], model: str) -> list[Message]:
        """If total tokens > 40% of model max, summarize older messages.
        Uses a smaller/cheaper LLM for summarization to save budget.
        Preserves the most recent messages untouched — only summarizes older ones.
        The 40% threshold leaves room for the model's response + tool results."""
        max_tokens = MODEL_CONTEXT_LIMITS.get(model, 128_000)
        threshold = int(max_tokens * self.prune_threshold)
        current_tokens = self._count_tokens(messages)
        if current_tokens > threshold:
            return await self._summarize_older(messages, threshold)
        return messages

    def _count_tokens(self, messages: list[Message]) -> int:
        """Approximate token count (tiktoken or model-specific tokenizer)"""
```

### 7. Heartbeat & Lifecycle
*Pattern: OpenClaw presence + laptop-aware design*

```python
class HeartbeatManager:
    interval_seconds: int = 30

    async def start(self)
    async def stop(self)
    def is_alive(self) -> bool
    def on_shutdown(self, callback: Callable)
```

- Writes heartbeat to DB every 30s
- On startup: detect orphaned tasks (last heartbeat too old), offer to resume
- On shutdown: pause running tasks, save state, cleanup
- Signal handlers for SIGTERM/SIGINT for graceful shutdown

### 8. Triple-Layer Sandbox Architecture
*Pattern: BTW Hetzner VMs + lynaghk/vibe + swappable*

Three layers, not two:

| Aspect | Orchestrator (Host) | Brain Sandbox | Execution Sandbox |
|---|---|---|---|
| **Purpose** | Lifecycle mgmt, routing, budget | LLM reasoning, orchestration | Tool/code execution, file ops |
| **Contains** | Thin Python process, DB access | Agent loop code, soul, memory | File system, MCP servers, skills, browser |
| **File system** | Minimal (config + DB only) | **None** — no FS access | Full project file system |
| **Network** | localhost only | Outbound: LLM APIs only | Controlled by brain via API |
| **Persistence** | Config, DB | Agent code (versioned, auto-updated) | Project files, user data |
| **Risk** | Lowest (no LLM, no untrusted code) | Medium (LLM output, no FS) | Highest (executes LLM-generated code) |

```python
class Sandbox(Protocol):
    """Common interface for both brain and execution sandboxes"""
    async def execute(self, command: str, timeout: int = 60) -> ExecutionResult
    async def write_file(self, path: str, content: str) -> None
    async def read_file(self, path: str) -> str
    async def list_files(self, path: str) -> list[str]
    async def expose_port(self, port: int) -> str  # returns URL
    async def is_alive(self) -> bool
    async def start(self) -> None
    async def stop(self) -> None

class DockerSandbox(Sandbox): ...    # Linux dev + CI
class QEMUSandbox(Sandbox): ...      # Linux prod (KVM)
class E2BSandbox(Sandbox): ...       # Cloud (purpose-built AI sandbox)
class ModalSandbox(Sandbox): ...     # Cloud alternative
```

**Local mode:**
- Orchestrator = direct Python process on host
- Brain = Docker container (no volume mounts except agent code read-only)
- Execution = Docker container (project files mounted)

**Cloud mode:**
- Orchestrator = lightweight container service
- Brain = E2B/Modal sandbox (no FS)
- Execution = E2B/Modal sandbox (with persistent volume)

Communication: Unix socket (local) or HTTP API (remote) between orchestrator↔brain↔execution.

**Why sandbox the brain too?**
The agent loop executes LLM-generated tool calls and manages its own code updates.
Sandboxing it prevents a rogue agent from accessing the host filesystem, credentials
outside its scope, or other processes. The brain sandbox has NO file system — it can
only talk to LLM APIs (outbound) and the execution sandbox (via API).

### 9. Approval System
*Pattern: BTW manual/auto modes*

```python
class ApprovalMode(Enum):
    MANUAL = "manual"       # User approves each tool call
    AUTO = "auto"           # All auto-approved (cron default)
    SEMI_AUTO = "semi_auto" # Safe tools auto, dangerous manual

DANGEROUS_TOOLS = {"shell_exec", "file_delete", "network_request", "sandbox_expose"}

class ApprovalManager:
    async def check(self, tool_call: ToolCall, mode: ApprovalMode) -> bool
    async def request_approval(self, tool_call: ToolCall) -> bool
```

### 10. Event Bus
*Pattern: OpenClaw signal/ + hooks/*

```python
class EventBus:
    async def emit(self, event: Event) -> None
    def subscribe(self, event_type: str, handler: Callable) -> None
    def unsubscribe(self, event_type: str, handler: Callable) -> None

# Core event types:
# task.created, task.completed, task.failed, task.paused
# cron.triggered, cron.missed
# message.received.<channel>  (web, cli, telegram, api)
# sandbox.file_changed, sandbox.started, sandbox.stopped
# heartbeat.missed, heartbeat.restored
# agent.tool_call, agent.tool_result, agent.error, agent.circuit_break
# memory.updated, soul.updated
# webhook.<name>
```

- In-process asyncio pub/sub for local mode
- All events logged to DB for audit
- Future: Redis/NATS for distributed mode

### 11. Trigger System
*Pattern: OpenClaw multi-channel activation + BTW message router*

```python
class TriggerDispatcher:
    async def handle_manual(self, message: str, user_id: str, channel: str) -> Task
    async def handle_cron(self, cron_job: CronJob) -> Task
    async def handle_event(self, event_name: str, payload: dict) -> Task
    async def handle_api(self, request: APIRequest) -> Task
```

All triggers create or resume a Task — unified execution path.

### 12. Cross-Task Access
*Pattern: OpenClaw sessions_list/sessions_history/sessions_send*

Agent tools:
- `tasks_list(status_filter?)` → list tasks
- `tasks_get(task_id)` → full task detail + messages
- `tasks_send(task_id, message)` → inject message into another task
- `tasks_create(title, description)` → create sub-task

### 13. Secure File Exposure
- Execution sandbox owns the file system
- Brain accesses files via Sandbox protocol
- User access: lightweight file server in sandbox with token-based auth
- `sandbox.expose_port(8080)` returns tunneled URL
- Tokens are time-limited, single-use or session-scoped

### 14. Self-Improvement & Versioning (Auto-Update with Safety Net)

```
~/.lovelace/
├── soul/              # SOUL.md, RULES.md (versioned in DB)
├── skills/            # Custom skills agent created
├── tools/             # Custom tools agent created
├── versions/          # Agent loop versions
│   ├── v1/
│   ├── v2/            # Agent-created improvement
│   └── current -> v2  # Symlink to active version
└── config.toml
```

**Auto-update model** (no user approval gate — ship fast, auto-rollback on failure):

```python
class SelfUpdateManager:
    """Agent auto-deploys its own improvements. User is informed, not asked."""

    async def deploy_update(self, new_code: str, description: str) -> UpdateResult:
        """
        1. Save current version as rollback target
        2. Write new version to versions/vN+1/
        3. Update 'current' symlink to new version
        4. Report diff to user (via web dashboard + event bus notification)
        5. On next agent loop startup, use new version
        """

    async def health_check_after_update(self, version: str) -> bool:
        """
        After deploying, the orchestrator monitors the first 3 loop runs:
        - If any run crashes/errors → auto-rollback to previous version
        - If circuit breaker triggers → auto-rollback
        - If budget burn rate spikes >3x baseline → auto-rollback
        Report the rollback to user with reason.
        """

    async def rollback(self, to_version: str, reason: str) -> None:
        """Revert symlink + notify user with diff of what was rolled back"""
```

Flow:
1. Agent writes improved code → **auto-deployed immediately** (no approval gate)
2. Diff is posted to user via dashboard notification / Telegram / event
3. Orchestrator monitors next 3 runs as a "canary window"
4. If anything breaks (crash, circuit break, budget spike) → **auto-rollback**
5. User can also manually rollback anytime: `lovelace rollback --version v1`
6. All versions + diffs stored in DB for full audit trail

This is "deploy fast, rollback safe" — the agent iterates quickly on itself,
but the orchestrator acts as a safety net that catches regressions automatically.

### 15. Traces, Metrics & System Health
*Pattern: Jarvis agent — entropy and industrial engineering metrics*

```python
class TraceLogger:
    async def log_turn(self, task_id, turn, messages, tool_calls, tokens, duration_ms)
    async def log_error(self, task_id, error, context)
    async def log_metric(self, name: str, value: float, tags: dict)

class SystemHealthMonitor:
    """Industrial-engineering-inspired metrics for overall system health"""

    async def compute_entropy(self) -> float:
        """Shannon entropy of task outcomes — measures system predictability.
        Low entropy = system is consistent (most tasks succeed or most fail).
        High entropy = system is unpredictable (mixed outcomes).
        Healthy range: low entropy with high success rate."""

    async def compute_throughput(self) -> dict:
        """Tasks completed per hour/day, tokens consumed per task (efficiency)"""

    async def compute_cycle_time(self) -> dict:
        """Average time from task creation to completion, broken by trigger type"""

    async def compute_defect_rate(self) -> float:
        """Percentage of tasks that fail or require circuit-break intervention"""

    async def compute_utilization(self) -> float:
        """Ratio of active processing time vs idle time"""

    async def compute_rework_rate(self) -> float:
        """How often tasks are retried or require user correction"""

    async def compute_budget_burn_rate(self) -> dict:
        """Token spend velocity — current rate vs budget ceiling"""

    async def compute_drift_score(self) -> float:
        """How much agent behavior has diverged from baseline (soul adherence).
        Compares recent tool-call patterns and output style against a baseline
        snapshot. High drift = agent may be going off-rails."""

    async def get_health_report(self) -> HealthReport:
        """Composite health score combining all metrics above.
        Returns: overall_score (0-100), per-metric breakdown, trend arrows"""
```

DB tables: traces, metrics, health_snapshots
- Every agent turn: full input/output, tool calls, token count, duration
- Aggregates: tokens/day, tokens/task, tool calls/task, error rate
- **System health metrics** (computed periodically + on-demand):
  - **Entropy**: Shannon entropy of task outcome distribution
  - **Throughput**: tasks/hour, tokens/task efficiency
  - **Cycle time**: creation→completion latency
  - **Defect rate**: % failed/circuit-broken tasks
  - **Utilization**: active vs idle ratio
  - **Rework rate**: retries and corrections
  - **Budget burn rate**: token spend velocity vs ceiling
  - **Drift score**: behavioral divergence from soul baseline
- Health report exposed in web dashboard + API + periodic self-check by agent
- Agent can improve its own health metrics over time as a meta-goal

### 16. Swappable Database

```python
class Database(Protocol):
    async def execute(self, query: str, params: list) -> Any
    async def fetch_one(self, query: str, params: list) -> dict | None
    async def fetch_all(self, query: str, params: list) -> list[dict]
```

- SQLAlchemy Core (not ORM) for dialect-agnostic SQL
- Alembic for migrations
- Config: `database_url = "sqlite:///~/.lovelace/lovelace.db"` → swap to PG URL

### 17. MCP Servers
- Run **inside execution sandbox** (need file system + network)
- Brain calls MCP tools via Sandbox.execute()
- Config: `~/.lovelace/mcp/mcp_config.json` in execution sandbox

### 18. Budget Management Service

Budget management is a first-class service, not just a guardrail. Two tiers:

```python
@dataclass
class BudgetConfig:
    """Two-tier budget system"""
    # Per agent-loop invocation (single run of the loop)
    max_tokens_per_loop: int = 100_000          # 100K tokens per loop run
    # Per task (a task may span multiple loop invocations)
    max_tokens_per_task: int = 10_000_000        # 10M tokens per task

class BudgetManager:
    """Runs in the orchestrator — the brain cannot bypass it"""

    async def check_loop_budget(self, task_id: str, loop_id: str) -> BudgetStatus:
        """Called before each LLM call. Returns PROCEED, WARN (>80%), or EXHAUSTED"""

    async def check_task_budget(self, task_id: str) -> BudgetStatus:
        """Aggregate check across all loop runs for this task"""

    async def record_usage(self, task_id: str, loop_id: str, tokens: int) -> None
        """Record token consumption after each LLM response"""

    async def get_budget_report(self, task_id: str) -> BudgetReport:
        """Breakdown: tokens used per loop, per tool call, total remaining"""

    async def set_task_budget(self, task_id: str, max_tokens: int) -> None:
        """Override budget for specific task (via API/web UI)"""
```

Budget enforcement happens in the **orchestrator**, not in the brain sandbox.
The brain requests LLM calls through the orchestrator, which meters usage.
If budget is exhausted:
- Loop budget (100K): current loop run pauses, user notified, can resume with fresh budget
- Task budget (10M): task paused, requires explicit user approval to extend

### 19. Guardrails & Circuit Breaker

```python
@dataclass
class Guardrails:
    max_tool_calls_per_minute: int = 10
    max_consecutive_errors: int = 3

class CircuitBreaker:
    """Smaller LLM evaluates if agent is stuck in a loop"""
    async def evaluate(self, recent_turns: list[Turn]) -> Literal["continue", "pause", "abort"]
```

- Rate limiter on tool calls per minute (prevents runaway)
- 3 consecutive errors → circuit break → notify user
- Smaller LLM (Mistral Small) for loop detection
- Budget enforcement is separate (see BudgetManager above)

### 19. Web App (Default Dashboard)
*Pattern: Hourglass UI*

FastAPI backend serving:
- **Tasks kanban**: drag-drop board (pending → in_progress → completed → failed)
- **Task detail**: conversation history, tool calls, traces
- **Memory viewer**: long-term memory editor, episodic search
- **Cron manager**: create/edit/disable cron jobs
- **Metrics**: token usage, tool calls, errors, task throughput
- **Soul editor**: SOUL.md + RULES.md with version history
- **File browser**: browse execution sandbox files
- **Settings**: API keys, sandbox config, approval defaults

Tech: FastAPI + Jinja2 templates + HTMX + Tailwind CSS
- HTMX chosen over React: simpler, agent can modify templates directly, no build step
- Agent can improve the dashboard by editing Jinja templates in its own skills/

### 20. Entry Points

```python
class CLIEntryPoint:       # `lovelace chat "do X"` / `lovelace ask "question"`
class WebEntryPoint:       # FastAPI routes (always on)
class TelegramEntryPoint:  # python-telegram-bot (first messaging channel)
class APIEntryPoint:       # REST API for programmatic use
# Future: Slack, Discord, WhatsApp
```

All funnel into TriggerDispatcher → Task creation/resumption.

### 21. CLI & Installation

```bash
pip install lovelace-agent
lovelace init          # Interactive: API key, sandbox type
lovelace start         # Start brain + execution sandbox
lovelace chat "do X"   # One-shot task
lovelace web           # Open web dashboard in browser
lovelace status        # Show running tasks, heartbeat
lovelace stop          # Graceful shutdown
lovelace soul edit     # Edit SOUL.md
lovelace cron list     # List cron jobs
lovelace cron add      # Add cron job
```

- Single pip install, zero external deps for basic mode
- `lovelace init` creates ~/.lovelace/ with config, soul, DB
- Docker image auto-pulled on first sandbox use

### 22. Security Model

- Brain runs as user, no elevated privileges
- Execution sandbox fully isolated (container/VM)
- API keys in ~/.lovelace/config.toml with 0600 permissions
- Web app: localhost-only by default, token auth if exposed
- Telegram: pairing code for first connection (OpenClaw pattern)
- All tool calls logged (audit trail)
- Sandbox network: configurable allowlist (default deny-all except LLM APIs)
- File exposure: token-based, time-limited URLs

### 23. Future: Cloud SaaS

Architecture naturally extends:
- Brain → container service (Fly.io / Railway / Koyeb)
- Execution sandbox → E2B / Modal
- DB → managed PostgreSQL (Neon / Supabase)
- Entry points → multi-tenant API with user accounts
- Web app → hosted dashboard per user
- API: create agent, assign task, track progress, add comments

---

## Tech Stack

| Component | Technology | Rationale |
|---|---|---|
| Language | Python 3.11+ | User requirement |
| CLI | Typer | Modern, type-safe, auto-help |
| Web framework | FastAPI + Uvicorn | Async, fast, OpenAPI auto-docs |
| Frontend | Jinja2 + HTMX + Tailwind | No build step, agent-modifiable |
| Database | SQLAlchemy Core + Alembic | Dialect-agnostic, migration support |
| LLM (initial) | Mistral API | User requirement |
| Sandbox (local) | Docker (Linux/macOS) | Universal, simple |
| Sandbox (cloud) | E2B | Purpose-built AI sandboxes |
| Sandbox comms | Docker SDK for Python | Native, no SSH needed |
| Event bus | asyncio queues | Simple, in-process |
| Cron | APScheduler | Mature, async support |
| Telegram | python-telegram-bot | Well-maintained, async |
| Embeddings | Mistral Embeddings API | Same vendor, simple |
| Config | TOML (tomllib) | Python stdlib since 3.11 |
| Testing | pytest + pytest-asyncio | Standard |

---

## Implementation Phases

### Phase 1 — Foundation (MVP)
1. Project scaffold: Python package, Typer CLI, pyproject.toml
2. Config system (TOML loader, ~/.lovelace/ directory structure)
3. SQLite database + Alembic migrations (tasks, messages, memory, traces, cron, budgets, health)
4. Orchestrator: thin host process (router, sandbox lifecycle manager)
5. Docker-based brain sandbox (no FS, receives work via API)
6. Docker-based execution sandbox (project files mounted)
7. Soul system (SOUL.md loading, injection, versioning)
8. Basic Mistral agent loop (tool-call loop, runs inside brain sandbox)
9. Core tools: shell_exec, file_read, file_write, file_list (execute in execution sandbox)
10. Budget manager in orchestrator (100K per loop, 10M per task)
11. CLI entry point: `lovelace init`, `lovelace start`, `lovelace chat`
12. Heartbeat + graceful shutdown (signal handlers)
13. Basic trace logging to DB

### Phase 2 — Intelligence
1. Memory manager (working + episodic + long-term)
2. Context engine with token-based pruning (40% of model max)
3. Cron system (APScheduler + chain scheduling + failsafe poller)
4. Event bus (in-process asyncio)
5. Guardrails + circuit breaker
6. Approval system (manual/auto/semi-auto)
7. Cross-task tools (tasks_list, tasks_get, tasks_send, tasks_create)

### Phase 3 — Interface
1. Web dashboard (FastAPI + Jinja2 + HTMX + Tailwind)
2. Tasks kanban board
3. Memory viewer + soul editor
4. Cron manager UI
5. Metrics dashboard
6. File browser (sandbox files)
7. REST API entry point
8. Telegram entry point

### Phase 4 — Evolution
1. Self-improvement system (auto-update + canary window + auto-rollback)
2. System health monitor (entropy, throughput, drift, defect rate)
3. Skill system (agent creates/installs skills in sandbox)
3. MCP support in execution sandbox
4. PostgreSQL support (swappable DB)
5. E2B cloud sandbox backend
6. Multi-user API (create agent, assign task, track)
7. Additional entry points (Slack, Discord)

---

## Database Schema (Initial)

```sql
-- Core
CREATE TABLE tasks (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    trigger TEXT NOT NULL DEFAULT 'manual',
    approval_mode TEXT NOT NULL DEFAULT 'semi_auto',
    parent_task_id TEXT REFERENCES tasks(id),
    metadata JSON,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    completed_at TIMESTAMP
);

CREATE TABLE messages (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL REFERENCES tasks(id),
    role TEXT NOT NULL,  -- system, user, assistant, tool
    content TEXT,
    tool_calls JSON,
    tool_call_id TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Memory
CREATE TABLE memory_long_term (
    id TEXT PRIMARY KEY,
    content TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE memory_episodic (
    id TEXT PRIMARY KEY,
    task_id TEXT REFERENCES tasks(id),
    summary TEXT NOT NULL,
    embedding BLOB,  -- serialized vector
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Soul
CREATE TABLE soul_versions (
    id TEXT PRIMARY KEY,
    file_name TEXT NOT NULL,  -- SOUL.md, RULES.md
    content TEXT NOT NULL,
    version INTEGER NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Cron
CREATE TABLE cron_jobs (
    id TEXT PRIMARY KEY,
    expression TEXT NOT NULL,
    timezone TEXT NOT NULL DEFAULT 'UTC',
    task_template JSON NOT NULL,
    enabled BOOLEAN NOT NULL DEFAULT TRUE,
    last_run TIMESTAMP,
    next_run TIMESTAMP,
    approval_mode TEXT NOT NULL DEFAULT 'auto',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Traces
CREATE TABLE traces (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL REFERENCES tasks(id),
    turn_number INTEGER NOT NULL,
    input_messages JSON,
    output_message JSON,
    tool_calls JSON,
    tokens_used INTEGER,
    duration_ms INTEGER,
    error TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Metrics
CREATE TABLE metrics (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    value REAL NOT NULL,
    tags JSON,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Heartbeat
CREATE TABLE heartbeat (
    id INTEGER PRIMARY KEY DEFAULT 1,
    last_beat TIMESTAMP NOT NULL,
    pid INTEGER,
    status TEXT NOT NULL DEFAULT 'alive'
);

-- Budget tracking
CREATE TABLE budget_usage (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL REFERENCES tasks(id),
    loop_id TEXT NOT NULL,
    tokens_used INTEGER NOT NULL,
    model TEXT NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE budget_limits (
    id TEXT PRIMARY KEY,
    task_id TEXT REFERENCES tasks(id),  -- NULL = global default
    max_tokens_per_loop INTEGER NOT NULL DEFAULT 100000,
    max_tokens_per_task INTEGER NOT NULL DEFAULT 10000000,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- System health snapshots
CREATE TABLE health_snapshots (
    id TEXT PRIMARY KEY,
    entropy REAL,
    throughput_tasks_per_hour REAL,
    avg_cycle_time_seconds REAL,
    defect_rate REAL,
    utilization REAL,
    rework_rate REAL,
    budget_burn_rate REAL,
    drift_score REAL,
    overall_score REAL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Agent code versions
CREATE TABLE agent_versions (
    id TEXT PRIMARY KEY,
    version INTEGER NOT NULL,
    description TEXT,
    diff TEXT,           -- unified diff from previous version
    status TEXT NOT NULL DEFAULT 'active',  -- active, rolled_back, canary
    canary_runs INTEGER DEFAULT 0,          -- how many runs since deploy
    canary_failures INTEGER DEFAULT 0,
    deployed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    rolled_back_at TIMESTAMP,
    rollback_reason TEXT
);

-- Events (audit log)
CREATE TABLE events (
    id TEXT PRIMARY KEY,
    event_type TEXT NOT NULL,
    payload JSON,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
```

---

## Directory Structure

```
lovelace/
├── pyproject.toml
├── README.md
├── alembic/
│   ├── alembic.ini
│   └── versions/
├── src/
│   └── lovelace/
│       ├── __init__.py
│       ├── cli.py                 # Typer CLI
│       ├── config.py              # TOML config loader
│       │
│       ├── orchestrator/          # HOST PROCESS — thin coordinator
│       │   ├── main.py            # Orchestrator entry point
│       │   ├── router.py          # Message routing to brain sandbox
│       │   ├── budget.py          # BudgetManager (enforces token limits)
│       │   ├── health.py          # SystemHealthMonitor (entropy, metrics)
│       │   ├── heartbeat.py       # HeartbeatManager
│       │   ├── cron.py            # CronManager (APScheduler)
│       │   ├── events.py          # EventBus
│       │   ├── self_update.py     # SelfUpdateManager (auto-deploy + canary)
│       │   └── sandbox_mgr.py     # Manages brain + execution sandbox lifecycle
│       │
│       ├── brain/                 # RUNS INSIDE BRAIN SANDBOX
│       │   ├── agent_loop.py      # AgentLoop protocol + MistralAgentLoop
│       │   ├── context_engine.py  # Context assembly + token-based pruning
│       │   ├── soul.py            # Soul loading + versioning
│       │   ├── memory.py          # MemoryManager (3-tier)
│       │   ├── task.py            # Task model + TaskManager
│       │   ├── guardrails.py      # Guardrails + CircuitBreaker
│       │   └── server.py          # API server (receives work from orchestrator)
│       │
│       ├── sandbox/               # Sandbox implementations (used by orchestrator)
│       │   ├── protocol.py        # Sandbox protocol
│       │   ├── docker.py          # DockerSandbox
│       │   └── e2b.py             # E2BSandbox (future)
│       │
│       ├── tools/                 # Tool definitions (loaded into brain)
│       │   ├── shell.py           # shell_exec (executes in execution sandbox)
│       │   ├── files.py           # file_read, file_write, file_list
│       │   ├── tasks.py           # tasks_list, tasks_get, tasks_send
│       │   └── registry.py        # Tool registry
│       │
│       ├── entry/                 # Entry points (part of orchestrator)
│       │   ├── web.py             # FastAPI app + routes
│       │   ├── telegram.py        # Telegram bot
│       │   └── api.py             # REST API
│       │
│       ├── db/
│       │   ├── database.py        # Database protocol + SQLite/PG
│       │   ├── models.py          # SQLAlchemy table definitions
│       │   └── migrations.py      # Alembic helpers
│       │
│       ├── traces/
│       │   ├── logger.py          # TraceLogger
│       │   └── metrics.py         # MetricsCollector
│       │
│       └── web/
│           ├── templates/         # Jinja2 templates
│           │   ├── base.html
│           │   ├── dashboard.html
│           │   ├── tasks.html
│           │   ├── task_detail.html
│           │   ├── memory.html
│           │   ├── cron.html
│           │   ├── metrics.html   # Includes health report (entropy etc)
│           │   ├── budget.html    # Budget usage per task/loop
│           │   ├── soul.html
│           │   ├── files.html
│           │   ├── versions.html  # Agent version history + diffs
│           │   └── settings.html
│           └── static/
│               ├── htmx.min.js
│               └── styles.css     # Tailwind output
├── docker/
│   ├── Dockerfile.brain           # Brain sandbox image (minimal, no FS tools)
│   ├── Dockerfile.execution       # Execution sandbox image (full toolchain)
│   └── Dockerfile.cloud           # Combined image for cloud deploy
├── tests/
│   ├── test_agent_loop.py
│   ├── test_sandbox.py
│   ├── test_budget.py
│   ├── test_health.py
│   ├── test_self_update.py
│   ├── test_memory.py
│   ├── test_cron.py
│   └── ...
└── docs/
    └── ARCHITECTURE.md            # This file
```

---

## Design Decisions (Resolved)

| Decision | Choice | Rationale |
|---|---|---|
| Frontend | HTMX + Jinja2 + Tailwind | No build step, agent can modify templates, simpler than React |
| Sandbox (local) | Docker for both brain + execution | Universal (Linux + macOS), brain has no FS mounts |
| Sandbox (cloud) | E2B | Purpose-built for AI, sub-second spin-up, Python SDK |
| DB abstraction | SQLAlchemy Core | Dialect-agnostic without ORM overhead |
| Budget per task | 10M tokens | Generous ceiling, prevents runaway |
| Budget per loop | 100K tokens | Tight leash per invocation |
| Context pruning | 40% of model max tokens | Adapts to model, leaves room for response |
| Self-improvement | Auto-update + auto-rollback | Fast iteration, orchestrator catches regressions |
| Web app process | Part of orchestrator (host) | Simpler deployment, one process |
| Embedding model | Mistral Embeddings API | Same vendor, consistent billing |
| Cron library | APScheduler | Mature, async, timezone support |
| Config format | TOML | Python stdlib since 3.11, human-readable |
| System health | Entropy + industrial eng. metrics | Quantifiable system quality, agent can optimize |
