# Everything the other modules stand on: resource group, logs, budget, identities and secrets.
data "azurerm_client_config" "current" {}

resource "random_string" "suffix" { # storage, key vault and AI names must be unique in the whole of Azure
  length  = 5
  special = false
  upper   = false
}

resource "azurerm_resource_group" "this" {
  name     = "rg-${var.name}"
  location = var.location
  tags     = var.tags
}

resource "azurerm_log_analytics_workspace" "this" {
  name                = "log-${var.name}"
  resource_group_name = azurerm_resource_group.this.name
  location            = azurerm_resource_group.this.location
  sku                 = "PerGB2018"
  retention_in_days   = 30
  daily_quota_gb      = 0.5 # stops a logging mistake from becoming expensive
}

resource "azurerm_consumption_budget_resource_group" "this" {
  name              = "budget-${var.name}"
  resource_group_id = azurerm_resource_group.this.id
  amount            = var.monthly_budget

  time_period {
    start_date = formatdate("YYYY-MM-01'T'00:00:00Z", plantimestamp())
  }
  dynamic "notification" {
    for_each = { Actual = 80, Forecasted = 100 }
    content {
      operator       = "GreaterThan"
      threshold      = notification.value
      threshold_type = notification.key
      contact_emails = [var.budget_email]
    }
  }
  lifecycle {
    ignore_changes = [time_period]
  }
}

# app:   used by the API and the jobs. Can read and write data, but not change tables.
# setup: used only by the setup job. Administrator of the database.
resource "azurerm_user_assigned_identity" "this" {
  for_each            = toset(["app", "setup"])
  name                = "id-${var.name}-${each.key}"
  resource_group_name = azurerm_resource_group.this.name
  location            = azurerm_resource_group.this.location
}

resource "azurerm_role_assignment" "pull_images" {
  for_each             = azurerm_user_assigned_identity.this
  scope                = var.registry_id
  role_definition_name = "AcrPull"
  principal_id         = each.value.principal_id
  principal_type       = "ServicePrincipal"
}

resource "azurerm_key_vault" "this" {
  name                       = "kv-${var.name}-${random_string.suffix.result}"
  resource_group_name        = azurerm_resource_group.this.name
  location                   = azurerm_resource_group.this.location
  tenant_id                  = data.azurerm_client_config.current.tenant_id
  sku_name                   = "standard"
  rbac_authorization_enabled = true
  purge_protection_enabled   = var.protect_data
  soft_delete_retention_days = 7
}

resource "azurerm_role_assignment" "write_secrets" {
  scope                = azurerm_key_vault.this.id
  role_definition_name = "Key Vault Secrets Officer"
  principal_id         = data.azurerm_client_config.current.object_id
}

resource "azurerm_role_assignment" "read_secrets" {
  scope                = azurerm_key_vault.this.id
  role_definition_name = "Key Vault Secrets User"
  principal_id         = azurerm_user_assigned_identity.this["app"].principal_id
  principal_type       = "ServicePrincipal"
}

resource "time_sleep" "roles" { # Azure needs some time until a new role works everywhere
  create_duration = "90s"
  depends_on      = [azurerm_role_assignment.write_secrets, azurerm_role_assignment.read_secrets, azurerm_role_assignment.pull_images]
}

# value_wo sends the value to Key Vault but never writes it into the Terraform state.
ephemeral "random_password" "mcp" {
  length  = 48
  special = false
}

resource "azurerm_key_vault_secret" "mcp_api_key" {
  name             = "mcp-api-key"
  key_vault_id     = azurerm_key_vault.this.id
  value_wo         = ephemeral.random_password.mcp.result
  value_wo_version = var.secret_version
  depends_on       = [time_sleep.roles]
}

resource "azurerm_key_vault_secret" "sap_api_key" {
  name             = "sap-api-key"
  key_vault_id     = azurerm_key_vault.this.id
  value_wo         = var.sap_api_key
  value_wo_version = var.secret_version
  depends_on       = [time_sleep.roles]
}
