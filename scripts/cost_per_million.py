"""Estimate the running cost of 1 million decisions at the tested load.

An estimate from list prices and measured replica counts, not a bill.
Prices: Azure Retail Prices API, australiaeast, INR, read on 12 December 2026.
The API rounds per-second prices to 4 decimals, so treat the total as approximate.
Replica counts: Azure Monitor during evidence/load/rps100-tuned.json.

  uv run python scripts/cost_per_million.py
"""

from pathlib import Path

VCPU_SECOND = 0.0032
GIB_SECOND = 0.0004
REQUESTS_PER_MILLION = 37.1635
THROUGHPUT_UNIT_HOUR = 2.7873
INGRESS_PER_MILLION = 2.6014

RPS = 100
THROUGHPUT_UNITS = 3
# name: (replicas, vCPU each, GiB each)
APPS = {"scorer": (5, 1.0, 2), "updater": (8, 0.5, 1), "redis": (1, 0.5, 1)}


def main() -> None:
    seconds = 1_000_000 / RPS
    lines = {
        name: replicas * seconds * (vcpu * VCPU_SECOND + gib * GIB_SECOND)
        for name, (replicas, vcpu, gib) in APPS.items()
    }
    lines["HTTP requests"] = REQUESTS_PER_MILLION
    lines["Event Hubs throughput units"] = THROUGHPUT_UNITS * seconds / 3600 * THROUGHPUT_UNIT_HOUR
    lines["Event Hubs ingress events"] = INGRESS_PER_MILLION

    report = [
        "Estimated cost per 1 million decisions at 100 requests per second (INR)",
        "List prices, before free grants. Lake, registry, logs and network are not included.",
        "",
        *[f"{name:32s}{cost:8.0f}" for name, cost in lines.items()],
        f"{'total':32s}{sum(lines.values()):8.0f}",
        "",
        "The feature updater ran at its maximum of 8 replicas. That is the first thing to tune.",
    ]
    out = Path(__file__).resolve().parents[1] / "evidence" / "cost" / "cost-per-million.txt"
    out.write_text("\n".join(report) + "\n")
    print("\n".join(report))


if __name__ == "__main__":
    main()
