output "apps_subnet_id" {
  value = azurerm_subnet.this["apps"].id
}

output "database_network" {
  value = {
    subnet_id   = azurerm_subnet.this["database"].id
    dns_zone_id = azurerm_private_dns_zone.database.id
  }
  depends_on = [azurerm_private_dns_zone_virtual_network_link.database]
}
