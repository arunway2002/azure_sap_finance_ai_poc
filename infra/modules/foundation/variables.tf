variable "name" {
  description = "Project and environment, for example invoice-dev."
  type        = string
}

variable "location" {
  type = string
}

variable "tags" {
  type = map(string)
}

variable "monthly_budget" {
  description = "Azure sends a mail at 80% of this amount, and when the forecast passes 100%."
  type        = number
}

variable "budget_email" {
  type = string
}

variable "registry_id" {
  description = "Container registry from the shared environment."
  type        = string
}

variable "protect_data" {
  description = "Purge protection for the key vault. A protected vault cannot be deleted for good during the retention time."
  type        = bool
}

variable "sap_api_key" {
  description = "Key from api.sap.com. Any text is enough for the simulator."
  type        = string
  sensitive   = true
  ephemeral   = true
}

variable "secret_version" {
  description = "Raise this number to write both secrets again."
  type        = number
}
