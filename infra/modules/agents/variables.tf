variable "name" {
  description = "Project and environment, for example invoice-dev. Part of every resource name."
  type        = string
}

variable "resource_group" {
  description = "Resource group with name and location."
  type        = object({ name = string, location = string })
}

variable "log_analytics_workspace_id" {
  type = string
}

variable "project" {
  description = "AI Foundry project that holds the agents."
  type        = object({ id = string, principal_id = string })
}

variable "account_id" {
  description = "AI Foundry resource of the project."
  type        = string
}

variable "registry_id" {
  type = string
}

variable "principal_ids" {
  description = "Identities that call the agents (app) or look them up (setup)."
  type        = map(string)
}

variable "mcp_servers" {
  description = "Connection name => address of the MCP server."
  type        = map(string)
}

variable "key_vault_id" {
  description = "Key Vault with the secret mcp-api-key."
  type        = string
}

variable "secret_version" {
  description = "A new number sends the MCP key to AI Foundry again."
  type        = number
}

variable "deployer_id" {
  description = "Object ID of the person who creates the agents, normally you."
  type        = string
}

variable "genie" {
  description = "Genie Agent in Databricks: address and client ID of the service principal. null = without Genie."
  type        = object({ url = string, client_id = string })
  default     = null
}
