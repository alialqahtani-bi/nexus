"""NEXUS - Power BI MCP smoke test."""
import asyncio
import csv
import io
import json
import os
import sys

from mcp import Client, StdioServerParameters

EXPECTED = {
    "Total Runs": 12,
    "Successful": 10,
    "Failed": 2,
    "Total Tokens": 12650,
    "Avg Duration Sec": 18.5,
    "Total Retries": 4,
}

DAX = (
    "EVALUATE ROW("
    '"Total Runs", COUNTROWS(agent_runs), '
    '"Successful", CALCULATE(COUNTROWS(agent_runs), agent_runs[Status] = "Success"), '
    '"Failed", CALCULATE(COUNTROWS(agent_runs), agent_runs[Status] = "Failed"), '
    '"Total Tokens", SUM(agent_runs[Tokens]), '
    '"Avg Duration Sec", AVERAGE(agent_runs[DurationSec]), '
    '"Total Retries", SUM(agent_runs[Retries]))'
)

ENV_KEYS = [
    "PATH", "PATHEXT", "SystemRoot", "SystemDrive", "windir", "COMSPEC",
    "APPDATA", "LOCALAPPDATA", "USERPROFILE", "HOMEDRIVE", "HOMEPATH",
    "TEMP", "TMP", "ProgramFiles", "ProgramFiles(x86)", "ProgramData",
    "USERNAME", "OS", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE",
]

SERVER = StdioServerParameters(
    command="cmd",
    args=["/c", "npx", "-y", "@microsoft/powerbi-modeling-mcp@latest",
          "--start", "--readonly", "--accepteula"],
    env={k: os.environ[k] for k in ENV_KEYS if k in os.environ},
)


def text_of(result):
    parts = []
    for block in result.content or []:
        text = getattr(block, "text", None)
        if not text:
            res = getattr(block, "resource", None)
            text = getattr(res, "text", None)
        if text:
            parts.append(text)
    if not parts:
        print("DEBUG blocks:", [type(b).__name__ for b in (result.content or [])])
        print("DEBUG raw:", repr(result)[:800])
    return "\n".join(parts)


async def call(client, tool, request):
    result = await client.call_tool(tool, {"request": request})
    text = text_of(result)
    if result.is_error:
        raise RuntimeError(tool + " failed: " + text)
    return text


def parse_csv(text):
    lines = [line for line in text.strip().splitlines() if line.strip()]
    rows = list(csv.reader(io.StringIO("\n".join(lines[-2:]))))
    header = [h.strip().strip("[]") for h in rows[0]]
    return dict(zip(header, rows[1]))


def pick_instance(instances):
    for inst in instances:
        if "NEXUS" in str(inst.get("parentWindowTitle", "")).upper():
            return inst
    return instances[0]


async def main():
    print("[1/4] Starting Power BI MCP server (read-only)...")
    async with Client(SERVER) as client:
        print("[2/4] Looking for Power BI Desktop...")
        listing = json.loads(await call(client, "connection_operations",
                                        {"operation": "ListLocalInstances"}))
        instances = listing.get("data") or []
        if not instances:
            print("FAIL: Power BI Desktop is not open.")
            return 1
        port = pick_instance(instances)["port"]
        print("      found Power BI Desktop on port", port)

        print("[3/4] Connecting to the model...")
        await call(client, "connection_operations",
                   {"operation": "Connect",
                    "connectionString": "Data Source=localhost:" + str(port)})

        print("[4/4] Running DAX query...")
        values = parse_csv(await call(client, "dax_query_operations",
                                      {"Operation": "Execute", "Query": DAX}))

    failures = 0
    print()
    print("Metric             Expected    Actual  Result")
    print("-" * 46)
    for name, expected in EXPECTED.items():
        try:
            actual = float(values[name])
        except (KeyError, ValueError):
            actual = float("nan")
        ok = abs(actual - expected) < 1e-9
        if not ok:
            failures += 1
        print(name.ljust(18), str(expected).rjust(9), ("%g" % actual).rjust(9),
              " PASS" if ok else " FAIL")
    print("-" * 46)
    if failures == 0:
        print("ALL CHECKS PASSED")
    else:
        print(failures, "CHECK(S) FAILED")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))