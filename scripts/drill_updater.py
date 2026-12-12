"""Failure drill: stop the feature updater, keep scoring, start it again, time the catch-up.

Progress is read from the updater's checkpoint blobs: the sum over all partitions of
the checkpointed sequence number plus one is the number of events it has processed.
The backlog is the number of payments the scorer accepted while the updater was off.

    python scripts/drill_updater.py
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

RG = "rg-risklens"
APP = "ca-risklens-updater"
SCORER_URL = "https://ca-risklens-scorer.orangewater-dcb8a674.australiaeast.azurecontainerapps.io"
STORAGE = "strisklens8fvp4e"
PREFIX = "evhns-risklens-8fvp4e.servicebus.windows.net/decisions/feature-updater/checkpoint/"
OUT = Path("evidence/drills/updater-stopped.txt")

def az(*args: str) -> str:
    # The laptop network drops now and then, so every call has a time limit and retries.
    for attempt in range(5):
        try:
            done = subprocess.run(["az", *args], capture_output=True, text=True,
                                  check=True, timeout=90)
            return done.stdout.strip()
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
            if attempt == 4:
                raise
            time.sleep(5)
    raise AssertionError("unreachable")

def processed() -> int:
    blobs = json.loads(
        az("storage", "blob", "list", "--account-name", STORAGE, "-c", "checkpoints",
           "--auth-mode", "key", "--prefix", PREFIX, "--include", "m",
           "--num-results", "200", "-o", "json", "--only-show-errors")
    )
    return sum(
        int(b["metadata"]["sequencenumber"]) + 1
        for b in blobs
        if "sequencenumber" in (b.get("metadata") or {})
    )

def main() -> None:
    lines: list[str] = []

    def say(text: str) -> None:
        line = f"{datetime.now(UTC):%H:%M:%S} {text}"
        print(line, flush=True)
        lines.append(line)

    revision = az("containerapp", "show", "-g", RG, "-n", APP,
                  "--query", "properties.latestRevisionName", "-o", "tsv")
    say(f"events processed before: {processed()}")
    az("containerapp", "revision", "deactivate", "-g", RG, "-n", APP,
       "--revision", revision, "-o", "none")
    try:
        say(f"updater stopped ({revision} deactivated)")
        time.sleep(20)  # let the last checkpoint land
        baseline = processed()
        report = Path("evidence/drills/updater-load.json")
        subprocess.run(
            [sys.executable, "-m", "risklens.generator.loadgen",
             "--url", SCORER_URL + "/v1/score", "--rps", "50", "--duration", "60",
             "--seed", str(int(time.time())), "--out", str(report)],
            check=True, capture_output=True,
        )
        load = json.loads(report.read_text())
        accepted = load["statuses"].get("200", 0)
        say(f"scoring while stopped: {load['sent']} sent, statuses {load['statuses']}, "
            f"degraded {load['degraded_responses']}, "
            f"server p99 {load['server_latency_ms']['p99']} ms")
        say(f"events processed while stopped: {processed() - baseline}, backlog {accepted}")
    finally:
        az("containerapp", "revision", "activate", "-g", RG, "-n", APP,
           "--revision", revision, "-o", "none")
    started = time.monotonic()
    say("updater started again")
    while time.monotonic() - started < 600:
        gained = processed() - baseline
        say(f"processed {gained} of {accepted} after {time.monotonic() - started:.0f} s")
        if gained >= accepted:
            say("caught up")
            break
        time.sleep(10)
    else:
        say("not caught up after 600 s")

    OUT.write_text("Updater stopped drill. Synthetic data.\n\n" + "\n".join(lines) + "\n")

if __name__ == "__main__":
    main()
