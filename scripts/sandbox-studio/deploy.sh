#!/usr/bin/env bash
# Solution 1 - Kata Sandbox Studio: (re)deploys everything in the cluster. Idempotent; run it after code changes.
#   snapshot storage config + policy, restore RBAC, code-interpreter SandboxTemplate + warm pool, portal.
# Requires the platform: ./scripts/platform/create.sh (cluster, Kata v2, Agent Sandbox, Pod snapshot).
#
# Image modes (see apps/sandbox-studio/*/Dockerfile and ./build-images.sh):
#   default                 stock Python image (WORKLOAD_IMAGE); portal code from a ConfigMap,
#                           session agent inlined into the SandboxTemplate (python3 -c)
#   STUDIO_PORTAL_IMAGE=..  portal runs the built image (no code ConfigMap)
#   STUDIO_SESSION_IMAGE=.. sessions run /app/session_agent.py from the built image
# Changing the session image/command changes container identity: snapshots taken before can't be restored.
#
# Usage: deploy.sh [--render]   (--render prints the manifests instead of applying them)
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=../config.sh
source "$SCRIPT_DIR/../config.sh"
K8S="$REPO_ROOT/k8s/sandbox-studio"
APP="$REPO_ROOT/apps/sandbox-studio"

PORTAL_IMAGE="${STUDIO_PORTAL_IMAGE:-$WORKLOAD_IMAGE}"
SESSION_IMAGE="${STUDIO_SESSION_IMAGE:-$WORKLOAD_IMAGE}"
export PORTAL_IMAGE SESSION_IMAGE

render() {
  envsubst '${DEMO_NAMESPACE} ${STORAGE_ACCOUNT} ${STORAGE_CONTAINER} ${PORTAL_IMAGE} ${SESSION_IMAGE} ${KATA_POOL_NAME} ${WARM_POOL_REPLICAS}' < "$1"
}

# Container command for the session: inline python (default) or the file baked into the built image.
session_command() {
  if [[ -n "$STUDIO_SESSION_IMAGE" ]]; then
    echo '          command: ["python3", "-u", "/app/session_agent.py"]'
  else
    echo '          command: ["python3", "-u", "-c"]'
    echo '          args:'
    echo '            - |'
    # skip the module docstring (documentation only), indent for the YAML literal block
    awk 'd < 2 { d += gsub(/"""/, "&"); next } { if (length($0)) print "              " $0; else print "" }' \
      "$APP/session/session_agent.py"
  fi
}
render_template() {
  # ENVIRON (not awk -v) so backslash escapes in the python code are kept verbatim
  render "$K8S/30-code-interpreter-template.yaml" | SESSION_CMD="$(session_command)" awk \
    '/# SESSION_COMMAND/ { print ENVIRON["SESSION_CMD"]; next } { print }'
}
render_portal() {
  if [[ -n "$STUDIO_PORTAL_IMAGE" ]]; then render "$K8S/40-portal.yaml" | grep -v 'app-code-configmap'
  else render "$K8S/40-portal.yaml"; fi
}

resolve_storage_account
if [[ "${1:-}" == "--render" ]]; then
  for f in 10-snapshot-storage-policy.yaml 20-restore-rbac.yaml; do render "$K8S/$f"; echo "---"; done
  render_template; echo "---"; render_portal
  exit 0
fi

require_platform

log "Snapshot storage config, namespace $DEMO_NAMESPACE and snapshot policy"
render "$K8S/10-snapshot-storage-policy.yaml" | kubectl apply -f -
kubectl -n "$DEMO_NAMESPACE" wait --for=condition=Ready podsnapshotpolicy/code-interpreter-policy --timeout=5m

log "Authorizing the Agent Sandbox controller to restore snapshots in $DEMO_NAMESPACE"
render "$K8S/20-restore-rbac.yaml" | kubectl apply -f -

log "code-interpreter SandboxTemplate (image: $SESSION_IMAGE) and warm pool ($WARM_POOL_REPLICAS)"
render_template | kubectl apply -f -

log "Sandbox portal (image: $PORTAL_IMAGE)"
if [[ -z "$STUDIO_PORTAL_IMAGE" ]]; then
  # relative paths so a native Windows kubectl works from Git Bash too
  (cd "$APP/portal" && kubectl -n "$DEMO_NAMESPACE" create configmap sandbox-portal-app \
    --from-file=server.py=server.py --from-file=index.html=index.html --dry-run=client -o yaml) | kubectl apply -f -
fi
render_portal | kubectl apply -f -
kubectl -n "$DEMO_NAMESPACE" rollout restart deployment/sandbox-portal >/dev/null
kubectl -n "$DEMO_NAMESPACE" rollout status deployment/sandbox-portal --timeout=5m

log "Waiting for the warm pool"
kubectl -n "$DEMO_NAMESPACE" wait --for=jsonpath='{.status.readyReplicas}'="$WARM_POOL_REPLICAS" \
  sandboxwarmpool/code-interpreter-pool --timeout=10m || warn "Warm pool not fully ready yet - check ./scripts/sandbox-studio/status.sh"

log "Deployed. Open the portal: ./scripts/sandbox-studio/run.sh  (http://localhost:$PORTAL_LOCAL_PORT)"
