# RiskLens

**Real-time payment risk decisions on Azure.** Each card payment gets `approve`, `step_up`
or `decline` with the reasons, and every decision is recorded so it can be audited.

A fraud check has to answer while the customer waits, keep working when a part of it fails,
and leave a trail that an analyst can question later. RiskLens builds that path end to end:
a scoring API, a streaming pipeline into a lakehouse, a model with monitoring, and an
investigator that answers questions about the decisions.

This is a personal project on **synthetic data**. Nobody uses it, and it was load-tested at
100 requests per second. The Azure resources are now switched off, so the results here come
from saved evidence, and the two demos run on your own machine.

## Highlights

| Area | Result |
|---|---|
| Speed | 100 requests per second, 12,000 of 12,000 succeeded, p99 12.92 ms inside the API |
| Failure handling | With Redis stopped, payments were still scored using rules only |
| Safe releases | A broken canary release was rolled back in 23.7 s |
| Data quality | 64 dbt data tests and 1 unit test, with reconciliation from raw events to gold |
| Model | Gini 0.896 and KS 0.843 on a time-based test split |
| Investigator | 34 of 35 number questions correct on its golden set |

What fell short is written down too: see [Measured results](#measured-results) and
[Not built](#not-built).

## Try it

Clone the repository and open either file in a browser. Neither needs a server or an account.

| [Score a payment](demo/index.html) | [Browse the investigator](demo/investigator.html) |
|---|---|
| ![Payment demo declining a card testing burst](docs/images/payment-demo.png) | ![Investigator page with a cited policy answer](docs/images/investigator.png) |

## Built with

| Part | Tools |
|---|---|
| Scoring API | Python, FastAPI, ONNX Runtime, Redis |
| Streaming | Azure Event Hubs, Container Apps with KEDA |
| Lakehouse | Databricks, Delta Lake, Unity Catalog, dbt |
| Models and checks | Logistic regression, LightGBM, scorecard, PSI and CSI, R |
| Investigator | Azure OpenAI, Azure AI Search, MCP, React |
| Operations | Terraform, GitHub Actions with OIDC, Key Vault, Application Insights |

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

### Burst, drills and releases

| Test | Result |
|---|---|
| Burst from inside Azure, 1,000 rps offered for 60 s | About 706 rps achieved. All 48,574 requests sent returned 200, 6.0% degraded, server p99 67 to 81 ms. 1,000 rps was not reached. |
| Broken release (wrong Redis host) on a 10% canary | 99.5% degraded at the gate, rolled back in 23.7 s |
| Healthy release, canary at 10%, 50%, 100% | Promoted, no errors or degraded responses in the probes |
| Feature updater stopped while scoring | 2,955 payments accepted. The backlog cleared within 21 s of the restart. |
| Three broken events sent to Event Hubs | Logged and skipped by the updater, quarantined with a reason each |
| Feature freshness, updater kept warm, light load | 643 updates, all under 5 s, mean 1.7 s, worst 2.7 s |

**Freshness has a limit.** In the earlier load tests the updater was allowed to scale to
zero, and many updates took longer than 5 s, some more than a minute. The 643-event result
is not a result under load ([detail](evidence/load/feature-freshness.txt)).

The canary is a script run by hand ([scripts/canary.py](scripts/canary.py)). The pipeline
itself deploys directly.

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

106,466 rows in bronze, 106,220 in silver after removing duplicates, 3 in quarantine and
106,220 in gold. dbt builds 4 gold models with 64 data tests and 1 unit test, including
reconciliation from bronze to gold. Metrics are defined once in
[metrics/metrics.yml](metrics/metrics.yml).

- A Databricks job runs bronze, silver and dbt in order. Its daily schedule is paused to avoid cost.
- A row filter limits the gold tables by region ([test](evidence/row-filter.txt)).
- A [Databricks dashboard](evidence/screenshots/dashboard-top.png) sits over the gold tables.

![dbt lineage](evidence/screenshots/dbt-lineage.png)

### Investigator

A question and answer tool for a fraud analyst, using Azure OpenAI and Azure AI Search. It
has read-only tools and can also run as an MCP server. On a golden set of 55 questions:

| Check | Result |
|---|---|
| Correct numbers | 34 of 35 |
| Policy answers with the right citation | 8 of 9 |
| Answers grounded in the policy text | 9 of 9 |
| Refused what it should refuse | 9 of 10 |
| Card token or device ID leaks | 0 |

The instructions were corrected after the first run, so these questions are not an unseen
test set ([report](evidence/copilot/eval-report.txt)).

The answers can be browsed in a small React page ([web](web)). It replays the recorded
answers and does not call a model.

Two other models were compared with the live one, and a monitoring report and an R check of
the statistics are in [evidence/model](evidence/model).

### Cost

About ₹443 per 1 million decisions at 100 rps, estimated from list prices and measured
replica counts ([method](evidence/cost/cost-per-million.txt)). The actual bill for the
build from 10 to 12 December was ₹720 when read, mostly Databricks
([detail](evidence/cost/cost-10-to-12-dec.txt)).

## Run it

```bash
uv sync
uv run pytest
cd web && npm ci && npm run build   # rebuilds demo/investigator.html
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
| `metrics`, `evals` | Metric definitions and the investigator's golden questions |
| `dashboards`, `scripts` | Dashboard definition, drills, canary and job deployment |
| `web` | React page for the investigator's recorded answers |
| `demo` | Offline demo |
| `docs` | Decision records and manual steps |
| `evidence` | Test output, reports and screenshots |

## Not built

- Power BI report.
- dbt and the investigator evaluation are not part of CI. There is no secret scan, type check or nightly run.
- The canary is not part of the deploy pipeline.
- Services use public endpoints. At work I would add private endpoints and a firewall.
- One region only.
