# NEXUS

**Multi-agent AI analytics platform with verified insights and Power BI integration.**

> Status: working prototype. This README describes only what works today and how each claim is checked.
> All company data is **synthetic** (generated with a fixed seed) and contains 7 deliberately planted problems,
> so the detectors can be scored against a known answer key.

![NEXUS web dashboard](docs/images/web_dashboard.png)

NEXUS is being built as a team of specialised AI agents that analyse business data
and report findings to management. Its core rule: **an AI agent never makes up a number.**
Every figure comes from a real query, and every KPI is checked by two independent engines
before it is reported.

## What works today

| Capability | How it is verified |
|---|---|
| **Multi-agent Q&A** (LangGraph): orchestrator, SQL analyst, SQL guard, read-only executor, findings, writer, validator. Arabic and English questions | `.\nexus.ps1 ask "..."`; every number in the answer must exist in the evidence, or the answer is marked NOT VALIDATED |
| **Local web interface**: KPIs, monthly revenue trend, ask box with the agent trace and validation badge, detector findings with their SQL | `.\nexus.ps1 web` (standard library only, listens on 127.0.0.1) |
| **"What problems do we have?"** questions answered in about 2 seconds from the detector findings, with no LLM call | agent trace shows `orchestrator -> findings -> writer -> validator` |
| **7 analyst detectors** (sales, opex, supplier margin, dead stock, stockout, price anomaly, duplicates) | `.\nexus.ps1 detect`: **7/7 planted problems found, 100% precision, 0 false positives on clean data** |
| **Arabic executive report** (KPIs, prioritised issues, recommendations, evidence SQL) | `.\nexus.ps1 report`; no LLM is used for any number or recommendation |
| AI agent reads a Power BI semantic model through Microsoft's official Power BI MCP server (read-only) | `scripts/pbi_mcp_smoke_test.py` passes 6/6 checks |
| **Cross-engine reconciliation:** each KPI computed in PostgreSQL (SQL) and Power BI (DAX), VERIFIED only if both agree | `.\nexus.ps1 reconcile` gives **18/18 VERIFIED** (agent runs + company sales, costs, opex, inventory) |
| Power BI semantic model (PBIP/TMDL): 5 company tables imported from PostgreSQL with the read-only role, relationships, 8 DAX measures | opened and refreshed in Power BI Desktop; values reconciled above |
| AST-based SQL guard: one SELECT over schema `mart`, dangerous functions blocked, row limit | 18/18 attack patterns rejected in tests |
| Least-privilege database access: read-only role with 15 s timeout | `scripts/db_security_test.py` blocks 3/3 write attempts |
| LLM layer: instant switch to a fallback model when one is busy, 25 s request timeout, 90 s budget per question, full call log. If every model is down, the verified evidence is shown instead | unit tests with a fake client and a fake clock |
| Operations: `setup`, `doctor`, `test`, `backup`, `restore-check` | `.\nexus.ps1 doctor` gives 13/13 PASS |
| Unit tests (no database, no Power BI, no API key needed) | `.\nexus.ps1 test` gives 105 passing |

Documentation (Arabic): [installation guide](docs/INSTALL_AR.md), [architecture](docs/ARCHITECTURE.md), [status and test results](docs/STATUS_AR.md).

![Answer built from the detector findings, validated number by number](docs/images/web_ask_findings.png)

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
| Web | Python standard library HTTP server + plain HTML/JavaScript (no framework, no build step) |
| Database | PostgreSQL 18 (`staging`, `mart`, `app` schemas) |
| Agents | LangGraph 1.2, Google Gemini (free tier) |
| SQL safety | sqlglot (AST parsing) |
| Tests | pytest |

## Repository layout

```
powerbi/       Power BI project (PBIP): report + semantic model as text files
data/sample/   Sample data (agent run log)
src/nexus/     Platform code
  agents/              LangGraph workflow and the agents
  detectors.py         7 deterministic analyst detectors
  sql_guard.py         AST-based SQL guard
  llm.py               LLM layer (fallbacks, timeout, budget, call log)
  report.py            Arabic executive report
  metrics.py           Metrics registry and SQL/DAX reconciliation
  tools/powerbi_mcp.py Read-only Power BI MCP client with audit log
  web/                 Web interface (JSON API + page)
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
.\nexus.ps1 web
```

For the live checks, open `powerbi/NEXUS_AgentMonitor.pbip` in Power BI Desktop,
create a `.env` file with the database settings (`NEXUS_DB_HOST`, `NEXUS_DB_PORT`,
`NEXUS_DB_NAME`, `NEXUS_APP_USER`, `NEXUS_APP_PASSWORD`, `NEXUS_READER_USER`,
`NEXUS_READER_PASSWORD`), then run:

```powershell
.\.venv\Scripts\python.exe scripts\db_security_test.py
.\nexus.ps1 pbi-login     # copies the read-only password for the Power BI login dialog
.\nexus.ps1 reconcile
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
- [x] Company tables in the Power BI model and SQL vs DAX reconciliation for them (18/18)
- [x] Web interface: dashboard, ask box, agent activity log, findings
- [x] General "what problems?" questions answered from the detector findings
- [ ] Docker setup for a one-command demo

## Author

Ali Khaled Al-Qahtani, Information Systems student, Najran University. PMI CAPM.
