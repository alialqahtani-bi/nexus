"""SQL guard for NEXUS agents.

Every query an AI agent writes passes through validate() before it reaches
PostgreSQL. Only a single read-only SELECT over approved schemas is allowed.
This is the second line of defence; the read-only database role is the first.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError

DEFAULT_SCHEMAS = frozenset({"mart"})
MAX_ROWS = 1000
MAX_LENGTH = 5000

# Node types that write, change structure or lock rows. getattr keeps this
# working across sqlglot versions where a class may not exist.
_FORBIDDEN_NODES = tuple(
    cls for cls in (
        getattr(exp, name, None) for name in (
            "Insert", "Update", "Delete", "Merge", "Drop", "Create", "Alter",
            "AlterTable", "TruncateTable", "Command", "Copy", "Grant", "Set",
            "Into", "Lock", "Transaction", "Commit", "Rollback",
        )
    ) if isinstance(cls, type)
)

_QUERY_ROOTS = tuple(
    cls for cls in (
        getattr(exp, name, None)
        for name in ("Query", "Select", "Union", "Intersect", "Except", "SetOperation")
    ) if isinstance(cls, type)
)

_BLOCKED_FUNCTION_PREFIXES = (
    "pg_", "dblink", "lo_", "set_config", "current_setting",
    "query_to_xml", "copy", "txid_", "nextval", "setval",
)


@dataclass
class GuardResult:
    allowed: bool
    sql: str = ""
    reason: str = ""
    tables: list[str] = field(default_factory=list)


def _reject(reason: str) -> GuardResult:
    return GuardResult(allowed=False, reason=reason)


def _function_name(node: exp.Func) -> str:
    if isinstance(node, exp.Anonymous):
        return str(node.name).lower()
    return node.sql_name().lower()


def validate(sql: str,
             allowed_schemas: frozenset[str] = DEFAULT_SCHEMAS,
             max_rows: int = MAX_ROWS) -> GuardResult:
    """Check one agent query. Returns a safe, row-limited query or a reason."""
    if not sql or not sql.strip():
        return _reject("empty query")
    if len(sql) > MAX_LENGTH:
        return _reject(f"query longer than {MAX_LENGTH} characters")

    try:
        statements = [s for s in sqlglot.parse(sql, dialect="postgres") if s is not None]
    except ParseError as exc:
        return _reject(f"cannot parse SQL: {str(exc).splitlines()[0]}")
    if len(statements) != 1:
        return _reject(f"exactly one statement allowed, got {len(statements)}")
    stmt = statements[0]

    if not isinstance(stmt, _QUERY_ROOTS):
        return _reject(f"only SELECT is allowed, got {stmt.key.upper()}")

    for node in stmt.walk():
        if isinstance(node, _FORBIDDEN_NODES):
            return _reject(f"forbidden operation inside query: {node.key.upper()}")

    for func in stmt.find_all(exp.Func):
        name = _function_name(func)
        if name.startswith(_BLOCKED_FUNCTION_PREFIXES):
            return _reject(f"function not allowed: {name}")

    cte_names = {cte.alias_or_name.lower() for cte in stmt.find_all(exp.CTE)}
    tables = []
    for table in stmt.find_all(exp.Table):
        name = str(table.name or "").lower()
        schema = str(table.db or "").lower()
        if not name:
            return _reject("table functions are not allowed in FROM")
        if not schema and name in cte_names:
            continue
        if not schema:
            return _reject(f"table must be schema-qualified: {name}")
        if schema not in allowed_schemas:
            return _reject(f"schema not allowed: {schema}")
        tables.append(f"{schema}.{name}")

    inner = stmt.sql(dialect="postgres")
    safe_sql = f"SELECT * FROM ({inner}) AS guarded_q LIMIT {int(max_rows)}"
    return GuardResult(allowed=True, sql=safe_sql, tables=sorted(set(tables)))