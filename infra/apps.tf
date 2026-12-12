# ---- identities: one per service, smallest roles ------------------------------------
resource "azurerm_user_assigned_identity" "scorer" {
  name                = "id-risklens-scorer"
  location            = local.location
  resource_group_name = local.rg
  tags                = local.tags
}

resource "azurerm_user_assigned_identity" "updater" {
  name                = "id-risklens-updater"
  location            = local.location
  resource_group_name = local.rg
  tags                = local.tags
}

locals {
  role_assignments = {
    scorer_pull     = { principal = azurerm_user_assigned_identity.scorer.principal_id, role = "AcrPull", scope = data.azurerm_container_registry.acr.id }
    updater_pull    = { principal = azurerm_user_assigned_identity.updater.principal_id, role = "AcrPull", scope = data.azurerm_container_registry.acr.id }
    scorer_send     = { principal = azurerm_user_assigned_identity.scorer.principal_id, role = "Azure Event Hubs Data Sender", scope = azurerm_eventhub.decisions.id }
    updater_recv    = { principal = azurerm_user_assigned_identity.updater.principal_id, role = "Azure Event Hubs Data Receiver", scope = azurerm_eventhub.decisions.id }
    updater_checkp  = { principal = azurerm_user_assigned_identity.updater.principal_id, role = "Storage Blob Data Contributor", scope = azurerm_storage_container.checkpoints.id }
    scorer_secrets  = { principal = azurerm_user_assigned_identity.scorer.principal_id, role = "Key Vault Secrets User", scope = azurerm_key_vault.main.id }
    updater_secrets = { principal = azurerm_user_assigned_identity.updater.principal_id, role = "Key Vault Secrets User", scope = azurerm_key_vault.main.id }
  }
}

resource "azurerm_role_assignment" "svc" {
  for_each             = local.role_assignments
  principal_id         = each.value.principal
  principal_type       = "ServicePrincipal"
  role_definition_name = each.value.role
  scope                = each.value.scope
}

# ---- Container Apps environment (VNet-integrated, consumption profile) -----------------
resource "azurerm_container_app_environment" "env" {
  name                               = "cae-risklens"
  location                           = local.location
  resource_group_name                = local.rg
  log_analytics_workspace_id         = azurerm_log_analytics_workspace.law.id
  infrastructure_subnet_id           = azurerm_subnet.cae.id
  infrastructure_resource_group_name = "ME_rg-risklens-cae"
  internal_load_balancer_enabled     = false

  workload_profile {
    name                  = "Consumption"
    workload_profile_type = "Consumption"
  }

  tags = local.tags
}

# ---- Redis: online feature store (dev profile: a container, no persistence) ------------
resource "azurerm_container_app" "redis" {
  name                         = "ca-risklens-redis"
  container_app_environment_id = azurerm_container_app_environment.env.id
  resource_group_name          = local.rg
  revision_mode                = "Single"
  workload_profile_name        = "Consumption"

  template {
    min_replicas = 1
    max_replicas = 1
    container {
      name   = "redis"
      image  = "docker.io/library/redis:7.4-alpine"
      cpu    = 0.5
      memory = "1Gi"
      # Wrapped in sh because an empty "--save" argument crashes the azurerm provider.
      command = ["sh", "-c", "exec redis-server --save '' --appendonly no --maxmemory 700mb --maxmemory-policy allkeys-lru"]
    }
  }

  ingress {
    external_enabled = false
    transport        = "tcp"
    target_port      = 6379
    exposed_port     = 6379
    traffic_weight {
      latest_revision = true
      percentage      = 100
    }
  }

  tags = local.tags
}

# ---- Scoring API ------------------------------------------------------------------
resource "azurerm_container_app" "scorer" {
  name                         = "ca-risklens-scorer"
  container_app_environment_id = azurerm_container_app_environment.env.id
  resource_group_name          = local.rg
  revision_mode                = "Single"
  workload_profile_name        = "Consumption"

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.scorer.id]
  }

  registry {
    server   = data.azurerm_container_registry.acr.login_server
    identity = azurerm_user_assigned_identity.scorer.id
  }

  secret {
    name                = "appinsights-conn"
    key_vault_secret_id = azurerm_key_vault_secret.appinsights_conn.versionless_id
    identity            = azurerm_user_assigned_identity.scorer.id
  }

  template {
    min_replicas = var.scorer_min_replicas
    max_replicas = var.scorer_max_replicas

    http_scale_rule {
      name                = "http-concurrency"
      concurrent_requests = "40"
    }

    container {
      name   = "scorer"
      image  = local.image
      cpu    = 1.0
      memory = "2Gi"

      env {
        name  = "REDIS_HOST"
        value = azurerm_container_app.redis.name
      }
      env {
        name  = "REDIS_PORT"
        value = "6379"
      }
      env {
        name  = "EVENTHUB_NAMESPACE"
        value = azurerm_eventhub_namespace.ns.name
      }
      env {
        name  = "EVENTHUB_NAME"
        value = azurerm_eventhub.decisions.name
      }
      env {
        name  = "AZURE_CLIENT_ID"
        value = azurerm_user_assigned_identity.scorer.client_id
      }
      env {
        name        = "APPLICATIONINSIGHTS_CONNECTION_STRING"
        secret_name = "appinsights-conn"
      }

      liveness_probe {
        transport = "HTTP"
        port      = 8000
        path      = "/health"
      }
      readiness_probe {
        transport = "HTTP"
        port      = 8000
        path      = "/ready"
      }
    }
  }

  ingress {
    external_enabled = true
    target_port      = 8000
    transport        = "auto"
    traffic_weight {
      latest_revision = true
      percentage      = 100
    }
  }

  tags       = local.tags
  depends_on = [azurerm_role_assignment.svc]
}

# ---- Feature updater (KEDA scales it on Event Hubs lag) -------------------------------
resource "azurerm_container_app" "updater" {
  name                         = "ca-risklens-updater"
  container_app_environment_id = azurerm_container_app_environment.env.id
  resource_group_name          = local.rg
  revision_mode                = "Single"
  workload_profile_name        = "Consumption"

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.updater.id]
  }

  registry {
    server   = data.azurerm_container_registry.acr.login_server
    identity = azurerm_user_assigned_identity.updater.id
  }

  secret {
    name                = "appinsights-conn"
    key_vault_secret_id = azurerm_key_vault_secret.appinsights_conn.versionless_id
    identity            = azurerm_user_assigned_identity.updater.id
  }
  secret {
    name                = "eh-listen-conn"
    key_vault_secret_id = azurerm_key_vault_secret.eh_listen_conn.versionless_id
    identity            = azurerm_user_assigned_identity.updater.id
  }
  secret {
    name                = "storage-conn"
    key_vault_secret_id = azurerm_key_vault_secret.storage_conn.versionless_id
    identity            = azurerm_user_assigned_identity.updater.id
  }

  template {
    min_replicas = 0
    max_replicas = var.updater_max_replicas

    custom_scale_rule {
      name             = "eventhub-lag"
      custom_rule_type = "azure-eventhub"
      metadata = {
        consumerGroup             = azurerm_eventhub_consumer_group.updater.name
        unprocessedEventThreshold = "200"
        blobContainer             = azurerm_storage_container.checkpoints.name
        checkpointStrategy        = "blobMetadata"
      }
      authentication {
        secret_name       = "eh-listen-conn"
        trigger_parameter = "connection"
      }
      authentication {
        secret_name       = "storage-conn"
        trigger_parameter = "storageConnection"
      }
    }

    container {
      name    = "updater"
      image   = local.image
      cpu     = 0.5
      memory  = "1Gi"
      command = ["python", "-m", "risklens.feature_updater.main"]

      env {
        name  = "REDIS_HOST"
        value = azurerm_container_app.redis.name
      }
      env {
        name  = "EVENTHUB_NAMESPACE"
        value = azurerm_eventhub_namespace.ns.name
      }
      env {
        name  = "EVENTHUB_NAME"
        value = azurerm_eventhub.decisions.name
      }
      env {
        name  = "CONSUMER_GROUP"
        value = azurerm_eventhub_consumer_group.updater.name
      }
      env {
        name  = "CHECKPOINT_ACCOUNT_URL"
        value = azurerm_storage_account.lake.primary_blob_endpoint
      }
      env {
        name  = "AZURE_CLIENT_ID"
        value = azurerm_user_assigned_identity.updater.client_id
      }
      env {
        name        = "APPLICATIONINSIGHTS_CONNECTION_STRING"
        secret_name = "appinsights-conn"
      }
    }
  }

  tags       = local.tags
  depends_on = [azurerm_role_assignment.svc]
}
