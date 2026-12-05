#!/usr/bin/env bash
# Solution 1 - Kata Sandbox Studio: opens the portal on http://localhost:$PORTAL_LOCAL_PORT (kubectl port-forward).
# The portal is ClusterIP only (no authentication of its own) - never expose it publicly.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=../config.sh
source "$SCRIPT_DIR/../config.sh"
aks_credentials
kubectl -n "$DEMO_NAMESPACE" get svc sandbox-portal >/dev/null 2>&1 || {
  echo "Solution 1 is not deployed - run ./scripts/sandbox-studio/create.sh"; exit 1; }

echo "Kata Sandbox Studio: http://localhost:$PORTAL_LOCAL_PORT  (Ctrl+C to stop)"
# reconnect automatically when the portal pod is replaced (e.g. after deploy.sh)
trap 'exit 0' INT TERM
while true; do
  kubectl -n "$DEMO_NAMESPACE" port-forward svc/sandbox-portal "$PORTAL_LOCAL_PORT:80" || true
  echo "port-forward dropped - reconnecting in 2s..."; sleep 2
done
