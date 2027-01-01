# What the agents in AI Foundry need: traces, access to the MCP servers and permissions.
# The agents themselves come from agents/deploy.py, because each release makes a new agent version.
locals {
  roles        = "/subscriptions/${split("/", var.account_id)[2]}/providers/Microsoft.Authorization/roleDefinitions"
  foundry_user = "${local.roles}/53ca6127-db72-4b80-b1b0-d745d6d5456d" # role "Foundry User"
  connection   = "Microsoft.CognitiveServices/accounts/projects/connections@2025-04-01-preview"
}

resource "azurerm_application_insights" "this" {
  name                = "appi-${var.name}"
  resource_group_name = var.resource_group.name
  location            = var.resource_group.location
  workspace_id        = var.log_analytics_workspace_id
  application_type    = "web"
}

resource "azapi_resource" "traces" {
  type      = local.connection
  name      = "traces"
  parent_id = var.project.id
  body = {
    properties = {
      category = "AppInsights"
      target   = azurerm_application_insights.this.id
      authType = "ApiKey"
      metadata = { ApiType = "Azure", ResourceId = azurerm_application_insights.this.id }
    }
  }
  sensitive_body            = { properties = { credentials = { key = azurerm_application_insights.this.connection_string } } }
  schema_validation_enabled = false
}

# The key goes from Key Vault to AI Foundry and is never written into the Terraform state.
ephemeral "azurerm_key_vault_secret" "mcp" {
  name         = "mcp-api-key"
  key_vault_id = var.key_vault_id
}

resource "azapi_resource" "mcp" {
  for_each  = var.mcp_servers
  type      = local.connection
  name      = each.key
  parent_id = var.project.id
  body = {
    properties = { category = "RemoteTool", target = each.value, authType = "CustomKeys" }
  }
  sensitive_body = {
    properties = { credentials = { keys = { Authorization = "Bearer ${ephemeral.azurerm_key_vault_secret.mcp.value}" } } }
  }
  sensitive_body_version    = { "properties.credentials.keys.Authorization" = tostring(var.secret_version) }
  schema_validation_enabled = false
}

# The supervisor reads the result of the rules itself, so its container gets the key too: ${{connections.agent-secrets...}} in deploy.py.
resource "azapi_resource" "secrets" {
  type      = local.connection
  name      = "agent-secrets"
  parent_id = var.project.id
  body = {
    properties = { category = "CustomKeys", target = var.mcp_servers["invoice-mcp"], authType = "CustomKeys" }
  }
  sensitive_body            = { properties = { credentials = { keys = { mcp_api_key = ephemeral.azurerm_key_vault_secret.mcp.value } } } }
  sensitive_body_version    = { "properties.credentials.keys.mcp_api_key" = tostring(var.secret_version) }
  schema_validation_enabled = false
}

# Only with Genie: the secret for the sign-in to Databricks. You put it into Key Vault yourself, so Terraform never creates or stores it.
ephemeral "azurerm_key_vault_secret" "genie" {
  count        = var.genie == null ? 0 : 1
  name         = "databricks-client-secret"
  key_vault_id = var.key_vault_id
}

resource "azapi_resource" "genie" {
  count     = var.genie == null ? 0 : 1
  type      = local.connection
  name      = "genie-secrets"
  parent_id = var.project.id
  body = {
    properties = { category = "CustomKeys", target = var.genie.url, authType = "CustomKeys" }
  }
  sensitive_body = { properties = { credentials = { keys = { client_secret = ephemeral.azurerm_key_vault_secret.genie[0].value } } } }
  # The address is part of the version. AI Foundry refuses a change of the address when the secret is not sent again with it.
  sensitive_body_version    = { "properties.credentials.keys.client_secret" = "${var.genie.client_id}-${var.secret_version}-${var.genie.url}" }
  schema_validation_enabled = false
}

# AI Foundry pulls the image of the supervisor with the identity of the project.
resource "azurerm_role_assignment" "pull_images" {
  scope                = var.registry_id
  role_definition_name = "AcrPull"
  principal_id         = var.project.principal_id
  principal_type       = "ServicePrincipal"
}

resource "azurerm_role_assignment" "project" {
  scope              = var.account_id
  role_definition_id = local.foundry_user
  principal_id       = var.project.principal_id
  principal_type     = "ServicePrincipal"
}

resource "azurerm_role_assignment" "deployer" { # the person who runs agents/deploy.py: role "Foundry Project Manager"
  scope              = var.project.id
  role_definition_id = "${local.roles}/eadc314b-1a2d-4efa-be10-5d325db5065e"
  principal_id       = var.deployer_id
}

resource "azurerm_role_assignment" "callers" {
  for_each           = var.principal_ids
  scope              = var.project.id
  role_definition_id = local.foundry_user
  principal_id       = each.value
  principal_type     = "ServicePrincipal"
}
