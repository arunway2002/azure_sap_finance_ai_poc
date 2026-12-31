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

variable "environment" {
  type = string
  validation {
    condition     = contains(["dev", "uat", "prod"], var.environment)
    error_message = "Use dev, uat or prod."
  }
}

variable "monthly_budget" {
  type = number
}

variable "protect_data" {
  type    = bool
  default = false
}

variable "secret_version" {
  type    = number
  default = 1
}

variable "private_network" {
  description = "Address range /24 for a private network. Null = no private network, which is cheaper."
  type        = string
  default     = null
}

variable "database_sku" {
  type    = string
  default = "B_Standard_B1ms" # the smallest one
}

variable "database_backup_days" {
  type    = number
  default = 7
}

variable "database_administrators" {
  description = "More Entra administrators of the database, for example yourself in dev."
  type        = map(object({ name = string, object_id = string, type = string }))
  default     = {}
}

variable "allowed_ip_addresses" {
  type    = map(string)
  default = {}
}

variable "model_capacity" {
  description = "Limit of each model in thousand tokens per minute."
  type        = number
  default     = 30
}

variable "min_replicas" {
  description = "0 = the apps stop when nobody uses them. The first request then takes some seconds."
  type        = number
  default     = 0
}

variable "demo_users" {
  description = "Lets one person act as clerk, manager and director to test the four-eyes rule. Never in prod."
  type        = bool
  default     = false
  validation {
    condition     = !(var.demo_users && var.environment == "prod")
    error_message = "Demo users are not allowed in prod."
  }
}

variable "user_object_ids" {
  description = "More people who may sign in."
  type        = map(string)
  default     = {}
}

variable "sap_mode" {
  type    = string
  default = "simulator"
  validation {
    condition     = contains(["simulator", "sandbox"], var.sap_mode)
    error_message = "Use simulator or sandbox."
  }
}

variable "sap_base_url" {
  description = "Only for the sandbox."
  type        = string
  default     = "https://sandbox.api.sap.com/s4hanacloud"
}

variable "sap_company_code" {
  type    = string
  default = "DE01"
}

variable "sap_schedule" {
  description = "When the SAP data is copied, as a cron expression in UTC."
  type        = string
  default     = "0 5 * * 1-5"
}

variable "chat_model" {
  description = "Model for the assistant and Content Understanding. A free trial cannot use gpt-5.6-luna: take gpt-4.1-mini, version 2025-04-14, sku GlobalStandard."
  type        = object({ name = string, version = string, sku = string })
  default     = { name = "gpt-5.6-luna", version = "2026-07-09", sku = "DataZoneStandard" }
}

variable "agents" {
  description = "The agent team. off = not created, foundry = supervisor as hosted agent in AI Foundry, container = supervisor in Container Apps."
  type        = string
  default     = "off"
  validation {
    condition     = contains(["off", "foundry", "container"], var.agents)
    error_message = "Use off, foundry or container."
  }
  validation {
    condition     = var.agents == "off" || var.private_network == null
    error_message = "The agents need the environment without a private network, because AI Foundry must reach the database and the MCP servers."
  }
}
