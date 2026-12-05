#!/usr/bin/env bash
# Solution 1 - Kata Sandbox Studio: builds the container images from apps/sandbox-studio/*/Dockerfile.
#   default        az acr build into $ACR_NAME (created if missing, AcrPull granted to the cluster)
#   --local        docker build only (no registry, nothing pushed) - e.g. to test the Dockerfiles
#   --deploy       redeploy with the new images afterwards (portal + sessions)
# Note: switching the session image changes container identity - snapshots taken with the previous image
# (or with the default inline mode) can no longer be restored. Run ./reset.sh first if in doubt.
# Usage: build-images.sh [--local] [--deploy]
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=../config.sh
source "$SCRIPT_DIR/../config.sh"
APP="$REPO_ROOT/apps/sandbox-studio"
DEPLOY=0
for a in "$@"; do
  case "$a" in
    --local) export BUILD_LOCAL=1 ;;
    --deploy) DEPLOY=1 ;;
    *) echo "unknown option $a"; exit 1 ;;
  esac
done

[[ "${BUILD_LOCAL:-0}" == "1" ]] || ensure_acr
log "Building portal and session images"
PORTAL=$(build_image "$APP/portal" sandbox-studio/portal)
SESSION=$(build_image "$APP/session" sandbox-studio/session)
echo "  portal : $PORTAL"
echo "  session: $SESSION"

if [[ "${BUILD_LOCAL:-0}" == "1" ]]; then
  echo "Local build only. Try the session: docker run --rm -p 8080:8080 -e INIT_SECONDS=3 $SESSION"
elif (( DEPLOY )); then
  STUDIO_PORTAL_IMAGE="$PORTAL" STUDIO_SESSION_IMAGE="$SESSION" "$SCRIPT_DIR/deploy.sh"
else
  echo "Deploy with:"
  echo "  STUDIO_PORTAL_IMAGE=$PORTAL STUDIO_SESSION_IMAGE=$SESSION ./scripts/sandbox-studio/deploy.sh"
fi
