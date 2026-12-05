#!/usr/bin/env bash
# Solution 2 - Agent Workspaces: (re)deploys everything in the cluster. Idempotent; run it after code changes.
#   namespace + AIO API key, AIO SandboxTemplate + warm pool + image pre-pull + snapshot policy, orchestrator portal.
# Requires the platform (./scripts/platform/create.sh) and ./install-azure.sh. Store the GitHub token once with
# ./set-github-token.sh (create.sh does all three).
#
# Image modes (see apps/agent-workspaces/*/Dockerfile and ./build-images.sh):
#   default                   orchestrator = stock Python image (WORKLOAD_IMAGE) + code from a ConfigMap,
#                             workspaces = upstream AIO Sandbox image (WS_IMAGE)
#   WS_ORCHESTRATOR_IMAGE=..  orchestrator runs the built image (no code ConfigMap)
#   WS_IMAGE=..               workspaces run a custom AIO image (apps/agent-workspaces/aio-workspace/Dockerfile)
#
# Usage: deploy.sh [--render]   (--render prints the manifests instead of applying them)
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=../config.sh
source "$SCRIPT_DIR/../config.sh"
K8S="$REPO_ROOT/k8s/agent-workspaces"
APP="$REPO_ROOT/apps/agent-workspaces/orchestrator"

resolve_keyvault
resolve_storage_account
ORCHESTRATOR_IMAGE="${WS_ORCHESTRATOR_IMAGE:-$WORKLOAD_IMAGE}"
WS_CLIENT_ID=$(az identity show -g "$RG" -n "$WS_IDENTITY" --query clientId -o tsv 2>/dev/null) || {
  echo "Identity $WS_IDENTITY not found - run ./scripts/agent-workspaces/install-azure.sh first"; exit 1; }
FOUNDRY_ENDPOINT=$(az cognitiveservices account show -g "$FOUNDRY_RG" -n "$FOUNDRY_ACCOUNT" --query properties.endpoint -o tsv)
KEYVAULT_URI="https://${WS_KEYVAULT}.vault.azure.net/"
export ORCHESTRATOR_IMAGE WS_CLIENT_ID FOUNDRY_ENDPOINT KEYVAULT_URI

render() {
  envsubst '${WS_NAMESPACE} ${WS_IMAGE} ${KATA_POOL_NAME} ${WS_WARM_POOL_REPLICAS} ${ORCHESTRATOR_IMAGE} ${WS_CLIENT_ID} ${FOUNDRY_ENDPOINT} ${FOUNDRY_DEPLOYMENT} ${KEYVAULT_URI} ${GITHUB_REPO} ${STORAGE_ACCOUNT} ${STORAGE_CONTAINER}' < "$1"
}
render_portal() {
  if [[ -n "$WS_ORCHESTRATOR_IMAGE" ]]; then render "$K8S/20-portal.yaml" | grep -v 'app-code-configmap'
  else render "$K8S/20-portal.yaml"; fi
}
if [[ "${1:-}" == "--render" ]]; then
  render "$K8S/10-aio-workspace.yaml"; echo "---"; render_portal
  exit 0
fi

require_platform

log "Namespace $WS_NAMESPACE and per-namespace AIO API key"
kubectl create namespace "$WS_NAMESPACE" --dry-run=client -o yaml | kubectl apply -f - >/dev/null
if ! kubectl -n "$WS_NAMESPACE" get secret aio-api-key >/dev/null 2>&1; then
  kubectl -n "$WS_NAMESPACE" create secret generic aio-api-key --from-literal=key="$(openssl rand -hex 24)" >/dev/null
  echo "created secret aio-api-key"
fi

log "AIO SandboxTemplate (image: $WS_IMAGE), warm pool ($WS_WARM_POOL_REPLICAS), image pre-pull, snapshot policy"
render "$K8S/10-aio-workspace.yaml" | kubectl apply -f -

log "Orchestrator portal (image: $ORCHESTRATOR_IMAGE, model $FOUNDRY_DEPLOYMENT, repo $GITHUB_REPO)"
# The Azure Linux base image ships only ca-certificates-base (Microsoft roots); GitHub needs Sectigo roots.
# Mount Mozilla's CA bundle (verified against the published SHA-256) for outbound TLS from the orchestrator.
CA_TMP=$(mktemp -d)
curl -fsSL https://curl.se/ca/cacert.pem > "$CA_TMP/cacert.pem"
curl -fsSL https://curl.se/ca/cacert.pem.sha256 > "$CA_TMP/cacert.pem.sha256"
(cd "$CA_TMP" && sha256sum -c cacert.pem.sha256 >/dev/null) || { echo "CA bundle checksum mismatch"; exit 1; }
(cd "$CA_TMP" && kubectl -n "$WS_NAMESPACE" create configmap ca-bundle --from-file=cacert.pem=cacert.pem \
  --dry-run=client -o yaml) | kubectl apply -f -
rm -rf "$CA_TMP"
if [[ -z "$WS_ORCHESTRATOR_IMAGE" ]]; then
  (cd "$APP" && kubectl -n "$WS_NAMESPACE" create configmap workspaces-portal-app \
    --from-file=server.py=server.py --from-file=index.html=index.html --dry-run=client -o yaml) | kubectl apply -f -
fi
render_portal | kubectl apply -f -
kubectl -n "$WS_NAMESPACE" rollout restart deployment/workspaces-portal >/dev/null
kubectl -n "$WS_NAMESPACE" rollout status deployment/workspaces-portal --timeout=5m

log "Waiting for image pre-pull and the warm pool"
kubectl -n "$WS_NAMESPACE" rollout status daemonset/aio-prepull --timeout=15m
kubectl -n "$WS_NAMESPACE" wait --for=jsonpath='{.status.readyReplicas}'="$WS_WARM_POOL_REPLICAS" \
  sandboxwarmpool/aio-pool --timeout=10m || warn "warm pool not ready yet - check ./scripts/agent-workspaces/status.sh"

log "Deployed. Portal: ./scripts/agent-workspaces/run.sh (http://localhost:$WS_PORTAL_LOCAL_PORT)"
