terraform {
  required_version = ">= 1.11"
  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 5.16"
    }
  }
  backend "azurerm" { # the storage account comes from ../../backend.hcl, written by scripts/bootstrap.sh
    key = "shared.tfstate"
  }
}

provider "azurerm" {
  subscription_id     = var.subscription_id
  storage_use_azuread = true
  features {}
}
