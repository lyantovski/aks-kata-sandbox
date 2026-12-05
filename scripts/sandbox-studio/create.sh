#!/usr/bin/env bash
# Solution 1 - Kata Sandbox Studio: first-time setup. Checks the platform, deploys the solution and prints how to open it.
# Solution 1 needs no Azure resources of its own: it uses the platform's Pod snapshot storage.
# Usage: create.sh        (re-run ./deploy.sh after code changes; ./delete.sh removes the solution)
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=../config.sh
source "$SCRIPT_DIR/../config.sh"

log "Checking the platform (cluster, Kata v2, Agent Sandbox, Pod snapshot)"
require_platform
kubectl get runtimeclass kata-vm-isolation-v2 >/dev/null

"$SCRIPT_DIR/deploy.sh"

log "Kata Sandbox Studio is ready"
echo "  open the portal : ./scripts/sandbox-studio/run.sh     (http://localhost:$PORTAL_LOCAL_PORT)"
echo "  status          : ./scripts/sandbox-studio/status.sh"
echo "  clean sessions  : ./scripts/sandbox-studio/reset.sh"
echo "  remove          : ./scripts/sandbox-studio/delete.sh"
