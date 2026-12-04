#!/usr/bin/env bash
# Opens the sandbox portal on http://localhost:$PORTAL_LOCAL_PORT through kubectl port-forward.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=config.sh
source "$SCRIPT_DIR/config.sh"

echo "Sandbox portal: http://localhost:$PORTAL_LOCAL_PORT  (Ctrl+C to stop)"
kubectl -n "$DEMO_NAMESPACE" port-forward svc/sandbox-portal "$PORTAL_LOCAL_PORT:80"
