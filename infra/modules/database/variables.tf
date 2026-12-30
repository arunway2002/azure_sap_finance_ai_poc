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

variable "sku_name" {
  type = string
}

variable "backup_days" {
  type = number
}

variable "database_name" {
  type = string
}

variable "administrators" {
  description = "Entra administrators of the server. The key is only a label."
  type        = map(object({ name = string, object_id = string, type = string }))
}

variable "network" {
  description = "Subnet and DNS zone for a private server. Null = public address with a firewall."
  type        = object({ subnet_id = string, dns_zone_id = string })
}

variable "allowed_ip_addresses" {
  description = "Your own addresses for psql or pgAdmin, for example { home = \"203.0.113.7\" }. Only without a private network."
  type        = map(string)
}
