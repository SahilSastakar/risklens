# Cost

| Figure | Value | Source |
|---|---|---|
| Spend this month, whole subscription, when read | ₹2,472 | [cost-final.txt](../evidence/cost/cost-final.txt) |
| Of which RiskLens | ₹725 | same file |
| Of which older, unrelated resources | ₹1,747 | same file |
| Estimated running cost per 1 million decisions at 100 rps | ₹443 | [cost-per-million.txt](../evidence/cost/cost-per-million.txt) |

Billing data lags, so the final bill is higher than the figures read on 12 December 2026.

## Where to save first
1. The feature updater ran at its maximum of 8 replicas during the load test. One consumer
   handles many partitions, so a lower maximum or a higher lag threshold should cost less.
2. Databricks was the largest RiskLens cost. Run streams on a schedule, not on demand by hand.
3. Keep minimum replicas at 0 outside tests.

## Teardown
`make teardown` removes what Terraform created. It keeps the registry, the Terraform state and
the resource groups. Delete those by hand if the project will not be rebuilt.
