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

: "${TAGS:=environment=dev project=aks-kata-sandbox owner=lyantovski managed-by=azcli}"

# Prevent Git Bash on Windows from rewriting /subscriptions/... resource IDs
export MSYS_NO_PATHCONV=1

export LOCATION RG VNET SUBNET VNET_V4 SUBNET_V4 IDENTITY_NAME CLUSTER_NAME \
  POD_CIDR_V4 SVC_CIDR_V4 DNS_IP_V4 SYSTEM_POOL_NAME SYSTEM_VM_SIZE SYSTEM_NODE_COUNT \
  KATA_POOL_NAME KATA_VM_SIZE KATA_NODE_COUNT AGENT_SANDBOX_EXT_NAME TAGS
