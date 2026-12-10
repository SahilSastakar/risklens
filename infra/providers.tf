terraform {
  required_version = ">= 1.9"
  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 4.30"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.6"
    }
  }
  # Partial config: storage account and container come from -backend-config.
  backend "azurerm" {
    key              = "risklens.tfstate"
    use_azuread_auth = true
  }
}

provider "azurerm" {
  features {
    resource_group {
      prevent_deletion_if_contains_resources = false
    }
  }
  # The pipeline identity has rights on one resource group only, so it cannot
  # register providers. bootstrap.sh registers them once.
  resource_provider_registrations = "none"
  storage_use_azuread             = true
}
