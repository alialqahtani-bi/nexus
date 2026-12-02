r"""NEXUS doctor - checks that everything NEXUS needs is installed and reachable.

Run:  .\.venv\Scripts\python.exe scripts\doctor.py
Read-only: it never writes to the database or changes files. It never prints secrets.
"""
from __future__ import annotations

import importlib.util
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

REQUIRED_KEYS = [
    "NEXUS_DB_HOST", "NEXUS_DB_PORT", "NEXUS_DB_NAME",
    "NEXUS_APP_USER", "NEXUS_APP_PASSWORD",
    "NEXUS_READER_USER", "NEXUS_READER_PASSWORD",
]
OPTIONAL_KEYS = ["GEMINI_API_KEY", "NEXUS_LLM_MODEL"]
PACKAGES = ["mcp", "psycopg", "dotenv", "sqlglot", "google.genai", "pytest"]
COMPANY_FILES = ["dim_branch.csv", "dim_product.csv", "fact_sales.csv",
                 "fact_inventory.csv", "fact_opex.csv"]

PASS, WARN, FAIL = "PASS", "WARN", "FAIL"


def read_env_file(path: Path) -> dict:
    """Parse KEY=VALUE lines. Values are kept in memory only, never printed."""
    values = {}
    if not path.exists():
        return values
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip()
    return values


def check_env_keys(values: dict) -> list[tuple[str, str, str]]:
    results = []
    missing = [k for k in REQUIRED_KEYS if not values.get(k)]
    results.append((".env required keys", FAIL if missing else PASS,
                    "missing: " + ", ".join(missing) if missing else f"{len(REQUIRED_KEYS)} keys present"))
    missing_opt = [k for k in OPTIONAL_KEYS if not values.get(k)]
    results.append((".env AI keys", WARN if missing_opt else PASS,
                    "missing: " + ", ".join(missing_opt) + " (AI agents will not run)" if missing_opt
                    else "GEMINI_API_KEY and model set (values hidden)"))
    return results


def check_python():
    ok = sys.version_info >= (3, 11)
    return ("Python", PASS if ok else FAIL, platform.python_version())


def check_packages():
    missing = [p for p in PACKAGES if importlib.util.find_spec(p) is None]
    if missing:
        return ("Python packages", FAIL, "missing: " + ", ".join(missing) + " -> pip install -r requirements.txt")
    return ("Python packages", PASS, f"{len(PACKAGES)} packages importable")


def check_tool(name, label, needed_for):
    path = shutil.which(name)
    return (label, PASS if path else WARN, path or f"not found (needed for {needed_for})")


def check_powerbi():
    if platform.system() != "Windows":
        return ("Power BI Desktop", WARN, "not Windows; Power BI checks skipped")
    try:
        out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq PBIDesktop.exe"],
                             capture_output=True, text=True, timeout=15).stdout
    except Exception as exc:  # noqa: BLE001
        return ("Power BI Desktop", WARN, f"could not check: {exc}")
    running = "PBIDesktop.exe" in out
    return ("Power BI Desktop", PASS if running else WARN,
            "running" if running else "not running (open powerbi/NEXUS_AgentMonitor.pbip for live BI checks)")


def check_data_files():
    folder = ROOT / "data" / "company"
    missing = [f for f in COMPANY_FILES if not (folder / f).exists()]
    if missing:
        return ("Company CSV files", WARN, "missing; regenerate: python scripts/generate_company_data.py")
    return ("Company CSV files", PASS, f"{len(COMPANY_FILES)} files in data/company")


def check_database(values: dict):
    results = []
    try:
        import psycopg
    except ImportError:
        return [("Database", FAIL, "psycopg not installed")]
    try:
        with psycopg.connect(host=values["NEXUS_DB_HOST"], port=values["NEXUS_DB_PORT"],
                             dbname=values["NEXUS_DB_NAME"], user=values["NEXUS_READER_USER"],
                             password=values["NEXUS_READER_PASSWORD"], connect_timeout=5) as conn:
            conn.autocommit = True
            with conn.cursor() as cur:
                cur.execute("SELECT current_database(), current_setting('server_version')")
                db, version = cur.fetchone()
                results.append(("Database connection", PASS, f"{db} on PostgreSQL {version}"))
                cur.execute("SHOW default_transaction_read_only")
                ro = cur.fetchone()[0]
                results.append(("Reader is read-only", PASS if ro == "on" else FAIL, ro))
                cur.execute("SELECT table_name FROM information_schema.tables WHERE table_schema = 'mart' ORDER BY 1")
                tables = [r[0] for r in cur.fetchall()]
                needed = ["dim_branch", "dim_product", "fact_inventory", "fact_opex", "fact_sales"]
                absent = [t for t in needed if t not in tables]
                results.append(("Company tables in mart", WARN if absent else PASS,
                                "missing: " + ", ".join(absent) + " -> python scripts/load_company_data.py"
                                if absent else f"{len(tables)} tables: " + ", ".join(tables)))
                if not absent:
                    cur.execute("SELECT COUNT(*), SUM(revenue) FROM mart.fact_sales")
                    rows, revenue = cur.fetchone()
                    results.append(("Sales data", PASS if rows else WARN, f"{rows:,} rows, revenue {revenue:,.2f}"))
    except KeyError as exc:
        results.append(("Database connection", FAIL, f".env key missing: {exc}"))
    except Exception as exc:  # noqa: BLE001
        msg = str(exc).splitlines()[0] if str(exc) else type(exc).__name__
        results.append(("Database connection", FAIL, msg + " (is the PostgreSQL service running?)"))
    return results


def main() -> int:
    env_path = ROOT / ".env"
    values = read_env_file(env_path)
    results = [check_python(), check_packages()]
    if not env_path.exists():
        results.append((".env file", FAIL, f"not found at {env_path}"))
    else:
        results.append((".env file", PASS, "found (values hidden)"))
        results += check_env_keys(values)
        results += check_database(values)
    results += [
        check_data_files(),
        check_tool("git", "Git", "saving versions"),
        check_tool("npx", "Node.js (npx)", "the Power BI MCP server"),
        check_powerbi(),
    ]
    width = max(len(r[0]) for r in results)
    print("NEXUS doctor")
    print("-" * 72)
    for name, status, detail in results:
        print(f"{status:<5} {name:<{width}}  {detail}")
    print("-" * 72)
    fails = sum(r[1] == FAIL for r in results)
    warns = sum(r[1] == WARN for r in results)
    print(f"{len(results) - fails - warns} pass, {warns} warning(s), {fails} failure(s)")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
