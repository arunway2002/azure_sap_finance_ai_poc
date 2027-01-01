#!/usr/bin/env bash
# Brings a new image version to an environment. Terraform manages everything except the image version.
# Usage: infra/scripts/release.sh <project> <environment> <registry_name> <tag>
set -euo pipefail
name="$1-$2" registry="${3%.azurecr.io}.azurecr.io" tag=${4:?tag missing}
group="rg-$name"

job() { az containerapp job update --name "job-$name-$1" --resource-group "$group" --image "$registry/$2:$tag" --output none; }
app() { az containerapp update --name "ca-$name-$1" --resource-group "$group" --image "$registry/$2:$tag" --output none; }

job setup invoice-backend
echo "Updating the database..."
run=$(az containerapp job start --name "job-$name-setup" --resource-group "$group" --query name --output tsv)
for _ in $(seq 60); do
  status=$(az containerapp job execution show --name "job-$name-setup" --resource-group "$group" --job-execution-name "$run" --query properties.status --output tsv)
  [[ "$status" == Succeeded ]] && break
  [[ "$status" == Failed ]] && { echo "The setup job failed. Look at its log before you go on."; exit 1; }
  sleep 10
done
[[ "$status" == Succeeded ]] || { echo "The setup job is still running after 10 minutes. Look at its log."; exit 1; }

job read invoice-backend
job policies invoice-backend
job sap sap-connector
if [[ -n "$(az containerapp job list --resource-group "$group" --query "[?name=='job-$name-lake'].name" --output tsv)" ]]; then job lake sap-connector; fi   # only with Databricks
[[ -z "$(az containerapp list --resource-group "$group" --query "[?name=='ca-$name-sap'].name" --output tsv)" ]] || app sap sap-simulator
exists() { [[ -n "$(az containerapp list --resource-group "$group" --query "[?name=='ca-$name-$1'].name" --output tsv)" ]]; }
if exists sapmcp; then app sapmcp sap-mcp; fi          # only when the agents are switched on
if exists agent; then app agent invoice-supervisor; fi # only plan B. In AI Foundry: agents/deploy.py deploy --tag <tag>
app api invoice-backend
app ui invoice-ui
echo "Version $tag is running in $2."
