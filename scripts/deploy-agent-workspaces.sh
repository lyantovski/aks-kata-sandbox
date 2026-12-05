#!/usr/bin/env bash
# Deploys the Agent Workspaces solution (namespace, AIO SandboxTemplate + warm pool, pre-pull, orchestrator portal).
# Requires: create-env.sh, install-pod-snapshot.sh, install-agent-workspaces.sh. Then run set-github-token.sh once.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
# shellcheck source=config.sh
source "$SCRIPT_DIR/config.sh"
log() { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }

resolve_keyvault
WS_CLIENT_ID=$(az identity show -g "$RG" -n "$WS_IDENTITY" --query clientId -o tsv)
FOUNDRY_ENDPOINT=$(az cognitiveservices account show -g "$FOUNDRY_RG" -n "$FOUNDRY_ACCOUNT" --query properties.endpoint -o tsv)
KEYVAULT_URI="https://${WS_KEYVAULT}.vault.azure.net/"
export WS_CLIENT_ID FOUNDRY_ENDPOINT KEYVAULT_URI
render() {
  envsubst '${WS_NAMESPACE} ${WS_IMAGE} ${KATA_POOL_NAME} ${WS_WARM_POOL_REPLICAS} ${WORKLOAD_IMAGE} ${WS_CLIENT_ID} ${FOUNDRY_ENDPOINT} ${FOUNDRY_DEPLOYMENT} ${KEYVAULT_URI} ${GITHUB_REPO}' < "$1"
}
az aks get-credentials -g "$RG" -n "$CLUSTER_NAME" --overwrite-existing -o none

log "Namespace $WS_NAMESPACE and per-namespace AIO API key"
kubectl create namespace "$WS_NAMESPACE" --dry-run=client -o yaml | kubectl apply -f - >/dev/null
if ! kubectl -n "$WS_NAMESPACE" get secret aio-api-key >/dev/null 2>&1; then
  kubectl -n "$WS_NAMESPACE" create secret generic aio-api-key --from-literal=key="$(openssl rand -hex 24)" >/dev/null
  echo "created secret aio-api-key"
fi

log "AIO SandboxTemplate, warm pool ($WS_WARM_POOL_REPLICAS), image pre-pull, snapshot policy"
render "$ROOT_DIR/k8s/workspaces/10-aio-workspace.yaml" | kubectl apply -f -

log "Orchestrator portal (Workload Identity, model $FOUNDRY_DEPLOYMENT, repo $GITHUB_REPO)"
# The Azure Linux base image ships only ca-certificates-base (Microsoft roots); GitHub needs Sectigo roots.
# Mount Mozilla's CA bundle (verified against the published SHA-256) for outbound TLS from the orchestrator.
CA_TMP=$(mktemp -d)
curl -fsSL https://curl.se/ca/cacert.pem > "$CA_TMP/cacert.pem"
curl -fsSL https://curl.se/ca/cacert.pem.sha256 > "$CA_TMP/cacert.pem.sha256"
(cd "$CA_TMP" && sha256sum -c cacert.pem.sha256 >/dev/null) || { echo "CA bundle checksum mismatch"; exit 1; }
kubectl -n "$WS_NAMESPACE" create configmap ca-bundle --from-file=cacert.pem="$(cd "$CA_TMP" && pwd -W 2>/dev/null || pwd)/cacert.pem" \
  --dry-run=client -o yaml | kubectl apply -f -
rm -rf "$CA_TMP"
(cd "$ROOT_DIR" && kubectl -n "$WS_NAMESPACE" create configmap workspaces-portal-app \
  --from-file=server.py=workspaces/server.py --from-file=index.html=workspaces/index.html \
  --dry-run=client -o yaml) | kubectl apply -f -
render "$ROOT_DIR/k8s/workspaces/20-portal.yaml" | kubectl apply -f -
kubectl -n "$WS_NAMESPACE" rollout restart deployment/workspaces-portal >/dev/null
kubectl -n "$WS_NAMESPACE" rollout status deployment/workspaces-portal --timeout=5m

log "Waiting for image pre-pull and the warm pool"
kubectl -n "$WS_NAMESPACE" rollout status daemonset/aio-prepull --timeout=15m
kubectl -n "$WS_NAMESPACE" wait --for=jsonpath='{.status.readyReplicas}'="$WS_WARM_POOL_REPLICAS" \
  sandboxwarmpool/aio-pool --timeout=10m || echo "warm pool not ready yet - check the portal"

log "Done. Store the GitHub token once: ./scripts/set-github-token.sh   Portal: ./scripts/workspaces-portal.sh (http://localhost:$WS_PORTAL_LOCAL_PORT)"
