#!/usr/bin/env bash
# Solution 2 - Agent Workspaces: opens the portal on http://localhost:$WS_PORTAL_LOCAL_PORT (kubectl port-forward).
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=../config.sh
source "$SCRIPT_DIR/../config.sh"
echo "Agent Workspaces portal: http://localhost:$WS_PORTAL_LOCAL_PORT  (Ctrl+C to stop)"
# kubectl port-forward can drop when long-lived websockets (VNC / VS Code) close abruptly - reconnect automatically.
trap 'exit 0' INT TERM
while true; do
  kubectl -n "$WS_NAMESPACE" port-forward svc/workspaces-portal "$WS_PORTAL_LOCAL_PORT:80" || true
  echo "port-forward dropped - reconnecting in 2s..."; sleep 2
done
