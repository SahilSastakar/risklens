"""Check that the browser scorer agrees with the Python scorer on recorded payments.

  uv run --group train python demo/check_parity.py     (needs node)
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "training"))

from train import build_matrix  # noqa: E402

from risklens.common.schemas import Features, Transaction  # noqa: E402
from risklens.scoring_api import rules  # noqa: E402
from risklens.scoring_api.model import Model  # noqa: E402

SCRIPT = """
const s = require("./demo/scoring.js");
const {model, rows} = JSON.parse(require("fs").readFileSync(0, "utf8"));
console.log(JSON.stringify(rows.map(([t, f]) => {
  const r = s.decide(model, t, f, false);
  return [r.score, r.reasons.map((x) => x.code).filter((c) => c !== "MODEL_HIGH_RISK"),
          s.vector(t, f)];
})));
"""


def main() -> None:
    ledger = pd.read_parquet(ROOT / "data" / "export" / "silver_decisions.parquet")
    ledger = ledger[~ledger.degraded]
    flagged = ledger[ledger.decision != "approve"]
    sample = pd.concat([flagged, ledger.sample(3000, random_state=2)])
    rows, expected = [], []
    model = Model(str(ROOT / "models" / "model.onnx"))
    for record, vector in zip(sample.to_dict("records"), build_matrix(sample), strict=True):
        txn = Transaction(**{k: record[k] for k in Transaction.model_fields if k in record})
        features = Features(**{k: record[k] for k in Features.model_fields})
        rows.append([txn.model_dump(mode="json"), features.model_dump(mode="json")])
        _, fired = rules.evaluate(txn, features, frozenset({"m_blocked_001"}))
        expected.append((model.score(vector.tolist()), fired))
    payload = json.dumps({"model": json.loads((ROOT / "models/model.json").read_text()),
                          "rows": rows})
    done = subprocess.run(
        ["node", "-e", SCRIPT], input=payload, capture_output=True, text=True, cwd=ROOT, check=True
    )
    actual = json.loads(done.stdout)
    score_gap = max(abs(a[0] - e[0]) for a, e in zip(actual, expected, strict=True))
    rule_diffs = sum(a[1] != e[1] for a, e in zip(actual, expected, strict=True))
    print(f"{len(rows)} payments, largest score gap {score_gap:.6f}, rule differences {rule_diffs}")
    if score_gap > 1e-4 or rule_diffs:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
