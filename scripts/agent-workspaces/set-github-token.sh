#!/usr/bin/env bash
# Solution 2 - Agent Workspaces: stores the GitHub token (default: `gh auth token`, or $GITHUB_TOKEN) in Key Vault.
# The vault only allows private-endpoint access, so the write is done from inside the cluster by the
# orchestrator pod (Workload Identity) with a temporary "Key Vault Secrets Officer" role that is removed
# afterwards. The token is piped through stdin - never printed, never stored in Kubernetes.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=../config.sh
source "$SCRIPT_DIR/../config.sh"
resolve_keyvault

KV_ID=$(az keyvault show -n "$WS_KEYVAULT" --query id -o tsv)
MI_PRINCIPAL=$(az identity show -g "$RG" -n "$WS_IDENTITY" --query principalId -o tsv)
TOKEN="${GITHUB_TOKEN:-$(gh auth token)}"
[[ -n "$TOKEN" ]] || { echo "no GitHub token (set GITHUB_TOKEN or run gh auth login)"; exit 1; }

echo "Granting temporary Key Vault Secrets Officer to $WS_IDENTITY"
ASSIGNMENT=$(az role assignment create --assignee-object-id "$MI_PRINCIPAL" --assignee-principal-type ServicePrincipal \
  --role "Key Vault Secrets Officer" --scope "$KV_ID" --query id -o tsv)
trap 'echo "Removing temporary role"; az role assignment delete --ids "$ASSIGNMENT" -o none' EXIT

for i in {1..12}; do
  if printf '%s' "$TOKEN" | kubectl -n "$WS_NAMESPACE" exec -i deploy/workspaces-portal -- python3 /app/server.py --store-github-token; then
    exit 0
  fi
  echo "  role not effective yet, retrying ($i)..."; sleep 20
done
echo "failed to store the token"; exit 1
