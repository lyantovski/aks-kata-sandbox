#!/usr/bin/env bash
# Shared configuration and helpers for all scripts. Override any value by exporting it before running a script.
#
# Layout:
#   scripts/platform/          AKS + Kata v2 + Agent Sandbox + Pod snapshot (shared)   create | install-pod-snapshot | verify | status | delete
#   scripts/sandbox-studio/    Solution 1 (code-interpreter, warm pool, snapshot/restore) create | deploy | run | status | reset | delete | build-images
#   scripts/agent-workspaces/  Solution 2 (browser & coding agents in AIO Sandbox)      create | install-azure | deploy | set-github-token | run | status | reset | delete | build-images

# Kata VM Isolation v2 (preview) regions:
# westcentralus, eastasia, uksouth, centralus, australiaeast, brazilsouth, canadacentral,
# centralindia, eastus2, francecentral, germanywestcentral, japaneast
: "${LOCATION:=westcentralus}"
: "${RG:=rg-sandbox-kata}"

: "${VNET:=kata-vnet}"
: "${SUBNET:=kata-snet-aks}"
: "${VNET_V4:=172.16.0.0/16}"
: "${SUBNET_V4:=172.16.1.0/24}"

: "${IDENTITY_NAME:=kata-sandbox-aks-mi}"

: "${CLUSTER_NAME:=sandbox-kata-aks-v2}"
: "${POD_CIDR_V4:=10.244.0.0/16}"
: "${SVC_CIDR_V4:=10.0.0.0/16}"
: "${DNS_IP_V4:=10.0.0.10}"

: "${SYSTEM_POOL_NAME:=system}"
: "${SYSTEM_VM_SIZE:=standard_d4ads_v6}"
: "${SYSTEM_NODE_COUNT:=2}"

: "${KATA_POOL_NAME:=katapool}"
: "${KATA_VM_SIZE:=Standard_D4as_v6}"
: "${KATA_NODE_COUNT:=2}"

: "${AGENT_SANDBOX_EXT_NAME:=agent-sandbox}"

# Pod snapshot extension (Blob storage + broker workload identity)
: "${POD_SNAPSHOT_EXT_NAME:=pod-snapshot}"
: "${STORAGE_ACCOUNT:=}"               # default derived from subscription id in install-pod-snapshot.sh
: "${STORAGE_CONTAINER:=pod-snapshots}"
: "${PE_SUBNET:=kata-snet-pe}"
: "${PE_SUBNET_V4:=172.16.2.0/24}"
: "${BROKER_IDENTITY:=pod-snapshot-broker-demo}"

# Demo (web portal + code-interpreter sessions)
: "${DEMO_NAMESPACE:=sandbox-demo}"
: "${WORKLOAD_IMAGE:=mcr.microsoft.com/azurelinux/base/python:3.12.16-2-azl3.0.20261128-amd64@sha256:be45ee4623e8b4fda12aeca78f1013e6421fede433c94201ceb399735a34c23f}"
: "${WARM_POOL_REPLICAS:=2}"
: "${PORTAL_LOCAL_PORT:=8080}"

# Agent workspaces (second solution: AIO sandbox for browser / coding agents)
: "${WS_NAMESPACE:=agent-workspaces}"
: "${WS_IMAGE:=ghcr.io/agent-infra/sandbox:1.11.0@sha256:6328d7fd2f0ff0b4c147c3d05b3df1ce331f4a482eb6e550ecd64ed1fcf906e7}"
: "${WS_IDENTITY:=workspaces-orchestrator-mi}"
: "${WS_KEYVAULT:=}"                    # default derived from subscription id
: "${WS_WARM_POOL_REPLICAS:=1}"
: "${WS_PORTAL_LOCAL_PORT:=8081}"
: "${FOUNDRY_ACCOUNT:=ly-foundry}"
: "${FOUNDRY_RG:=ly-swedencentral-rg}"
: "${FOUNDRY_DEPLOYMENT:=kata-gpt-4-1}"
: "${GITHUB_REPO:=lyantovski/aks-store-demo}"

# Container images built from the Dockerfiles in apps/ (scripts/*/build-images.sh -> ACR).
# Empty = default "no registry" mode: stock Python image (WORKLOAD_IMAGE) + code mounted from ConfigMaps.
: "${ACR_NAME:=}"                      # default derived from subscription id (acrkata<sub>)
: "${STUDIO_PORTAL_IMAGE:=}"           # e.g. <acr>.azurecr.io/sandbox-studio/portal:<tag>
: "${STUDIO_SESSION_IMAGE:=}"          # e.g. <acr>.azurecr.io/sandbox-studio/session:<tag>
: "${WS_ORCHESTRATOR_IMAGE:=}"         # e.g. <acr>.azurecr.io/agent-workspaces/orchestrator:<tag>

: "${TAGS:=environment=dev project=aks-kata-sandbox owner=lyantovski managed-by=azcli}"

# Prevent Git Bash on Windows from rewriting /subscriptions/... resource IDs
export MSYS_NO_PATHCONV=1

# Globally unique default storage account name, derived from the subscription id.
resolve_storage_account() {
  if [[ -z "$STORAGE_ACCOUNT" ]]; then
    local sub
    sub=$(az account show --query id -o tsv)
    STORAGE_ACCOUNT="stkatasnap${sub//-/}"
    STORAGE_ACCOUNT="${STORAGE_ACCOUNT:0:24}"
  fi
  export STORAGE_ACCOUNT
}

export LOCATION RG VNET SUBNET VNET_V4 SUBNET_V4 IDENTITY_NAME CLUSTER_NAME \
  POD_CIDR_V4 SVC_CIDR_V4 DNS_IP_V4 SYSTEM_POOL_NAME SYSTEM_VM_SIZE SYSTEM_NODE_COUNT \
  KATA_POOL_NAME KATA_VM_SIZE KATA_NODE_COUNT AGENT_SANDBOX_EXT_NAME TAGS \
  POD_SNAPSHOT_EXT_NAME STORAGE_ACCOUNT STORAGE_CONTAINER PE_SUBNET PE_SUBNET_V4 BROKER_IDENTITY \
  DEMO_NAMESPACE WORKLOAD_IMAGE WARM_POOL_REPLICAS PORTAL_LOCAL_PORT \
  WS_NAMESPACE WS_IMAGE WS_IDENTITY WS_KEYVAULT WS_WARM_POOL_REPLICAS WS_PORTAL_LOCAL_PORT \
  FOUNDRY_ACCOUNT FOUNDRY_RG FOUNDRY_DEPLOYMENT GITHUB_REPO \
  ACR_NAME STUDIO_PORTAL_IMAGE STUDIO_SESSION_IMAGE WS_ORCHESTRATOR_IMAGE

# ---------- shared helpers ----------
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
log() { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
warn() { printf '\033[1;33m%s\033[0m\n' "$*"; }

# confirm "question" [args...] - skipped when -y/--yes is among the args
confirm() {
  local q="$1"; shift
  for a in "$@"; do [[ "$a" == "-y" || "$a" == "--yes" ]] && return 0; done
  read -r -p "$q [y/N] " ans
  [[ "$ans" =~ ^[Yy]$ ]] || { echo "aborted"; exit 1; }
}

aks_credentials() { az aks get-credentials -g "$RG" -n "$CLUSTER_NAME" --overwrite-existing -o none; }

# fails with a hint when the platform (cluster + Pod snapshot extension) is missing
require_platform() {
  az aks show -g "$RG" -n "$CLUSTER_NAME" -o none 2>/dev/null || {
    echo "Cluster $CLUSTER_NAME not found - run ./scripts/platform/create.sh first"; exit 1; }
  aks_credentials
  kubectl get crd podsnapshotpolicies.podsnapshot.aks.azure.com >/dev/null 2>&1 || {
    echo "Pod snapshot extension missing - run ./scripts/platform/install-pod-snapshot.sh"; exit 1; }
}

resolve_acr() {
  if [[ -z "$ACR_NAME" ]]; then
    local sub
    sub=$(az account show --query id -o tsv)
    ACR_NAME="acrkata${sub//-/}"
    ACR_NAME="${ACR_NAME:0:24}"
  fi
  export ACR_NAME
}

# Creates the registry if needed and lets the cluster's kubelet identity pull from it (AcrPull).
ensure_acr() {
  resolve_acr
  if ! az acr show -n "$ACR_NAME" -o none 2>/dev/null; then
    log "Creating Azure Container Registry $ACR_NAME (Basic, admin user disabled)"
    az acr create -g "$RG" -n "$ACR_NAME" -l "$LOCATION" --sku Basic --admin-enabled false --tags $TAGS -o none
  fi
  local acr_id kubelet
  acr_id=$(az acr show -n "$ACR_NAME" --query id -o tsv)
  kubelet=$(az aks show -g "$RG" -n "$CLUSTER_NAME" --query identityProfile.kubeletidentity.objectId -o tsv)
  if [[ -z "$(az role assignment list --scope "$acr_id" --assignee "$kubelet" --role AcrPull --query '[].id' -o tsv)" ]]; then
    log "Granting AcrPull on $ACR_NAME to the cluster kubelet identity"
    az role assignment create --assignee-object-id "$kubelet" --assignee-principal-type ServicePrincipal \
      --role AcrPull --scope "$acr_id" -o none
  fi
}

# build_image <context dir> <repository>  -> prints the full image reference
#   default: az acr build (cloud build, no local Docker needed); BUILD_LOCAL=1: docker build only (no push)
build_image() {
  local ctx="$1" repo="$2" tag
  tag="${IMAGE_TAG:-$(git -C "$REPO_ROOT" rev-parse --short HEAD 2>/dev/null || date +%Y%m%d%H%M)}"
  if [[ "${BUILD_LOCAL:-0}" == "1" ]]; then
    (cd "$ctx" && docker build -q -t "$repo:$tag" . >&2)
    echo "$repo:$tag"
  else
    (cd "$ctx" && az acr build -r "$ACR_NAME" -t "$repo:$tag" --platform linux/amd64 . -o none >&2)
    echo "${ACR_NAME}.azurecr.io/$repo:$tag"
  fi
}

resolve_keyvault() {
  if [[ -z "$WS_KEYVAULT" ]]; then
    local sub
    sub=$(az account show --query id -o tsv)
    WS_KEYVAULT="kv-ws-${sub//-/}"
    WS_KEYVAULT="${WS_KEYVAULT:0:24}"
  fi
  export WS_KEYVAULT
}
