output "app_url" {
  description = "Open this address in the browser."
  value       = module.ui.url
}

output "mcp_url" {
  value = "${module.ui.url}/mcp"
}

output "resource_group" {
  value = module.foundation.resource_group.name
}

output "key_vault" {
  value = module.foundation.key_vault_name
}

output "database_server" {
  value = module.database.server_name
}

output "ai_foundry" {
  value = module.ai_foundry.account_name
}

output "jobs" {
  value = { for key, job in module.job : key => job.name }
}
