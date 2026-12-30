# A web app in a container. It stops when nobody uses it and starts again with the next request.
resource "azurerm_container_app" "this" {
  name                         = var.name
  resource_group_name          = var.resource_group.name
  container_app_environment_id = var.environment_id
  revision_mode                = "Single"
  workload_profile_name        = "Consumption"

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

  ingress {
    external_enabled = var.public
    target_port      = var.port
    transport        = "http"
    traffic_weight {
      latest_revision = true
      percentage      = 100
    }
  }

  template {
    min_replicas = var.min_replicas
    max_replicas = var.max_replicas

    container {
      name   = "app"
      image  = var.image
      cpu    = var.cpu
      memory = "${var.cpu * 2}Gi"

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

      startup_probe {
        transport               = "HTTP"
        port                    = var.port
        path                    = var.health_path
        interval_seconds        = 3
        failure_count_threshold = 40
      }
      readiness_probe {
        transport        = "HTTP"
        port             = var.port
        path             = var.health_path
        interval_seconds = 15
      }
    }
  }
  lifecycle {
    ignore_changes = [template[0].container[0].image]
  }
}
