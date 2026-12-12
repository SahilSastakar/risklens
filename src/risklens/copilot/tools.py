"""Read-only tools. Each one is safe to call with whatever the model sends."""

from __future__ import annotations

from datetime import date

import sqlglot
from sqlglot import exp

from risklens.copilot.data import ALLOWED_TABLES, METRICS

MAX_ROWS = 50
GROUPS = ("region", "event_date", "merchant_category", "channel", "decision")
FILTERS = ("region", "merchant_category", "channel", "decision")
METRIC_SQL = {m["name"]: m["sql"] for m in METRICS["metrics"]}


class ToolError(ValueError):
    """A request the tool refuses. The message is safe to show to the model."""


def _rows(cursor) -> list[dict]:
    names = [c[0] for c in cursor.description]
    return [dict(zip(names, row, strict=True)) for row in cursor.fetchmany(MAX_ROWS)]


def run_metric_query(
    con,
    metric: str,
    group_by: str | None = None,
    filters: dict | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
) -> list[dict]:
    """A governed metric. The SQL comes from metrics.yml, never from the model."""
    if metric not in METRIC_SQL:
        raise ToolError(f"unknown metric. Choose one of: {', '.join(METRIC_SQL)}")
    if group_by and group_by not in GROUPS:
        raise ToolError(f"group_by must be one of: {', '.join(GROUPS)}")
    where, params = [], []
    for column, value in (filters or {}).items():
        if column not in FILTERS:
            raise ToolError(f"filters allow only: {', '.join(FILTERS)}")
        where.append(f"{column} = ?")
        params.append(value)
    for op, value in ((">=", start_date), ("<=", end_date)):
        if value:
            where.append(f"event_date {op} ?")
            params.append(date.fromisoformat(value))
    select = f"{METRIC_SQL[metric]} as {metric}"
    sql = f"select {group_by + ', ' if group_by else ''}{select} from fct_decisions"
    if where:
        sql += " where " + " and ".join(where)
    if group_by:
        sql += f" group by {group_by} order by {group_by}"
    return _rows(con.execute(sql, params))


def check_sql(query: str) -> str:
    """Allow one SELECT over the listed tables. Anything else is refused."""
    try:
        statements = sqlglot.parse(query, read="duckdb")
    except sqlglot.errors.SqlglotError as exc:
        raise ToolError("the SQL could not be parsed") from exc
    if len(statements) != 1 or not isinstance(statements[0], exp.Query):
        raise ToolError("only one SELECT statement is allowed")
    tree = statements[0]
    ctes = {c.alias_or_name for c in tree.find_all(exp.CTE)}
    for table in tree.find_all(exp.Table):
        # A function in FROM (read_csv, ...) has no table name and is refused too.
        if table.db or table.catalog or table.name not in {*ALLOWED_TABLES, *ctes}:
            raise ToolError(f"only these tables are allowed: {', '.join(ALLOWED_TABLES)}")
    return tree.sql(dialect="duckdb")


def run_sql(con, query: str) -> list[dict]:
    try:
        return _rows(con.execute(check_sql(query)))
    except ToolError:
        raise
    except Exception as exc:
        raise ToolError(f"query failed: {str(exc)[:200]}") from exc


def explain_decision(con, transaction_id: str) -> dict:
    rows = _rows(
        con.execute(
            "select transaction_id, amount, merchant_category, channel, region, decision, "
            "rules_fired, degraded, model_version, is_confirmed_fraud from fct_decisions "
            "where transaction_id = ?",
            [transaction_id],
        )
    )
    if not rows:
        raise ToolError("no decision with that transaction_id")
    return rows[0]
