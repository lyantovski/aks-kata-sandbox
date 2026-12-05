#!/usr/bin/env bash
# Platform status: cluster, node pools, extensions, Kata v2 nodes, snapshot storage and which solutions are deployed.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=../config.sh
source "$SCRIPT_DIR/../config.sh"

log "AKS $CLUSTER_NAME ($RG)"
az aks show -g "$RG" -n "$CLUSTER_NAME" \
  --query '{state:provisioningState,power:powerState.code,kubernetes:currentKubernetesVersion,location:location,oidc:oidcIssuerProfile.enabled}' -o table
az aks nodepool list -g "$RG" --cluster-name "$CLUSTER_NAME" \
  --query '[].{pool:name,mode:mode,size:vmSize,count:count,runtime:workloadRuntime,state:provisioningState}' -o table

log "Cluster extensions"
az k8s-extension list -g "$RG" --cluster-name "$CLUSTER_NAME" --cluster-type managedClusters \
  --query '[].{name:name,version:currentVersion,state:provisioningState}' -o table

aks_credentials
log "Kata v2 nodes"
kubectl get nodes -l "kubernetes.azure.com/kata-vm-isolation-v2=true" \
  -o custom-columns='NODE:.metadata.name,POOL:.metadata.labels.agentpool,READY:.status.conditions[?(@.type=="Ready")].status,IMAGE:.metadata.labels.kubernetes\.azure\.com/node-image-version'

log "Snapshot storage configs"
kubectl get podsnapshotstorageconfigs 2>/dev/null || warn "Pod snapshot extension not installed"

log "Solutions"
for ns in "$DEMO_NAMESPACE" "$WS_NAMESPACE"; do
  if kubectl get namespace "$ns" >/dev/null 2>&1; then
    echo "  $ns: deployed ($(kubectl -n "$ns" get sandboxes --no-headers 2>/dev/null | wc -l | tr -d ' ') sandboxes)"
  else
    echo "  $ns: not deployed"
  fi
done
echo "Details: ./scripts/sandbox-studio/status.sh  |  ./scripts/agent-workspaces/status.sh"
