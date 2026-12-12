"""Publishes decision events to Event Hubs without slowing the request.

A request only puts its event on an in-memory queue. There is one queue and one
sender task per partition. While a send is in flight, new events wait in the
queue and go out together in the next batch, so batches grow with load.

The partition is chosen from account_id, so one account's events stay in order.

Trade-off (docs/adr/0003): events still queued when a replica dies are lost from
the ledger. The counters below make any loss or backlog visible in /ready.
"""

from __future__ import annotations

import asyncio
import logging
import zlib
from typing import Protocol

from risklens.common.schemas import DecisionEvent

log = logging.getLogger(__name__)

DEFAULT_PARTITIONS = 32


class Publisher(Protocol):
    async def start(self) -> None: ...
    async def publish(self, event: DecisionEvent) -> None: ...
    async def close(self) -> None: ...
    def stats(self) -> dict[str, int]: ...


class NullPublisher:
    """Used locally and in tests when no Event Hubs namespace is configured."""

    def __init__(self) -> None:
        self.events: list[DecisionEvent] = []

    async def start(self) -> None:
        return None

    async def publish(self, event: DecisionEvent) -> None:
        self.events.append(event)

    async def close(self) -> None:
        return None

    def stats(self) -> dict[str, int]:
        return {"sent": len(self.events), "failed": 0, "dropped": 0, "queued": 0}


def partition_for(account_id: str, partitions: int) -> int:
    """Stable across processes, unlike Python's hash()."""
    return zlib.crc32(account_id.encode()) % partitions


class EventHubPublisher:
    def __init__(self, namespace: str, eventhub: str, client=None, max_queue: int = 2_000) -> None:
        self._credential = None
        if client is None:
            from azure.eventhub.aio import EventHubProducerClient
            from azure.identity.aio import DefaultAzureCredential

            self._credential = DefaultAzureCredential()
            client = EventHubProducerClient(
                fully_qualified_namespace=f"{namespace}.servicebus.windows.net",
                eventhub_name=eventhub,
                credential=self._credential,
            )
        self._client = client
        self._max_queue = max_queue
        self._queues: list[asyncio.Queue] = []
        self._workers: list[asyncio.Task] = []
        self.sent = 0
        self.failed = 0
        self.dropped = 0

    async def start(self) -> None:
        """Connect and fetch the token at startup, not on the first payment."""
        try:
            ids = await asyncio.wait_for(self._client.get_partition_ids(), timeout=20)
            partitions = len(ids)
        except Exception as exc:
            log.warning("could not read partitions, assuming %d: %s", DEFAULT_PARTITIONS, exc)
            partitions = DEFAULT_PARTITIONS
        self._queues = [asyncio.Queue(maxsize=self._max_queue) for _ in range(partitions)]
        self._workers = [asyncio.create_task(self._send_loop(p)) for p in range(partitions)]

    async def publish(self, event: DecisionEvent) -> None:
        partition = partition_for(event.transaction.account_id, len(self._queues))
        try:
            self._queues[partition].put_nowait(event.model_dump_json())
        except asyncio.QueueFull:
            # Never block the payment path. Count the loss so it can be alerted on.
            self.dropped += 1

    async def _send_loop(self, partition: int) -> None:
        queue = self._queues[partition]
        while True:
            bodies = [await queue.get()]
            while len(bodies) < 500 and not queue.empty():
                bodies.append(queue.get_nowait())
            try:
                await self._send(str(partition), bodies)
            finally:
                for _ in bodies:
                    queue.task_done()

    async def _send(self, partition_id: str, bodies: list[str]) -> None:
        from azure.eventhub import EventData

        for attempt in (1, 2):
            done = 0
            try:
                batch = await self._client.create_batch(partition_id=partition_id)
                for body in bodies:
                    try:
                        batch.add(EventData(body))
                    except ValueError:  # batch is full
                        await self._client.send_batch(batch, timeout=10)
                        done += len(batch)
                        self.sent += len(batch)
                        batch = await self._client.create_batch(partition_id=partition_id)
                        batch.add(EventData(body))
                await self._client.send_batch(batch, timeout=10)
                self.sent += len(batch)
                return
            except Exception as exc:
                bodies = bodies[done:]
                log.warning("send to partition %s failed (try %d): %s", partition_id, attempt, exc)
        self.failed += len(bodies)

    def stats(self) -> dict[str, int]:
        return {
            "sent": self.sent,
            "failed": self.failed,
            "dropped": self.dropped,
            "queued": sum(q.qsize() for q in self._queues),
        }

    async def close(self) -> None:
        """Drain the queues before the replica stops."""
        try:
            await asyncio.wait_for(asyncio.gather(*(q.join() for q in self._queues)), timeout=20)
        except TimeoutError:
            log.error("shutdown with unsent events: %s", self.stats())
        for worker in self._workers:
            worker.cancel()
        await self._client.close()
        if self._credential:
            await self._credential.close()
