output "endpoint" {
  value      = "https://${azurerm_cognitive_account.this.custom_subdomain_name}.cognitiveservices.azure.com"
  depends_on = [azurerm_cognitive_deployment.this, azurerm_role_assignment.this]
}

output "account_name" {
  value = azurerm_cognitive_account.this.name
}
