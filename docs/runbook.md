# Runbook

No alerts are configured apart from the budget emails. These are the three signals to alert
on, and what to do when each one fires. Set `API` to the scorer URL first.

## 1. Degraded decisions above 5 percent
1. `curl $API/ready` and read `redis_breaker`.
2. In Azure, open `ca-risklens-redis` and check that one replica is running.
3. Restart it from the Revisions page. The features are a cache and refill from new events.
4. Review degraded decisions above 500 AUD the next business day (policy FP-005).

## 2. p99 latency above 100 ms
1. In Application Insights, open Performance and select `POST /v1/score`.
2. Check the replica count. At the maximum, raise `scorer_max_replicas` and deploy.
3. If only the first requests are slow, the app was scaled to zero. Set `scorer_min_replicas` to 1.

## 3. Events not reaching the lake or the features
1. `curl $API/ready` and read `publisher`. Rising `failed` or `dropped` points at Event Hubs.
2. Check the throughput units, and raise `eventhub_capacity` if requests are throttled.
3. If the publisher is healthy, check the replicas and logs of `ca-risklens-updater`.
   It scales to zero when idle, so the first updates after a quiet period are slow.
4. Replayed events are safe: the updater and the silver merge both ignore duplicates.

## Roll back a bad release
Revert the merge commit and push. The deploy workflow applies the earlier version.
This takes one full pipeline run.

To release a change gradually, run `python scripts/canary.py --env NAME=VALUE`. It shifts
10, 50 and 100 percent of traffic and rolls back if errors, degraded responses or p95 are too high.
