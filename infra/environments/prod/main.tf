# Private network, longer backups, protected key vault and always one running replica.
module "stack" {
  source           = "../../modules/stack"
  environment      = "prod"
  subscription_id  = var.subscription_id
  project          = var.project
  location         = var.location
  budget_email     = var.budget_email
  registry_name    = var.registry_name
  image_tag        = var.image_tag
  chat_model       = var.chat_model
  sap_api_key      = var.sap_api_key
  finance_director = var.finance_director
  user_object_ids  = var.user_object_ids

  monthly_budget       = 150
  private_network      = "10.30.0.0/24"
  protect_data         = true
  database_backup_days = 30
  min_replicas         = 1
}
