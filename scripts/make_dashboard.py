"""Write dashboards/risklens.lvdash.json, the Databricks dashboard over the gold tables."""

from __future__ import annotations

import json
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "dashboards" / "risklens.lvdash.json"

# Rates are recomputed from counts, so they stay correct when days or regions are added up.
DAILY = """select cast(event_date as string) as day, region, payments, total_amount,
  round(decline_rate * payments) as declines, step_up_rate * payments as step_ups,
  degraded_rate * payments as degraded, loss_amount_prevented
from risklens.gold.daily_risk_metrics"""

# One row per day, so the line charts plot the value as it is, with no widget arithmetic.
RATES = """select cast(event_date as string) as day,
  sum(decline_rate * payments) / sum(payments) as decline_rate,
  sum(step_up_rate * payments) / sum(payments) as step_up_rate,
  sum(degraded_rate * payments) / sum(payments) as degraded_rate
from risklens.gold.daily_risk_metrics
group by event_date"""

CATEGORY = """select merchant_category, count(*) as payments,
  sum(if(decision <> 'approve', 1, 0)) as stopped,
  sum(if(is_confirmed_fraud, 1, 0)) as confirmed_fraud
from risklens.gold.fct_decisions
group by merchant_category"""

def widget(name, dataset, fields, spec, x, y, width, height, disaggregated=False):
    return {
        "widget": {
            "name": name,
            "queries": [{"name": "main_query", "query": {
                "datasetName": dataset,
                "fields": [{"name": n, "expression": e} for n, e in fields],
                "disaggregated": disaggregated,
            }}],
            "spec": spec,
        },
        "position": {"x": x, "y": y, "width": width, "height": height},
    }

def counter(name, title, field, expression, x):
    spec = {"version": 2, "widgetType": "counter",
            "encodings": {"value": {"fieldName": field, "displayName": title}},
            "frame": {"showTitle": True, "title": title}}
    return widget(name, "daily", [(field, expression)], spec, x, 0, 2, 3)

def chart(name, title, kind, dataset, x_field, y_fields, x, y, width, colour=None):
    x_name, x_expr, x_scale = x_field
    encodings = {"x": {"fieldName": x_name, "scale": {"type": x_scale}, "displayName": x_name}}
    if len(y_fields) == 1:
        encodings["y"] = {"fieldName": y_fields[0][0], "scale": {"type": "quantitative"},
                          "displayName": y_fields[0][0]}
    else:
        encodings["y"] = {"scale": {"type": "quantitative"},
                          "fields": [{"fieldName": n, "displayName": n} for n, _ in y_fields]}
    fields = [(x_name, x_expr), *y_fields]
    if colour:
        encodings["color"] = {"fieldName": colour, "scale": {"type": "categorical"},
                              "displayName": colour}
        fields.append((colour, f"`{colour}`"))
    spec = {"version": 3, "widgetType": kind, "encodings": encodings,
            **({"mark": {"layout": "group"}} if len(y_fields) > 1 else {}),
            "frame": {"showTitle": True, "title": title}}
    return widget(name, dataset, fields, spec, x, y, width, 6)

def main() -> None:
    day = ("day", "`day`", "categorical")
    layout = [
        counter("payments", "Payments", "payments", "SUM(`payments`)", 0),
        counter("declines", "Declined", "declines", "SUM(`declines`)", 2),
        counter("prevented", "Fraud amount stopped (AUD)", "prevented",
                "SUM(`loss_amount_prevented`)", 4),
        chart("volume", "Payments per day by region", "bar", "daily", day,
              [("payments", "SUM(`payments`)")], 0, 3, 6, colour="region"),
        chart("rates", "Decline and step-up rate per day", "bar", "rates", day,
              [("decline_rate", "SUM(`decline_rate`)"),
               ("step_up_rate", "SUM(`step_up_rate`)")], 0, 9, 3),
        chart("degraded", "Share scored in degraded mode", "bar", "rates", day,
              [("degraded_rate", "SUM(`degraded_rate`)")], 3, 9, 3),
        chart("category", "Confirmed fraud by merchant category", "bar", "category",
              ("merchant_category", "`merchant_category`", "categorical"),
              [("confirmed_fraud", "SUM(`confirmed_fraud`)")], 0, 15, 6),
    ]
    dashboard = {
        "datasets": [
            {"name": "daily", "displayName": "Daily risk metrics", "queryLines": [DAILY]},
            {"name": "rates", "displayName": "Rates per day", "queryLines": [RATES]},
            {"name": "category", "displayName": "By merchant category",
             "queryLines": [CATEGORY]},
        ],
        "pages": [{"name": "overview", "displayName": "RiskLens overview (synthetic data)",
                   "layout": layout}],
    }
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps(dashboard, indent=2) + "\n")
    print(f"wrote {OUT}")

if __name__ == "__main__":
    main()
