# Manual steps

Everything is Terraform except these one-time steps.

| Date | Step | Why it cannot be Terraform |
|---|---|---|
| 2026-12-10 | Ran `infra/bootstrap/bootstrap.sh` with my own `az login` | Terraform needs somewhere to keep its state and an identity to run as before it can run in CI. This script makes both: the state storage account, the registry, the Entra app with GitHub OIDC federated credentials, and role assignments scoped to `rg-risklens` |
