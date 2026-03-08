"""Orchestrator — the thin host process that coordinates everything."""

from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import datetime, timezone
from typing import Any

from lovelace.brain.agent_loop import MistralAgentLoop, AgentResult
from lovelace.brain.context_engine import ContextEngine
from lovelace.brain.guardrails import Guardrails, CircuitBreaker, GuardrailConfig, GuardrailVerdict
from lovelace.brain.health import SystemHealthMonitor
from lovelace.brain.memory import MemoryManager
from lovelace.brain.self_update import SelfUpdateManager
from lovelace.brain.skills import SkillManager
from lovelace.brain.soul import SoulManager
from lovelace.config import Config
from lovelace.db.database import Database
from lovelace.orchestrator.approval import ApprovalManager, ApprovalMode, ApprovalResult
from lovelace.orchestrator.budget import BudgetManager, BudgetStatus
from lovelace.orchestrator.events import EventBus
from lovelace.orchestrator.heartbeat import HeartbeatManager
from lovelace.traces.logger import TraceLogger
from lovelace.tools.registry import ToolRegistry
from lovelace.tools.shell import create_shell_exec_tool
from lovelace.tools.files import create_file_read_tool, create_file_write_tool, create_file_list_tool
from lovelace.tools.tasks import create_tasks_list_tool, create_tasks_get_tool, create_tasks_create_tool, create_tasks_send_tool
from lovelace.tools.self_serve import (
    create_skill_install_tool, create_skill_list_tool, create_skill_remove_tool,
    create_pip_install_tool, create_self_update_tool, create_health_report_tool,
    create_entry_point_tool, create_entry_point_list_tool,
    _load_entry_point_configs,
)
from lovelace.sandbox.protocol import Sandbox

logger = logging.getLogger(__name__)


def _create_sandbox(config: Config) -> Sandbox:
    """Factory: create the right sandbox based on config."""
    sandbox_type = config.sandbox.type
    if sandbox_type == "local":
        from lovelace.sandbox.local import LocalSandbox

        return LocalSandbox(workspace=config.sandbox.workspace)
    elif sandbox_type == "docker":
        from lovelace.sandbox.docker import DockerSandbox

        return DockerSandbox(
            image=config.sandbox.execution_image,
            name="lovelace-execution",
            cpus=config.sandbox.execution_cpus,
            memory_mb=config.sandbox.execution_memory_mb,
            network_mode="bridge",
        )
    else:
        raise ValueError(f"Unknown sandbox type: {sandbox_type}")


class Orchestrator:
    """Thin coordinator — manages sandboxes, budget, and routing."""

    def __init__(self, config: Config):
        self.config = config
        self.db = Database(config.database_url)
        self.budget = BudgetManager(
            self.db,
            default_per_loop=config.budget.max_tokens_per_loop,
            default_per_task=config.budget.max_tokens_per_task,
        )
        self.heartbeat = HeartbeatManager(self.db)
        self.trace_logger = TraceLogger(self.db)
        self.soul = SoulManager(self.db)
        self.memory = MemoryManager(self.db)
        self.context_engine = ContextEngine(self.soul, self.memory, self.db)
        self.event_bus = EventBus(trace_logger=self.trace_logger)
        self.guardrails = Guardrails(GuardrailConfig())
        self.circuit_breaker = CircuitBreaker()
        self.approval = ApprovalManager(
            mode=ApprovalMode.SEMI_AUTO,
        )
        self.health_monitor = SystemHealthMonitor(self.db)
        self.self_update = SelfUpdateManager(self.db, event_bus=self.event_bus)
        self.skill_manager = SkillManager()
        self._execution_sandbox: Sandbox | None = None
        self._agent_loop: MistralAgentLoop | None = None
        self._tools: ToolRegistry | None = None
        self._entry_points: list[Any] = []
        self._running = False

    async def start(self) -> None:
        """Initialize all systems."""
        from lovelace.config import ensure_directories

        logger.info("Starting Lovelace orchestrator...")

        # Ensure directories exist
        ensure_directories()

        # DB
        await self.db.connect()
        await self.db.create_tables()

        # Soul defaults
        self.soul.ensure_defaults()

        # Heartbeat
        self.heartbeat.on_shutdown(self._shutdown)
        await self.heartbeat.start()

        # Execution sandbox (local or docker based on config)
        self._execution_sandbox = _create_sandbox(self.config)
        await self._execution_sandbox.start()

        # Agent loop
        self._agent_loop = MistralAgentLoop(
            api_key=self.config.llm.api_key,
            model=self.config.llm.model,
            base_url=self.config.llm.base_url,
        )

        # Tools — all execute in the execution sandbox
        self._tools = ToolRegistry()
        self._tools.register(create_shell_exec_tool(self._execution_sandbox))
        self._tools.register(create_file_read_tool(self._execution_sandbox))
        self._tools.register(create_file_write_tool(self._execution_sandbox))
        self._tools.register(create_file_list_tool(self._execution_sandbox))
        self._tools.register(create_tasks_list_tool(self.db))
        self._tools.register(create_tasks_get_tool(self.db))
        self._tools.register(create_tasks_create_tool(self))
        self._tools.register(create_tasks_send_tool(self))

        # Self-serve tools — agent can improve itself
        self._tools.register(create_skill_install_tool(self))
        self._tools.register(create_skill_list_tool(self))
        self._tools.register(create_skill_remove_tool(self))
        self._tools.register(create_pip_install_tool())
        self._tools.register(create_self_update_tool(self))
        self._tools.register(create_health_report_tool(self))
        self._tools.register(create_entry_point_tool(self))
        self._tools.register(create_entry_point_list_tool(self))

        # Load any pre-existing skills
        loaded = self.skill_manager.load_all()
        if loaded:
            self.skill_manager.register_skills(self._tools)

        # Set dangerous tools on approval manager from registry
        self.approval._dangerous_tools = self._tools.dangerous_tool_names()

        self._running = True
        await self.event_bus.emit("orchestrator.started", {"sandbox": self.config.sandbox.type})
        logger.info(
            f"Lovelace orchestrator started (sandbox: {self.config.sandbox.type})"
        )

        # Auto-start persisted entry points (e.g., Telegram configured by the agent)
        await self._restore_entry_points()

    async def stop(self) -> None:
        """Graceful shutdown."""
        await self._shutdown()

    async def _restore_entry_points(self) -> None:
        """Auto-start any entry points the agent previously configured."""
        try:
            configs = await _load_entry_point_configs(self)
            for cfg in configs:
                entry_type = cfg.get("entry_type")
                config = cfg.get("config", {})
                if entry_type == "telegram":
                    token = config.get("token", "")
                    if not token:
                        continue
                    try:
                        from lovelace.entry.telegram import TelegramEntryPoint
                        allowed_users = config.get("allowed_users")
                        ep = TelegramEntryPoint(token=token, allowed_users=allowed_users)
                        await self.add_entry_point(ep)
                        logger.info("Auto-restored Telegram entry point")
                    except ImportError:
                        logger.warning("Telegram entry point configured but python-telegram-bot not installed")
                    except Exception as e:
                        logger.error(f"Failed to restore Telegram entry point: {e}")
        except Exception as e:
            logger.error(f"Failed to restore entry points: {e}")

    async def add_entry_point(self, entry_point: Any) -> None:
        """Register and start an entry point (Telegram, Slack, etc.)."""
        await entry_point.start(self)
        self._entry_points.append(entry_point)
        logger.info(f"Entry point started: {entry_point.name}")

    async def _shutdown(self) -> None:
        logger.info("Shutting down orchestrator...")
        self._running = False
        await self.event_bus.emit("orchestrator.stopping", {})
        for ep in self._entry_points:
            try:
                await ep.stop()
            except Exception as e:
                logger.error(f"Error stopping entry point {ep.name}: {e}")
        if self._execution_sandbox:
            await self._execution_sandbox.stop()
        await self.heartbeat.stop()
        await self.db.disconnect()
        logger.info("Orchestrator stopped")

    async def create_task(
        self,
        title: str,
        trigger: str = "manual",
        approval_mode: str = "semi_auto",
        parent_task_id: str | None = None,
        budget_max_tokens: int | None = None,
    ) -> str:
        """Create a new task. Returns task_id."""
        from lovelace.db.models import tasks

        task_id = str(uuid.uuid4())
        await self.db.execute(
            tasks.insert().values(
                id=task_id,
                title=title,
                status="pending",
                trigger=trigger,
                approval_mode=approval_mode,
                parent_task_id=parent_task_id,
                budget_max_tokens=budget_max_tokens or self.config.budget.max_tokens_per_task,
                tokens_used=0,
            )
        )
        await self.trace_logger.log_event("task.created", {"task_id": task_id, "title": title})
        return task_id

    async def add_message(self, task_id: str, role: str, content: str) -> str:
        """Add a message to a task's conversation."""
        from lovelace.db.models import messages

        msg_id = str(uuid.uuid4())
        await self.db.execute(
            messages.insert().values(
                id=msg_id,
                task_id=task_id,
                role=role,
                content=content,
            )
        )
        return msg_id

    async def get_task_messages(self, task_id: str) -> list[dict]:
        """Get all messages for a task."""
        from lovelace.db.models import messages
        from sqlalchemy import select

        rows = await self.db.fetch_all(
            select(messages.c.role, messages.c.content, messages.c.tool_calls, messages.c.tool_call_id)
            .where(messages.c.task_id == task_id)
            .order_by(messages.c.created_at)
        )
        result = []
        for row in rows:
            msg: dict[str, Any] = {"role": row["role"], "content": row["content"] or ""}
            if row["tool_calls"]:
                msg["tool_calls"] = row["tool_calls"]
            if row["tool_call_id"]:
                msg["tool_call_id"] = row["tool_call_id"]
            result.append(msg)
        return result

    async def run_task(self, task_id: str, user_message: str) -> AgentResult:
        """Run the agent loop for a task."""
        from lovelace.db.models import tasks

        if not self._agent_loop or not self._tools:
            raise RuntimeError("Orchestrator not started")

        # Update task status
        await self.db.execute(
            tasks.update().where(tasks.c.id == task_id).values(status="in_progress")
        )
        await self.event_bus.emit("task.started", {"task_id": task_id})

        # Add user message
        await self.add_message(task_id, "user", user_message)

        # Get conversation history
        conversation = await self.get_task_messages(task_id)

        # Check budget
        loop_id = str(uuid.uuid4())
        budget_remaining = await self.budget.remaining_for_loop(task_id, loop_id)
        if budget_remaining <= 0:
            await self.db.execute(
                tasks.update().where(tasks.c.id == task_id).values(status="paused")
            )
            await self.event_bus.emit("task.budget_exhausted", {"task_id": task_id})
            return AgentResult(
                task_id=task_id, loop_id=loop_id,
                final_message="Budget exhausted. Task paused.",
                turns=[], total_tokens=0, status="budget_exhausted",
            )

        # Assemble context with memory + soul via context engine
        assembled = await self.context_engine.assemble(
            task_id=task_id,
            task_messages=conversation,
            model=self.config.llm.model,
        )

        # Extract system prompt from assembled context (first message is system)
        system_prompt = assembled[0]["content"] if assembled and assembled[0]["role"] == "system" else self.soul.get_system_prompt()
        context_messages = assembled[1:] if assembled and assembled[0]["role"] == "system" else assembled

        # Run agent loop with guardrails and approval
        result = await self._agent_loop.run(
            task_id=task_id,
            system_prompt=system_prompt,
            messages=context_messages,
            tools=self._tools,
            budget_remaining=budget_remaining,
            guardrails=self.guardrails,
            circuit_breaker=self.circuit_breaker,
            approval_manager=self.approval,
        )

        # Record budget usage
        if result.total_tokens > 0:
            await self.budget.record_usage(
                task_id, result.loop_id, result.total_tokens, self.config.llm.model
            )

        # Log traces
        for turn in result.turns:
            await self.trace_logger.log_turn(
                task_id=task_id,
                loop_id=result.loop_id,
                turn_number=turn.turn_number,
                tool_calls=turn.tool_calls,
                tokens_used=turn.input_tokens + turn.output_tokens,
                duration_ms=turn.duration_ms,
                error=turn.error,
            )

        # Save assistant response
        if result.final_message:
            await self.add_message(task_id, "assistant", result.final_message)

        # Update task status
        final_status = "completed" if result.status == "completed" else "paused"
        update_vals: dict[str, Any] = {"status": final_status}
        if final_status == "completed":
            update_vals["completed_at"] = datetime.now(timezone.utc)
        await self.db.execute(
            tasks.update().where(tasks.c.id == task_id).values(**update_vals)
        )

        await self.event_bus.emit(
            f"task.{final_status}",
            {"task_id": task_id, "tokens": result.total_tokens, "status": result.status},
        )

        # Save episodic memory on task completion
        if final_status == "completed":
            try:
                summary = await self.memory.summarize_task(task_id)
                if summary:
                    await self.memory.save_episode(task_id, summary)
            except Exception as e:
                logger.error(f"Failed to save episodic memory for task {task_id}: {e}")

        # Record canary run for self-update system
        try:
            is_success = result.status == "completed"
            rollback_reason = await self.self_update.record_canary_run(is_success)
            if rollback_reason:
                logger.warning(f"Auto-rollback triggered: {rollback_reason}")
        except Exception as e:
            logger.error(f"Canary tracking error: {e}")

        return result
