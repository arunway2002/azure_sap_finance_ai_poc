# Plans the environments with invented Azure answers. Needs no Azure account and costs nothing.
# Run in infra/modules/stack:  terraform init -backend=false && terraform test
mock_provider "azurerm" {
  mock_data "azurerm_client_config" {
    defaults = { object_id = "55555555-5555-5555-5555-555555555555", tenant_id = "66666666-6666-6666-6666-666666666666" }
  }
  mock_resource "azurerm_container_app" {
    defaults = { ingress = { fqdn = "app.example.azurecontainerapps.io" } }
  }
}
mock_provider "azuread" {
  mock_data "azuread_service_principal" {
    defaults = {
      object_id                   = "11111111-1111-1111-1111-111111111111"
      oauth2_permission_scope_ids = { openid = "22222222-2222-2222-2222-222222222222", profile = "33333333-3333-3333-3333-333333333333", email = "44444444-4444-4444-4444-444444444444" }
    }
  }
  mock_data "azuread_client_config" {
    defaults = { object_id = "55555555-5555-5555-5555-555555555555", tenant_id = "66666666-6666-6666-6666-666666666666" }
  }
}
mock_provider "azapi" {}
mock_provider "time" {}

variables {
  subscription_id = "00000000-0000-0000-0000-000000000000"
  project         = "invoice"
  location        = "swedencentral"
  budget_email    = "you@example.com"
  registry_name   = "acrinvoicetest"
  image_tag       = "1.0.0"
  sap_api_key     = "test"
  monthly_budget  = 30
}

run "dev" {
  command = plan
  variables {
    environment = "dev"
    demo_users  = true
  }
  assert {
    condition     = length(module.network) == 0 && length(module.job) == 4
    error_message = "dev must have four jobs and no private network."
  }
}

run "uat_with_private_network" {
  command = plan
  variables {
    environment     = "uat"
    private_network = "10.20.0.0/24"
  }
  assert {
    condition     = length(module.network) == 1
    error_message = "uat needs the private network."
  }
}

run "sandbox_needs_no_simulator" {
  command = plan
  variables {
    environment = "dev"
    sap_mode    = "sandbox"
  }
  assert {
    condition     = length(module.sap_simulator) == 0
    error_message = "The simulator is not needed with the sandbox."
  }
}

run "demo_users_are_refused_in_prod" {
  command = plan
  variables {
    environment = "prod"
    demo_users  = true
  }
  expect_failures = [var.demo_users]
}

run "agents_are_off_by_default" {
  command = plan
  variables {
    environment = "dev"
  }
  assert {
    condition     = length(module.sap_mcp) + length(module.agents) + length(module.supervisor) == 0 && output.agents == null
    error_message = "Without agents = foundry nothing of the agent route may be created."
  }
}

run "agents_in_foundry" {
  command = plan
  variables {
    environment = "dev"
    agents      = "foundry"
  }
  assert {
    condition     = length(module.sap_mcp) == 1 && length(module.agents) == 1 && length(module.supervisor) == 0
    error_message = "AI Foundry runs the supervisor, so no container app is needed for it."
  }
}

run "agents_in_a_container" {
  command = plan
  variables {
    environment = "dev"
    agents      = "container"
  }
  assert {
    condition     = length(module.supervisor) == 1
    error_message = "Plan B needs the supervisor as a container app."
  }
}

run "agents_need_public_access" {
  command = plan
  variables {
    environment     = "uat"
    private_network = "10.20.0.0/24"
    agents          = "foundry"
  }
  expect_failures = [var.agents]
}

run "databricks_is_off_by_default" {
  command = plan
  variables {
    environment = "dev"
  }
  assert {
    condition     = length(module.databricks) == 0 && output.databricks == null
    error_message = "Without databricks = on no workspace may be created."
  }
}

run "databricks_on" {
  command = plan
  variables {
    environment = "dev"
    databricks  = "on"
  }
  assert {
    condition     = length(module.databricks) == 1
    error_message = "databricks = on must create the workspace."
  }
}

run "databricks_gets_a_new_name_each_time" {
  module {
    source = "../databricks"
  }
  variables {
    name           = "invoice-dev"
    resource_group = { name = "rg-invoice-dev", location = "swedencentral" }
  }
  assert {
    condition = (startswith(output.workspace.name, "dbw-invoice-dev-") &&
    endswith(output.workspace.managed_resource_group, substr(output.workspace.name, -5, 5)))
    error_message = "Both names need the same new suffix, so that the cleanup of an old workspace never meets a new one."
  }
}

run "databricks_refuses_other_values" {
  command = plan
  variables {
    environment = "dev"
    databricks  = "yes"
  }
  expect_failures = [var.databricks]
}

run "genie_needs_databricks" {
  command = plan
  variables {
    environment     = "dev"
    agents          = "foundry"
    genie_agent_id  = "0123456789abcdef0123456789abcdef"
    genie_client_id = "01234567-89ab-cdef-0123-456789abcdef"
  }
  expect_failures = [var.genie_agent_id]
}

run "genie_with_databricks" {
  command = plan
  variables {
    environment     = "dev"
    agents          = "container"
    databricks      = "on"
    genie_agent_id  = "0123456789abcdef0123456789abcdef"
    genie_client_id = "01234567-89ab-cdef-0123-456789abcdef"
  }
  assert {
    condition     = length(module.databricks) == 1 && length(module.supervisor) == 1
    error_message = "The supervisor and the workspace are needed."
  }
}

run "genie_needs_a_client_id" {
  command = plan
  variables {
    environment    = "dev"
    agents         = "foundry"
    databricks     = "on"
    genie_agent_id = "0123456789abcdef0123456789abcdef"
  }
  expect_failures = [var.genie_client_id]
}

run "lake_job_only_with_databricks" {
  command = plan
  variables {
    environment = "dev"
    databricks  = "on"
  }
  assert {
    condition     = contains(keys(module.job), "lake") && length(module.job) == 5
    error_message = "The load job is missing."
  }
}

run "no_lake_job_without_databricks" {
  command = plan
  variables {
    environment = "dev"
  }
  assert {
    condition     = length(module.job) == 4
    error_message = "Without Databricks there are only the four known jobs."
  }
}
