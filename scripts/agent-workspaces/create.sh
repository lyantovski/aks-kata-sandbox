#!/usr/bin/env bash
# Solution 2 - Agent Workspaces: first-time setup, end to end.
#   1. ./install-azure.sh     Key Vault + Private Endpoint, orchestrator identity, roles on Foundry/Key Vault
#   2. ./deploy.sh            AIO template + warm pool + pre-pull, orchestrator portal
#   3. ./set-github-token.sh  stores `gh auth token` (or $GITHUB_TOKEN) in Key Vault (skip with SKIP_GITHUB_TOKEN=1)
# Prerequisites: platform (./scripts/platform/create.sh), an Azure OpenAI deployment in Foundry
# ($FOUNDRY_ACCOUNT / $FOUNDRY_DEPLOYMENT, ~100K TPM) and the gh CLI signed in.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=../config.sh
source "$SCRIPT_DIR/../config.sh"

log "Checking prerequisites (platform, Foundry deployment $FOUNDRY_DEPLOYMENT)"
require_platform
az cognitiveservices account deployment show -g "$FOUNDRY_RG" -n "$FOUNDRY_ACCOUNT" --deployment-name "$FOUNDRY_DEPLOYMENT" \
  --query '{model:properties.model.name,version:properties.model.version,capacity:sku.capacity}' -o table || {
  echo "Foundry deployment $FOUNDRY_ACCOUNT/$FOUNDRY_DEPLOYMENT not found - set FOUNDRY_* in scripts/config.sh"; exit 1; }

"$SCRIPT_DIR/install-azure.sh"
"$SCRIPT_DIR/deploy.sh"
if [[ "${SKIP_GITHUB_TOKEN:-0}" != "1" ]]; then
  "$SCRIPT_DIR/set-github-token.sh"
fi

log "Agent Workspaces is ready"
echo "  open the portal : ./scripts/agent-workspaces/run.sh     (http://localhost:$WS_PORTAL_LOCAL_PORT)"
echo "  status          : ./scripts/agent-workspaces/status.sh"
echo "  release tasks   : ./scripts/agent-workspaces/reset.sh"
echo "  remove          : ./scripts/agent-workspaces/delete.sh [--azure]"
