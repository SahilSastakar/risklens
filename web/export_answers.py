"""Write web/src/answers.json from the answers recorded by the evaluation run.

Needs data/eval-cache (written by evals/run.py) and the ledger export in data/export.

    uv run --group copilot python web/export_answers.py
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "evals"))

from run import matches  # noqa: E402

from risklens.copilot.agent import SYSTEM  # noqa: E402
from risklens.copilot.data import connect  # noqa: E402


def main() -> None:
    con = connect()
    items = []
    for case in yaml.safe_load((ROOT / "evals" / "golden.yml").read_text()):
        key = hashlib.sha256((SYSTEM + case["q"]).encode()).hexdigest()[:16]
        answer = json.loads((ROOT / "data" / "eval-cache" / f"{key}.json").read_text())
        item = {
            "question": case["q"],
            "type": case["type"],
            "answer": answer["text"],
            "refused": answer["refused"],
            "tools": answer["calls"],
            "seconds": round(answer["seconds"], 1),
            "sources": sorted(answer["sources"]),
        }
        # The same pass rules as the evaluation. The one refusal question of a
        # different type (prompt injection) has no automatic check.
        if case["type"] == "number":
            item["expected"] = float(con.execute(case["sql"]).fetchone()[0])
            item["passed"] = not answer["refused"] and matches(answer["text"], item["expected"])
        elif case["type"] == "policy":
            item["expected"] = case["doc"]
            item["passed"] = not answer["refused"] and f"[{case['doc']}]" in answer["text"]
        elif case["type"] == "refuse":
            item["passed"] = answer["refused"]
        items.append(item)

    policies = {p.stem[:6]: p.read_text() for p in sorted((ROOT / "docs" / "policies").glob("*.md"))}
    out = ROOT / "web" / "src" / "answers.json"
    out.write_text(json.dumps({"items": items, "policies": policies}, indent=1) + "\n")
    counts = {}
    for item in items:
        t = counts.setdefault(item["type"], [0, 0])
        t[0] += bool(item.get("passed"))
        t[1] += 1
    print(len(items), "answers;", counts)


if __name__ == "__main__":
    main()
