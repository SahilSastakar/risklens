output "scorer_url" {
  value = "https://${azurerm_container_app.scorer.ingress[0].fqdn}"
}

output "eventhub_namespace" {
  value = azurerm_eventhub_namespace.ns.name
}

output "storage_account" {
  value = azurerm_storage_account.lake.name
}

output "app_insights_name" {
  value = azurerm_application_insights.ai.name
}

output "log_analytics_workspace_id" {
  value = azurerm_log_analytics_workspace.law.workspace_id
}

output "databricks_workspace_url" {
  value = "https://${azurerm_databricks_workspace.main.workspace_url}"
}

output "openai_endpoint" {
  value = azurerm_cognitive_account.openai.endpoint
}

output "search_endpoint" {
  value = "https://${azurerm_search_service.main.name}.search.windows.net"
}

output "key_vault_name" {
  value = azurerm_key_vault.main.name
}
