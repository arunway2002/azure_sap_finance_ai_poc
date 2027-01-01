variable "subscription_id" {
  description = "Your Azure subscription."
  type        = string
}

variable "project" {
  description = "Short name, part of every resource name. Lower case letters and digits."
  type        = string
  validation {
    condition     = can(regex("^[a-z][a-z0-9]{2,9}$", var.project))
    error_message = "Use 3 to 10 lower case letters and digits, starting with a letter."
  }
}

variable "location" {
  type = string
}

variable "budget_email" {
  description = "Azure sends budget warnings to this address."
  type        = string
}

variable "registry_name" {
  description = "Container registry of the shared environment. 5 to 50 letters and digits, unique in Azure."
  type        = string
}

variable "image_tag" {
  description = "Image version for the first start of the containers."
  type        = string
}

variable "sap_api_key" {
  description = "Set it with TF_VAR_sap_api_key. Any text for the simulator, your key from api.sap.com for the sandbox."
  type        = string
  sensitive   = true
  ephemeral   = true
  validation {
    condition     = length(var.sap_api_key) > 0
    error_message = "The SAP key is empty. For the simulator type any text, for example: export TF_VAR_sap_api_key=simulator"
  }
}

variable "finance_director" {
  description = "Sign-in name of the person who may approve every amount. Empty = nobody."
  type        = string
  default     = ""
}

variable "database_administrators" {
  description = "Yourself as database administrator, to look into the tables."
  type        = map(object({ name = string, object_id = string, type = string }))
  default     = {}
}

variable "allowed_ip_addresses" {
  description = "Your public IP address, for example { home = \"203.0.113.7\" }."
  type        = map(string)
  default     = {}
}

variable "user_object_ids" {
  description = "More people who may sign in, for example { max = \"object ID from Entra\" }. You are always on the list."
  type        = map(string)
  default     = {}
}

variable "chat_model" {
  description = "Model for the assistant and Content Understanding. A free trial cannot use gpt-5.6-luna: take gpt-4.1-mini, version 2025-04-14, sku GlobalStandard."
  type        = object({ name = string, version = string, sku = string })
  default     = { name = "gpt-5.6-luna", version = "2026-07-09", sku = "DataZoneStandard" }
}

variable "agents" {
  description = "The agent team: off, foundry or container. See docs/Agent_Guide.docx."
  type        = string
  default     = "off"
}

variable "databricks" {
  description = "Azure Databricks workspace: off or on. It costs money every day while it exists, also without use."
  type        = string
  default     = "off"
}

variable "genie_agent_id" {
  description = "ID of the Genie Agent in Databricks that the supervisor may ask. Empty = the agents work without Genie."
  type        = string
  default     = ""
}

variable "genie_client_id" {
  description = "Client ID of the service principal in Databricks. Its secret is in Key Vault with the name databricks-client-secret."
  type        = string
  default     = ""
}

variable "lake_history" {
  description = "Also copy the made-up history from test_data/lake to Databricks. Without it there are only 7 orders."
  type        = bool
  default     = true
}
