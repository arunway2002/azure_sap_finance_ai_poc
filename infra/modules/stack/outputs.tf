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

output "agents" {
  description = "Values for agents/deploy.py. Null when the agents are switched off."
  value = var.agents == "off" ? null : {
    project_endpoint = module.ai_foundry.project.endpoint
    project_id       = module.ai_foundry.project.id
    supervisor_place = var.agents
    supervisor_image = local.images["invoice-supervisor"]
    model            = var.chat_model.name
    sap_mcp_url      = "${module.sap_mcp[0].url}/mcp"
    invoice_mcp_url  = "${module.ui.url}/mcp"
    database_host    = module.database.host
    database_name    = module.database.database_name
    setup_job        = module.job["setup"].name
    resource_group   = module.foundation.resource_group.name
    traces           = module.agents[0].traces
    genie_mcp_url    = local.genie_mcp_url
    genie_client_id  = var.genie_client_id
  }
}

output "databricks" {
  description = "Name and address of the workspace, and the identity that copies the data (loader_id). Null when Databricks is switched off."
  value       = var.databricks == "off" ? null : merge(module.databricks[0].workspace, { loader_id = module.foundation.identities["app"].client_id })
}
