data "azurerm_resource_group" "rg" {
  name = var.resource_group_name
}

data "azurerm_container_registry" "acr" {
  name                = var.acr_name
  resource_group_name = data.azurerm_resource_group.rg.name
}

resource "random_string" "suffix" {
  length  = 6
  upper   = false
  special = false
}

locals {
  suffix   = random_string.suffix.result
  location = data.azurerm_resource_group.rg.location
  rg       = data.azurerm_resource_group.rg.name
  image    = "${data.azurerm_container_registry.acr.login_server}/risklens:${var.image_tag}"
  tags = {
    project = "risklens"
    data    = "synthetic"
    owner   = "terraform"
  }
}

# ---- observability ------------------------------------------------------------
resource "azurerm_log_analytics_workspace" "law" {
  name                = "log-risklens-${local.suffix}"
  location            = local.location
  resource_group_name = local.rg
  sku                 = "PerGB2018"
  retention_in_days   = 30
  daily_quota_gb      = 0.5 # cost guard: logs stop at 0.5 GB per day
  tags                = local.tags
}

resource "azurerm_application_insights" "ai" {
  name                = "appi-risklens-${local.suffix}"
  location            = local.location
  resource_group_name = local.rg
  workspace_id        = azurerm_log_analytics_workspace.law.id
  application_type    = "web"
  tags                = local.tags
}

# ---- network (needed for the internal TCP ingress to Redis) ----------------------
resource "azurerm_virtual_network" "vnet" {
  name                = "vnet-risklens"
  location            = local.location
  resource_group_name = local.rg
  address_space       = ["10.40.0.0/16"]
  tags                = local.tags
}

resource "azurerm_subnet" "cae" {
  name                 = "snet-containerapps"
  resource_group_name  = local.rg
  virtual_network_name = azurerm_virtual_network.vnet.name
  address_prefixes     = ["10.40.0.0/23"]

  delegation {
    name = "containerapps"
    service_delegation {
      name    = "Microsoft.App/environments"
      actions = ["Microsoft.Network/virtualNetworks/subnets/join/action"]
    }
  }
}

# ---- budget ---------------------------------------------------------------------
resource "azurerm_consumption_budget_resource_group" "budget" {
  count             = var.alert_email == "" ? 0 : 1
  name              = "budget-risklens"
  resource_group_id = data.azurerm_resource_group.rg.id
  amount            = var.budget_amount
  time_grain        = "Monthly"

  time_period {
    start_date = "2026-12-01T00:00:00Z"
  }

  dynamic "notification" {
    for_each = [25, 50, 75]
    content {
      enabled        = true
      threshold      = notification.value
      operator       = "GreaterThanOrEqualTo"
      threshold_type = "Actual"
      contact_emails = [var.alert_email]
    }
  }

  notification {
    enabled        = true
    threshold      = 100
    operator       = "GreaterThanOrEqualTo"
    threshold_type = "Forecasted"
    contact_emails = [var.alert_email]
  }
}
