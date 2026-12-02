"""NEXUS agent workflow built with LangGraph.

    START -> orchestrator --reject (empty/too long)--> END
                  |     \--findings (obvious "what problems?" wording, no LLM call)--> findings
                  |
                  v
             sql_analyst --reject (not a data question)--> END
                  |      \--findings ("what problems do we have?")--> findings --> writer
                  v
             executor --error, attempts left--> sql_analyst
                                |
                             success / no attempts left
                                v
                             writer -> validator -> END
"""
from __future__ import annotations

import operator
from typing import Annotated, Callable, TypedDict

from langgraph.graph import END, START, StateGraph

from nexus.agents import core


class NexusState(TypedDict, total=False):
    question: str
    route: str
    route_reason: str
    sql: str
    safe_sql: str
    sql_error: str
    sql_attempts: int
    evidence: Annotated[list, operator.add]
    answer: str
    writer_fallback: bool
    validation: dict
    log: Annotated[list, operator.add]


def default_run_findings(run_select: Callable, guard: Callable):
    """Run the 7 analyst detectors (through the SQL guard) and return finding dicts."""
    import dataclasses

    from nexus.detectors import run_detectors

    def run():
        findings, _ = run_detectors(run_select, guard=guard)
        return [dataclasses.asdict(f) for f in findings]
    return run


def build_graph(llm, guard: Callable, run_select: Callable, run_findings: Callable | None = None):
    run_findings = run_findings or default_run_findings(run_select, guard)
    g = StateGraph(NexusState)
    g.add_node("orchestrator", lambda s: core.orchestrator(s, llm))
    g.add_node("sql_analyst", lambda s: core.sql_analyst(s, llm, guard))
    g.add_node("executor", lambda s: core.executor(s, run_select))
    g.add_node("findings", lambda s: core.findings_agent(s, run_findings))
    g.add_node("writer", lambda s: core.writer(s, llm))
    g.add_node("validator", core.validator)

    g.add_edge(START, "orchestrator")
    g.add_conditional_edges("orchestrator", lambda s: s.get("route", "reject"),
                            {"sql": "sql_analyst", "findings": "findings", "reject": END})
    g.add_conditional_edges("sql_analyst",
                            lambda s: s.get("route") if s.get("route") in ("reject", "findings") else "run",
                            {"run": "executor", "reject": END, "findings": "findings"})
    g.add_edge("findings", "writer")

    def after_executor(s):
        if s.get("sql_error") and s.get("sql_attempts", 0) < core.MAX_SQL_ATTEMPTS:
            return "retry"
        return "write"

    g.add_conditional_edges("executor", after_executor, {"retry": "sql_analyst", "write": "writer"})
    g.add_edge("writer", "validator")
    g.add_edge("validator", END)
    return g.compile()


def ask(question: str, llm, guard: Callable, run_select: Callable,
        run_findings: Callable | None = None) -> dict:
    """Run the full workflow for one question and return the final state."""
    graph = build_graph(llm, guard, run_select, run_findings)
    return graph.invoke({"question": question, "evidence": [], "log": [], "sql_attempts": 0})
