# Used by dev, uat and prod together. Create this first, then push the images.
resource "azurerm_resource_group" "this" {
  name     = "rg-${var.project}-shared"
  location = var.location
  tags     = { project = var.project, environment = "shared", managed_by = "terraform" }
}

resource "azurerm_container_registry" "this" {
  name                = var.registry_name
  resource_group_name = azurerm_resource_group.this.name
  location            = azurerm_resource_group.this.location
  sku                 = "Basic"
  admin_enabled       = false
}

resource "azurerm_consumption_budget_resource_group" "this" {
  name              = "budget-${var.project}-shared"
  resource_group_id = azurerm_resource_group.this.id
  amount            = 10

  time_period {
    start_date = formatdate("YYYY-MM-01'T'00:00:00Z", plantimestamp())
  }
  notification {
    operator       = "GreaterThan"
    threshold      = 80
    contact_emails = [var.budget_email]
  }
  lifecycle {
    ignore_changes = [time_period]
  }
}

output "registry_server" {
  value = azurerm_container_registry.this.login_server
}
