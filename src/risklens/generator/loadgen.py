"""Open-loop load generator for the scoring API.

Open loop means requests start on a fixed schedule whatever the response time.
A closed loop (send, wait, send) slows down when the server slows down and
hides the tail latency (coordinated omission). This one does not.

Writes a JSON summary (for /evidence) and a labels JSONL file (for training).

Example:
  uv run python -m risklens.generator.loadgen --url https://<scorer>/v1/score \
      --rps 100 --duration 60 --out evidence/load/run.json --labels data/labels.jsonl
"""

from __future__ import annotations

import argparse
import asyncio
import json
import subprocess
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

import httpx
import numpy as np

from risklens.generator.synthetic import SyntheticGenerator


def percentile_summary(latencies_ms: list[float]) -> dict:
    if not latencies_ms:
        return {"count": 0}
    arr = np.asarray(latencies_ms)
    return {
        "count": int(arr.size),
        "mean": round(float(arr.mean()), 2),
        "p50": round(float(np.percentile(arr, 50)), 2),
        "p95": round(float(np.percentile(arr, 95)), 2),
        "p99": round(float(np.percentile(arr, 99)), 2),
        "max": round(float(arr.max()), 2),
    }


def _git_sha() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], text=True).strip()
    except Exception:
        return "unknown"


async def run(args: argparse.Namespace) -> dict:
    gen = SyntheticGenerator(seed=args.seed, drift=args.drift, fraud_rate=args.fraud_rate)
    stream = gen.events()
    client_lat: list[float] = []
    server_lat: list[float] = []
    statuses: Counter[str] = Counter()
    decisions: Counter[str] = Counter()
    degraded = 0
    labels_file = None
    if args.labels:
        Path(args.labels).parent.mkdir(parents=True, exist_ok=True)
        labels_file = open(args.labels, "a")  # noqa: SIM115

    limits = httpx.Limits(max_connections=args.max_conn, max_keepalive_connections=args.max_conn)
    sem = asyncio.Semaphore(args.max_in_flight)
    dropped = 0

    async with httpx.AsyncClient(timeout=args.timeout, limits=limits, http2=False) as client:

        async def one(item) -> None:
            nonlocal degraded
            async with sem:
                started = time.perf_counter()
                try:
                    resp = await client.post(
                        args.url,
                        content=item.txn.model_dump_json(),
                        headers={"content-type": "application/json"},
                    )
                    elapsed = (time.perf_counter() - started) * 1000
                    statuses[str(resp.status_code)] += 1
                    if resp.status_code == 200:
                        body = resp.json()
                        client_lat.append(elapsed)
                        server_lat.append(body["latency_ms"])
                        decisions[body["decision"]] += 1
                        degraded += int(body["degraded"])
                except httpx.HTTPError as exc:
                    statuses[type(exc).__name__] += 1
            if labels_file:
                labels_file.write(
                    json.dumps(
                        {
                            "transaction_id": str(item.txn.transaction_id),
                            "is_fraud": item.is_fraud,
                            "pattern": item.pattern,
                        }
                    )
                    + "\n"
                )

        tasks: set[asyncio.Task] = set()
        interval = 1.0 / args.rps
        start = time.perf_counter()
        total = int(args.rps * args.duration)
        for i in range(total):
            target = start + i * interval
            delay = target - time.perf_counter()
            if delay > 0:
                await asyncio.sleep(delay)
            if len(tasks) >= args.max_in_flight * 4:
                dropped += 1  # client cannot keep up: count it, do not hide it
                continue
            task = asyncio.create_task(one(next(stream)))
            tasks.add(task)
            task.add_done_callback(tasks.discard)
        await asyncio.gather(*tasks)
        wall = time.perf_counter() - start

    if labels_file:
        labels_file.close()

    ok = statuses.get("200", 0)
    sent = sum(statuses.values())
    return {
        "run_at": datetime.now(UTC).isoformat(),
        "git_sha": _git_sha(),
        "url": args.url,
        "target_rps": args.rps,
        "duration_s": args.duration,
        "achieved_rps": round(sent / wall, 1),
        "sent": sent,
        "client_dropped": dropped,
        "error_rate": round(1 - ok / sent, 5) if sent else None,
        "statuses": dict(statuses),
        "decisions": dict(decisions),
        "degraded_responses": degraded,
        "client_latency_ms": percentile_summary(client_lat),
        "server_latency_ms": percentile_summary(server_lat),
        "note": "Synthetic data. Client latency includes the network path from the load generator.",
    }


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--url", required=True)
    p.add_argument("--rps", type=float, default=50)
    p.add_argument("--duration", type=float, default=30)
    p.add_argument("--seed", type=int, default=7)
    p.add_argument("--fraud-rate", type=float, default=0.005)
    p.add_argument("--drift", action="store_true")
    p.add_argument("--timeout", type=float, default=5.0)
    p.add_argument("--max-conn", type=int, default=200)
    p.add_argument("--max-in-flight", type=int, default=500)
    p.add_argument("--out", default="")
    p.add_argument("--labels", default="")
    args = p.parse_args()
    summary = asyncio.run(run(args))
    text = json.dumps(summary, indent=2)
    print(text)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(text + "\n")


if __name__ == "__main__":
    main()
