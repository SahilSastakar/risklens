# Key Vault and the AI services used by the investigator. All access is by role,
# with no keys: local authentication is switched off where the service allows it.

data "azurerm_client_config" "current" {}

resource "azurerm_key_vault" "main" {
  name                       = "kv-risklens-${local.suffix}"
  location                   = local.location
  resource_group_name        = local.rg
  tenant_id                  = data.azurerm_client_config.current.tenant_id
  sku_name                   = "standard"
  rbac_authorization_enabled = true
  soft_delete_retention_days = 7
  purge_protection_enabled   = false # the project is torn down after the build
  tags                       = local.tags
}

resource "azurerm_cognitive_account" "openai" {
  name                  = "oai-risklens-${local.suffix}"
  location              = local.location
  resource_group_name   = local.rg
  kind                  = "OpenAI"
  sku_name              = "S0"
  custom_subdomain_name = "oai-risklens-${local.suffix}"
  local_auth_enabled    = false
  tags                  = local.tags
}

# Capacity is in thousands of tokens per minute. Billing is per token used.
resource "azurerm_cognitive_deployment" "chat" {
  name                 = "chat"
  cognitive_account_id = azurerm_cognitive_account.openai.id
  model {
    format  = "OpenAI"
    name    = "gpt-4.1-mini"
    version = "2025-04-14"
  }
  sku {
    name     = "GlobalStandard"
    capacity = 50
  }
}

resource "azurerm_cognitive_deployment" "embed" {
  name                 = "embed"
  cognitive_account_id = azurerm_cognitive_account.openai.id
  model {
    format  = "OpenAI"
    name    = "text-embedding-3-small"
    version = "1"
  }
  sku {
    name     = "GlobalStandard"
    capacity = 50
  }
  depends_on = [azurerm_cognitive_deployment.chat] # one deployment change at a time
}

resource "azurerm_search_service" "main" {
  name                         = "srch-risklens-${local.suffix}"
  location                     = local.location
  resource_group_name          = local.rg
  sku                          = "free"
  local_authentication_enabled = false
  tags                         = local.tags
}

# The developer who runs the investigator and its evaluation from a laptop.
locals {
  developer_roles = var.developer_object_id == "" ? {} : {
    openai_user  = { role = "Cognitive Services OpenAI User", scope = azurerm_cognitive_account.openai.id }
    search_admin = { role = "Search Service Contributor", scope = azurerm_search_service.main.id }
    search_data  = { role = "Search Index Data Contributor", scope = azurerm_search_service.main.id }
    secrets      = { role = "Key Vault Secrets Officer", scope = azurerm_key_vault.main.id }
  }
}

resource "azurerm_role_assignment" "developer" {
  for_each             = local.developer_roles
  principal_id         = var.developer_object_id
  principal_type       = "User"
  role_definition_name = each.value.role
  scope                = each.value.scope
}

# ---- Secrets the container apps read, by reference ---------------------------------
# The pipeline has to read these on every plan, so it needs a data plane role too.
resource "azurerm_role_assignment" "pipeline_secrets" {
  count                = var.pipeline_object_id == "" ? 0 : 1
  principal_id         = var.pipeline_object_id
  principal_type       = "ServicePrincipal"
  role_definition_name = "Key Vault Secrets Officer"
  scope                = azurerm_key_vault.main.id
}

resource "azurerm_key_vault_secret" "appinsights_conn" {
  name         = "appinsights-conn"
  value        = azurerm_application_insights.ai.connection_string
  key_vault_id = azurerm_key_vault.main.id
  depends_on   = [azurerm_role_assignment.developer, azurerm_role_assignment.pipeline_secrets]
}

resource "azurerm_key_vault_secret" "eh_listen_conn" {
  name         = "eh-listen-conn"
  value        = azurerm_eventhub_authorization_rule.listen.primary_connection_string
  key_vault_id = azurerm_key_vault.main.id
  depends_on   = [azurerm_role_assignment.developer, azurerm_role_assignment.pipeline_secrets]
}

resource "azurerm_key_vault_secret" "storage_conn" {
  name         = "storage-conn"
  value        = azurerm_storage_account.lake.primary_connection_string
  key_vault_id = azurerm_key_vault.main.id
  depends_on   = [azurerm_role_assignment.developer, azurerm_role_assignment.pipeline_secrets]
}
