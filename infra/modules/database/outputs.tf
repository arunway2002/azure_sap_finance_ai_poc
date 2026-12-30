output "host" {
  value = azurerm_postgresql_flexible_server.this.fqdn
}

output "server_name" {
  value = azurerm_postgresql_flexible_server.this.name
}

output "database_name" {
  value      = azurerm_postgresql_flexible_server_database.this.name
  depends_on = [azurerm_postgresql_flexible_server_active_directory_administrator.this, azurerm_postgresql_flexible_server_firewall_rule.this]
}
