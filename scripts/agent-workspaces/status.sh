#!/usr/bin/env bash
# Solution 2 - Agent Workspaces: what is running (warm pool, task workspaces, orchestrator) and its Azure dependencies.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=../config.sh
source "$SCRIPT_DIR/../config.sh"
NS="$WS_NAMESPACE"
resolve_keyvault
aks_credentials
kubectl get namespace "$NS" >/dev/null 2>&1 || { echo "Solution 2 is not deployed (namespace $NS missing) - ./scripts/agent-workspaces/create.sh"; exit 0; }

log "Template, warm pool and image pre-pull"
kubectl -n "$NS" get sandboxtemplates,sandboxwarmpools
kubectl -n "$NS" get daemonset aio-prepull
log "Workspaces (Sandboxes) and task claims"
kubectl -n "$NS" get sandboxes,sandboxclaims -o wide
kubectl -n "$NS" get sandboxclaims -l ws.aks.azure.com/task \
  -o custom-columns='CLAIM:.metadata.name,TASK:.metadata.labels.ws\.aks\.azure\.com/task,KIND:.metadata.labels.ws\.aks\.azure\.com/kind,TTL:.spec.lifecycle.shutdownTime' 2>/dev/null || true
log "Orchestrator"
kubectl -n "$NS" get deployment/workspaces-portal -o custom-columns='DEPLOYMENT:.metadata.name,READY:.status.readyReplicas,IMAGE:.spec.template.spec.containers[0].image'

log "Azure dependencies"
az identity show -g "$RG" -n "$WS_IDENTITY" --query '{identity:name,clientId:clientId}' -o table
az keyvault show -n "$WS_KEYVAULT" --query '{keyVault:name,publicAccess:properties.publicNetworkAccess,rbac:properties.enableRbacAuthorization}' -o table
az cognitiveservices account deployment show -g "$FOUNDRY_RG" -n "$FOUNDRY_ACCOUNT" --deployment-name "$FOUNDRY_DEPLOYMENT" \
  --query '{deployment:name,model:properties.model.name,capacityK_TPM:sku.capacity}' -o table
echo "Open: ./scripts/agent-workspaces/run.sh  (http://localhost:$WS_PORTAL_LOCAL_PORT)"
