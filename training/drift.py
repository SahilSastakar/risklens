"""Offline drift scenario: does PSI notice a fraud pattern the model never saw?

Replays generated events through the real feature code (in-memory Redis), so
features are built the same way as online. Compares a normal stream with one
where the wallet_mule pattern appears.

  uv run --group train --group dev python training/drift.py
"""

from __future__ import annotations

import asyncio
import itertools
from datetime import UTC, datetime, timedelta
from pathlib import Path

import fakeredis
import numpy as np
from train import band, psi

from risklens.common.schemas import Decision, DecisionEvent
from risklens.feature_updater.updater import FeatureUpdater
from risklens.generator.synthetic import SyntheticGenerator
from risklens.scoring_api.features import FeatureStore
from risklens.scoring_api.model import Model, feature_vector
from risklens.scoring_api.settings import Settings

ROOT = Path(__file__).resolve().parents[1]
EVENTS = 20_000
START = datetime(2026, 12, 1, tzinfo=UTC)


async def replay(model: Model, *, seed: int, drift: bool) -> tuple[np.ndarray, np.ndarray]:
    redis = fakeredis.FakeAsyncRedis()
    store, updater = FeatureStore(redis, timeout_s=5), FeatureUpdater(redis)
    generator = SyntheticGenerator(seed=seed, drift=drift)
    scores, mule = [], []
    for i, item in enumerate(itertools.islice(generator.events(), EVENTS)):
        # 20 payments a second of simulated time.
        txn = item.txn.model_copy(update={"event_time": START + timedelta(seconds=i / 20)})
        read = await store.read(txn)
        score = model.score(feature_vector(txn, read.features))
        scores.append(score)
        mule.append(item.pattern == "wallet_mule")
        decision = Decision(
            transaction_id=txn.transaction_id,
            decision="approve",
            score=score,
            reason_codes=[],
            rules_fired=[],
            model_version=model.version,
            degraded=False,
            latency_ms=0,
        )
        event = DecisionEvent(
            transaction=txn, features=read.features, decision=decision, decided_at=txn.event_time
        )
        await updater.apply([event])
    await redis.aclose()
    return np.asarray(scores), np.asarray(mule)


async def main() -> None:
    model = Model(str(ROOT / "models" / "model.onnx"))
    threshold = Settings().threshold_step_up
    baseline, _ = await replay(model, seed=501, drift=False)
    edges = np.unique(np.quantile(baseline, np.linspace(0.1, 0.9, 9)))
    report = [
        "Drift scenario (offline simulation, synthetic data)",
        f"model: {model.version}, {EVENTS} events per stream, frozen bins from the baseline",
        "",
    ]
    for name, drift, seed in (("no drift", False, 502), ("new pattern", True, 503)):
        scores, mule = await replay(model, seed=seed, drift=drift)
        value = psi(baseline, scores, edges)
        line = f"{name}: score PSI {value:.4f} ({band(value)})"
        if mule.any():
            caught = int((scores[mule] >= threshold).sum())
            line += f", wallet_mule events caught {caught} of {int(mule.sum())}"
        report.append(line)
    out = ROOT / "evidence" / "model" / "drift-report.txt"
    out.write_text("\n".join(report) + "\n")
    print("\n".join(report))


if __name__ == "__main__":
    asyncio.run(main())
