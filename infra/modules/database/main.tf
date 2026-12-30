# Smallest PostgreSQL Flexible Server. Sign-in only with Microsoft Entra, so no database password exists.
data "azurerm_client_config" "current" {}

resource "azurerm_postgresql_flexible_server" "this" {
  name                          = "psql-${var.name}-${var.suffix}"
  resource_group_name           = var.resource_group.name
  location                      = var.resource_group.location
  version                       = "16"
  sku_name                      = var.sku_name
  storage_mb                    = 32768
  backup_retention_days         = var.backup_days
  public_network_access_enabled = var.network == null
  delegated_subnet_id           = try(var.network.subnet_id, null)
  private_dns_zone_id           = try(var.network.dns_zone_id, null)

  authentication {
    active_directory_auth_enabled = true
    password_auth_enabled         = false
    tenant_id                     = data.azurerm_client_config.current.tenant_id
  }
  lifecycle {
    ignore_changes = [zone] # Azure picks the zone
  }
}

resource "azurerm_postgresql_flexible_server_database" "this" {
  name      = var.database_name
  server_id = azurerm_postgresql_flexible_server.this.id
}

resource "azurerm_postgresql_flexible_server_configuration" "extensions" {
  name      = "azure.extensions"
  server_id = azurerm_postgresql_flexible_server.this.id
  value     = "VECTOR"
}

resource "azurerm_postgresql_flexible_server_active_directory_administrator" "this" {
  for_each            = var.administrators
  server_name         = azurerm_postgresql_flexible_server.this.name
  resource_group_name = var.resource_group.name
  tenant_id           = data.azurerm_client_config.current.tenant_id
  object_id           = each.value.object_id
  principal_name      = each.value.name
  principal_type      = each.value.type
  depends_on          = [azurerm_postgresql_flexible_server_configuration.extensions]
}

# Without a private network: 0.0.0.0 lets in services that run in Azure. They still need an Entra token.
resource "azurerm_postgresql_flexible_server_firewall_rule" "this" {
  for_each         = var.network == null ? merge({ azure-services = "0.0.0.0" }, var.allowed_ip_addresses) : {}
  name             = each.key
  server_id        = azurerm_postgresql_flexible_server.this.id
  start_ip_address = each.value
  end_ip_address   = each.value
}
