# ---- Event Hubs -------------------------------------------------------------------
# Standard tier: Kafka endpoint, up to 20 consumer groups, 32 partitions max.
# Partitions cannot be raised later on Standard, and cost nothing, so start at 32.
resource "azurerm_eventhub_namespace" "ns" {
  name                         = "evhns-risklens-${local.suffix}"
  location                     = local.location
  resource_group_name          = local.rg
  sku                          = "Standard"
  capacity                     = var.eventhub_capacity
  auto_inflate_enabled         = false
  minimum_tls_version          = "1.2"
  local_authentication_enabled = true # needed by the KEDA scaler and the Databricks Kafka reader
  tags                         = local.tags
}

resource "azurerm_eventhub" "decisions" {
  name              = "decisions"
  namespace_id      = azurerm_eventhub_namespace.ns.id
  partition_count   = 32
  message_retention = 1
}

resource "azurerm_eventhub_consumer_group" "updater" {
  name                = "feature-updater"
  namespace_name      = azurerm_eventhub_namespace.ns.name
  eventhub_name       = azurerm_eventhub.decisions.name
  resource_group_name = local.rg
}

resource "azurerm_eventhub_consumer_group" "lakehouse" {
  name                = "lakehouse"
  namespace_name      = azurerm_eventhub_namespace.ns.name
  eventhub_name       = azurerm_eventhub.decisions.name
  resource_group_name = local.rg
}

# Listen-only key for readers that cannot use managed identity (KEDA, Spark Kafka).
resource "azurerm_eventhub_authorization_rule" "listen" {
  name                = "listen-only"
  namespace_name      = azurerm_eventhub_namespace.ns.name
  eventhub_name       = azurerm_eventhub.decisions.name
  resource_group_name = local.rg
  listen              = true
  send                = false
  manage              = false
}

# ---- Storage: checkpoints + data lake (ADLS Gen2) ------------------------------------
resource "azurerm_storage_account" "lake" {
  name                            = "strisklens${local.suffix}"
  location                        = local.location
  resource_group_name             = local.rg
  account_tier                    = "Standard"
  account_replication_type        = "LRS"
  account_kind                    = "StorageV2"
  is_hns_enabled                  = true
  min_tls_version                 = "TLS1_2"
  allow_nested_items_to_be_public = false
  shared_access_key_enabled       = true # KEDA checkpoint reader needs a connection string
  tags                            = local.tags
}

resource "azurerm_storage_container" "checkpoints" {
  name               = "checkpoints"
  storage_account_id = azurerm_storage_account.lake.id
}

resource "azurerm_storage_container" "lake" {
  name               = "lake"
  storage_account_id = azurerm_storage_account.lake.id
}
