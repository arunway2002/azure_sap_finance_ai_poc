output "endpoint" {
  value      = "https://${azurerm_cognitive_account.this.custom_subdomain_name}.cognitiveservices.azure.com"
  depends_on = [azurerm_cognitive_deployment.this, azurerm_role_assignment.this]
}

output "account_name" {
  value = azurerm_cognitive_account.this.name
}

output "account_id" {
  value = azurerm_cognitive_account.this.id
}

output "project" {
  description = "Project for the agents, with its own address and identity."
  value = {
    id           = azurerm_cognitive_account_project.this.id
    name         = azurerm_cognitive_account_project.this.name
    principal_id = azurerm_cognitive_account_project.this.identity[0].principal_id
    endpoint     = "https://${azurerm_cognitive_account.this.custom_subdomain_name}.services.ai.azure.com/api/projects/${azurerm_cognitive_account_project.this.name}"
  }
}
