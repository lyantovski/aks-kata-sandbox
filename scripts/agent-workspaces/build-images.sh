#!/usr/bin/env bash
# Solution 2 - Agent Workspaces: builds the container images from apps/agent-workspaces/*/Dockerfile.
#   default        orchestrator image, az acr build into $ACR_NAME (created if missing, AcrPull granted to the cluster)
#   --with-aio     also the AIO workspace image (thin layer over the ~3.4 GB upstream image)
#   --local        docker build only (no registry, nothing pushed) - e.g. to test the Dockerfiles
#   --deploy       redeploy with the new images afterwards
# Usage: build-images.sh [--with-aio] [--local] [--deploy]
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=../config.sh
source "$SCRIPT_DIR/../config.sh"
APP="$REPO_ROOT/apps/agent-workspaces"
DEPLOY=0; AIO=0
for a in "$@"; do
  case "$a" in
    --local) export BUILD_LOCAL=1 ;;
    --deploy) DEPLOY=1 ;;
    --with-aio) AIO=1 ;;
    *) echo "unknown option $a"; exit 1 ;;
  esac
done

[[ "${BUILD_LOCAL:-0}" == "1" ]] || ensure_acr
log "Building the orchestrator image"
ORCH=$(build_image "$APP/orchestrator" agent-workspaces/orchestrator)
echo "  orchestrator : $ORCH"
AIO_IMAGE="$WS_IMAGE"
if (( AIO )); then
  log "Building the AIO workspace image (large base image - takes a few minutes)"
  AIO_IMAGE=$(build_image "$APP/aio-workspace" agent-workspaces/aio-workspace)
  echo "  aio-workspace: $AIO_IMAGE"
fi

if [[ "${BUILD_LOCAL:-0}" == "1" ]]; then
  echo "Local build only (nothing pushed)."
elif (( DEPLOY )); then
  WS_ORCHESTRATOR_IMAGE="$ORCH" WS_IMAGE="$AIO_IMAGE" "$SCRIPT_DIR/deploy.sh"
else
  echo "Deploy with:"
  echo "  WS_ORCHESTRATOR_IMAGE=$ORCH WS_IMAGE=$AIO_IMAGE ./scripts/agent-workspaces/deploy.sh"
fi
