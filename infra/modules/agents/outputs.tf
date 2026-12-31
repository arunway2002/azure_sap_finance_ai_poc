output "traces" {
  description = "Application Insights with the traces of the agents."
  value       = azurerm_application_insights.this.name
}
