#!/usr/bin/env bash
# Solution 1 - Kata Sandbox Studio: what is running (template, warm pool, sessions, claims, snapshots, portal).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=../config.sh
source "$SCRIPT_DIR/../config.sh"
NS="$DEMO_NAMESPACE"
aks_credentials
kubectl get namespace "$NS" >/dev/null 2>&1 || { echo "Solution 1 is not deployed (namespace $NS missing) - ./scripts/sandbox-studio/create.sh"; exit 0; }

log "Template and warm pool"
kubectl -n "$NS" get sandboxtemplates,sandboxwarmpools
log "Sessions (Sandboxes) and claims"
kubectl -n "$NS" get sandboxes,sandboxclaims -o wide
log "Session pods (Kata v2 micro-VMs)"
kubectl -n "$NS" get pods -l app=code-interpreter \
  -o custom-columns='POD:.metadata.name,PHASE:.status.phase,RUNTIME:.spec.runtimeClassName,NODE:.spec.nodeName,IP:.status.podIP'
log "Snapshot policy, triggers and snapshots"
kubectl -n "$NS" get podsnapshotpolicies,podsnapshotmanualtriggers,podsnapshots
log "Portal"
kubectl -n "$NS" get deployment/sandbox-portal -o custom-columns='DEPLOYMENT:.metadata.name,READY:.status.readyReplicas,IMAGE:.spec.template.spec.containers[0].image'
echo "Open: ./scripts/sandbox-studio/run.sh  (http://localhost:$PORTAL_LOCAL_PORT)"
