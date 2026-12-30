variable "name" {
  description = "Project and environment, for example invoice-dev. Part of every resource name."
  type        = string
}

variable "resource_group" {
  description = "Resource group with name and location."
  type        = object({ name = string, location = string })
}

variable "address_space" {
  description = "Address range of the network, /24. It is split into subnets of /27."
  type        = string
}
