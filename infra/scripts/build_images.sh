#!/usr/bin/env bash
# Builds the six images for Azure (linux/amd64, also on a Mac with Apple silicon) and pushes them to the registry.
# Usage: infra/scripts/build_images.sh <registry_name> <tag>      example: build_images.sh acrinvoiceab12c 1.0.0
set -euo pipefail
cd "$(dirname "$0")/../.."
registry=${1:?registry name missing} tag=${2:?tag missing}
registry=${registry%.azurecr.io}    # the full server name is fine too

az acr login --name "$registry"
build() { docker buildx build --platform linux/amd64 --provenance=false --push --tag "$registry.azurecr.io/$1:$tag" "${@:2}" .; }
build invoice-backend --file backend/Dockerfile
build invoice-ui --file ui/Dockerfile
build sap-connector --file sap_connector/Dockerfile --target connector
build sap-simulator --file sap_connector/Dockerfile --target simulator
build sap-mcp --file sap_mcp/Dockerfile
build invoice-supervisor --file agents/Dockerfile
