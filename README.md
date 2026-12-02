\# NEXUS



\*\*Multi-agent AI analytics platform with verified insights and Power BI integration.\*\*



> Status: early development. This README describes only what works today.



NEXUS is being built as a team of specialised AI agents that analyse business data

and report findings to management. Its core rule: \*\*an AI agent never makes up a number.\*\*

Every figure comes from a real query, and every KPI is checked by two independent engines

before it is reported.



\## What works today



| Capability | How it is verified |

|---|---|

| AI agent reads a Power BI semantic model through Microsoft's official Power BI MCP server (read-only) | `scripts/pbi\_mcp\_smoke\_test.py` passes 6/6 checks |

| Every KPI is defined once in SQL and in DAX (metrics registry) | `tests/test\_metrics.py` |

| \*\*Cross-engine reconciliation:\*\* each KPI is computed in PostgreSQL (SQL) and in Power BI (DAX) and is marked VERIFIED only if both agree | `scripts/reconcile\_kpis.py` gives 7/7 VERIFIED |

| Least-privilege database access: the analyst role is read-only and has a 15 s statement timeout | `scripts/db\_security\_test.py` blocks 3/3 write attempts |

| Audit log of every MCP tool call (tool, operation, duration, result) | Printed by the reconciliation run |

| Unit tests, no Power BI needed | `pytest` gives 11 passing |



\## How the verification works



```mermaid

flowchart LR

&#x20;   R\[Metrics registry<br/>one KPI = SQL + DAX] --> S\[SQL engine<br/>PostgreSQL, read-only role]

&#x20;   R --> D\[DAX engine<br/>Power BI via MCP, read-only]

&#x20;   S --> V{Validation<br/>values agree?}

&#x20;   D --> V

&#x20;   V -->|yes| OK\[VERIFIED]

&#x20;   V -->|no| X\[MISMATCH + difference]

```



\## Tech stack



| Layer | Technology |

|---|---|

| Language | Python 3.13 |

| Agent tools | Model Context Protocol (MCP) Python SDK 2.x |

| BI | Power BI Desktop, PBIP / TMDL project format, Power BI Authoring MCP server (local, `--readonly`) |

| Database | PostgreSQL 18 (`staging`, `mart`, `app` schemas) |

| Tests | pytest |



\## Repository layout



```

powerbi/       Power BI project (PBIP): report + semantic model as text files

data/sample/   Sample data (agent run log)

src/nexus/     Platform code

&#x20; metrics.py           Metrics registry and SQL/DAX reconciliation

&#x20; tools/powerbi\_mcp.py Read-only Power BI MCP client with audit log

scripts/       Runnable checks (smoke test, security test, reconciliation)

tests/         Unit tests

docs/          Documentation

```



\## Run it locally (Windows)



Requirements: Windows 10/11, Power BI Desktop, Python 3.11+, Node.js LTS, PostgreSQL 16+.



```powershell

git clone https://github.com/alialqahtani-bi/nexus.git

cd nexus

python -m venv .venv

.\\.venv\\Scripts\\python.exe -m pip install -r requirements.txt

.\\.venv\\Scripts\\python.exe -m pytest

```



For the live checks, open `powerbi/NEXUS\_AgentMonitor.pbip` in Power BI Desktop,

create a `.env` file with the database settings (`NEXUS\_DB\_HOST`, `NEXUS\_DB\_PORT`,

`NEXUS\_DB\_NAME`, `NEXUS\_APP\_USER`, `NEXUS\_APP\_PASSWORD`, `NEXUS\_READER\_USER`,

`NEXUS\_READER\_PASSWORD`), then run:



```powershell

.\\.venv\\Scripts\\python.exe scripts\\db\_security\_test.py

.\\.venv\\Scripts\\python.exe scripts\\reconcile\_kpis.py

```



`.env` is git-ignored. Credentials are never stored in the repository.



\## Roadmap



\- \[x] Power BI MCP integration (read-only)

\- \[x] PostgreSQL with least-privilege roles

\- \[x] Cross-engine KPI reconciliation (SQL vs DAX)

\- \[ ] SQL guard: parse every agent query and allow only safe `SELECT`

\- \[ ] Multi-agent workflow with LangGraph (Orchestrator, SQL Analyst, BI, Validation, ...)

\- \[ ] Realistic company dataset with planted issues and an evaluation score

\- \[ ] Executive report with every recommendation linked to its evidence

\- \[ ] Web interface (Next.js): dashboard, agent activity log, workflow view



\## Author



Ali Khaled Al-Qahtani, Information Systems student, Najran University. PMI CAPM.

