output "resource_group" {
  value = { name = azurerm_resource_group.this.name, location = azurerm_resource_group.this.location }
}

output "suffix" {
  value = random_string.suffix.result
}

output "log_analytics_workspace_id" {
  value = azurerm_log_analytics_workspace.this.id
}

output "identities" {
  description = "app and setup, each with id, client_id, principal_id and name."
  value = { for key, i in azurerm_user_assigned_identity.this : key => {
    id = i.id, client_id = i.client_id, principal_id = i.principal_id, name = i.name
  } }
  depends_on = [time_sleep.roles]
}

output "key_vault_name" {
  value = azurerm_key_vault.this.name
}

output "secret_ids" {
  description = "Addresses of the secrets, not the values."
  value = {
    mcp-api-key = azurerm_key_vault_secret.mcp_api_key.versionless_id
    sap-api-key = azurerm_key_vault_secret.sap_api_key.versionless_id
  }
}

output "key_vault_id" {
  value      = azurerm_key_vault.this.id
  depends_on = [azurerm_key_vault_secret.mcp_api_key]
}
