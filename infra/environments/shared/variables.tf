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
