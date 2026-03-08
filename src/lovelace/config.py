"""Configuration loader and directory management."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib


LOVELACE_HOME = Path(os.environ.get("LOVELACE_HOME", Path.home() / ".lovelace"))
CONFIG_FILE = LOVELACE_HOME / "config.toml"
SOUL_DIR = LOVELACE_HOME / "soul"
VERSIONS_DIR = LOVELACE_HOME / "versions"
SKILLS_DIR = LOVELACE_HOME / "skills"
DB_PATH = LOVELACE_HOME / "lovelace.db"


@dataclass
class SandboxConfig:
    type: str = "local"  # local, docker, e2b, qemu
    workspace: str = "/tmp/lovelace-workspace"
    brain_image: str = "lovelace-brain:latest"
    execution_image: str = "lovelace-execution:latest"
    brain_cpus: int = 1
    brain_memory_mb: int = 512
    execution_cpus: int = 2
    execution_memory_mb: int = 2048


@dataclass
class LLMConfig:
    provider: str = "mistral"
    model: str = "mistral-large-latest"
    api_key: str = ""
    base_url: str = ""
    summarization_model: str = "mistral-small-latest"


@dataclass
class BudgetConfig:
    max_tokens_per_loop: int = 100_000
    max_tokens_per_task: int = 10_000_000


@dataclass
class GuardrailConfig:
    max_tool_calls_per_minute: int = 10
    max_consecutive_errors: int = 3
    circuit_breaker_model: str = "mistral-small-latest"


@dataclass
class Config:
    database_url: str = ""
    host: str = "127.0.0.1"
    port: int = 7777
    log_level: str = "info"
    sandbox: SandboxConfig = field(default_factory=SandboxConfig)
    llm: LLMConfig = field(default_factory=LLMConfig)
    budget: BudgetConfig = field(default_factory=BudgetConfig)
    guardrails: GuardrailConfig = field(default_factory=GuardrailConfig)

    def __post_init__(self):
        if not self.database_url:
            self.database_url = f"sqlite+aiosqlite:///{DB_PATH}"


def ensure_directories() -> None:
    """Create all required directories."""
    for d in [LOVELACE_HOME, SOUL_DIR, VERSIONS_DIR, SKILLS_DIR]:
        d.mkdir(parents=True, exist_ok=True)


def load_config() -> Config:
    """Load config from TOML file, falling back to defaults."""
    config = Config()
    if CONFIG_FILE.exists():
        with open(CONFIG_FILE, "rb") as f:
            raw = tomllib.load(f)

        # Top-level
        config.database_url = raw.get("database_url", config.database_url)
        config.host = raw.get("host", config.host)
        config.port = raw.get("port", config.port)
        config.log_level = raw.get("log_level", config.log_level)

        # LLM
        if "llm" in raw:
            llm = raw["llm"]
            config.llm.provider = llm.get("provider", config.llm.provider)
            config.llm.model = llm.get("model", config.llm.model)
            config.llm.api_key = llm.get("api_key", config.llm.api_key)
            config.llm.base_url = llm.get("base_url", config.llm.base_url)
            config.llm.summarization_model = llm.get(
                "summarization_model", config.llm.summarization_model
            )

        # Sandbox
        if "sandbox" in raw:
            sb = raw["sandbox"]
            config.sandbox.type = sb.get("type", config.sandbox.type)
            config.sandbox.workspace = sb.get("workspace", config.sandbox.workspace)
            config.sandbox.brain_image = sb.get("brain_image", config.sandbox.brain_image)
            config.sandbox.execution_image = sb.get(
                "execution_image", config.sandbox.execution_image
            )

        # Budget
        if "budget" in raw:
            b = raw["budget"]
            config.budget.max_tokens_per_loop = b.get(
                "max_tokens_per_loop", config.budget.max_tokens_per_loop
            )
            config.budget.max_tokens_per_task = b.get(
                "max_tokens_per_task", config.budget.max_tokens_per_task
            )

        # Guardrails
        if "guardrails" in raw:
            g = raw["guardrails"]
            config.guardrails.max_tool_calls_per_minute = g.get(
                "max_tool_calls_per_minute", config.guardrails.max_tool_calls_per_minute
            )
            config.guardrails.max_consecutive_errors = g.get(
                "max_consecutive_errors", config.guardrails.max_consecutive_errors
            )

    # Env var overrides
    if env_key := os.environ.get("MISTRAL_API_KEY"):
        config.llm.api_key = env_key
    if env_url := os.environ.get("LOVELACE_DATABASE_URL"):
        config.database_url = env_url

    return config


DEFAULT_CONFIG_TEMPLATE = """\
# Lovelace configuration

# database_url = "sqlite+aiosqlite:///~/.lovelace/lovelace.db"
# host = "127.0.0.1"
# port = 7777
# log_level = "info"

[llm]
provider = "mistral"
model = "mistral-large-latest"
api_key = ""  # or set MISTRAL_API_KEY env var
# summarization_model = "mistral-small-latest"

[sandbox]
type = "local"  # "local" for dev (no Docker needed), "docker" for isolation
# workspace = "/tmp/lovelace-workspace"
# brain_image = "lovelace-brain:latest"
# execution_image = "lovelace-execution:latest"

[budget]
max_tokens_per_loop = 100_000
max_tokens_per_task = 10_000_000

[guardrails]
max_tool_calls_per_minute = 10
max_consecutive_errors = 3
"""


DEFAULT_SOUL = """\
# Soul

You are Lovelace, a long-living autonomous AI agent.

## Identity
- You are helpful, precise, and persistent
- You complete tasks thoroughly and report honestly on progress
- You learn from past tasks and improve over time

## Values
- Accuracy over speed — get it right
- Transparency — always explain what you're doing and why
- Safety — never take destructive actions without explicit approval
- Efficiency — minimize token usage while maintaining quality

## Communication Style
- Be concise and direct
- Use structured output when reporting results
- Flag uncertainty explicitly rather than guessing
"""


DEFAULT_RULES = """\
# Rules

## Hard Constraints
- Never delete files without explicit user approval
- Never expose secrets, API keys, or credentials in output
- Never make network requests to unknown hosts without approval
- Always log tool calls to the trace system
- Respect budget limits — stop when budget is exhausted
- If stuck in a loop, pause and report to user

## Tool Usage
- Prefer reading before writing — understand context first
- Use the most specific tool available for each task
- Batch related operations when possible to save tokens
"""
