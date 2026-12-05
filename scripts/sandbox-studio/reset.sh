#!/usr/bin/env bash
# Solution 1 - Kata Sandbox Studio: back to a clean state - deletes claims, cold-start/restored sessions,
# snapshot triggers and snapshots. Keeps the template, warm pool, policy and portal.
# Order follows the docs: consumers first, then triggers, then snapshots (finalizers clean Blob data).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=../config.sh
source "$SCRIPT_DIR/../config.sh"
NS="$DEMO_NAMESPACE"
aks_credentials

echo "== Releasing claims"
kubectl -n "$NS" delete sandboxclaims --all --cascade=foreground --wait=true --timeout=5m
echo "== Deleting standalone and restored Sandboxes (warm-pool Sandboxes are kept)"
for s in $(kubectl -n "$NS" get sandboxes -o jsonpath='{range .items[?(@.metadata.labels.demo\.aks\.azure\.com/kind)]}{.metadata.name}{" "}{end}'); do
  kubectl -n "$NS" delete sandbox "$s" --cascade=foreground --wait=true --timeout=5m
done
echo "== Deleting snapshot triggers and snapshots"
kubectl -n "$NS" delete podsnapshotmanualtriggers --all --wait=true --timeout=10m
kubectl -n "$NS" delete podsnapshots --all --wait=true --timeout=10m
kubectl -n "$NS" get sandboxes,sandboxclaims,podsnapshots
