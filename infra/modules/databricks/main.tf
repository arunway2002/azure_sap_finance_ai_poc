# Azure Databricks workspace (hybrid: serverless compute and normal clusters). Databricks creates a second resource group
# for its network and storage. The NAT gateway in it costs money every hour, also when nobody works.
resource "random_string" "suffix" { # new for every workspace: the cleanup of a deleted one can damage a new one with the same name
  length  = 5
  special = false
  upper   = false
}

resource "azurerm_databricks_workspace" "this" {
  name                        = "dbw-${var.name}-${random_string.suffix.result}"
  resource_group_name         = var.resource_group.name
  location                    = var.resource_group.location
  sku                         = "premium" # Unity Catalog and Genie need it
  managed_resource_group_name = "rg-${var.name}-databricks-${random_string.suffix.result}"

  custom_parameters {
    no_public_ip = true # clusters get no public address
  }
}
