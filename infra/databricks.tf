# Databricks workspace for the lakehouse (bronze, silver, gold).

resource "azurerm_databricks_workspace" "main" {
  name                        = "dbw-risklens-${local.suffix}"
  resource_group_name         = local.rg
  location                    = local.location
  sku                         = "premium" # "trial" is refused on free-trial subscriptions; Unity Catalog needs premium
  managed_resource_group_name = "rg-risklens-dbw-managed"

  custom_parameters {
    # false: cluster machines get public IPs while they run, so no NAT gateway.
    # Cheaper for synthetic data. At work: true plus private networking.
    no_public_ip = false
  }

  tags = local.tags

}
# Gives Databricks an Azure identity, so it can use the lake without a key.

resource "azurerm_databricks_access_connector" "main" {
  name                = "dbac-risklens-${local.suffix}"
  resource_group_name = local.rg
  location            = local.location


  identity {
    type = "SystemAssigned"
  }

  tags = local.tags
}

# Least privilege: read and write files in the lake, nothing on the account itself.
resource "azurerm_role_assignment" "dbw_lake" {
  scope                = azurerm_storage_account.lake.id
  role_definition_name = "Storage Blob Data Contributor"
  principal_id         = azurerm_databricks_access_connector.main.identity[0].principal_id
  principal_type       = "ServicePrincipal"
}
