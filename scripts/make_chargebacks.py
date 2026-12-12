"""Write the delayed fraud labels as a dbt seed.

Labels arrive after the payment, as chargebacks do. The clock is compressed:
one simulated day is ten minutes, and a chargeback takes 3 to 10 days.

  uv run --group train python scripts/make_chargebacks.py
"""

from __future__ import annotations

import random
import sys
from datetime import timedelta
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "training"))

from train import LEDGER, load_labels  # noqa: E402


def main() -> None:
    labels = load_labels()
    ledger = pd.read_parquet(LEDGER, columns=["transaction_id", "event_time"])
    fraud = ledger[ledger.transaction_id.map(labels).eq(True)].sort_values("event_time")
    rng = random.Random(7)
    fraud = fraud.assign(
        confirmed_at=[
            (t + timedelta(minutes=10 * rng.randint(3, 10))).strftime("%Y-%m-%d %H:%M:%S")
            for t in fraud.event_time
        ]
    )
    out = ROOT / "lakehouse" / "dbt" / "risklens" / "seeds" / "chargebacks.csv"
    fraud[["transaction_id", "confirmed_at"]].to_csv(out, index=False)
    print(f"wrote {len(fraud)} chargebacks")


if __name__ == "__main__":
    main()
