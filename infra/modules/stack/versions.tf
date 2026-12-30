terraform {
  required_providers {
    azurerm = { source = "hashicorp/azurerm" }
    azuread = { source = "hashicorp/azuread" }
    azapi   = { source = "Azure/azapi" }
    random  = { source = "hashicorp/random" }
    time    = { source = "hashicorp/time" }
  }
}
