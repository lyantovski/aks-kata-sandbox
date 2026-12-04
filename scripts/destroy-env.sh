#!/usr/bin/env bash
# Deletes the entire environment (resource group and everything in it).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=config.sh
source "$SCRIPT_DIR/config.sh"

read -r -p "Delete resource group '$RG' and all resources? [y/N] " ans
[[ "$ans" =~ ^[Yy]$ ]] || exit 0
az group delete --name "$RG" --yes --no-wait
echo "Deletion of $RG started."
