#!/usr/bin/env bash
# Deletes the whole platform: resource group $RG with the cluster, both solutions, storage, Key Vault,
# identities, ACR and networking. Also removes the Solution 2 role assignment on the Foundry account,
# which lives outside $RG. To remove only one solution use scripts/<solution>/delete.sh instead.
# Usage: delete.sh [-y]
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=../config.sh
source "$SCRIPT_DIR/../config.sh"

confirm "Delete resource group '$RG' and EVERYTHING in it (cluster, both solutions, storage, Key Vault)?" "$@"

# Role assignment outside the resource group (Solution 2 orchestrator -> Foundry)
MI_PRINCIPAL=$(az identity show -g "$RG" -n "$WS_IDENTITY" --query principalId -o tsv 2>/dev/null || true)
FOUNDRY_ID=$(az cognitiveservices account show -g "$FOUNDRY_RG" -n "$FOUNDRY_ACCOUNT" --query id -o tsv 2>/dev/null || true)
if [[ -n "$MI_PRINCIPAL" && -n "$FOUNDRY_ID" ]]; then
  az role assignment delete --assignee "$MI_PRINCIPAL" --scope "$FOUNDRY_ID" -o none 2>/dev/null || true
  echo "removed $WS_IDENTITY role assignment on $FOUNDRY_ACCOUNT"
fi

az group delete --name "$RG" --yes --no-wait
echo "Deletion of $RG started (takes ~10 min). Key Vault stays soft-deleted for 7 days:"
echo "  az keyvault purge -n <vault>   # to reuse the same name earlier"
