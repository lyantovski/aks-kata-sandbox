#!/usr/bin/env bash
# Platform (shared by both solutions), ~25 min, idempotent:
#   resource group, VNet, cluster identity, AKS with a Kata VM Isolation v2 (preview) node pool,
#   Agent Sandbox cluster extension, then Pod snapshot extension (install-pod-snapshot.sh: Blob storage,
#   Private Endpoint subnet kata-snet-pe, broker identity). SKIP_POD_SNAPSHOT=1 skips the last part.
#
# Docs:
#   https://learn.microsoft.com/azure/aks/use-pod-sandboxing?pivots=kata-vm-isolation-v2-preview
#   https://learn.microsoft.com/azure/aks/agent-sandbox-cluster-extension?pivots=sandbox-kata
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=../config.sh
source "$SCRIPT_DIR/../config.sh"

# ---------- Prerequisites ----------
log "Registering KataVMIsolationV2Preview feature (if needed)"
state=$(az feature show --namespace Microsoft.ContainerService --name KataVMIsolationV2Preview --query properties.state -o tsv)
if [[ "$state" != "Registered" ]]; then
  az feature register --namespace Microsoft.ContainerService --name KataVMIsolationV2Preview -o none
  until [[ "$(az feature show --namespace Microsoft.ContainerService --name KataVMIsolationV2Preview --query properties.state -o tsv)" == "Registered" ]]; do
    echo "  waiting for feature registration..."; sleep 30
  done
  az provider register --namespace Microsoft.ContainerService --wait
fi

log "Ensuring CLI extensions (aks-preview, k8s-extension)"
az extension add --name aks-preview --upgrade --only-show-errors
az extension add --name k8s-extension --upgrade --only-show-errors

SUBSCRIPTION_ID=$(az account show --query id -o tsv)
echo "Subscription: $SUBSCRIPTION_ID"

# ---------- Resource group & network ----------
log "Creating resource group $RG in $LOCATION"
az group create --name "$RG" --location "$LOCATION" --tags $TAGS -o none

log "Creating VNet $VNET and subnet $SUBNET"
az network vnet create -g "$RG" -n "$VNET" --address-prefixes "$VNET_V4" --tags $TAGS -o none
az network vnet subnet create -g "$RG" --vnet-name "$VNET" -n "$SUBNET" --address-prefixes "$SUBNET_V4" -o none
SUBNET_ID=$(az network vnet subnet show -g "$RG" --vnet-name "$VNET" -n "$SUBNET" --query id -o tsv)
VNET_ID=$(az network vnet show -g "$RG" -n "$VNET" --query id -o tsv)

# ---------- Managed identity ----------
log "Creating user-assigned managed identity $IDENTITY_NAME"
az identity create -g "$RG" -n "$IDENTITY_NAME" -l "$LOCATION" --tags $TAGS -o none
IDENTITY_ID=$(az identity show -g "$RG" -n "$IDENTITY_NAME" --query id -o tsv)
IDENTITY_PRINCIPAL_ID=$(az identity show -g "$RG" -n "$IDENTITY_NAME" --query principalId -o tsv)

log "Assigning Network Contributor on VNet to the identity"
if [[ -z "$(az role assignment list --scope "$VNET_ID" --assignee "$IDENTITY_PRINCIPAL_ID" --role "Network Contributor" --query '[].id' -o tsv)" ]]; then
  for i in {1..10}; do
    az role assignment create --scope "$VNET_ID" --role "Network Contributor" \
      --assignee-object-id "$IDENTITY_PRINCIPAL_ID" --assignee-principal-type ServicePrincipal -o none && break
    echo "  identity not yet replicated, retrying ($i)..."; sleep 15
  done
fi

# ---------- AKS cluster ----------
if az aks show -g "$RG" -n "$CLUSTER_NAME" -o none 2>/dev/null; then
  log "AKS cluster $CLUSTER_NAME already exists - skipping create"
else
  log "Creating AKS cluster $CLUSTER_NAME (this takes ~10 minutes)"
  az aks create \
    --resource-group "$RG" \
    --name "$CLUSTER_NAME" \
    --location "$LOCATION" \
    --vnet-subnet-id "$SUBNET_ID" \
    --assign-identity "$IDENTITY_ID" \
    --network-plugin azure \
    --network-plugin-mode overlay \
    --os-sku AzureLinux \
    --node-vm-size "$SYSTEM_VM_SIZE" \
    --enable-managed-identity \
    --nodepool-name "$SYSTEM_POOL_NAME" \
    --pod-cidrs "$POD_CIDR_V4" \
    --service-cidrs "$SVC_CIDR_V4" \
    --dns-service-ip "$DNS_IP_V4" \
    --node-count "$SYSTEM_NODE_COUNT" \
    --enable-workload-identity \
    --enable-oidc-issuer \
    --generate-ssh-keys \
    --tags $TAGS \
    -o none
fi

log "Tainting system pool with CriticalAddonsOnly=true:NoSchedule"
az aks nodepool update -g "$RG" --cluster-name "$CLUSTER_NAME" -n "$SYSTEM_POOL_NAME" \
  --node-taints CriticalAddonsOnly=true:NoSchedule -o none

# ---------- Kata v2 node pool ----------
if az aks nodepool show -g "$RG" --cluster-name "$CLUSTER_NAME" -n "$KATA_POOL_NAME" -o none 2>/dev/null; then
  log "Node pool $KATA_POOL_NAME already exists - skipping"
else
  log "Adding Kata VM Isolation node pool $KATA_POOL_NAME"
  az aks nodepool add \
    --resource-group "$RG" \
    --cluster-name "$CLUSTER_NAME" \
    --name "$KATA_POOL_NAME" \
    --node-count "$KATA_NODE_COUNT" \
    --node-vm-size "$KATA_VM_SIZE" \
    --os-sku AzureLinux \
    --workload-runtime KataVmIsolation \
    --tags $TAGS \
    -o none
fi

# Reconcile so the kata-vm-isolation-v2 label/config is applied to the Kata nodes
# (nodes get re-provisioned). See "Reconcile cluster configuration" in the pod-sandboxing docs.
log "Reconciling cluster (az aks update) to apply kata-vm-isolation-v2 to node pool"
az aks update -g "$RG" -n "$CLUSTER_NAME" --yes -o none

az aks get-credentials -g "$RG" -n "$CLUSTER_NAME" --overwrite-existing -o none
v2_nodes=$(kubectl get nodes -l "kubernetes.azure.com/agentpool=$KATA_POOL_NAME,kubernetes.azure.com/kata-vm-isolation-v2=true" -o name | wc -l)
if (( v2_nodes == 0 )); then
  log "Kata v2 node label missing - running node-image upgrade on $KATA_POOL_NAME"
  az aks nodepool upgrade -g "$RG" --cluster-name "$CLUSTER_NAME" -n "$KATA_POOL_NAME" --node-image-only --yes -o none
fi

az aks nodepool show -g "$RG" --cluster-name "$CLUSTER_NAME" -n "$KATA_POOL_NAME" \
  --query "{workloadRuntime:workloadRuntime,osSKU:osSku,vmSize:vmSize,nodeImageVersion:nodeImageVersion}" -o table

# ---------- Agent Sandbox extension ----------
if az k8s-extension show -g "$RG" --cluster-name "$CLUSTER_NAME" --cluster-type managedClusters -n "$AGENT_SANDBOX_EXT_NAME" -o none 2>/dev/null; then
  log "Extension $AGENT_SANDBOX_EXT_NAME already installed - skipping"
else
  log "Installing Agent Sandbox cluster extension"
  az k8s-extension create \
    --resource-group "$RG" \
    --cluster-name "$CLUSTER_NAME" \
    --cluster-type managedClusters \
    --name "$AGENT_SANDBOX_EXT_NAME" \
    --extension-type Microsoft.AgentSandbox \
    -o none
fi
az k8s-extension show -g "$RG" --cluster-name "$CLUSTER_NAME" --cluster-type managedClusters -n "$AGENT_SANDBOX_EXT_NAME" \
  --query '{type:extensionType,state:provisioningState,version:currentVersion}' -o table

# ---------- Credentials ----------
log "Fetching kubeconfig"
az aks get-credentials -g "$RG" -n "$CLUSTER_NAME" --overwrite-existing

# ---------- Pod snapshot extension (shared by both solutions) ----------
if [[ "${SKIP_POD_SNAPSHOT:-0}" != "1" ]]; then
  "$SCRIPT_DIR/install-pod-snapshot.sh"
fi

log "Platform ready. Validate: ./scripts/platform/verify.sh   Then deploy a solution:"
echo "  ./scripts/sandbox-studio/create.sh      # Solution 1 - code-interpreter, warm pool, snapshot/restore"
echo "  ./scripts/agent-workspaces/create.sh    # Solution 2 - browser & coding agents (AIO Sandbox)"
