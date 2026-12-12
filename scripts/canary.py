"""Canary release for the scorer: 10 percent, check, then 50 and 100, or roll back.

A new revision is checked on its own label URL, so the health figures describe
only the new code. If it fails, traffic goes back to the previous revision.

  uv run python scripts/canary.py --env REDIS_HOST=wrong-host      # drill: must roll back
  uv run python scripts/canary.py --env LOG_LEVEL=INFO             # healthy: must promote
"""

from __future__ import annotations

import argparse
import itertools
import json
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx
import numpy as np

from risklens.generator.synthetic import SyntheticGenerator

RG, APP = "rg-risklens", "ca-risklens-scorer"
LIMITS = {"error_rate": 0.01, "degraded_rate": 0.05, "p95_ms": 100.0}
PROBES = 200
ROOT = Path(__file__).resolve().parents[1]


def az(*args: str) -> str:
    return subprocess.run(["az", *args], check=True, capture_output=True, text=True).stdout.strip()


def app(query: str) -> str:
    return az("containerapp", "show", "-g", RG, "-n", APP, "--query", query, "-o", "tsv")


def traffic(weights: dict[str, int]) -> None:
    pairs = [f"{name}={weight}" for name, weight in weights.items()]
    az("containerapp", "ingress", "traffic", "set", "-g", RG, "-n", APP,
       "--revision-weight", *pairs)


def probe(url: str, seed: int) -> dict:
    events = itertools.islice(SyntheticGenerator(seed=seed).events(), PROBES)
    errors, degraded, latency = 0, 0, []
    with httpx.Client(timeout=30) as client:
        for item in events:
            try:
                response = client.post(f"{url}/v1/score", content=item.txn.model_dump_json(),
                                       headers={"content-type": "application/json"})
                response.raise_for_status()
                body = response.json()
                degraded += body["degraded"]
                latency.append(body["latency_ms"])
            except httpx.HTTPError:
                errors += 1
    return {
        "error_rate": errors / PROBES,
        "degraded_rate": degraded / PROBES,
        "p95_ms": float(np.percentile(latency, 95)) if latency else float("inf"),
    }


def healthy(result: dict) -> bool:
    return all(result[name] <= limit for name, limit in LIMITS.items())


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--env", required=True, help="NAME=value set on the new revision")
    args = parser.parse_args()
    name, _ = args.env.split("=", 1)
    log: list[str] = []

    def say(text: str) -> None:
        line = f"{datetime.now(UTC):%H:%M:%S} {text}"
        print(line, flush=True)
        log.append(line)

    previous_value = app(
        f"properties.template.containers[0].env[?name=='{name}'].value | [0]"
    )
    az("containerapp", "revision", "set-mode", "-g", RG, "-n", APP, "--mode", "multiple")
    stable = app("properties.latestReadyRevisionName")
    traffic({stable: 100})
    say(f"stable revision {stable}")

    suffix = f"c{int(time.time()) % 100000}"
    new = f"{APP}--{suffix}"
    az("containerapp", "update", "-g", RG, "-n", APP, "--revision-suffix", suffix,
       "--set-env-vars", args.env)
    az("containerapp", "revision", "label", "add", "-g", RG, "-n", APP,
       "--label", "canary", "--revision", new, "--no-prompt")
    fqdn = app("properties.configuration.ingress.fqdn")
    label_url = "https://" + fqdn.replace(f"{APP}.", f"{APP}---canary.", 1)
    say(f"new revision {new} with {args.env}")

    promoted = True
    for seed, weight in ((901, 10), (902, 50), (903, 100)):
        started = time.perf_counter()
        traffic({stable: 100 - weight, new: weight})
        result = probe(label_url, seed)
        say(f"{weight}% traffic: errors {result['error_rate']:.3f}, "
            f"degraded {result['degraded_rate']:.3f}, p95 {result['p95_ms']:.1f} ms")
        if not healthy(result):
            started = time.perf_counter()
            traffic({stable: 100, new: 0})
            say(f"gate failed, rolled back in {time.perf_counter() - started:.1f}s")
            promoted = False
            break
    if not promoted:
        az("containerapp", "revision", "deactivate", "-g", RG, "-n", APP, "--revision", new)
        # Single mode sends traffic to the newest revision, so make the newest one good again.
        restore = (["--set-env-vars", f"{name}={previous_value}"] if previous_value
                   else ["--remove-env-vars", name])
        az("containerapp", "update", "-g", RG, "-n", APP,
           "--revision-suffix", f"{suffix}r", *restore)
    az("containerapp", "revision", "set-mode", "-g", RG, "-n", APP, "--mode", "single")
    say("promoted" if promoted else "stable configuration restored")

    out = ROOT / "evidence" / "drills" / f"canary-{'promoted' if promoted else 'rollback'}.txt"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        f"Canary release on {datetime.now(UTC):%Y-%m-%d}. Limits: {json.dumps(LIMITS)}. "
        f"{PROBES} probes per step.\n\n" + "\n".join(log) + "\n"
    )


if __name__ == "__main__":
    main()
