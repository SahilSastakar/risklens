"""Event Hubs consumer that keeps the online features fresh.

KEDA scales this app on unprocessed events (consumer lag). Checkpoints go to
blob storage after each batch is applied, so a crash replays at most one batch,
and the idempotent update makes the replay harmless.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from datetime import UTC, datetime

from opentelemetry import metrics
from redis.asyncio import Redis

from risklens.common.schemas import DecisionEvent
from risklens.feature_updater.updater import FeatureUpdater

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
# The Azure SDK logs every HTTP call at INFO. That would fill the daily log cap.
logging.getLogger("azure").setLevel(logging.WARNING)
log = logging.getLogger("risklens.feature_updater")

if os.getenv("APPLICATIONINSIGHTS_CONNECTION_STRING"):
    from azure.monitor.opentelemetry import configure_azure_monitor

    configure_azure_monitor(logger_name="risklens")

meter = metrics.get_meter("risklens.feature_updater")
staleness_hist = meter.create_histogram(
    "risklens.feature_staleness_s",
    unit="s",
    description="Time from decision to the feature update being applied",
)
applied_counter = meter.create_counter("risklens.features_applied")
duplicate_counter = meter.create_counter("risklens.features_duplicates")
poison_counter = meter.create_counter("risklens.poison_events")


async def run() -> None:
    from azure.eventhub.aio import EventHubConsumerClient
    from azure.eventhub.extensions.checkpointstoreblobaio import BlobCheckpointStore
    from azure.identity.aio import DefaultAzureCredential

    namespace = os.environ["EVENTHUB_NAMESPACE"]
    credential = DefaultAzureCredential()
    checkpoint_store = BlobCheckpointStore(
        blob_account_url=os.environ["CHECKPOINT_ACCOUNT_URL"],
        container_name=os.getenv("CHECKPOINT_CONTAINER", "checkpoints"),
        credential=credential,
    )
    redis = Redis(
        host=os.getenv("REDIS_HOST", "localhost"),
        port=int(os.getenv("REDIS_PORT", "6379")),
        socket_timeout=2,
    )
    updater = FeatureUpdater(redis)
    client = EventHubConsumerClient(
        fully_qualified_namespace=f"{namespace}.servicebus.windows.net",
        eventhub_name=os.getenv("EVENTHUB_NAME", "decisions"),
        consumer_group=os.getenv("CONSUMER_GROUP", "feature-updater"),
        credential=credential,
        checkpoint_store=checkpoint_store,
    )

    async def on_batch(partition_context, events) -> None:
        if not events:
            return
        parsed: list[DecisionEvent] = []
        for ev in events:
            try:
                parsed.append(DecisionEvent.model_validate_json(ev.body_as_str()))
            except Exception:
                # Poison message: log and skip, never block the partition.
                # The lake keeps the raw event and quarantines it in silver.
                poison_counter.add(1)
                log.warning(
                    "poison event on partition %s offset %s",
                    partition_context.partition_id,
                    ev.offset,
                )
        new = await updater.apply(parsed)
        now = datetime.now(UTC)
        for ev in parsed:
            staleness_hist.record((now - ev.decided_at).total_seconds())
        applied_counter.add(new)
        duplicate_counter.add(len(parsed) - new)
        await partition_context.update_checkpoint(events[-1])

    log.info("feature updater starting")
    async with client:
        await client.receive_batch(
            on_event_batch=on_batch,
            max_batch_size=300,
            max_wait_time=1,
            starting_position="-1",
        )


def main() -> None:
    started = time.monotonic()
    try:
        asyncio.run(run())
    finally:
        log.info("feature updater stopped after %.0f s", time.monotonic() - started)


if __name__ == "__main__":
    main()
