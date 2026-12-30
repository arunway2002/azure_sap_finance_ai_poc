# Like prod, but it stops when unused. The private network adds the cost of a load balancer.
module "stack" {
  source           = "../../modules/stack"
  environment      = "uat"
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

  monthly_budget  = 60
  private_network = "10.20.0.0/24"
}
