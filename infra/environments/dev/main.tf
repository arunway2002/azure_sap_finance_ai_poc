# Cheapest version: no private network, everything stops when unused, demo users for tests.
module "stack" {
  source           = "../../modules/stack"
  environment      = "dev"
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
  agents           = var.agents
  databricks       = var.databricks
  lake_history     = var.lake_history
  genie_agent_id   = var.genie_agent_id
  genie_client_id  = var.genie_client_id

  monthly_budget          = 30
  demo_users              = true
  database_administrators = var.database_administrators
  allowed_ip_addresses    = var.allowed_ip_addresses
}
