# 0005 Identity and secrets

- Context: no secrets in the repo, least privilege where the budget allows.
- Decision: GitHub Actions logs in with OIDC (no client secret exists). Each service has its own user-assigned managed identity with only the roles it needs. The pipeline identity is scoped to one resource group.
- Exceptions: the KEDA Event Hubs scaler and the checkpoint reader use a listen-only key and a storage connection string, held as Container Apps secrets that Terraform sets from its state. They never appear in the repo.
- At work: move those into Key Vault references, use KEDA workload identity, add private endpoints, and restrict the RBAC Administrator role with a condition.
