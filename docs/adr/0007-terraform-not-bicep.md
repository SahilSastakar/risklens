# 0007 Terraform, not Bicep

- Context: the environment must be rebuildable from the repository and deployed by CI.
- Decision: Terraform with the azurerm provider and remote state in Azure Storage.
- Alternatives: Bicep needs no state file and supports new Azure features sooner.
- Consequences: state must be protected and a one-time bootstrap creates it.
