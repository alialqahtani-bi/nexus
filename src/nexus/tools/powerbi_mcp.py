"""Power BI MCP tool for NEXUS agents.

Wraps Microsoft's Power BI Authoring MCP server (local, stdio).
Read-only by default: the server is started with --readonly, so no
agent can change the semantic model through this tool.
"""
from __future__ import annotations

import csv
import io
import json
import os
import time
from dataclasses import dataclass

from mcp import Client, StdioServerParameters

PACKAGE = "@microsoft/powerbi-modeling-mcp@latest"

# The server process gets a minimal environment; pass what npx needs on Windows.
_ENV_KEYS = [
    "PATH", "PATHEXT", "SystemRoot", "SystemDrive", "windir", "COMSPEC",
    "APPDATA", "LOCALAPPDATA", "USERPROFILE", "HOMEDRIVE", "HOMEPATH",
    "TEMP", "TMP", "ProgramFiles", "ProgramFiles(x86)", "ProgramData",
    "USERNAME", "OS", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE",
]


class PowerBIMCPError(RuntimeError):
    """Raised when the Power BI MCP server reports an error."""


@dataclass
class ToolCall:
    """One audited call to the MCP server."""
    tool: str
    operation: str
    duration_ms: float
    ok: bool
    error: str | None = None


def _clean_header(name: str) -> str:
    """'[Total Runs]' -> 'Total Runs', 'agent_runs[Agent]' -> 'Agent'."""
    name = name.strip().lstrip("\ufeff")
    if "[" in name and name.endswith("]"):
        name = name[name.rfind("[") + 1:-1]
    return name


def _to_number(value: str):
    """Convert '12' -> 12 and '18.5' -> 18.5; leave other text unchanged."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return value
    if number.is_integer() and "." not in value and "e" not in value.lower():
        return int(number)
    return number


def parse_dax_csv(text: str) -> list[dict]:
    """Turn the CSV text returned by a DAX query into a list of row dicts."""
    text = (text or "").strip().lstrip("\ufeff")
    if not text:
        return []
    rows = [row for row in csv.reader(io.StringIO(text)) if row]
    header = [_clean_header(h) for h in rows[0]]
    return [{h: _to_number(v) for h, v in zip(header, row)} for row in rows[1:]]


def _split_content(result) -> tuple[list[str], list[str]]:
    """Separate plain text blocks from embedded resource blocks."""
    texts, resources = [], []
    for block in result.content or []:
        text = getattr(block, "text", None)
        if text:
            texts.append(text)
            continue
        res_text = getattr(getattr(block, "resource", None), "text", None)
        if res_text:
            resources.append(res_text)
    return texts, resources


class PowerBIMCP:
    """Async client for the Power BI Authoring MCP server.

    Usage:
        async with PowerBIMCP() as pbi:
            await pbi.connect()
            rows = await pbi.execute_dax("EVALUATE ROW(\"x\", 1)")
    """

    def __init__(self, readonly: bool = True) -> None:
        args = ["/c", "npx", "-y", PACKAGE, "--start", "--accepteula"]
        if readonly:
            args.append("--readonly")
        self.readonly = readonly
        self._server = StdioServerParameters(
            command="cmd",
            args=args,
            env={k: os.environ[k] for k in _ENV_KEYS if k in os.environ},
        )
        self._client = None
        self.calls: list[ToolCall] = []
        self.connected_port: int | None = None

    async def __aenter__(self) -> "PowerBIMCP":
        self._client = Client(self._server)
        await self._client.__aenter__()
        return self

    async def __aexit__(self, *exc_info) -> None:
        if self._client is not None:
            await self._client.__aexit__(*exc_info)
            self._client = None

    def _log(self, tool: str, operation: str, start: float, ok: bool,
             error: str | None = None) -> None:
        duration = (time.perf_counter() - start) * 1000
        self.calls.append(ToolCall(tool, operation, round(duration, 1), ok, error))

    async def _call(self, tool: str, request: dict) -> tuple[str, str]:
        if self._client is None:
            raise PowerBIMCPError("Use 'async with PowerBIMCP() as pbi:' first.")
        operation = request.get("operation") or request.get("Operation", "")
        start = time.perf_counter()
        try:
            result = await self._client.call_tool(tool, {"request": request})
        except Exception as exc:
            self._log(tool, operation, start, False, str(exc))
            raise
        texts, resources = _split_content(result)
        if result.is_error:
            message = "\n".join(texts + resources)
            self._log(tool, operation, start, False, message)
            raise PowerBIMCPError(f"{tool}.{operation} failed: {message}")
        self._log(tool, operation, start, True)
        return "\n".join(texts), "\n".join(resources)

    async def list_instances(self) -> list[dict]:
        """Power BI Desktop instances currently open on this machine."""
        text, resource = await self._call(
            "connection_operations", {"operation": "ListLocalInstances"})
        return json.loads(text or resource).get("data") or []

    async def connect(self, port: int | None = None, title_hint: str = "NEXUS") -> int:
        """Connect to Power BI Desktop. Finds the port automatically if not given."""
        if port is None:
            instances = await self.list_instances()
            if not instances:
                raise PowerBIMCPError("Power BI Desktop is not open.")
            chosen = next(
                (i for i in instances
                 if title_hint.upper() in str(i.get("parentWindowTitle", "")).upper()),
                instances[0],
            )
            port = int(chosen["port"])
        await self._call("connection_operations",
                         {"operation": "Connect",
                          "connectionString": f"Data Source=localhost:{port}"})
        self.connected_port = port
        return port

    async def execute_dax(self, query: str) -> list[dict]:
        """Run a DAX query and return its rows as dicts."""
        text, resource = await self._call(
            "dax_query_operations", {"Operation": "Execute", "Query": query})
        return parse_dax_csv(resource or text)