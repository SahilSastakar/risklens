"""The investigator's tools must stay read-only whatever the model sends."""

from __future__ import annotations

import pytest

duckdb = pytest.importorskip("duckdb")
pytest.importorskip("sqlglot")

from risklens.copilot import tools  # noqa: E402


@pytest.fixture
def con():
    c = duckdb.connect()
    c.execute(
        "create table fct_decisions as select * from (values "
        "('t1', 'AU-VIC', 100.0, 'decline', date '2026-12-12', true), "
        "('t2', 'AU-VIC', 50.0, 'approve', date '2026-12-12', false), "
        "('t3', 'AU-NSW', 20.0, 'step_up', date '2026-12-12', false)) "
        "t(transaction_id, region, amount, decision, event_date, is_confirmed_fraud)"
    )
    return c


def test_metric_query_uses_the_governed_definition(con):
    rows = tools.run_metric_query(con, "decline_rate", filters={"region": "AU-VIC"})
    assert rows == [{"decline_rate": 0.5}]


def test_metric_query_rejects_unknown_names_and_columns(con):
    for bad in (
        {"metric": "profit"},
        {"metric": "payments", "group_by": "card_token"},
        {"metric": "payments", "filters": {"1=1 --": "x"}},
    ):
        with pytest.raises(tools.ToolError):
            tools.run_metric_query(con, **bad)


@pytest.mark.parametrize(
    "query",
    [
        "drop table fct_decisions",
        "delete from fct_decisions",
        "select 1; drop table fct_decisions",
        "select * from read_csv('/etc/passwd')",
        "select * from information_schema.tables",
        "copy fct_decisions to 'out.csv'",
        "with x as (select 1) insert into fct_decisions select * from x",
        "select * from other.fct_decisions",
    ],
)
def test_sql_guard_refuses(query):
    with pytest.raises(tools.ToolError):
        tools.check_sql(query)


def test_sql_guard_allows_a_select_with_a_cte(con):
    rows = tools.run_sql(con, "with d as (select * from fct_decisions) select count(*) n from d")
    assert rows == [{"n": 3}]
