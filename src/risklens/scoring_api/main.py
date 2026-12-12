"""RiskLens scoring API.

Hot path per request: one Redis pipeline, rules, one in-process model call,
one non-blocking put onto the publish queue. No database query.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from contextlib import asynccontextmanager
from datetime import UTC, datetime

from fastapi import FastAPI, Request
from opentelemetry import metrics

from risklens.common.schemas import Decision, DecisionEvent, DecisionLabel, Transaction
from risklens.scoring_api import rules
from risklens.scoring_api.features import FeatureStore, default_features
from risklens.scoring_api.model import Model, feature_vector
from risklens.scoring_api.publisher import EventHubPublisher, NullPublisher, Publisher
from risklens.scoring_api.settings import Settings

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
# The Azure SDK logs every HTTP call at INFO. That would fill the daily log cap.
logging.getLogger("azure").setLevel(logging.WARNING)
log = logging.getLogger("risklens.scoring_api")

if os.getenv("APPLICATIONINSIGHTS_CONNECTION_STRING"):
    from azure.monitor.opentelemetry import configure_azure_monitor

    configure_azure_monitor(logger_name="risklens")

meter = metrics.get_meter("risklens.scoring_api")
decision_counter = meter.create_counter("risklens.decisions", description="Decisions by outcome")
latency_hist = meter.create_histogram("risklens.score_latency_ms", unit="ms")


REDIS_POOL_SIZE = 32


async def warm_up(rl: dict) -> None:
    """Open connections before the replica reports ready. Never fails startup."""
    try:
        pings = (rl["redis"].ping() for _ in range(REDIS_POOL_SIZE))
        await asyncio.wait_for(asyncio.gather(*pings, return_exceptions=True), timeout=5)
    except Exception as exc:
        log.warning("redis warm-up failed: %s", type(exc).__name__)
    await rl["publisher"].start()


def build_state(settings: Settings, redis_client=None, publisher: Publisher | None = None) -> dict:
    if redis_client is None:
        from redis.asyncio import BlockingConnectionPool, Redis

        # A fixed pool, opened at startup. Opening a connection takes longer than
        # the 20 ms read budget, so it must not happen inside a request.
        pool = BlockingConnectionPool(
            host=settings.redis_host,
            port=settings.redis_port,
            max_connections=REDIS_POOL_SIZE,
            timeout=settings.redis_timeout_s,
            socket_connect_timeout=1.0,
            socket_timeout=0.2,  # backstop; the request budget is enforced in FeatureStore
            health_check_interval=30,
        )
        redis_client = Redis(connection_pool=pool)
    if publisher is None:
        publisher = (
            EventHubPublisher(settings.eventhub_namespace, settings.eventhub_name)
            if settings.eventhub_namespace
            else NullPublisher()
        )
    return {
        "settings": settings,
        "redis": redis_client,
        "features": FeatureStore(redis_client, settings.redis_timeout_s),
        "model": Model(settings.model_path),
        "publisher": publisher,
    }


def create_app(state: dict | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.rl = state or build_state(Settings())
        await warm_up(app.state.rl)
        yield
        await app.state.rl["publisher"].close()
        await app.state.rl["redis"].aclose()

    app = FastAPI(title="RiskLens scoring API", version="0.1.0", lifespan=lifespan)

    @app.get("/health")
    async def health() -> dict:
        """Liveness: the process is up. Never depends on Redis."""
        return {"status": "ok"}

    @app.get("/ready")
    async def ready(request: Request) -> dict:
        """Readiness: we can still serve in degraded mode, so report rather than fail."""
        rl = request.app.state.rl
        return {
            "status": "ready",
            "model_version": rl["model"].version,
            "redis_breaker": rl["features"].breaker.state,
            "publisher": rl["publisher"].stats(),
        }

    @app.post("/v1/score", response_model=Decision)
    async def score(txn: Transaction, request: Request) -> Decision:
        started = time.perf_counter()
        rl = request.app.state.rl
        settings: Settings = rl["settings"]
        store: FeatureStore = rl["features"]
        model: Model = rl["model"]

        read = await store.read(txn)
        if read is not None and read.cached_decision is not None:
            return read.cached_decision.model_copy(update={"idempotent_replay": True})

        degraded = read is None
        features = default_features(txn) if degraded else read.features

        action, fired = rules.evaluate(
            txn, features, settings.blocked_merchants, settings.disabled_rules
        )
        reasons = list(fired)

        # Degraded mode is rules only: default features would mislead the model.
        vector = [] if degraded else feature_vector(txn, features)
        score_value = None if degraded else model.score(vector)
        if score_value is not None:
            model_action: DecisionLabel = "approve"
            if score_value >= settings.threshold_decline:
                model_action = "decline"
            elif score_value >= settings.threshold_step_up:
                model_action = "step_up"
            if model_action != "approve":
                reasons.append("MODEL_HIGH_RISK")
                reasons += [f"FACTOR_{name.upper()}" for name in model.top_factors(vector)]
            action = rules.strictest(action, model_action)

        decision = Decision(
            transaction_id=txn.transaction_id,
            decision=action,
            score=score_value,
            reason_codes=reasons,
            rules_fired=fired,
            model_version=model.version if not degraded else f"{model.version}+rules_only",
            degraded=degraded,
            latency_ms=0.0,
        )

        if not degraded:
            earlier = await store.store_decision(decision)
            if earlier is not None:  # a duplicate request won the race
                return earlier.model_copy(update={"idempotent_replay": True})

        decision.latency_ms = round((time.perf_counter() - started) * 1000, 3)
        await rl["publisher"].publish(
            DecisionEvent(
                transaction=txn, features=features, decision=decision, decided_at=datetime.now(UTC)
            )
        )
        decision_counter.add(1, {"decision": action, "degraded": str(degraded).lower()})
        latency_hist.record(decision.latency_ms, {"degraded": str(degraded).lower()})
        return decision

    return app


app = create_app()
