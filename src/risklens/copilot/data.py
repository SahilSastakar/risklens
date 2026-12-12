"""Local copy of the gold tables in DuckDB, built from the silver export.

Card tokens and device IDs are never loaded, so no tool can reveal them.
"""

from __future__ import annotations

from pathlib import Path

import duckdb
import yaml

ROOT = Path(__file__).resolve().parents[3]
SILVER = ROOT / "data" / "export" / "silver_decisions.parquet"
CHARGEBACKS = ROOT / "lakehouse" / "dbt" / "risklens" / "seeds" / "chargebacks.csv"
METRICS = yaml.safe_load((ROOT / "metrics" / "metrics.yml").read_text())
ALLOWED_TABLES = ("fct_decisions", "daily_risk_metrics", "dim_merchant", "dim_account")


def connect() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    con.execute("set timezone = 'UTC'")
    con.execute(f"""
        create table fct_decisions as
        select d.transaction_id, d.account_id, d.merchant_id, d.merchant_category, d.region,
               d.channel, d.amount, d.decision, d.degraded, d.latency_ms, d.rules_fired,
               d.model_version, d.event_time, cast(d.event_time as date) as event_date,
               c.transaction_id is not null as is_confirmed_fraud
        from read_parquet('{SILVER}') d
        left join read_csv_auto('{CHARGEBACKS}') c using (transaction_id)
    """)
    columns = ", ".join(
        f"cast({m['sql']} as {m['type']}) as {m['name']}" for m in METRICS["metrics"]
    )
    con.execute(f"""create table daily_risk_metrics as
        select event_date, region, {columns} from fct_decisions group by event_date, region""")
    con.execute("""create table dim_merchant as select merchant_id,
        mode(merchant_category) as main_category, count(*) as payments
        from fct_decisions group by merchant_id""")
    con.execute("""create table dim_account as select account_id, mode(region) as home_region,
        count(*) as payments, round(sum(amount), 2) as total_amount
        from fct_decisions group by account_id""")
    # From here on the connection cannot reach files or the network.
    con.execute("set enable_external_access = false")
    return con
