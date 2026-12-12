# 0006 Databricks, not Fabric

- Context: the lake needs streaming ingestion, SQL and dbt.
- Decision: Azure Databricks with Unity Catalog and serverless compute.
- Alternatives: Microsoft Fabric. Not tried in this project.
- Consequences: classic clusters were blocked on the trial subscription, so only serverless was used. Databricks was the largest project cost.
