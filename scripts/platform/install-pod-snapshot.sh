#!/usr/bin/env bash
# Platform: Pod snapshot cluster extension (Kata v2 runtime, Azure Blob backend), used by both solutions.
# Creates the snapshot storage account, the Private Endpoint subnet kata-snet-pe (also used by Solution 2's
# Key Vault), the broker identity and the extension. Called by ./create.sh; idempotent.
# Docs: https://learn.microsoft.com/azure/aks/pod-snapshot-cluster-extension?pivots=sandbox-kata
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=../config.sh
source "$SCRIPT_DIR/../config.sh"


SUBSCRIPTION_ID=$(az account show --query id -o tsv)
TENANT_ID=$(az account show --query tenantId -o tsv)
resolve_storage_account
echo "Storage account: $STORAGE_ACCOUNT"

log "Registering resource providers"
for ns in Microsoft.KubernetesConfiguration Microsoft.Storage Microsoft.ManagedIdentity; do
  az provider register --namespace "$ns" --wait -o none
done
az extension add --name k8s-extension --upgrade --only-show-errors

log "Creating storage account (no shared key, no public blob access)"
az storage account create -g "$RG" -n "$STORAGE_ACCOUNT" -l "$LOCATION" \
  --sku Standard_LRS --kind StorageV2 --https-only true --min-tls-version TLS1_2 \
  --allow-blob-public-access false --allow-shared-key-access false --tags $TAGS -o none
az storage container-rm create -g "$RG" --storage-account "$STORAGE_ACCOUNT" \
  -n "$STORAGE_CONTAINER" --public-access off -o none
STORAGE_ID=$(az storage account show -g "$RG" -n "$STORAGE_ACCOUNT" --query id -o tsv)

# Private Endpoint so the snapshot broker and node workers reach Blob storage privately
# (also required when policy forces publicNetworkAccess=Disabled on storage accounts).
log "Creating Blob Private Endpoint in $VNET/$PE_SUBNET with private DNS"
if ! az network vnet subnet show -g "$RG" --vnet-name "$VNET" -n "$PE_SUBNET" -o none 2>/dev/null; then
  az network vnet subnet create -g "$RG" --vnet-name "$VNET" -n "$PE_SUBNET" --address-prefixes "$PE_SUBNET_V4" -o none
fi
DNS_ZONE="privatelink.blob.core.windows.net"
az network private-dns zone show -g "$RG" -n "$DNS_ZONE" -o none 2>/dev/null || \
  az network private-dns zone create -g "$RG" -n "$DNS_ZONE" --tags $TAGS -o none
az network private-dns link vnet show -g "$RG" -z "$DNS_ZONE" -n "${VNET}-link" -o none 2>/dev/null || \
  az network private-dns link vnet create -g "$RG" -z "$DNS_ZONE" -n "${VNET}-link" -v "$VNET" -e false -o none
PE_NAME="pe-${STORAGE_ACCOUNT}-blob"
if ! az network private-endpoint show -g "$RG" -n "$PE_NAME" -o none 2>/dev/null; then
  az network private-endpoint create -g "$RG" -n "$PE_NAME" -l "$LOCATION" \
    --vnet-name "$VNET" --subnet "$PE_SUBNET" \
    --private-connection-resource-id "$STORAGE_ID" --group-id blob \
    --connection-name "${PE_NAME}-conn" --tags $TAGS -o none
  az network private-endpoint dns-zone-group create -g "$RG" --endpoint-name "$PE_NAME" \
    -n default --private-dns-zone "$DNS_ZONE" --zone-name blob -o none
fi

log "Creating broker identity $BROKER_IDENTITY"
az identity create -g "$RG" -n "$BROKER_IDENTITY" -l "$LOCATION" --tags $TAGS -o none
BROKER_CLIENT_ID=$(az identity show -g "$RG" -n "$BROKER_IDENTITY" --query clientId -o tsv)
BROKER_PRINCIPAL_ID=$(az identity show -g "$RG" -n "$BROKER_IDENTITY" --query principalId -o tsv)
OIDC_ISSUER=$(az aks show -g "$RG" -n "$CLUSTER_NAME" --query oidcIssuerProfile.issuerUrl -o tsv)
[[ -n "$OIDC_ISSUER" ]] || { echo "ERROR: cluster has no OIDC issuer"; exit 1; }

log "Assigning Storage Blob Data Contributor to broker identity"
if [[ -z "$(az role assignment list --scope "$STORAGE_ID" --assignee "$BROKER_PRINCIPAL_ID" --role "Storage Blob Data Contributor" --query '[].id' -o tsv)" ]]; then
  for i in {1..10}; do
    az role assignment create --assignee-object-id "$BROKER_PRINCIPAL_ID" --assignee-principal-type ServicePrincipal \
      --role "Storage Blob Data Contributor" --scope "$STORAGE_ID" -o none && break
    echo "  identity not yet replicated, retrying ($i)..."; sleep 15
  done
fi

log "Federating broker identity with pod-snapshot-system/pod-snapshot-broker"
if ! az identity federated-credential show -g "$RG" --identity-name "$BROKER_IDENTITY" -n pod-snapshot-broker -o none 2>/dev/null; then
  az identity federated-credential create -g "$RG" --identity-name "$BROKER_IDENTITY" -n pod-snapshot-broker \
    --issuer "$OIDC_ISSUER" \
    --subject system:serviceaccount:pod-snapshot-system:pod-snapshot-broker \
    --audiences api://AzureADTokenExchange -o none
fi

if az k8s-extension show -g "$RG" --cluster-name "$CLUSTER_NAME" --cluster-type managedClusters -n "$POD_SNAPSHOT_EXT_NAME" -o none 2>/dev/null; then
  log "Extension $POD_SNAPSHOT_EXT_NAME already installed - skipping"
else
  log "Installing Pod snapshot cluster extension"
  az k8s-extension create \
    --resource-group "$RG" \
    --cluster-name "$CLUSTER_NAME" \
    --cluster-type managedClusters \
    --name "$POD_SNAPSHOT_EXT_NAME" \
    --extension-type Microsoft.PodSnapshot \
    --configuration-settings \
      "broker.storageAccount=$STORAGE_ACCOUNT" \
      "azureBlob.workloadIdentity.clientID=$BROKER_CLIENT_ID" \
      "azureBlob.workloadIdentity.tenantID=$TENANT_ID" \
      "nodeWorker.nodeSelector.kubernetes\\.azure\\.com/agentpool=$KATA_POOL_NAME" \
    -o none
fi
az k8s-extension show -g "$RG" --cluster-name "$CLUSTER_NAME" --cluster-type managedClusters -n "$POD_SNAPSHOT_EXT_NAME" \
  --query '{type:extensionType,state:provisioningState,version:currentVersion}' -o table

log "Waiting for manager, broker and node workers"
az aks get-credentials -g "$RG" -n "$CLUSTER_NAME" --overwrite-existing -o none
kubectl -n pod-snapshot-system rollout status deployment/pod-snapshot-manager deployment/pod-snapshot-broker \
  daemonset/pod-snapshot-node-worker --timeout=10m
kubectl -n pod-snapshot-system get pods -o wide

log "Pod snapshot extension ready. Storage account: $STORAGE_ACCOUNT"
