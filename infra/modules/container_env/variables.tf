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

variable "subnet_id" {
  description = "Subnet for uat and prod. Null = network managed by Azure."
  type        = string
}
