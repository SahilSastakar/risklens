#!/usr/bin/env bash
# One-time bootstrap. The only step that is not Terraform (recorded in docs/manual-steps.md).
# Safe to run again: every step checks or tolerates existing resources.
#
# Creates:
#   rg-risklens-tfstate   storage account + container for Terraform state
#   rg-risklens           the app resource group (Terraform fills it) + container registry
#   Entra app "risklens-github-oidc" with federated credentials for this GitHub repo
#   Role assignments scoped to rg-risklens only (not the whole subscription)
#   GitHub repo variables (identifiers only, no secrets)
set -euo pipefail

REPO="${REPO:-SahilSastakar/risklens}"
LOCATION="${LOCATION:-australiaeast}"
SUB_ID="$(az account show --query id -o tsv)"
TENANT_ID="$(az account show --query tenantId -o tsv)"
SHORT="${SUB_ID:0:6}"
APP_RG="rg-risklens"
STATE_RG="rg-risklens-tfstate"
STATE_SA="strisklenstf${SHORT}"
STATE_CONTAINER="tfstate"
ACR="acrrisklens${SHORT}"
APP_NAME="risklens-github-oidc"

echo "== providers"
for ns in Microsoft.App Microsoft.EventHub Microsoft.ContainerRegistry Microsoft.OperationalInsights \
          Microsoft.Insights Microsoft.Network Microsoft.ManagedIdentity Microsoft.Storage \
          Microsoft.Consumption Microsoft.Databricks Microsoft.KeyVault; do
  az provider register --namespace "$ns" -o none
done

echo "== resource groups"
az group create -n "$STATE_RG" -l "$LOCATION" -o none
az group create -n "$APP_RG" -l "$LOCATION" -o none

echo "== terraform state storage"
az storage account create -n "$STATE_SA" -g "$STATE_RG" -l "$LOCATION" --sku Standard_LRS \
  --kind StorageV2 --min-tls-version TLS1_2 --allow-blob-public-access false -o none
az storage container create -n "$STATE_CONTAINER" --account-name "$STATE_SA" --auth-mode key -o none
SA_ID="$(az storage account show -n "$STATE_SA" -g "$STATE_RG" --query id -o tsv)"

echo "== container registry"
az acr create -n "$ACR" -g "$APP_RG" -l "$LOCATION" --sku Basic --admin-enabled false -o none
ACR_ID="$(az acr show -n "$ACR" --query id -o tsv)"

echo "== entra app + federated credentials for GitHub OIDC"
CLIENT_ID="$(az ad app list --display-name "$APP_NAME" --query '[0].appId' -o tsv)"
if [[ -z "$CLIENT_ID" ]]; then
  CLIENT_ID="$(az ad app create --display-name "$APP_NAME" --query appId -o tsv)"
fi
az ad sp show --id "$CLIENT_ID" -o none 2>/dev/null || az ad sp create --id "$CLIENT_ID" -o none
SP_OID="$(az ad sp show --id "$CLIENT_ID" --query id -o tsv)"

add_fic() {
  local name="$1" subject="$2"
  if ! az ad app federated-credential list --id "$CLIENT_ID" --query "[?name=='$name']" -o tsv | grep -q .; then
    az ad app federated-credential create --id "$CLIENT_ID" --parameters "{
      \"name\": \"$name\", \"issuer\": \"https://token.actions.githubusercontent.com\",
      \"subject\": \"$subject\", \"audiences\": [\"api://AzureADTokenExchange\"]}" -o none
  fi
}
# GitHub now sends subjects with numeric IDs (owner@id/repo@id). Register both forms.
IDS="$(gh api "repos/${REPO}" -q '"\(.owner.login)@\(.owner.id)/\(.name)@\(.id)"')"
for subj in "$REPO" "$IDS"; do
  sfx="$( [[ "$subj" == "$REPO" ]] && echo "" || echo "-ids" )"
  add_fic "gh-main${sfx}" "repo:${subj}:ref:refs/heads/main"
  add_fic "gh-pr${sfx}" "repo:${subj}:pull_request"
  add_fic "gh-env-prod${sfx}" "repo:${subj}:environment:prod"
done

echo "== role assignments (least privilege that still lets Terraform work)"
RG_ID="$(az group show -n "$APP_RG" --query id -o tsv)"
assign() {
  az role assignment create --assignee-object-id "$1" --assignee-principal-type "$2" \
    --role "$3" --scope "$4" -o none 2>/dev/null || true
}
assign "$SP_OID" ServicePrincipal "Contributor" "$RG_ID"
# Terraform creates role assignments for the app identities, so it needs this on the RG only.
assign "$SP_OID" ServicePrincipal "Role Based Access Control Administrator" "$RG_ID"
assign "$SP_OID" ServicePrincipal "Storage Blob Data Contributor" "$SA_ID"
assign "$SP_OID" ServicePrincipal "AcrPush" "$ACR_ID"
# The signed-in user can also run Terraform locally with the same state.
ME_OID="$(az ad signed-in-user show --query id -o tsv)"
assign "$ME_OID" User "Storage Blob Data Contributor" "$SA_ID"

echo "== GitHub variables (identifiers, not secrets)"
gh variable set AZURE_CLIENT_ID --repo "$REPO" --body "$CLIENT_ID"
gh variable set AZURE_TENANT_ID --repo "$REPO" --body "$TENANT_ID"
gh variable set AZURE_SUBSCRIPTION_ID --repo "$REPO" --body "$SUB_ID"
gh variable set TF_STATE_RG --repo "$REPO" --body "$STATE_RG"
gh variable set TF_STATE_SA --repo "$REPO" --body "$STATE_SA"
gh variable set ACR_NAME --repo "$REPO" --body "$ACR"
gh variable set PIPELINE_OBJECT_ID --repo "$REPO" --body "$SP_OID"
if [[ -n "${ALERT_EMAIL:-}" ]]; then
  gh secret set ALERT_EMAIL --repo "$REPO" --body "$ALERT_EMAIL"
fi

cat <<EOF
Done.
  state:    $STATE_SA/$STATE_CONTAINER (rg $STATE_RG)
  registry: $ACR
  client:   $CLIENT_ID
Next: push to main, or run Terraform locally with infra/backend.hcl.
EOF
