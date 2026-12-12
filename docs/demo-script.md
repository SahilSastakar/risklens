# Demo video script (about 3 minutes)

Record the screen with Cmd+Shift+5 and speak over it. Open `demo/index.html` first.
Close mail and chat windows, and hide the bookmarks bar.

| Time | Show | Say |
|---|---|---|
| 0:00 | Architecture tab | "RiskLens decides whether to approve a card payment, ask for another check, or decline it. It runs on Azure. All the data is synthetic." |
| 0:25 | Same tab, point along the flow | "The API reads features from Redis, runs rules and a model in the same process, and publishes the decision to Event Hubs. The same events update the features and land in a lake." |
| 0:50 | Try a payment: Normal, then Card testing burst | "A normal payment is approved. Ten tiny payments in a row are declined by the velocity rules. The model alone scores this low, which is why I keep both." |
| 1:15 | Account takeover, then Impossible travel | "A new device with a large amount is caught by a rule and the model. A card used in two countries in ten minutes is caught by a rule." |
| 1:35 | Tick Stop Redis, run Account takeover | "If the feature store fails, the API still answers, with rules only, and says so. It fails open, so this one gets through. That is a trade-off I would raise with a risk team." |
| 1:55 | Recorded decisions, press Play | "These are decisions the deployed API recorded." |
| 2:10 | Measured results | "With the model live, at 100 requests per second the server p99 was 13 milliseconds. An earlier rules-only run had 1,055 degraded decisions. I traced it to the circuit breaker and fixed it." |
| 2:35 | Drift report | "My drift metric stayed green while the model missed a new fraud pattern completely. Score drift alone is not enough." |
| 2:50 | GitHub repo, Actions tab | "Infrastructure is Terraform, and every merge deploys through GitHub Actions." |

## Before you record

- Rehearse once with a timer.
- Say "synthetic" early. Do not say "production system" or "real users".
- If asked what 100 times more load would need, say what you have not tested.
