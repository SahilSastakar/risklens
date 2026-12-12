"""Pack recorded decisions, model weights and measured results into demo/data.js.

The demo then opens straight from disk, with no server and no cloud.

  uv run --group train python demo/build.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "training"))

from train import build_matrix, load_labels  # noqa: E402

from risklens.scoring_api.model import Model  # noqa: E402


def sample_decisions() -> list[dict]:
    """A readable sample: every kind of outcome, in time order."""
    ledger = pd.read_parquet(ROOT / "data" / "export" / "silver_decisions.parquet")
    labels = load_labels()
    ledger = ledger[ledger.transaction_id.isin(labels.keys())].copy()
    ledger["is_fraud"] = ledger.transaction_id.map(labels)
    groups = [
        ledger[ledger.is_fraud].pipe(lambda d: d.sample(min(len(d), 80), random_state=1)),
        ledger[~ledger.is_fraud & (ledger.decision != "approve")].sample(80, random_state=1),
        ledger[~ledger.is_fraud & (ledger.decision == "approve")].sample(240, random_state=1),
    ]
    sample = pd.concat(groups).sort_values("event_time")
    model = Model(str(ROOT / "models" / "model.onnx"))
    matrix = build_matrix(sample)
    rows = []
    for record, vector in zip(sample.to_dict("records"), matrix, strict=True):
        rows.append(
            {
                "time": record["event_time"].strftime("%d %b %H:%M:%S"),
                "account": record["account_id"],
                "category": record["merchant_category"],
                "channel": record["channel"],
                "region": record["region"],
                "amount": float(record["amount"]),
                "decision": record["decision"],
                "rules": list(record["rules_fired"]),
                "degraded": bool(record["degraded"]),
                "latency": round(float(record["latency_ms"]), 2),
                "offline_score": None
                if record["degraded"]
                else round(model.score(vector.tolist()), 3),
                "fraud": bool(record["is_fraud"]),
            }
        )
    return rows


def load_run(name: str) -> dict:
    run = json.loads((ROOT / "evidence" / "load" / f"{name}.json").read_text())
    return {
        "sent": run["sent"],
        "errors": run["error_rate"],
        "degraded": run["degraded_responses"],
        "p50": run["server_latency_ms"]["p50"],
        "p99": run["server_latency_ms"]["p99"],
        "client_p99": run["client_latency_ms"]["p99"],
    }


def main() -> None:
    text = lambda *parts: ROOT.joinpath(*parts).read_text()  # noqa: E731
    data = {
        "model": json.loads(text("models", "model.json")),
        "decisions": sample_decisions(),
        "runs": [
            {"name": "100 rps, before tuning", **load_run("rps100")},
            {"name": "100 rps, after tuning", **load_run("rps100-tuned")},
            {"name": "100 rps, model live", **load_run("rps100-model")},
            {"name": "20 rps, Redis stopped", **load_run("drill-redis-down")},
        ],
        "reports": {
            "Model": text("evidence", "model", "model-report.txt"),
            "Drift scenario": text("evidence", "model", "drift-report.txt"),
            "Data pipeline row counts": text("evidence", "dbt", "row-counts.txt"),
            "Cost per 1 million decisions": text("evidence", "cost", "cost-per-million.txt"),
        },
    }
    out = ROOT / "demo" / "data.js"
    out.write_text("window.DATA = " + json.dumps(data, separators=(",", ":")) + ";\n")
    print(f"wrote {out} with {len(data['decisions'])} decisions")


if __name__ == "__main__":
    main()
