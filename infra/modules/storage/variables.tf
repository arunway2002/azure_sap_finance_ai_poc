variable "name" {
  description = "Project and environment, for example invoice-dev. Part of every resource name."
  type        = string
}

variable "resource_group" {
  description = "Resource group with name and location."
  type        = object({ name = string, location = string })
}

variable "suffix" {
  description = "Random letters that make the name unique in Azure."
  type        = string
}

variable "principal_ids" {
  description = "Principal IDs of the identities app and setup."
  type        = map(string)
}
