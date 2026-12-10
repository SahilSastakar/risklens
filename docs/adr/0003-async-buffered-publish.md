# 0003 Publish decisions asynchronously from a buffer

- Context: the scoring path has a latency budget near 100 ms at p99. A synchronous send to Event Hubs adds a network round trip to every request.
- Decision: the scorer puts each decision event in the Event Hubs SDK buffer and returns. The SDK sends batches in the background.
- Alternatives: synchronous send (safer, slower); the outbox pattern with a local store (safest, more moving parts).
- Consequences: if a replica crashes, events still in its buffer are lost from the ledger even though the payment got a decision. At work I would use an outbox or a synchronous send with a tight timeout. This trade-off is stated, not hidden.
