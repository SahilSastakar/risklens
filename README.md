# RiskLens

Real-time payment risk decisions on Azure. Each payment gets `approve`, `step_up` or
`decline`, with the reasons, and every decision is recorded so it can be audited.

All data is synthetic and nobody uses this system. It is a personal project with a
production-style architecture, load-tested at 100 requests per second.

**Try it offline:** clone the repo and open [demo/index.html](demo/index.html) in a browser.

## How it works

```mermaid
flowchart LR
  G[Load generator] --> A[Scoring API<br/>FastAPI on Container Apps<br/>rules + ONNX model]
  A <--> R[(Redis<br/>online features)]
  A -- async publish --> E[[Event Hubs<br/>32 partitions, key = account]]
  E --> U[Feature updater<br/>idempotent] --> R
  E --> B[(Bronze)] --> S[(Silver<br/>dedupe, quarantine)] --> Go[(Gold<br/>dbt)]
  S --> T[Model training] --> A
```

The request path does one Redis round trip, runs the rules and the model in process,
and queues the event. It never queries a database. If Redis is slow or down, the API
decides with rules only and marks the response `degraded`.

## Measured results

Load tests ran from a laptop in India against Australia East on 12 December 2026.
"Server" is time inside the API.
Only the run marked "model live" includes the model. The others were rules only.

| Run | Requests | Errors | Degraded | Server p99 |
|---|---|---|---|---|
| 100 rps, before tuning | 12,000 | 0 | 1,055 | 17.5 ms |
| 100 rps, after tuning | 12,000 | 0 | 0 | 12.35 ms |
| 100 rps with the model live | 12,000 | 0 | 3 | 12.92 ms |
| 20 rps with Redis stopped | 1,200 | 0 | 1,200 | 9.8 ms |

- **What the first run found:** 48 slow Redis reads led to 1,055 degraded decisions,
  because the circuit breaker stayed open for 10 seconds each time. A longer read limit
  and a 1 second cooldown removed them ([ADR 0004](docs/adr/0004-redis-container-and-degraded-mode.md)).
- **Client p99 was 263 ms** in the tuned run. That includes the network from India.
- **300 rps was not proven.** The load generator ran out of capacity first.
- **Fail-open:** with Redis stopped, every payment in the drill was approved. A real
  payment system might prefer to step up large amounts instead.

Raw results are in [evidence/load](evidence/load).

### Model

Logistic regression, trained from the recorded decisions using the features as they
stood at decision time, split by time. Test window: 10,675 payments, 78 of them fraud.

| | Fraud caught | Precision |
|---|---|---|
| Rules alone | 23 of 78 | 0.08 |
| Model alone, threshold 0.3 | 34 of 78 | 0.63 |
| Rules or model | 36 of 78 | 0.12 |

PR-AUC 0.514, Gini 0.896, KS 0.843. These describe the model on synthetic data only.
The same accounts appear in train and test.

**Drift:** in an offline simulation with a new fraud pattern, the score PSI stayed green
(0.001) while the model caught 0 of 71 of the new events. A small new pattern does not
move the overall score distribution, so it takes labels or per-segment checks to see it.

### Data pipeline

39,307 rows in bronze, 39,283 in silver after removing duplicates, 39,283 in gold.
dbt builds 2 models with 10 tests, including a gold to silver reconciliation.

### Cost

About ₹443 per 1 million decisions at 100 rps, estimated from list prices and measured
replica counts ([method](evidence/cost/cost-per-million.txt)). The actual bill for the
build from 10 to 12 December was ₹720 when read, mostly Databricks
([detail](evidence/cost/cost-10-to-12-dec.txt)).

## Run it

```bash
uv sync
uv run pytest
uv run --group train python training/train.py   # needs the ledger export in data/export
```

To deploy it you need an Azure subscription. Run `infra/bootstrap/bootstrap.sh` once (it sets
the GitHub variables) and merge to `main`. See [docs/manual-steps.md](docs/manual-steps.md).

## Repository

| Folder | Content |
|---|---|
| `src/risklens` | Scoring API, feature updater, load generator |
| `infra` | Terraform |
| `.github/workflows` | CI and deploy, with OIDC and no stored cloud password |
| `lakehouse` | Databricks notebooks and the dbt project |
| `training` | Model training and the drift scenario |
| `demo` | Offline demo |
| `docs` | Decision records and manual steps |
| `evidence` | Test output, reports and screenshots |

## Not built

- AI investigator, Power BI report and canary releases.
- dbt runs from a laptop, not in CI.
- Services use public endpoints. At work I would add private endpoints and a firewall.
- One region only.
