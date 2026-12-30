# Invoice PDFs, policy PDFs and the queue of invoices that wait to be read. No access keys, only identities.
resource "azurerm_storage_account" "this" {
  name                            = "st${replace(var.name, "-", "")}${var.suffix}"
  resource_group_name             = var.resource_group.name
  location                        = var.resource_group.location
  account_tier                    = "Standard"
  account_replication_type        = "LRS"
  shared_access_key_enabled       = false
  default_to_oauth_authentication = true
  allow_nested_items_to_be_public = false

  blob_properties {
    delete_retention_policy {
      days = 7
    }
  }
}

resource "azurerm_storage_container" "this" {
  for_each           = toset(["invoices", "policies"])
  name               = each.key
  storage_account_id = azurerm_storage_account.this.id
}

resource "azurerm_storage_queue" "invoices" {
  name               = "invoices"
  storage_account_id = azurerm_storage_account.this.id
}

resource "azurerm_role_assignment" "this" {
  for_each = {
    app_files   = { identity = "app", role = "Storage Blob Data Contributor" }
    app_queue   = { identity = "app", role = "Storage Queue Data Contributor" }
    setup_files = { identity = "setup", role = "Storage Blob Data Contributor" }
  }
  scope                = azurerm_storage_account.this.id
  role_definition_name = each.value.role
  principal_id         = var.principal_ids[each.value.identity]
  principal_type       = "ServicePrincipal"
}
