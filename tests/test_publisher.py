from __future__ import annotations

from datetime import UTC, datetime

from test_scoring import make_txn

from risklens.common.schemas import Decision, DecisionEvent, Features
from risklens.scoring_api.publisher import EventHubPublisher, partition_for


class FakeBatch(list):
    def __init__(self, partition_id):
        super().__init__()
        self.partition_id = partition_id

    def add(self, item):
        if len(self) >= 3:
            raise ValueError("full")
        self.append(item)


class FakeClient:
    def __init__(self, fail=False):
        self.fail = fail
        self.received = 0

    async def get_partition_ids(self):
        return [str(i) for i in range(4)]

    async def create_batch(self, partition_id):
        return FakeBatch(partition_id)

    async def send_batch(self, batch, timeout=None):
        if self.fail:
            raise ConnectionError("event hubs down")
        self.received += len(batch)

    async def close(self):
        return None


def event(account_id="acc_1") -> DecisionEvent:
    txn = make_txn(account_id=account_id)
    decision = Decision(
        transaction_id=txn.transaction_id,
        decision="approve",
        score=None,
        reason_codes=[],
        rules_fired=[],
        model_version="none",
        degraded=False,
        latency_ms=1.0,
    )
    return DecisionEvent(
        transaction=txn, features=Features(), decision=decision, decided_at=datetime.now(UTC)
    )


async def test_every_published_event_is_sent_by_close():
    client = FakeClient()
    publisher = EventHubPublisher("ns", "hub", client=client)
    await publisher.start()
    for i in range(50):
        await publisher.publish(event(f"acc_{i % 7}"))
    await publisher.close()
    assert client.received == 50
    assert publisher.stats() == {"sent": 50, "failed": 0, "dropped": 0, "queued": 0}


async def test_failures_and_full_queue_are_counted_not_hidden():
    publisher = EventHubPublisher("ns", "hub", client=FakeClient(fail=True), max_queue=2)
    await publisher.start()
    for _ in range(5):  # same account, same queue, no chance to drain in between
        await publisher.publish(event())
    await publisher.close()
    assert publisher.stats() == {"sent": 0, "failed": 2, "dropped": 3, "queued": 0}


def test_same_account_always_maps_to_the_same_partition():
    assert partition_for("acc_000123", 32) == partition_for("acc_000123", 32)
