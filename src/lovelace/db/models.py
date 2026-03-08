"""SQLAlchemy Core table definitions."""

from __future__ import annotations

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    func,
)
from sqlalchemy.dialects.sqlite import JSON

metadata = MetaData()

tasks = Table(
    "tasks",
    metadata,
    Column("id", String, primary_key=True),
    Column("title", Text, nullable=False),
    Column("status", String, nullable=False, default="pending"),
    Column("trigger", String, nullable=False, default="manual"),
    Column("approval_mode", String, nullable=False, default="semi_auto"),
    Column("parent_task_id", String, nullable=True),
    Column("budget_max_tokens", Integer, nullable=False, default=10_000_000),
    Column("tokens_used", Integer, nullable=False, default=0),
    Column("metadata_json", JSON, nullable=True),
    Column("created_at", DateTime, server_default=func.now()),
    Column("updated_at", DateTime, server_default=func.now(), onupdate=func.now()),
    Column("completed_at", DateTime, nullable=True),
)

messages = Table(
    "messages",
    metadata,
    Column("id", String, primary_key=True),
    Column("task_id", String, nullable=False),
    Column("role", String, nullable=False),
    Column("content", Text, nullable=True),
    Column("tool_calls", JSON, nullable=True),
    Column("tool_call_id", String, nullable=True),
    Column("tokens", Integer, nullable=True),
    Column("created_at", DateTime, server_default=func.now()),
)

memory_long_term = Table(
    "memory_long_term",
    metadata,
    Column("id", String, primary_key=True),
    Column("content", Text, nullable=False),
    Column("version", Integer, nullable=False, default=1),
    Column("created_at", DateTime, server_default=func.now()),
)

memory_episodic = Table(
    "memory_episodic",
    metadata,
    Column("id", String, primary_key=True),
    Column("task_id", String, nullable=True),
    Column("summary", Text, nullable=False),
    Column("embedding", Text, nullable=True),  # JSON-serialized vector
    Column("created_at", DateTime, server_default=func.now()),
)

soul_versions = Table(
    "soul_versions",
    metadata,
    Column("id", String, primary_key=True),
    Column("file_name", String, nullable=False),
    Column("content", Text, nullable=False),
    Column("version", Integer, nullable=False),
    Column("created_at", DateTime, server_default=func.now()),
)

cron_jobs = Table(
    "cron_jobs",
    metadata,
    Column("id", String, primary_key=True),
    Column("expression", String, nullable=False),
    Column("timezone", String, nullable=False, default="UTC"),
    Column("task_template", JSON, nullable=False),
    Column("enabled", Boolean, nullable=False, default=True),
    Column("last_run", DateTime, nullable=True),
    Column("next_run", DateTime, nullable=True),
    Column("approval_mode", String, nullable=False, default="auto"),
    Column("created_at", DateTime, server_default=func.now()),
)

traces = Table(
    "traces",
    metadata,
    Column("id", String, primary_key=True),
    Column("task_id", String, nullable=False),
    Column("loop_id", String, nullable=True),
    Column("turn_number", Integer, nullable=False),
    Column("input_messages", JSON, nullable=True),
    Column("output_message", JSON, nullable=True),
    Column("tool_calls", JSON, nullable=True),
    Column("tokens_used", Integer, nullable=True),
    Column("duration_ms", Integer, nullable=True),
    Column("error", Text, nullable=True),
    Column("created_at", DateTime, server_default=func.now()),
)

metrics = Table(
    "metrics",
    metadata,
    Column("id", String, primary_key=True),
    Column("name", String, nullable=False),
    Column("value", Float, nullable=False),
    Column("tags", JSON, nullable=True),
    Column("created_at", DateTime, server_default=func.now()),
)

heartbeat = Table(
    "heartbeat",
    metadata,
    Column("id", Integer, primary_key=True, default=1),
    Column("last_beat", DateTime, nullable=False),
    Column("pid", Integer, nullable=True),
    Column("status", String, nullable=False, default="alive"),
)

budget_usage = Table(
    "budget_usage",
    metadata,
    Column("id", String, primary_key=True),
    Column("task_id", String, nullable=False),
    Column("loop_id", String, nullable=False),
    Column("tokens_used", Integer, nullable=False),
    Column("model", String, nullable=False),
    Column("created_at", DateTime, server_default=func.now()),
)

budget_limits = Table(
    "budget_limits",
    metadata,
    Column("id", String, primary_key=True),
    Column("task_id", String, nullable=True),
    Column("max_tokens_per_loop", Integer, nullable=False, default=100_000),
    Column("max_tokens_per_task", Integer, nullable=False, default=10_000_000),
    Column("created_at", DateTime, server_default=func.now()),
)

health_snapshots = Table(
    "health_snapshots",
    metadata,
    Column("id", String, primary_key=True),
    Column("entropy", Float, nullable=True),
    Column("throughput_tasks_per_hour", Float, nullable=True),
    Column("avg_cycle_time_seconds", Float, nullable=True),
    Column("defect_rate", Float, nullable=True),
    Column("utilization", Float, nullable=True),
    Column("rework_rate", Float, nullable=True),
    Column("budget_burn_rate", Float, nullable=True),
    Column("drift_score", Float, nullable=True),
    Column("overall_score", Float, nullable=True),
    Column("created_at", DateTime, server_default=func.now()),
)

agent_versions = Table(
    "agent_versions",
    metadata,
    Column("id", String, primary_key=True),
    Column("version", Integer, nullable=False),
    Column("description", Text, nullable=True),
    Column("diff", Text, nullable=True),
    Column("status", String, nullable=False, default="active"),
    Column("canary_runs", Integer, default=0),
    Column("canary_failures", Integer, default=0),
    Column("deployed_at", DateTime, server_default=func.now()),
    Column("rolled_back_at", DateTime, nullable=True),
    Column("rollback_reason", Text, nullable=True),
)

events = Table(
    "events",
    metadata,
    Column("id", String, primary_key=True),
    Column("event_type", String, nullable=False),
    Column("payload", JSON, nullable=True),
    Column("created_at", DateTime, server_default=func.now()),
)
