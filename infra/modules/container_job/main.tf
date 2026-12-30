# A container that does one piece of work and stops. Starts by hand, by schedule or when the queue has messages.
resource "azurerm_container_app_job" "this" {
  name                         = var.name
  resource_group_name          = var.resource_group.name
  location                     = var.resource_group.location
  container_app_environment_id = var.environment_id
  workload_profile_name        = "Consumption"
  replica_timeout_in_seconds   = 1200
  replica_retry_limit          = 1

  identity {
    type         = "UserAssigned"
    identity_ids = [var.identity_id]
  }
  registry {
    server   = var.registry_server
    identity = var.identity_id
  }
  dynamic "secret" {
    for_each = var.secrets
    content {
      name                = secret.value.name
      key_vault_secret_id = secret.value.key_vault_secret_id
      identity            = var.identity_id
    }
  }

  dynamic "manual_trigger_config" {
    for_each = var.schedule == null && var.queue == null ? [1] : []
    content {
      parallelism              = 1
      replica_completion_count = 1
    }
  }
  dynamic "schedule_trigger_config" {
    for_each = var.schedule == null ? [] : [var.schedule]
    content {
      cron_expression = schedule_trigger_config.value
    }
  }
  dynamic "event_trigger_config" {
    for_each = var.queue == null ? [] : [var.queue]
    content {
      parallelism              = 1
      replica_completion_count = 1
      scale {
        min_executions              = 0
        max_executions              = 2
        polling_interval_in_seconds = 30
        rules {
          name             = "waiting-invoices"
          custom_rule_type = "azure-queue"
          identity_id      = var.identity_id
          metadata = {
            accountName = event_trigger_config.value.account_name
            queueName   = event_trigger_config.value.queue_name
            queueLength = "5"
          }
        }
      }
    }
  }

  template {
    container {
      name    = "job"
      image   = var.image
      command = var.command
      cpu     = 0.5
      memory  = "1Gi"

      dynamic "env" {
        for_each = var.env
        content {
          name  = env.key
          value = env.value
        }
      }
      dynamic "env" {
        for_each = var.secrets
        content {
          name        = env.key
          secret_name = env.value.name
        }
      }

    }
  }
  lifecycle {
    ignore_changes = [template[0].container[0].image]
  }
}
