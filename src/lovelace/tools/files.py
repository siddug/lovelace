"""File operation tools — read, write, list files in the execution sandbox."""

from __future__ import annotations

from lovelace.sandbox.protocol import Sandbox
from lovelace.tools.registry import Tool, ToolParameter


def create_file_read_tool(sandbox: Sandbox) -> Tool:
    async def file_read(path: str) -> str:
        try:
            return await sandbox.read_file(path)
        except FileNotFoundError as e:
            return f"Error: {e}"

    return Tool(
        name="file_read",
        description="Read the contents of a file in the execution sandbox.",
        parameters=[
            ToolParameter(name="path", type="string", description="Absolute path to the file"),
        ],
        execute=file_read,
        dangerous=False,
    )


def create_file_write_tool(sandbox: Sandbox) -> Tool:
    async def file_write(path: str, content: str) -> str:
        try:
            await sandbox.write_file(path, content)
            return f"Successfully wrote {len(content)} bytes to {path}"
        except Exception as e:
            return f"Error writing file: {e}"

    return Tool(
        name="file_write",
        description="Write content to a file in the execution sandbox. Creates the file if it doesn't exist, overwrites if it does.",
        parameters=[
            ToolParameter(name="path", type="string", description="Absolute path to the file"),
            ToolParameter(name="content", type="string", description="Content to write"),
        ],
        execute=file_write,
        dangerous=True,
    )


def create_file_list_tool(sandbox: Sandbox) -> Tool:
    async def file_list(path: str = "/workspace") -> str:
        files = await sandbox.list_files(path)
        if not files:
            return f"No files found in {path} (or directory does not exist)"
        return "\n".join(files)

    return Tool(
        name="file_list",
        description="List files in a directory in the execution sandbox.",
        parameters=[
            ToolParameter(
                name="path",
                type="string",
                description="Directory path to list (default: /workspace)",
                required=False,
            ),
        ],
        execute=file_list,
        dangerous=False,
    )
