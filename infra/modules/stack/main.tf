# One complete environment. dev, uat and prod call this module with different values.
data "azuread_client_config" "current" {}

locals {
  name     = "${var.project}-${var.environment}"
  database = "invoice_match"
  registry = {
    id     = "/subscriptions/${var.subscription_id}/resourceGroups/rg-${var.project}-shared/providers/Microsoft.ContainerRegistry/registries/${var.registry_name}"
    server = "${var.registry_name}.azurecr.io"
  }
  images = { for name in ["invoice-backend", "invoice-ui", "sap-connector", "sap-simulator", "sap-mcp", "invoice-supervisor"] : name => "${local.registry.server}/${name}:${var.image_tag}" }

  models = {
    (var.chat_model.name)    = { version = var.chat_model.version, sku = var.chat_model.sku, capacity = var.model_capacity }
    "text-embedding-3-small" = { version = "1", sku = "DataZoneStandard", capacity = var.model_capacity }
  }

  # What every container of this project gets. APP and SETUP differ only in the identity.
  database_env = { for key, i in module.foundation.identities : key => {
    AZURE_CLIENT_ID = i.client_id
    PG_AUTH         = "entra"
    PGHOST          = module.database.host
    PGDATABASE      = module.database.database_name
    PGUSER          = i.name
  } }
  sap_env = {
    SAP_MODE         = var.sap_mode
    SAP_BASE_URL     = var.sap_mode == "simulator" ? module.sap_simulator[0].url : var.sap_base_url
    SAP_COMPANY_CODE = var.sap_company_code
    SAP_MAX_ORDERS   = "20"
  }
  azure_env = {
    FOUNDRY_ENDPOINT = module.ai_foundry.endpoint
    CHAT_MODEL       = var.chat_model.name
    STORAGE_ACCOUNT  = module.storage.account_name
    QUEUE_NAME       = module.storage.queue_name
  }
  sap_secret = { SAP_API_KEY = { name = "sap-api-key", key_vault_secret_id = module.foundation.secret_ids["sap-api-key"] } }
  # Where the API finds the supervisor. The address of plan B is built from the name, because the supervisor itself needs the API. Empty when the agents are switched off, then nothing below changes.
  project_env = var.agents == "off" ? {} : { AGENT_PROJECT_ENDPOINT = module.ai_foundry.project.endpoint }
  agent_env = var.agents == "off" ? {} : merge(local.project_env, {
    AGENTS_ENABLED = "true"
    AGENT_URL = (var.agents == "foundry" ? "${module.ai_foundry.project.endpoint}/agents/invoice-supervisor/endpoint/protocols/invocations?api-version=v1" :
    "https://ca-${local.name}-agent.internal.${module.container_env.default_domain}/invocations")
  })
  mcp_secret = { MCP_API_KEY = { name = "mcp-api-key", key_vault_secret_id = module.foundation.secret_ids["mcp-api-key"] } }
}

module "foundation" {
  source         = "../foundation"
  name           = local.name
  location       = var.location
  tags           = { project = var.project, environment = var.environment, managed_by = "terraform" }
  monthly_budget = var.monthly_budget
  budget_email   = var.budget_email
  registry_id    = local.registry.id
  protect_data   = var.protect_data
  sap_api_key    = var.sap_api_key
  secret_version = var.secret_version
}

module "network" {
  source         = "../network"
  count          = var.private_network == null ? 0 : 1
  name           = local.name
  resource_group = module.foundation.resource_group
  address_space  = var.private_network
}

module "storage" {
  source         = "../storage"
  name           = local.name
  resource_group = module.foundation.resource_group
  suffix         = module.foundation.suffix
  principal_ids  = { for key, i in module.foundation.identities : key => i.principal_id }
}

module "database" {
  source         = "../database"
  name           = local.name
  resource_group = module.foundation.resource_group
  suffix         = module.foundation.suffix
  sku_name       = var.database_sku
  backup_days    = var.database_backup_days
  database_name  = local.database
  network        = var.private_network == null ? null : module.network[0].database_network
  administrators = merge(var.database_administrators, {
    setup = { name = module.foundation.identities["setup"].name, object_id = module.foundation.identities["setup"].principal_id, type = "ServicePrincipal" }
  })
  allowed_ip_addresses = var.allowed_ip_addresses
}

module "ai_foundry" {
  source         = "../ai_foundry"
  name           = local.name
  resource_group = module.foundation.resource_group
  suffix         = module.foundation.suffix
  principal_ids  = { for key, i in module.foundation.identities : key => i.principal_id }
  models         = local.models
}

module "container_env" {
  source                     = "../container_env"
  name                       = local.name
  resource_group             = module.foundation.resource_group
  log_analytics_workspace_id = module.foundation.log_analytics_workspace_id
  subnet_id                  = var.private_network == null ? null : module.network[0].apps_subnet_id
}

# ---- Web apps: the UI is public, the API and the SAP simulator are reachable only inside the environment ----

module "sap_simulator" {
  source          = "../container_app"
  count           = var.sap_mode == "simulator" ? 1 : 0
  name            = "ca-${local.name}-sap"
  resource_group  = module.foundation.resource_group
  environment_id  = module.container_env.id
  image           = local.images["sap-simulator"]
  registry_server = local.registry.server
  identity_id     = module.foundation.identities["app"].id
  port            = 8020
  health_path     = "/health"
  max_replicas    = 1 # it keeps posted invoices in memory
  env             = {}
  secrets         = local.sap_secret
}

module "api" {
  source          = "../container_app"
  name            = "ca-${local.name}-api"
  resource_group  = module.foundation.resource_group
  environment_id  = module.container_env.id
  image           = local.images["invoice-backend"]
  registry_server = local.registry.server
  identity_id     = module.foundation.identities["app"].id
  port            = 8000
  health_path     = "/api/health"
  cpu             = 0.5
  min_replicas    = var.min_replicas
  env = merge(local.database_env["app"], local.sap_env, local.azure_env, local.agent_env, {
    AUTH_MODE  = "entra"
    DEMO_USERS = tostring(var.demo_users)
  })
  secrets = merge(local.sap_secret, local.mcp_secret)
}

module "ui" {
  source          = "../container_app"
  name            = "ca-${local.name}-ui"
  resource_group  = module.foundation.resource_group
  environment_id  = module.container_env.id
  image           = local.images["invoice-ui"]
  registry_server = local.registry.server
  identity_id     = module.foundation.identities["app"].id
  public          = true
  port            = 8080
  health_path     = "/"
  min_replicas    = var.min_replicas
  env             = { API_URL = module.api.url }
}

module "sign_in" {
  source           = "../sign_in"
  name             = var.environment
  container_app_id = module.ui.id
  url              = module.ui.url
  user_object_ids  = merge({ owner = data.azuread_client_config.current.object_id }, var.user_object_ids)
}

# ---- Agents: only with agents = "foundry" or "container" ----

module "sap_mcp" { # public, because AI Foundry calls it from outside. Protected by the MCP key.
  source          = "../container_app"
  count           = var.agents == "off" ? 0 : 1
  name            = "ca-${local.name}-sapmcp"
  resource_group  = module.foundation.resource_group
  environment_id  = module.container_env.id
  image           = local.images["sap-mcp"]
  registry_server = local.registry.server
  identity_id     = module.foundation.identities["app"].id
  public          = true
  port            = 8030
  health_path     = "/health"
  env             = local.sap_env
  secrets         = merge(local.sap_secret, local.mcp_secret)
}

module "agents" {
  source                     = "../agents"
  count                      = var.agents == "off" ? 0 : 1
  name                       = local.name
  resource_group             = module.foundation.resource_group
  log_analytics_workspace_id = module.foundation.log_analytics_workspace_id
  project                    = module.ai_foundry.project
  account_id                 = module.ai_foundry.account_id
  registry_id                = local.registry.id
  principal_ids              = { for key, i in module.foundation.identities : key => i.principal_id }
  mcp_servers                = { sap-mcp = "${module.sap_mcp[0].url}/mcp", invoice-mcp = "${module.ui.url}/mcp" }
  deployer_id                = data.azuread_client_config.current.object_id
  key_vault_id               = module.foundation.key_vault_id
  secret_version             = var.secret_version
  genie                      = var.genie_agent_id == "" ? null : { url = local.genie_mcp_url, client_id = var.genie_client_id }
}

module "supervisor" { # plan B: the same container here, if the subscription cannot run hosted agents in AI Foundry
  source          = "../container_app"
  count           = var.agents == "container" ? 1 : 0
  name            = "ca-${local.name}-agent"
  resource_group  = module.foundation.resource_group
  environment_id  = module.container_env.id
  image           = local.images["invoice-supervisor"]
  registry_server = local.registry.server
  identity_id     = module.foundation.identities["app"].id
  port            = 8088
  health_path     = "/readiness"
  cpu             = 0.5
  max_replicas    = 1
  env = merge(local.database_env["app"], local.project_env, {
    CHAT_MODEL      = var.chat_model.name
    SAP_MCP_URL     = "${module.sap_mcp[0].url}/mcp"
    INVOICE_MCP_URL = "${module.ui.url}/mcp"
    }, var.genie_agent_id == "" ? {} : {
    GENIE_MCP_URL        = local.genie_mcp_url
    DATABRICKS_CLIENT_ID = var.genie_client_id
  })
  secrets = merge(local.mcp_secret, var.genie_agent_id == "" ? {} : {
    DATABRICKS_CLIENT_SECRET = {
      name                = "databricks-client-secret"
      key_vault_secret_id = replace(local.mcp_secret.MCP_API_KEY.key_vault_secret_id, "mcp-api-key", "databricks-client-secret")
    }
  })
}

# ---- Databricks: only with databricks = "on" ----

module "databricks" {
  source         = "../databricks"
  count          = var.databricks == "on" ? 1 : 0
  name           = local.name
  resource_group = module.foundation.resource_group
}

locals {
  genie_mcp_url = var.genie_agent_id == "" ? "" : "${module.databricks[0].workspace.url}/api/2.0/mcp/genie/${var.genie_agent_id}"
}

# ---- Jobs ----

locals {
  read_job_queue = { account_name = module.storage.account_name, queue_name = module.storage.queue_name }
  jobs = {
    setup = { # run by hand after the first deployment and after each change of the database scripts
      image    = "invoice-backend"
      command  = ["python", "-m", "invoice_app.jobs", "setup"]
      identity = "setup"
      env = merge(local.database_env["setup"], local.azure_env, local.project_env, {
        APP_DB_ROLE      = module.foundation.identities["app"].name
        FINANCE_DIRECTOR = var.finance_director
      })
      secrets  = {}
      schedule = null
      queue    = null
    }
    read = { # starts when PDFs wait in the queue
      image    = "invoice-backend"
      command  = ["python", "-m", "invoice_app.jobs", "read-documents"]
      identity = "app"
      env      = merge(local.database_env["app"], local.azure_env)
      secrets  = {}
      schedule = null
      queue    = local.read_job_queue
    }
    policies = { # indexes new policy PDFs from Blob Storage
      image    = "invoice-backend"
      command  = ["python", "-m", "invoice_app.jobs", "index-policies"]
      identity = "app"
      env      = merge(local.database_env["app"], local.azure_env)
      secrets  = {}
      schedule = null
      queue    = null
    }
    sap = { # copies SAP data into PostgreSQL
      image    = "sap-connector"
      command  = null
      identity = "app"
      env      = merge(local.database_env["app"], local.sap_env)
      secrets  = local.sap_secret
      schedule = var.sap_schedule
      queue    = null
    }
  }
  lake_jobs = { for key, job in {
    lake = { # copies SAP data and the results of the rules to Databricks. Started by hand.
      image    = "sap-connector"
      command  = ["python", "lake.py"]
      identity = "app"
      env = merge(local.database_env["app"], local.sap_env, {
        DATABRICKS_HOST    = try(module.databricks[0].workspace.url, "")
        DATABRICKS_CATALOG = try(replace(module.databricks[0].workspace.name, "-", "_"), "")
        LAKE_HISTORY       = var.lake_history ? "/app/sap_history.json.gz" : ""
      })
      secrets  = local.sap_secret
      schedule = null
      queue    = null
    }
  } : key => job if var.databricks == "on" && var.sap_mode == "simulator" }
}

module "job" {
  source          = "../container_job"
  for_each        = merge(local.jobs, local.lake_jobs)
  name            = "job-${local.name}-${each.key}"
  resource_group  = module.foundation.resource_group
  environment_id  = module.container_env.id
  image           = local.images[each.value.image]
  registry_server = local.registry.server
  identity_id     = module.foundation.identities[each.value.identity].id
  command         = each.value.command
  env             = each.value.env
  secrets         = each.value.secrets
  schedule        = each.value.schedule
  queue           = each.value.queue
}
