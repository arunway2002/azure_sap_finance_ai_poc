output "workspace" {
  value = {
    name                   = azurerm_databricks_workspace.this.name
    url                    = "https://${azurerm_databricks_workspace.this.workspace_url}"
    managed_resource_group = azurerm_databricks_workspace.this.managed_resource_group_name
  }
}
