# 0004 Redis as a container, with a rules-only fallback

- Context: online features need sub-10 ms reads. Managed Redis costs more than this budget wants.
- Decision: Redis 7 runs as an internal container app (TCP ingress, no persistence). If a read takes over 20 ms or fails, the scorer decides with rules only and returns `degraded=true`. A circuit breaker stops retries for 10 s after 5 straight failures.
- Alternatives: Azure Managed Redis (the production choice), Cosmos DB free tier.
- Consequences: a Redis restart loses features. That is acceptable for a cache rebuilt from the stream, and the failure drill uses exactly this case. TCP ingress needs a VNet-integrated environment, so the environment has its own subnet.
