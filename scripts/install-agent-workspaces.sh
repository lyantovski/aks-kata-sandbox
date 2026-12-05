#!/usr/bin/env bash
# Azure side of the "Agent workspaces" solution (AIO sandbox for browser / coding agents):
#   * Key Vault (RBAC) reachable only through a Private Endpoint in kata-snet-pe
#   * user-assigned identity for the orchestrator (Workload Identity, federated to its ServiceAccount)
#     - Cognitive Services OpenAI User on the Foundry account (no API keys)
#     - Key Vault Secrets User on the vault (reads the GitHub token)
# Requires create-env.sh (cluster, VNet, OIDC) and install-pod-snapshot.sh (kata-snet-pe subnet).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=config.sh
source "$SCRIPT_DIR/config.sh"

log() { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
resolve_keyvault

log "Key Vault $WS_KEYVAULT (RBAC, private access only)"
if ! az keyvault show -n "$WS_KEYVAULT" -o none 2>/dev/null; then
  az keyvault create -g "$RG" -n "$WS_KEYVAULT" -l "$LOCATION" --enable-rbac-authorization true \
    --public-network-access Disabled --retention-days 7 --tags $TAGS -o none
fi
KV_ID=$(az keyvault show -n "$WS_KEYVAULT" --query id -o tsv)

log "Private Endpoint + DNS for Key Vault"
DNS_ZONE="privatelink.vaultcore.azure.net"
az network private-dns zone show -g "$RG" -n "$DNS_ZONE" -o none 2>/dev/null || \
  az network private-dns zone create -g "$RG" -n "$DNS_ZONE" --tags $TAGS -o none
az network private-dns link vnet show -g "$RG" -z "$DNS_ZONE" -n "${VNET}-link" -o none 2>/dev/null || \
  az network private-dns link vnet create -g "$RG" -z "$DNS_ZONE" -n "${VNET}-link" -v "$VNET" -e false -o none
PE_NAME="pe-${WS_KEYVAULT}"
if ! az network private-endpoint show -g "$RG" -n "$PE_NAME" -o none 2>/dev/null; then
  az network private-endpoint create -g "$RG" -n "$PE_NAME" -l "$LOCATION" --vnet-name "$VNET" --subnet "$PE_SUBNET" \
    --private-connection-resource-id "$KV_ID" --group-id vault --connection-name "${PE_NAME}-conn" --tags $TAGS -o none
  az network private-endpoint dns-zone-group create -g "$RG" --endpoint-name "$PE_NAME" -n default \
    --private-dns-zone "$DNS_ZONE" --zone-name vault -o none
fi

log "Orchestrator identity $WS_IDENTITY"
az identity create -g "$RG" -n "$WS_IDENTITY" -l "$LOCATION" --tags $TAGS -o none
MI_PRINCIPAL=$(az identity show -g "$RG" -n "$WS_IDENTITY" --query principalId -o tsv)
OIDC_ISSUER=$(az aks show -g "$RG" -n "$CLUSTER_NAME" --query oidcIssuerProfile.issuerUrl -o tsv)
FOUNDRY_ID=$(az cognitiveservices account show -g "$FOUNDRY_RG" -n "$FOUNDRY_ACCOUNT" --query id -o tsv)

assign() {  # role scope
  if [[ -z "$(az role assignment list --scope "$2" --assignee "$MI_PRINCIPAL" --role "$1" --query '[].id' -o tsv)" ]]; then
    for i in {1..10}; do
      az role assignment create --assignee-object-id "$MI_PRINCIPAL" --assignee-principal-type ServicePrincipal \
        --role "$1" --scope "$2" -o none && break
      echo "  identity not yet replicated, retrying ($i)..."; sleep 15
    done
  fi
}
assign "Cognitive Services OpenAI User" "$FOUNDRY_ID"
assign "Key Vault Secrets User" "$KV_ID"

if ! az identity federated-credential show -g "$RG" --identity-name "$WS_IDENTITY" -n workspaces-portal -o none 2>/dev/null; then
  az identity federated-credential create -g "$RG" --identity-name "$WS_IDENTITY" -n workspaces-portal \
    --issuer "$OIDC_ISSUER" --subject "system:serviceaccount:${WS_NAMESPACE}:workspaces-portal" \
    --audiences api://AzureADTokenExchange -o none
fi

log "Done. Key Vault: https://${WS_KEYVAULT}.vault.azure.net/  identity clientId: $(az identity show -g "$RG" -n "$WS_IDENTITY" --query clientId -o tsv)"
