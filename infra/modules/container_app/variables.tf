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

variable "port" {
  type = number
}

variable "public" {
  description = "True gives the app an address on the internet."
  type        = bool
  default     = false
}

variable "health_path" {
  type = string
}

variable "cpu" {
  description = "0.25, 0.5 and so on. Memory is always the double in GiB."
  type        = number
  default     = 0.25
}

variable "min_replicas" {
  type    = number
  default = 0
}

variable "max_replicas" {
  type    = number
  default = 2
}
