#!/usr/bin/env bash
# Shared configuration. Override any value by exporting it before running the scripts.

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
  FOUNDRY_ACCOUNT FOUNDRY_RG FOUNDRY_DEPLOYMENT GITHUB_REPO

resolve_keyvault() {
  if [[ -z "$WS_KEYVAULT" ]]; then
    local sub
    sub=$(az account show --query id -o tsv)
    WS_KEYVAULT="kv-ws-${sub//-/}"
    WS_KEYVAULT="${WS_KEYVAULT:0:24}"
  fi
  export WS_KEYVAULT
}
