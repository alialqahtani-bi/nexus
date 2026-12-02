# NEXUS

**Multi-agent AI analytics platform with verified insights and Power BI integration.**

> Status: early development. This README describes only what works today.

NEXUS is being built as a team of specialised AI agents that analyse business data
and report findings to management. Its core rule: **an AI agent never makes up a number.**
Every figure comes from a real query, and every KPI is checked by two independent engines
before it is reported.

## What works today

| Capability | How it is verified |
|---|---|
| **Multi-agent Q&A** (LangGraph): orchestrator, SQL analyst, SQL guard, read-only executor, writer, validator. Arabic and English questions | `.\nexus.ps1 ask "..."`; every number in the answer must exist in the query results |
| **7 analyst detectors** (sales, opex, supplier margin, dead stock, stockout, price anomaly, duplicates) | `.\nexus.ps1 detect`: **7/7 planted problems found, 100% precision, 0 false positives on clean data** |
| **Arabic executive report** (KPIs, prioritised issues, recommendations, evidence SQL) | `.\nexus.ps1 report`; no LLM is used for any number or recommendation |
| AI agent reads a Power BI semantic model through Microsoft's official Power BI MCP server (read-only) | `scripts/pbi_mcp_smoke_test.py` passes 6/6 checks |
| **Cross-engine reconciliation:** each KPI computed in PostgreSQL (SQL) and Power BI (DAX), VERIFIED only if both agree | `.\nexus.ps1 live` gives 7/7 VERIFIED |
| AST-based SQL guard: one SELECT over schema `mart`, dangerous functions blocked, row limit | 18/18 attack patterns rejected in tests |
| Least-privilege database access: read-only role with 15 s timeout | `scripts/db_security_test.py` blocks 3/3 write attempts |
| LLM layer with retry, backoff and 3 fallback models; full call log | unit tests with a fake client |
| Operations: `setup`, `doctor`, `test`, `backup`, `restore-check` | `.\nexus.ps1 doctor` gives 13/13 PASS |
| Unit tests (no database, no Power BI, no API key needed) | `.\nexus.ps1 test` gives 82 passing |

Documentation (Arabic): [installation guide](docs/INSTALL_AR.md), [architecture](docs/ARCHITECTURE.md), [status and test results](docs/STATUS_AR.md).

## How the verification works

```mermaid
flowchart LR
    R[Metrics registry<br/>one KPI = SQL + DAX] --> S[SQL engine<br/>PostgreSQL, read-only role]
    R --> D[DAX engine<br/>Power BI via MCP, read-only]
    S --> V{Validation<br/>values agree?}
    D --> V
    V -->|yes| OK[VERIFIED]
    V -->|no| X[MISMATCH + difference]
```

## Tech stack

| Layer | Technology |
|---|---|
| Language | Python 3.13 |
| Agent tools | Model Context Protocol (MCP) Python SDK 2.x |
| BI | Power BI Desktop, PBIP / TMDL project format, Power BI Authoring MCP server (local, `--readonly`) |
| Database | PostgreSQL 18 (`staging`, `mart`, `app` schemas) |
| Agents | LangGraph 1.2, Google Gemini (free tier) |
| SQL safety | sqlglot (AST parsing) |
| Tests | pytest |

## Repository layout

```
powerbi/       Power BI project (PBIP): report + semantic model as text files
data/sample/   Sample data (agent run log)
src/nexus/     Platform code
  metrics.py           Metrics registry and SQL/DAX reconciliation
  tools/powerbi_mcp.py Read-only Power BI MCP client with audit log
scripts/       Runnable checks (smoke test, security test, reconciliation)
tests/         Unit tests
docs/          Documentation
```

## Run it locally (Windows)

Requirements: Windows 10/11, Power BI Desktop, Python 3.11+, Node.js LTS, PostgreSQL 16+.
Full step-by-step guide (Arabic): [docs/INSTALL_AR.md](docs/INSTALL_AR.md).

```powershell
git clone https://github.com/alialqahtani-bi/nexus.git NEXUS
cd NEXUS
.\nexus.ps1 setup
.\scripts\setup_database.ps1
.\.venv\Scripts\python.exe scripts\generate_company_data.py
.\.venv\Scripts\python.exe scripts\load_company_data.py
.\nexus.ps1 doctor
.\nexus.ps1 detect
.\nexus.ps1 report
```

For the live checks, open `powerbi/NEXUS_AgentMonitor.pbip` in Power BI Desktop,
create a `.env` file with the database settings (`NEXUS_DB_HOST`, `NEXUS_DB_PORT`,
`NEXUS_DB_NAME`, `NEXUS_APP_USER`, `NEXUS_APP_PASSWORD`, `NEXUS_READER_USER`,
`NEXUS_READER_PASSWORD`), then run:

```powershell
.\.venv\Scripts\python.exe scripts\db_security_test.py
.\.venv\Scripts\python.exe scripts\reconcile_kpis.py
```

`.env` is git-ignored. Credentials are never stored in the repository.

## Roadmap

- [x] Power BI MCP integration (read-only)
- [x] PostgreSQL with least-privilege roles
- [x] Cross-engine KPI reconciliation (SQL vs DAX)
- [x] SQL guard: parse every agent query and allow only safe `SELECT`
- [x] Multi-agent workflow with LangGraph (orchestrator, SQL analyst, executor, writer, validator)
- [x] Realistic company dataset with planted issues and an evaluation score (7/7)
- [x] Executive report with every recommendation linked to its evidence
- [ ] Company tables in the Power BI model and SQL vs DAX reconciliation for them
- [ ] Web interface (Next.js): dashboard, agent activity log, workflow view

## Author

Ali Khaled Al-Qahtani, Information Systems student, Najran University. PMI CAPM.
