#!/usr/bin/env bash
# Solution 2 - Agent Workspaces: removes the solution. The platform and Solution 1 are not touched.
#   default   cluster side: task workspaces, namespace $WS_NAMESPACE, PodSnapshotStorageConfig agent-workspaces-storage
#   --azure   also the Azure side created by install-azure.sh: role assignments (Foundry, Key Vault), identity
#             $WS_IDENTITY, Key Vault private endpoint and the Key Vault itself (soft-deleted for 7 days;
#             --purge purges it). The shared private DNS zone privatelink.vaultcore.azure.net is kept.
# Usage: delete.sh [--azure] [--purge] [-y]
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=../config.sh
source "$SCRIPT_DIR/../config.sh"
AZURE=0; PURGE=0
for a in "$@"; do
  case "$a" in --azure) AZURE=1 ;; --purge) PURGE=1 ;; -y|--yes) ;; *) echo "unknown option $a"; exit 1 ;; esac
done
resolve_keyvault
what="namespace $WS_NAMESPACE"; (( AZURE )) && what="$what + Key Vault $WS_KEYVAULT, identity $WS_IDENTITY"
confirm "Delete Solution 2 ($what)?" "$@"

aks_credentials
if kubectl get namespace "$WS_NAMESPACE" >/dev/null 2>&1; then
  log "Releasing task workspaces and deleting namespace $WS_NAMESPACE"
  kubectl -n "$WS_NAMESPACE" delete sandboxclaims --all --cascade=foreground --wait=true --timeout=5m || true
  kubectl delete namespace "$WS_NAMESPACE" --wait=true --timeout=10m
fi
kubectl delete podsnapshotstorageconfig agent-workspaces-storage --ignore-not-found

if (( AZURE )); then
  log "Removing Azure resources of Solution 2"
  MI_PRINCIPAL=$(az identity show -g "$RG" -n "$WS_IDENTITY" --query principalId -o tsv 2>/dev/null || true)
  FOUNDRY_ID=$(az cognitiveservices account show -g "$FOUNDRY_RG" -n "$FOUNDRY_ACCOUNT" --query id -o tsv 2>/dev/null || true)
  if [[ -n "$MI_PRINCIPAL" ]]; then
    [[ -n "$FOUNDRY_ID" ]] && az role assignment delete --assignee "$MI_PRINCIPAL" --scope "$FOUNDRY_ID" -o none 2>/dev/null || true
    az identity delete -g "$RG" -n "$WS_IDENTITY" -o none
    echo "deleted identity $WS_IDENTITY (and its role assignments / federated credential)"
  fi
  az network private-endpoint delete -g "$RG" -n "pe-${WS_KEYVAULT}" -o none 2>/dev/null && echo "deleted private endpoint pe-${WS_KEYVAULT}" || true
  if az keyvault show -n "$WS_KEYVAULT" -o none 2>/dev/null; then
    az keyvault delete -n "$WS_KEYVAULT" -o none && echo "deleted Key Vault $WS_KEYVAULT (soft-deleted)"
    (( PURGE )) && az keyvault purge -n "$WS_KEYVAULT" -o none && echo "purged $WS_KEYVAULT"
  fi
fi
log "Solution 2 removed. Re-create with ./scripts/agent-workspaces/create.sh"
