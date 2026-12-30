variable "name" {
  type = string
}

variable "container_app_id" {
  type = string
}

variable "url" {
  description = "Public address of the UI."
  type        = string
}

variable "user_object_ids" {
  description = "Label => object ID of each person who may sign in."
  type        = map(string)
}
