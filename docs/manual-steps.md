# Manual steps

Almost everything in RiskLens is made by Terraform. This page lists the steps that were done by hand, why each one was not Terraform, and how to check it worked.

Never write a secret value on this page. Write only the name of the secret.

## Summary

| Date | Step | Where | Why it was not Terraform |
|---|---|---|---|
| 2026-12-10 | Bootstrap script | Terminal (`az`, `gh`) | Terraform needs a place for its state and an identity to run as before it can run at all |
| 2026-12-11 | Checked that Unity Catalog is on | Databricks UI | A check only, nothing was created |
| 2026-12-11 | Storage credential `risklens_lake_cred` | Databricks UI | Unity Catalog object, not an Azure resource |
| 2026-12-11 | External location `risklens_lake` | Databricks UI | Unity Catalog object |
| 2026-12-11 | Catalog `risklens` and schemas `bronze`, `silver`, `gold` | Databricks SQL editor | Unity Catalog objects |
| 2026-12-11 | Databricks CLI, secret scope `risklens`, secret `eh-listen` | Terminal | Databricks objects, and the secret value must not go into Terraform files |
| 2026-12-11 | Compute: serverless instead of a cluster | Databricks UI | The free trial subscription cannot start any classic cluster |

The Unity Catalog steps could be Terraform with the `databricks` provider. That is a second provider with its own login, so it was skipped to save time. It is the first thing to automate later.

---

## 1. Bootstrap (2026-12-10)

**What:** ran `infra/bootstrap/bootstrap.sh` once, logged in with my own `az login`.

**What it made:**
- `rg-risklens-tfstate`: a storage account `strisklenstf640e32` with a `tfstate` container. Terraform keeps its state file here.
- `rg-risklens`: the resource group that Terraform fills, plus the container registry `acrrisklens640e32`.
- An Entra app `risklens-github-oidc`. GitHub Actions logs in as this app with OIDC, so no password is stored anywhere.
- Roles for that app, only on `rg-risklens`: Contributor, Role Based Access Control Administrator, AcrPush, and Storage Blob Data Contributor on the state storage account.
- GitHub variables (IDs, not secrets) and one GitHub secret, `ALERT_EMAIL`.

**Why by hand:** a chicken-and-egg problem. Terraform cannot create the place where it stores its own state, or the identity it logs in as.

**Problem hit:** GitHub now sends the repo identity with number IDs (`SahilSastakar@72205875/risklens@1487991061`). The first login failed with `AADSTS700213`. Fix: added federated credentials for that format too. The script now adds both.

**Check:** `gh variable list` shows 6 variables. `az group list` shows `rg-risklens` and `rg-risklens-tfstate`.

---

## 2. Check that Unity Catalog is on (2026-12-11)

**What:** in Databricks, opened **Catalog** and looked for a catalog with the workspace name.

**Result:** found `dbw_risklens_8fvp4e`. Unity Catalog is on.

**Remember:**
- The workspace is `dbw-risklens-8fvp4e`. Catalog names cannot have hyphens, so they become underscores.
- `dbw` = Databricks workspace. `evhns` = Event Hubs namespace. They share the suffix `8fvp4e`, which is easy to mix up.
- Other catalogs you will see: `hive_metastore` (old, not used), `samples`, `system`.

---

## 3. Storage credential `risklens_lake_cred` (2026-12-11)

**What it is:** tells Unity Catalog which Azure identity to use when it reads or writes the lake. It points to the access connector `dbac-risklens-8fvp4e` (made by Terraform), which has the role Storage Blob Data Contributor on the lake storage account. No storage key is used.

**How:**
1. Get the access connector ID:
   `az databricks access-connector show -n dbac-risklens-8fvp4e -g rg-risklens --query id -o tsv`
2. Databricks: **Catalog** > gear icon > **Credentials** > **Create credential**.
3. Type **Azure Managed Identity**, name `risklens_lake_cred`, paste the ID. Leave the user-assigned identity field empty.

**Check:** the credential is listed under **Credentials**.

---

## 4. External location `risklens_lake` (2026-12-11)

**What it is:** a storage path joined to the credential. Unity Catalog allows access to files only under external locations.

**How:**
1. Databricks: **Catalog** > gear icon > **External locations** > **Create**.
2. Name `risklens_lake`.
3. URL `abfss://lake@strisklens8fvp4e.dfs.core.windows.net/`
   - `abfss` = the ADLS Gen2 driver over TLS
   - `lake` = the container
   - `strisklens8fvp4e` = the storage account
   - `dfs.core.windows.net` = the ADLS Gen2 endpoint
4. Credential `risklens_lake_cred`, then **Test connection**.

**Result:** Read, List, Write, Delete, Path exists and Hierarchical namespace all passed.

**Skipped on purpose:** the two "File events" checks failed. File events only help Auto Loader, which watches a folder for new files. RiskLens reads from Event Hubs, not from files. The fix would add the role Storage Account Contributor, which can change the whole storage account. That breaks least privilege, so it was not added. Used **Force create**.

---

## 5. Catalog and schemas (2026-12-11)

**What:** created the catalog `risklens` and the schemas `bronze`, `silver`, `gold` in the SQL editor (runs on a serverless SQL warehouse).

**How:**
```sql
CREATE CATALOG IF NOT EXISTS risklens
  MANAGED LOCATION 'abfss://lake@strisklens8fvp4e.dfs.core.windows.net/uc';
CREATE SCHEMA IF NOT EXISTS risklens.bronze;
CREATE SCHEMA IF NOT EXISTS risklens.silver;
CREATE SCHEMA IF NOT EXISTS risklens.gold;
```

**Remember:**
- Table names have 3 parts: `catalog.schema.table`, for example `risklens.bronze.decisions_raw`.
- The managed location is where Unity Catalog stores the table files for this catalog.
- `IF NOT EXISTS` makes the statement safe to run again (idempotent).

**Check:** **Catalog** > `risklens` shows the three schemas.

---

## 6. Databricks CLI and the Event Hubs secret (2026-12-11)

**What:** stored the listen-only Event Hubs connection string in a Databricks secret scope, so the notebook can read it without the value ever being in the code.

**How:**
1. Install and log in:
   ```
   brew tap databricks/tap
   brew install databricks
   databricks auth login --host https://adb-7405605206658325.5.azuredatabricks.net
   ```
2. Create the scope:
   `databricks secrets create-scope risklens`
3. Copy the key from Azure straight into the secret, without showing it on screen:
   ```
   az eventhubs eventhub authorization-rule keys list -g rg-risklens \
     --namespace-name evhns-risklens-8fvp4e --eventhub-name decisions \
     --authorization-rule-name listen-only --query primaryConnectionString -o tsv \
     | tr -d '\n' | databricks secrets put-secret risklens eh-listen
   ```
   - `|` sends the output of one command into the next.
   - `tr -d '\n'` removes the line break at the end.
   - The rule needs `--authorization-rule-name`. `-n` does not work for this command.
4. In a notebook: `dbutils.secrets.get(scope="risklens", key="eh-listen")`. The value shows as `[REDACTED]`.

**Why the listen-only key:** it can read events but cannot send or delete them. If it leaks, the damage is small (least privilege).

**Check:** `databricks secrets list-secrets risklens` shows `eh-listen`. It shows names only, never values.

---

## 7. Compute: serverless, not a cluster (2026-12-11)

**What happened:** tried to create an all-purpose cluster with `Standard_DS3_v2`. The UI said "not available for current account type".

**Why:** a free trial subscription blocks most VM sizes. The only sizes left that Databricks supports (`Standard_DC4ads_v6`, `Standard_EC4ads_v6`, `Standard_NC4as_T4_v3`) have a quota of 0, and a free trial cannot ask for more quota.

**Fix:** used **serverless** compute in the notebooks. Serverless runs in the Databricks account, not in my subscription, so my VM limits do not apply. It supports streaming with `trigger(availableNow=True)`. No cluster to stop: it is billed only while code runs.

**Related Terraform problem:** the workspace SKU `trial` failed with `TrialSkuNotSupportedForSubscriptionType`. Changed to `premium` in `infra/databricks.tf`.

**At work:** a normal subscription would use a job cluster for scheduled runs (cheaper per DBU) and an all-purpose cluster only for development.

## 12 December 2026: steps run from a laptop, outside the pipeline
- `terraform apply` of the Key Vault secret references (same code and state the pipeline uses).
- `scripts/deploy_job.sh` creates the Databricks job `risklens-pipeline`. The schedule is paused.
- `databricks lakeview create` and `update` for the dashboard in `dashboards/risklens.lvdash.json`.
- `scripts/burst_job.py` creates the Container Apps job `job-risklens-burst` for the burst test.
- Failure drills and canary: `scripts/drill_updater.py`, `scripts/send_poison.py`, `scripts/canary.py`.
- For the drills, `az containerapp` changed replica limits and revisions by hand. The next
  `terraform apply` returns them to the values in `infra/`.
- Tomorrow before pushing: set the GitHub variable `PIPELINE_OBJECT_ID` (see `infra/bootstrap/bootstrap.sh`).
