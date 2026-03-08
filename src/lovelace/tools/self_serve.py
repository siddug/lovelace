"""Self-serve tools — let the agent install skills, update itself, and manage packages."""

from __future__ import annotations

import json
import logging
import subprocess
import sys
from typing import Any

from lovelace.tools.registry import Tool, ToolParameter

logger = logging.getLogger(__name__)


def create_skill_install_tool(orchestrator: Any) -> Tool:
    """Let the agent save a Python skill file to the host skills directory."""

    async def skill_install(name: str, code: str) -> str:
        try:
            path = orchestrator.skill_manager.save_skill(name, code)
            # Try loading it immediately to validate
            if orchestrator.skill_manager.load_skill(name):
                count = orchestrator.skill_manager.register_skills(orchestrator._tools)
                return json.dumps({
                    "status": "installed",
                    "name": name,
                    "path": str(path),
                    "tools_registered": count,
                })
            else:
                return json.dumps({
                    "status": "saved_but_load_failed",
                    "name": name,
                    "path": str(path),
                    "hint": "Check for syntax errors or missing imports",
                })
        except Exception as e:
            return f"Error installing skill: {e}"

    return Tool(
        name="skill_install",
        description=(
            "Install a custom skill on the host. The skill is a Python module with a "
            "`register(registry)` function that registers Tool objects. "
            "The skill is loaded immediately and its tools become available."
        ),
        parameters=[
            ToolParameter(name="name", type="string", description="Skill name (becomes the filename, e.g. 'telegram' → telegram.py)"),
            ToolParameter(name="code", type="string", description="Full Python source code for the skill module"),
        ],
        execute=skill_install,
        dangerous=True,
    )


def create_skill_list_tool(orchestrator: Any) -> Tool:
    """Let the agent see what skills are installed."""

    async def skill_list() -> str:
        skills = orchestrator.skill_manager.list_skills()
        return json.dumps(skills, indent=2)

    return Tool(
        name="skill_list",
        description="List all installed skills and their status.",
        parameters=[],
        execute=skill_list,
        dangerous=False,
    )


def create_skill_remove_tool(orchestrator: Any) -> Tool:
    """Let the agent remove a skill."""

    async def skill_remove(name: str) -> str:
        if orchestrator.skill_manager.remove_skill(name):
            return json.dumps({"status": "removed", "name": name})
        return json.dumps({"status": "not_found", "name": name})

    return Tool(
        name="skill_remove",
        description="Remove an installed skill.",
        parameters=[
            ToolParameter(name="name", type="string", description="Skill name to remove"),
        ],
        execute=skill_remove,
        dangerous=True,
    )


def create_pip_install_tool() -> Tool:
    """Let the agent install Python packages on the host."""

    async def pip_install(packages: str) -> str:
        # Validate: only allow package names, no shell injection
        pkg_list = packages.split()
        for pkg in pkg_list:
            # Allow package names with version specifiers like 'requests>=2.0'
            clean = pkg.replace(">=", "").replace("<=", "").replace("==", "").replace("!=", "").replace(">", "").replace("<", "")
            clean = clean.replace("[", "").replace("]", "").replace(",", "")
            if not all(c.isalnum() or c in "-_." for c in clean):
                return f"Invalid package name: {pkg}"

        try:
            result = subprocess.run(
                [sys.executable, "-m", "pip", "install", "--quiet"] + pkg_list,
                capture_output=True,
                text=True,
                timeout=120,
            )
            if result.returncode == 0:
                return json.dumps({
                    "status": "installed",
                    "packages": pkg_list,
                    "output": result.stdout[:500] if result.stdout else "",
                })
            else:
                return json.dumps({
                    "status": "failed",
                    "error": result.stderr[:500] if result.stderr else "unknown error",
                })
        except subprocess.TimeoutExpired:
            return json.dumps({"status": "timeout", "packages": pkg_list})
        except Exception as e:
            return f"Error: {e}"

    return Tool(
        name="pip_install",
        description="Install Python packages on the host system using pip. Packages become available to skills and the orchestrator.",
        parameters=[
            ToolParameter(name="packages", type="string", description="Space-separated package names (e.g. 'python-telegram-bot httpx')"),
        ],
        execute=pip_install,
        dangerous=True,
    )


def create_self_update_tool(orchestrator: Any) -> Tool:
    """Let the agent deploy updates to its own code."""

    async def self_update(code: str, description: str, file_path: str = "agent_loop.py") -> str:
        try:
            result = await orchestrator.self_update.deploy_update(
                new_code=code,
                description=description,
                file_path=file_path,
            )
            return json.dumps({
                "status": result.status,
                "version": result.version,
                "diff_lines": len(result.diff.splitlines()),
                "description": result.description,
            })
        except Exception as e:
            return f"Error deploying update: {e}"

    return Tool(
        name="self_update",
        description=(
            "Deploy an update to the agent's own code. The new code enters a canary window "
            "(3 runs). If any run fails, it auto-rolls back. Use this for self-improvement."
        ),
        parameters=[
            ToolParameter(name="code", type="string", description="Full new source code"),
            ToolParameter(name="description", type="string", description="What this update changes"),
            ToolParameter(name="file_path", type="string", description="File to update (default: agent_loop.py)", required=False),
        ],
        execute=self_update,
        dangerous=True,
    )


def create_health_report_tool(orchestrator: Any) -> Tool:
    """Let the agent check its own health metrics."""

    async def health_report(hours: str = "24") -> str:
        report = await orchestrator.health_monitor.get_health_report(int(hours))
        return json.dumps({
            "overall_score": report.overall_score,
            "entropy": report.entropy,
            "throughput_tasks_per_hour": report.throughput_tasks_per_hour,
            "avg_cycle_time_seconds": report.avg_cycle_time_seconds,
            "defect_rate": report.defect_rate,
            "utilization": report.utilization,
            "rework_rate": report.rework_rate,
            "budget_burn_rate": report.budget_burn_rate,
            "drift_score": report.drift_score,
        }, indent=2)

    return Tool(
        name="health_report",
        description="Get the system health report with entropy, throughput, defect rate, and other metrics.",
        parameters=[
            ToolParameter(name="hours", type="string", description="Time window in hours (default: 24)", required=False),
        ],
        execute=health_report,
        dangerous=False,
    )


def create_entry_point_tool(orchestrator: Any) -> Tool:
    """Let the agent start new entry points (Telegram, etc.) at runtime."""

    async def entry_point_start(entry_type: str, config_json: str) -> str:
        try:
            config = json.loads(config_json)
        except json.JSONDecodeError as e:
            return f"Invalid JSON config: {e}"

        if entry_type == "telegram":
            try:
                from lovelace.entry.telegram import TelegramEntryPoint
            except ImportError:
                # Try to install the package first
                result = subprocess.run(
                    [sys.executable, "-m", "pip", "install", "--quiet", "python-telegram-bot"],
                    capture_output=True, text=True, timeout=120,
                )
                if result.returncode != 0:
                    return json.dumps({
                        "status": "failed",
                        "error": "Could not install python-telegram-bot: " + (result.stderr[:300] or "unknown"),
                    })
                from lovelace.entry.telegram import TelegramEntryPoint

            token = config.get("token", "")
            if not token:
                return json.dumps({
                    "status": "failed",
                    "error": "Missing 'token' in config. Get one from @BotFather on Telegram.",
                })

            allowed_users = config.get("allowed_users")
            ep = TelegramEntryPoint(token=token, allowed_users=allowed_users)

            try:
                await orchestrator.add_entry_point(ep)
            except Exception as e:
                return json.dumps({"status": "failed", "error": str(e)})

            # Persist config so it auto-starts on next orchestrator boot
            await _save_entry_point_config(orchestrator, entry_type, config)

            return json.dumps({
                "status": "started",
                "entry_type": "telegram",
                "message": "Telegram bot is now running. Users can message the bot.",
            })
        else:
            return json.dumps({
                "status": "failed",
                "error": f"Unknown entry type: {entry_type}. Available: telegram",
            })

    return Tool(
        name="entry_point_start",
        description=(
            "Start a new message entry point at runtime. Currently supports 'telegram'. "
            "For Telegram, provide config_json with {\"token\": \"BOT_TOKEN\", \"allowed_users\": [123]} "
            "(allowed_users is optional — omit to allow anyone). "
            "The entry point persists across restarts."
        ),
        parameters=[
            ToolParameter(name="entry_type", type="string", description="Type of entry point: 'telegram'"),
            ToolParameter(name="config_json", type="string", description="JSON config for the entry point"),
        ],
        execute=entry_point_start,
        dangerous=True,
    )


def create_entry_point_list_tool(orchestrator: Any) -> Tool:
    """Let the agent see what entry points are running."""

    async def entry_point_list() -> str:
        running = [
            {"name": ep.name, "type": type(ep).__name__}
            for ep in orchestrator._entry_points
        ]

        # Also show persisted configs
        persisted = await _load_entry_point_configs(orchestrator)

        return json.dumps({
            "running": running,
            "persisted": persisted,
        }, indent=2)

    return Tool(
        name="entry_point_list",
        description="List running and configured entry points.",
        parameters=[],
        execute=entry_point_list,
        dangerous=False,
    )


async def _save_entry_point_config(orchestrator: Any, entry_type: str, config: dict) -> None:
    """Persist an entry point config to the DB events table for auto-restart."""
    await orchestrator.trace_logger.log_event(
        "entry_point.configured",
        {"entry_type": entry_type, "config": config},
    )


async def _load_entry_point_configs(orchestrator: Any) -> list[dict]:
    """Load persisted entry point configs from DB."""
    from lovelace.db.models import events
    from sqlalchemy import select

    rows = await orchestrator.db.fetch_all(
        select(events)
        .where(events.c.event_type == "entry_point.configured")
        .order_by(events.c.created_at.desc())
    )
    # Deduplicate by entry_type (latest wins)
    seen = set()
    configs = []
    for r in rows:
        payload = r.get("payload") or {}
        et = payload.get("entry_type")
        if et and et not in seen:
            seen.add(et)
            configs.append(payload)
    return configs
