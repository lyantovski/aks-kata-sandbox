#!/usr/bin/env bash
# Validates the platform: Kata v2 runtime and nodes, Agent Sandbox and Pod snapshot extensions.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=../config.sh
source "$SCRIPT_DIR/../config.sh"
aks_credentials

echo "== Nodes"
kubectl get nodes -o wide

echo; echo "== RuntimeClasses"
kubectl get runtimeclass
handler=$(kubectl get runtimeclass kata-vm-isolation-v2 -o jsonpath='{.handler}')
[[ "$handler" == "kata-v2" ]] || { echo "ERROR: kata-vm-isolation-v2 handler is '$handler'"; exit 1; }

echo; echo "== Kata v2 nodes in $KATA_POOL_NAME"
count=$(kubectl get nodes --selector "kubernetes.azure.com/kata-vm-isolation-v2=true,agentpool=$KATA_POOL_NAME" \
  -o go-template='{{len .items}}')
echo "$count"
(( count > 0 )) || { echo "ERROR: no Kata v2 nodes found"; exit 1; }

echo; echo "== Agent Sandbox controller"
kubectl -n agent-sandbox-system rollout status deployment/agent-sandbox-controller --timeout=5m

echo; echo "== Agent Sandbox APIs"
kubectl api-resources --api-group=agents.x-k8s.io
kubectl api-resources --api-group=extensions.agents.x-k8s.io

echo; echo "== Pod snapshot extension"
if kubectl get namespace pod-snapshot-system >/dev/null 2>&1; then
  kubectl -n pod-snapshot-system rollout status deployment/pod-snapshot-manager deployment/pod-snapshot-broker \
    daemonset/pod-snapshot-node-worker --timeout=5m
  kubectl api-resources --api-group=podsnapshot.aks.azure.com
else
  warn "not installed - run ./scripts/platform/install-pod-snapshot.sh (required by both solutions)"
  exit 1
fi

echo; echo "Platform OK."
