# Service level targets

These are targets for the scoring API. Measured values come from load tests, not from real traffic.

| Signal | Target | Measured on 12 December 2026 |
|---|---|---|
| p99 time inside the API at 100 requests per second | under 100 ms | 12.92 ms |
| Requests answered without error | 99.9 percent | 12,000 of 12,000 |
| Decisions made in degraded mode | under 5 percent | 3 of 12,000 |

**Error budget.** A 99.9 percent target allows 1 failed request in 1,000. If the budget for a
month is used up, stop feature changes and work on reliability until it recovers.

| Feature updates applied within 5 s (light load, warm updater) | 95 percent | 643 of 643 |
| Backlog cleared after the updater restarts | no target set | 2,955 events within 21 s |

The freshness target was not met in load tests where the updater scaled from zero.

**Not measured:** availability over time, and freshness under load with a warm updater.
