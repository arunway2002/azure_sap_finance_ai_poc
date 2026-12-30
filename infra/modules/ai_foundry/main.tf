# One AI Foundry resource gives Content Understanding (reads the PDFs) and the models (assistant and vectors).
resource "azurerm_cognitive_account" "this" {
  name                       = "aif-${var.name}-${var.suffix}"
  resource_group_name        = var.resource_group.name
  location                   = var.resource_group.location
  kind                       = "AIServices"
  sku_name                   = "S0"
  custom_subdomain_name      = "aif-${var.name}-${var.suffix}"
  project_management_enabled = true
  local_auth_enabled         = false # no API keys

  identity {
    type = "SystemAssigned"
  }
}

resource "azurerm_cognitive_account_project" "this" {
  name                 = "invoice-check"
  cognitive_account_id = azurerm_cognitive_account.this.id
  location             = var.resource_group.location

  identity {
    type = "SystemAssigned"
  }
}

resource "azurerm_cognitive_deployment" "this" {
  for_each             = var.models
  name                 = each.key
  cognitive_account_id = azurerm_cognitive_account.this.id

  model {
    format  = "OpenAI"
    name    = each.key
    version = each.value.version
  }
  sku {
    name     = each.value.sku
    capacity = each.value.capacity
  }
}

resource "azurerm_role_assignment" "this" {
  for_each             = var.principal_ids
  scope                = azurerm_cognitive_account.this.id
  role_definition_name = "Cognitive Services User"
  principal_id         = each.value
  principal_type       = "ServicePrincipal"
}
