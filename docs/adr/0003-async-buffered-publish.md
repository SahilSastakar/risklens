# 0003 Publish decisions from an in-memory queue

- Context: the scoring path has a latency budget near 100 ms at p99, and a synchronous send to Event Hubs adds a network round trip to every request.
- First attempt: the SDK's buffered mode. In the deployed system, events reached Event Hubs minutes late or not at all, and requests timed out waiting on the publish step.
- Decision: the request puts the event on a bounded queue. One sender task per partition sends whatever is waiting as a batch. Sent, failed, dropped and queued counts are shown in `/ready`.
- Alternatives: synchronous send (safer, slower); an outbox in a local store (safest, more moving parts).
- Consequences: events still queued when a replica dies are lost from the ledger. A full queue drops events instead of blocking payments, and counts them. At work I would use an outbox. The partition is picked from a hash of account_id, so the Kafka message key in bronze is now empty.
