"""Generate the dbt metric model and its schema from metrics/metrics.yml.

uv run --group train python scripts/gen_metrics.py
"""

from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
GOLD = ROOT / "lakehouse" / "dbt" / "risklens" / "models" / "gold"
NOTE = "Generated from metrics/metrics.yml by scripts/gen_metrics.py. Do not edit."


def main() -> None:
    spec = yaml.safe_load((ROOT / "metrics" / "metrics.yml").read_text())
    keys = [k.strip() for k in spec["grain"].split(",")]
    lines = [f"    cast({m['sql']} as {m['type']}) as {m['name']}" for m in spec["metrics"]]
    model = (
        f"-- {NOTE}\n-- Grain: one row per {' and '.join(keys)}\n\n"
        "{{ config(materialized='table') }}\n\nselect\n"
        + ",\n".join([f"    {k}" for k in keys] + lines)
        + f"\nfrom {{{{ ref('{spec['model']}') }}}}\ngroup by {', '.join(keys)}\n"
    )
    (GOLD / "daily_risk_metrics.sql").write_text(model)

    columns = [
        {
            "name": "event_date",
            "data_type": "date",
            "description": "Date of payment, UTC.",
            "data_tests": ["not_null"],
        },
        {
            "name": "region",
            "data_type": "string",
            "description": "Australian region.",
            "data_tests": ["not_null"],
        },
    ]
    for m in spec["metrics"]:
        column = {"name": m["name"], "data_type": m["type"], "description": m["description"]}
        column["data_tests"] = ["not_null"]
        columns.append(column)
    schema = {
        "version": 2,
        "models": [
            {
                "name": "daily_risk_metrics",
                "description": "Governed risk metrics. One row per event_date and region.",
                "config": {"contract": {"enforced": True}},
                "columns": columns,
            }
        ],
    }
    (GOLD / "metrics_schema.yml").write_text(
        f"# {NOTE}\n" + yaml.safe_dump(schema, sort_keys=False)
    )
    print(f"wrote {len(spec['metrics'])} metrics")


if __name__ == "__main__":
    main()
