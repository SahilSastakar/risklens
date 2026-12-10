# 0002 Event Hubs Standard with 32 partitions

- Context: decisions must reach the feature updater and the lake, in order per account, and the design should hold at 100x load.
- Decision: Event Hubs Standard, one hub with 32 partitions, partition key = account_id, 1 throughput unit by default.
- Alternatives: Basic has no Kafka endpoint and one consumer group. Premium and Dedicated cost too much. Self-run Kafka needs ops time.
- Consequences: 32 is the most Standard allows and it cannot be raised later, so it is set on day one (partitions are free). Consumer parallelism per group stops at 32. One TU takes 1 MB/s or 1,000 events/s in.
