"""Lovelace CLI — command-line interface."""

from __future__ import annotations

import asyncio
import logging
import sys

import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

app = typer.Typer(name="lovelace", help="Long-living autonomous AI agent")
console = Console()


def setup_logging(level: str = "info") -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper()),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )


@app.command()
def init():
    """Initialize Lovelace — create config, soul files, and database."""
    from lovelace.config import (
        ensure_directories,
        CONFIG_FILE,
        DEFAULT_CONFIG_TEMPLATE,
        SOUL_DIR,
        DEFAULT_SOUL,
        DEFAULT_RULES,
    )

    ensure_directories()

    if not CONFIG_FILE.exists():
        CONFIG_FILE.write_text(DEFAULT_CONFIG_TEMPLATE)
        CONFIG_FILE.chmod(0o600)
        console.print(f"[green]Created config:[/green] {CONFIG_FILE}")
    else:
        console.print(f"[yellow]Config already exists:[/yellow] {CONFIG_FILE}")

    soul_file = SOUL_DIR / "SOUL.md"
    rules_file = SOUL_DIR / "RULES.md"
    if not soul_file.exists():
        soul_file.write_text(DEFAULT_SOUL)
        console.print(f"[green]Created soul:[/green] {soul_file}")
    if not rules_file.exists():
        rules_file.write_text(DEFAULT_RULES)
        console.print(f"[green]Created rules:[/green] {rules_file}")

    # Initialize database
    async def _init_db():
        from lovelace.config import load_config
        from lovelace.db.database import Database

        config = load_config()
        db = Database(config.database_url)
        await db.connect()
        await db.create_tables()
        await db.disconnect()

    asyncio.run(_init_db())
    console.print("[green]Database initialized[/green]")

    console.print(Panel(
        "[bold green]Lovelace initialized![/bold green]\n\n"
        f"Home: ~/.lovelace/\n"
        f"Config: {CONFIG_FILE}\n"
        f"Soul: {soul_file}\n\n"
        "Next steps:\n"
        "1. Edit config.toml to set your API key (or set MISTRAL_API_KEY env var)\n"
        "2. Run: [bold]lovelace start[/bold]\n"
        "3. Run: [bold]lovelace chat \"Hello, Lovelace!\"[/bold]",
        title="Setup Complete",
    ))


@app.command()
def start(
    daemon: bool = typer.Option(False, "--daemon", "-d", help="Run in background"),
):
    """Start the Lovelace orchestrator."""
    setup_logging()

    if daemon:
        console.print("[yellow]Daemon mode not yet implemented. Running in foreground.[/yellow]")

    async def _start():
        from lovelace.config import load_config, ensure_directories
        from lovelace.orchestrator.main import Orchestrator

        ensure_directories()
        config = load_config()

        if not config.llm.api_key:
            console.print("[red]Error: No API key configured.[/red]")
            console.print("Set MISTRAL_API_KEY env var or edit ~/.lovelace/config.toml")
            raise typer.Exit(1)

        orchestrator = Orchestrator(config)
        await orchestrator.start()

        console.print("[green]Lovelace is running.[/green] Press Ctrl+C to stop.")

        try:
            while orchestrator._running:
                await asyncio.sleep(1)
        except KeyboardInterrupt:
            pass
        finally:
            await orchestrator.stop()

    asyncio.run(_start())


@app.command()
def chat(
    message: str = typer.Argument(..., help="Message to send to the agent"),
    task_id: str = typer.Option("", "--task", "-t", help="Resume existing task"),
):
    """Send a message to Lovelace and get a response."""
    setup_logging("warning")

    async def _chat():
        from lovelace.config import load_config, ensure_directories
        from lovelace.orchestrator.main import Orchestrator

        ensure_directories()
        config = load_config()

        if not config.llm.api_key:
            console.print("[red]Error: No API key. Set MISTRAL_API_KEY or edit config.toml[/red]")
            raise typer.Exit(1)

        orchestrator = Orchestrator(config)
        await orchestrator.start()

        try:
            # Create or resume task
            if not task_id:
                tid = await orchestrator.create_task(
                    title=message[:100],
                    trigger="manual",
                )
                console.print(f"[dim]Task: {tid}[/dim]")
            else:
                tid = task_id

            # Run
            with console.status("[bold blue]Thinking...[/bold blue]"):
                result = await orchestrator.run_task(tid, message)

            # Output
            console.print()
            if result.final_message:
                console.print(Panel(result.final_message, title="Lovelace", border_style="blue"))

            # Summary
            total_tool_calls = sum(len(t.tool_calls) for t in result.turns)
            console.print(
                f"[dim]Status: {result.status} | "
                f"Turns: {len(result.turns)} | "
                f"Tool calls: {total_tool_calls} | "
                f"Tokens: {result.total_tokens:,}[/dim]"
            )
        finally:
            await orchestrator.stop()

    asyncio.run(_chat())


@app.command()
def status():
    """Show current Lovelace status."""

    async def _status():
        from lovelace.config import load_config
        from lovelace.db.database import Database
        from lovelace.db.models import heartbeat, tasks
        from sqlalchemy import select, func

        config = load_config()
        db = Database(config.database_url)
        await db.connect()

        # Heartbeat
        hb = await db.fetch_one(select(heartbeat).where(heartbeat.c.id == 1))

        # Task counts
        task_counts = await db.fetch_all(
            select(tasks.c.status, func.count().label("count")).group_by(tasks.c.status)
        )

        await db.disconnect()

        # Display
        if hb:
            status_str = f"[green]{hb['status']}[/green]" if hb["status"] == "alive" else f"[red]{hb['status']}[/red]"
            console.print(f"Heartbeat: {status_str} (PID: {hb.get('pid', '?')}, last: {hb['last_beat']})")
        else:
            console.print("[yellow]No heartbeat found. Lovelace may not have been started.[/yellow]")

        if task_counts:
            table = Table(title="Tasks")
            table.add_column("Status")
            table.add_column("Count", justify="right")
            for row in task_counts:
                table.add_row(row["status"], str(row["count"]))
            console.print(table)
        else:
            console.print("[dim]No tasks yet.[/dim]")

    asyncio.run(_status())


@app.command()
def stop():
    """Stop a running Lovelace instance."""
    async def _stop():
        from lovelace.config import load_config
        from lovelace.db.database import Database
        from lovelace.db.models import heartbeat
        from sqlalchemy import select
        import os
        import signal

        config = load_config()
        db = Database(config.database_url)
        await db.connect()

        hb = await db.fetch_one(select(heartbeat).where(heartbeat.c.id == 1))
        await db.disconnect()

        if hb and hb.get("pid"):
            try:
                os.kill(hb["pid"], signal.SIGTERM)
                console.print(f"[green]Sent SIGTERM to PID {hb['pid']}[/green]")
            except OSError as e:
                console.print(f"[yellow]Could not stop PID {hb['pid']}: {e}[/yellow]")
        else:
            console.print("[yellow]No running instance found.[/yellow]")

    asyncio.run(_stop())


@app.command()
def web(
    host: str = typer.Option("127.0.0.1", "--host", "-H", help="Bind host"),
    port: int = typer.Option(8080, "--port", "-p", help="Bind port"),
):
    """Start the web dashboard and API server."""
    setup_logging()

    async def _web():
        import uvicorn
        from lovelace.config import load_config, ensure_directories
        from lovelace.orchestrator.main import Orchestrator
        from lovelace.web.app import create_app

        ensure_directories()
        config = load_config()

        if not config.llm.api_key:
            console.print("[red]Error: No API key configured.[/red]")
            console.print("Set MISTRAL_API_KEY env var or edit ~/.lovelace/config.toml")
            raise typer.Exit(1)

        orchestrator = Orchestrator(config)
        await orchestrator.start()

        fastapi_app = create_app(orchestrator=orchestrator)

        console.print(
            f"[green]Lovelace web dashboard running at[/green] "
            f"[bold]http://{host}:{port}[/bold]"
        )

        uv_config = uvicorn.Config(
            app=fastapi_app, host=host, port=port,
            log_level="info", access_log=False,
        )
        server = uvicorn.Server(uv_config)

        try:
            await server.serve()
        finally:
            await orchestrator.stop()

    asyncio.run(_web())


@app.command()
def telegram(
    token: str = typer.Option("", "--token", "-t", help="Telegram bot token (or set TELEGRAM_BOT_TOKEN env var)"),
    users: str = typer.Option("", "--users", "-u", help="Comma-separated allowed user IDs (empty = allow all)"),
    web_port: int = typer.Option(8080, "--web-port", help="Web dashboard port (0 to disable)"),
):
    """Start Lovelace with Telegram bot entry point."""
    setup_logging()

    async def _telegram():
        import os
        from lovelace.config import load_config, ensure_directories
        from lovelace.orchestrator.main import Orchestrator
        from lovelace.entry.telegram import TelegramEntryPoint

        ensure_directories()
        config = load_config()

        bot_token = token or os.environ.get("TELEGRAM_BOT_TOKEN", "")
        if not bot_token:
            console.print("[red]Error: No Telegram token. Use --token or set TELEGRAM_BOT_TOKEN[/red]")
            raise typer.Exit(1)

        if not config.llm.api_key:
            console.print("[red]Error: No API key configured.[/red]")
            raise typer.Exit(1)

        orchestrator = Orchestrator(config)
        await orchestrator.start()

        # Start Telegram entry point
        allowed_users = [int(u.strip()) for u in users.split(",") if u.strip()] if users else None
        tg = TelegramEntryPoint(token=bot_token, allowed_users=allowed_users)
        await orchestrator.add_entry_point(tg)

        console.print("[green]Lovelace + Telegram bot running.[/green] Press Ctrl+C to stop.")

        # Optionally start web dashboard too
        if web_port > 0:
            import uvicorn
            from lovelace.web.app import create_app

            fastapi_app = create_app(orchestrator=orchestrator)
            console.print(f"[green]Web dashboard at[/green] [bold]http://127.0.0.1:{web_port}[/bold]")

            uv_config = uvicorn.Config(
                app=fastapi_app, host="127.0.0.1", port=web_port,
                log_level="info", access_log=False,
            )
            server = uvicorn.Server(uv_config)
            try:
                await server.serve()
            finally:
                await orchestrator.stop()
        else:
            try:
                while orchestrator._running:
                    await asyncio.sleep(1)
            except KeyboardInterrupt:
                pass
            finally:
                await orchestrator.stop()

    asyncio.run(_telegram())


@app.command(name="soul")
def soul_cmd(
    action: str = typer.Argument("show", help="Action: show, edit"),
):
    """View or edit the soul configuration."""
    from lovelace.config import SOUL_DIR

    soul_file = SOUL_DIR / "SOUL.md"
    rules_file = SOUL_DIR / "RULES.md"

    if action == "show":
        if soul_file.exists():
            console.print(Panel(soul_file.read_text(), title="SOUL.md"))
        if rules_file.exists():
            console.print(Panel(rules_file.read_text(), title="RULES.md"))
    elif action == "edit":
        import subprocess
        editor = typer.get_text_editor()
        subprocess.run([editor, str(soul_file)])
    else:
        console.print(f"[red]Unknown action: {action}[/red]")


if __name__ == "__main__":
    app()
