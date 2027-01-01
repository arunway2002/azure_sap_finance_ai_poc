#!/usr/bin/env bash
# Run once. Registers the Azure services and creates the storage account that keeps the Terraform state.
# Usage: infra/scripts/bootstrap.sh   (after "az login" and after you filled infra/common.tfvars)
set -euo pipefail
cd "$(dirname "$0")/.."

value() { sed -nE "s/^$1[[:space:]]*=[[:space:]]*\"([^\"]*)\".*/\1/p" common.tfvars; }
subscription=$(value subscription_id) project=$(value project) location=$(value location)
[[ -n "$subscription" && -n "$project" && -n "$location" ]] || { echo "Fill infra/common.tfvars first."; exit 1; }
if [[ -f backend.hcl ]]; then echo "backend.hcl exists already, nothing to do."; exit 0; fi

az account set --subscription "$subscription"
for service in App CognitiveServices ContainerRegistry Databricks DBforPostgreSQL KeyVault ManagedIdentity Network OperationalInsights Storage Consumption; do
  az provider register --namespace "Microsoft.$service" --output none
done

group="rg-$project-tfstate"
account="sttf${project}$(openssl rand -hex 3)"
az group create --name "$group" --location "$location" --output none
az storage account create --name "$account" --resource-group "$group" --location "$location" --sku Standard_LRS \
  --allow-shared-key-access false --allow-blob-public-access false --min-tls-version TLS1_2 --output none
az storage account blob-service-properties update --account-name "$account" --resource-group "$group" --enable-versioning true --output none
id=$(az storage account show --name "$account" --resource-group "$group" --query id --output tsv)
az storage container-rm create --name tfstate --storage-account "$account" --resource-group "$group" --output none
az role assignment create --assignee-object-id "$(az ad signed-in-user show --query id --output tsv)" \
  --assignee-principal-type User --role "Storage Blob Data Contributor" --scope "$id" --output none

cat > backend.hcl <<EOF
resource_group_name  = "$group"
storage_account_name = "$account"
container_name       = "tfstate"
use_azuread_auth     = true
subscription_id      = "$subscription"
EOF
echo "State storage $account is ready. Wait 2 minutes until your new role works, then run terraform init."
