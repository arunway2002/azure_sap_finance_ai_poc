# Private network for uat and prod. The database gets no public address.
resource "azurerm_virtual_network" "this" {
  name                = "vnet-${var.name}"
  resource_group_name = var.resource_group.name
  location            = var.resource_group.location
  address_space       = [var.address_space]
}

resource "azurerm_subnet" "this" {
  for_each = {
    apps     = { number = 0, service = "Microsoft.App/environments" }
    database = { number = 1, service = "Microsoft.DBforPostgreSQL/flexibleServers" }
  }
  name                 = "snet-${each.key}"
  resource_group_name  = var.resource_group.name
  virtual_network_name = azurerm_virtual_network.this.name
  address_prefixes     = [cidrsubnet(var.address_space, 3, each.value.number)]

  delegation {
    name = each.key
    service_delegation {
      name    = each.value.service
      actions = ["Microsoft.Network/virtualNetworks/subnets/join/action"]
    }
  }
}

resource "azurerm_private_dns_zone" "database" {
  name                = "${var.name}.private.postgres.database.azure.com"
  resource_group_name = var.resource_group.name
}

resource "azurerm_private_dns_zone_virtual_network_link" "database" {
  name                = "link-${var.name}"
  private_dns_zone_id = azurerm_private_dns_zone.database.id
  virtual_network_id  = azurerm_virtual_network.this.id
}
