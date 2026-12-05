#!/usr/bin/env bash
# Solution 1 - Kata Sandbox Studio: removes the solution from the cluster. The platform (cluster, extensions,
# snapshot storage account) is kept; Solution 2 is not touched.
#   1. ./reset.sh  - claims, sessions, triggers and snapshots (snapshot finalizers delete the Blob data)
#   2. namespace $DEMO_NAMESPACE (template, warm pool, policy, RBAC, portal)
#   3. cluster-scoped PodSnapshotStorageConfig code-interpreter-storage
# Usage: delete.sh [-y]
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=../config.sh
source "$SCRIPT_DIR/../config.sh"
aks_credentials

if ! kubectl get namespace "$DEMO_NAMESPACE" >/dev/null 2>&1; then
  echo "Solution 1 is not deployed (namespace $DEMO_NAMESPACE missing)"; exit 0
fi
confirm "Delete Solution 1 (namespace $DEMO_NAMESPACE, its sessions and snapshots)?" "$@"

log "Deleting sessions, claims and snapshots"
"$SCRIPT_DIR/reset.sh"
log "Deleting namespace $DEMO_NAMESPACE"
kubectl delete namespace "$DEMO_NAMESPACE" --wait=true --timeout=10m
kubectl delete podsnapshotstorageconfig code-interpreter-storage --ignore-not-found
log "Solution 1 removed. Re-create with ./scripts/sandbox-studio/create.sh"
