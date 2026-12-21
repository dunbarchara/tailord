terraform {
  required_version = ">= 1.7.0"

  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 4.0"
    }
  }

  # State key for this project. The account is shared; see sic-platform/BOOTSTRAP.md.
  backend "azurerm" {
    resource_group_name  = "sic-platform"
    storage_account_name = "sicplatformtfstate"
    container_name       = "tfstate"
    key                  = "tailord.tfstate"
    use_azuread_auth     = true
  }
}

provider "azurerm" {
  features {}
  subscription_id = var.subscription_id
}
