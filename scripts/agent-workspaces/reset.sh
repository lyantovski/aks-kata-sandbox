#!/usr/bin/env bash
# Solution 2 - Agent Workspaces: back to a clean state - releases every task workspace (SandboxClaims labelled
# ws.aks.azure.com/task, including workspaces kept for review) and restarts the orchestrator, which clears
# the in-memory task history. Keeps the warm pool, template, Key Vault and identity.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=../config.sh
source "$SCRIPT_DIR/../config.sh"
NS="$WS_NAMESPACE"
aks_credentials

log "Releasing task workspaces"
kubectl -n "$NS" delete sandboxclaims -l ws.aks.azure.com/task --cascade=foreground --wait=true --timeout=5m
log "Restarting the orchestrator (clears task history)"
kubectl -n "$NS" rollout restart deployment/workspaces-portal >/dev/null
kubectl -n "$NS" rollout status deployment/workspaces-portal --timeout=5m
kubectl -n "$NS" get sandboxes,sandboxclaims
