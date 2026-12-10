"""Async, batched publishing of decision events to Event Hubs.

The producer runs in buffered mode: the request returns as soon as the event is
in the in-memory buffer, and the SDK sends batches in the background. The
partition key is account_id, so one account's events stay in order.

Trade-off (written down in docs/adr/0003): an event still in the buffer when a
replica crashes is lost from the ledger, even though the payer got a decision.
"""

from __future__ import annotations

import logging
from typing import Protocol

from risklens.common.schemas import DecisionEvent

log = logging.getLogger(__name__)


class Publisher(Protocol):
    async def publish(self, event: DecisionEvent) -> None: ...
    async def close(self) -> None: ...


class NullPublisher:
    """Used locally and in tests when no Event Hubs namespace is configured."""

    def __init__(self) -> None:
        self.events: list[DecisionEvent] = []

    async def publish(self, event: DecisionEvent) -> None:
        self.events.append(event)

    async def close(self) -> None:
        return None


class EventHubPublisher:
    def __init__(self, namespace: str, eventhub: str) -> None:
        from azure.eventhub.aio import EventHubProducerClient
        from azure.identity.aio import DefaultAzureCredential

        self.sent = 0
        self.failed = 0
        self._credential = DefaultAzureCredential()
        self._client = EventHubProducerClient(
            fully_qualified_namespace=f"{namespace}.servicebus.windows.net",
            eventhub_name=eventhub,
            credential=self._credential,
            buffered_mode=True,
            on_success=self._on_success,
            on_error=self._on_error,
            max_wait_time=0.5,
        )

    async def _on_success(self, events, partition_id) -> None:
        self.sent += len(events)

    async def _on_error(self, events, partition_id, error) -> None:
        self.failed += len(events)
        log.error(
            "publish failed for %d events on partition %s: %s", len(events), partition_id, error
        )

    async def publish(self, event: DecisionEvent) -> None:
        from azure.eventhub import EventData

        data = EventData(event.model_dump_json())
        data.properties = {"schema_version": event.transaction.schema_version}
        await self._client.send_event(data, partition_key=event.transaction.account_id)

    async def close(self) -> None:
        await self._client.close(flush=True)
        await self._credential.close()
