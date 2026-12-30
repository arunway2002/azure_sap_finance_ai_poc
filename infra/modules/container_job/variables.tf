variable "name" {
  type = string
  validation {
    condition     = length(var.name) <= 32
    error_message = "Container Apps allows at most 32 characters."
  }
}

variable "resource_group" {
  type = object({ name = string, location = string })
}

variable "environment_id" {
  type = string
}

variable "image" {
  description = "Image for the first start. Later versions come from scripts/release.sh or the deploy workflow."
  type        = string
}

variable "registry_server" {
  type = string
}

variable "identity_id" {
  description = "Identity that pulls the image, reads the secrets and runs the container."
  type        = string
}

variable "env" {
  description = "Environment variables without secrets."
  type        = map(string)
}

variable "secrets" {
  description = "Environment variable => { name of the secret, address in Key Vault }."
  type        = map(object({ name = string, key_vault_secret_id = string }))
  default     = {}
}

variable "command" {
  description = "Null = the command of the image."
  type        = list(string)
  default     = null
}

variable "schedule" {
  description = "Cron expression in UTC. Null = no schedule."
  type        = string
  default     = null
}

variable "queue" {
  description = "Storage queue that starts the job. Null = no queue."
  type        = object({ account_name = string, queue_name = string })
  default     = null
}
