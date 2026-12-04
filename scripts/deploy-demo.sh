#!/usr/bin/env bash
# Deploys the code-interpreter demo: snapshot storage/policy, restore RBAC, SandboxTemplate,
# SandboxWarmPool and the web portal. Requires create-env.sh and install-pod-snapshot.sh first.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
# shellcheck source=config.sh
source "$SCRIPT_DIR/config.sh"

log() { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
render() { envsubst '${DEMO_NAMESPACE} ${STORAGE_ACCOUNT} ${STORAGE_CONTAINER} ${WORKLOAD_IMAGE} ${KATA_POOL_NAME} ${WARM_POOL_REPLICAS}' < "$1"; }

resolve_storage_account
az aks get-credentials -g "$RG" -n "$CLUSTER_NAME" --overwrite-existing -o none

log "Applying snapshot storage config, namespace and policy"
render "$ROOT_DIR/k8s/demo/10-snapshot-storage-policy.yaml" | kubectl apply -f -
kubectl -n "$DEMO_NAMESPACE" wait --for=condition=Ready podsnapshotpolicy/code-interpreter-policy --timeout=5m

log "Authorizing the Agent Sandbox controller to restore snapshots in $DEMO_NAMESPACE"
render "$ROOT_DIR/k8s/demo/20-restore-rbac.yaml" | kubectl apply -f -

log "Applying code-interpreter SandboxTemplate and warm pool ($WARM_POOL_REPLICAS replicas)"
render "$ROOT_DIR/k8s/demo/30-code-interpreter-template.yaml" | kubectl apply -f -

log "Deploying the sandbox portal"
# Relative paths so a native Windows kubectl works from Git Bash too
(cd "$ROOT_DIR" && kubectl -n "$DEMO_NAMESPACE" create configmap sandbox-portal-app \
  --from-file=server.py=portal/server.py \
  --from-file=index.html=portal/index.html \
  --dry-run=client -o yaml) | kubectl apply -f -
render "$ROOT_DIR/k8s/demo/40-portal.yaml" | kubectl apply -f -
kubectl -n "$DEMO_NAMESPACE" rollout restart deployment/sandbox-portal >/dev/null
kubectl -n "$DEMO_NAMESPACE" rollout status deployment/sandbox-portal --timeout=5m

log "Waiting for the warm pool to become ready"
kubectl -n "$DEMO_NAMESPACE" wait --for=jsonpath='{.status.readyReplicas}'="$WARM_POOL_REPLICAS" \
  sandboxwarmpool/code-interpreter-pool --timeout=10m || echo "Warm pool not fully ready yet - check the portal."

log "Demo deployed. Open the portal with: ./scripts/portal.sh  (http://localhost:$PORTAL_LOCAL_PORT)"
