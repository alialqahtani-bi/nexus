"""NEXUS agent workflow built with LangGraph.

    START -> orchestrator --reject (empty/too long)--> END
                  |
                  v
             sql_analyst --reject (not a data question)--> END
                  |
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


def build_graph(llm, guard: Callable, run_select: Callable):
    g = StateGraph(NexusState)
    g.add_node("orchestrator", lambda s: core.orchestrator(s, llm))
    g.add_node("sql_analyst", lambda s: core.sql_analyst(s, llm, guard))
    g.add_node("executor", lambda s: core.executor(s, run_select))
    g.add_node("writer", lambda s: core.writer(s, llm))
    g.add_node("validator", core.validator)

    g.add_edge(START, "orchestrator")
    g.add_conditional_edges("orchestrator", lambda s: s.get("route", "reject"),
                            {"sql": "sql_analyst", "reject": END})
    g.add_conditional_edges("sql_analyst",
                            lambda s: "reject" if s.get("route") == "reject" else "run",
                            {"run": "executor", "reject": END})

    def after_executor(s):
        if s.get("sql_error") and s.get("sql_attempts", 0) < core.MAX_SQL_ATTEMPTS:
            return "retry"
        return "write"

    g.add_conditional_edges("executor", after_executor, {"retry": "sql_analyst", "write": "writer"})
    g.add_edge("writer", "validator")
    g.add_edge("validator", END)
    return g.compile()


def ask(question: str, llm, guard: Callable, run_select: Callable) -> dict:
    """Run the full workflow for one question and return the final state."""
    graph = build_graph(llm, guard, run_select)
    return graph.invoke({"question": question, "evidence": [], "log": [], "sql_attempts": 0})
