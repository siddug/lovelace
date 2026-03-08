"""Shell execution tool — runs commands in the execution sandbox."""

from __future__ import annotations

from lovelace.sandbox.protocol import Sandbox
from lovelace.tools.registry import Tool, ToolParameter


def create_shell_exec_tool(sandbox: Sandbox) -> Tool:
    async def shell_exec(command: str, timeout: str = "60") -> str:
        result = await sandbox.execute(command, timeout=int(timeout))
        output = ""
        if result.stdout:
            output += result.stdout
        if result.stderr:
            output += f"\nSTDERR:\n{result.stderr}"
        if result.timed_out:
            output += "\n[TIMED OUT]"
        output += f"\n[exit code: {result.exit_code}]"
        return output.strip()

    return Tool(
        name="shell_exec",
        description="Execute a shell command in the execution sandbox. Use for running programs, installing packages, or any shell operation.",
        parameters=[
            ToolParameter(name="command", type="string", description="The shell command to execute"),
            ToolParameter(
                name="timeout",
                type="string",
                description="Timeout in seconds (default: 60)",
                required=False,
            ),
        ],
        execute=shell_exec,
        dangerous=True,
    )
