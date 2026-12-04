# AKS Kata Sandbox

AKS cluster with **Kata VM Isolation v2 (preview)** and the **Agent Sandbox** cluster extension, created with Azure CLI.

## What gets created

| Resource | Name (default) | Notes |
|---|---|---|
| Resource group | `rg-sandbox-kata` | `westcentralus` |
| VNet / subnet | `kata-vnet` / `kata-snet-aks` | `172.16.0.0/16` / `172.16.1.0/24` |
| Managed identity | `kata-sandbox-aks-mi` | Network Contributor on the VNet |
| AKS cluster | `sandbox-kata-aks-v2` | Azure CNI Overlay, AzureLinux, OIDC + Workload Identity |
| System pool | `system` | 2 × `standard_d4ads_v6`, tainted `CriticalAddonsOnly=true:NoSchedule` |
| Kata pool | `katapool` | 2 × `Standard_D4as_v6`, `--workload-runtime KataVmIsolation` |
| Extension | `agent-sandbox` | `Microsoft.AgentSandbox` |

All defaults are in [`scripts/config.sh`](scripts/config.sh) and can be overridden with environment variables.

## Prerequisites

- Azure CLI 2.80+ logged in (`az login`, `az account set -s <sub>`)
- `kubectl`
- Bash (Git Bash / WSL / Linux / macOS)
- A [supported region](https://learn.microsoft.com/azure/aks/use-pod-sandboxing?pivots=kata-vm-isolation-v2-preview) for Kata v2

## Usage

```bash
./scripts/create-env.sh     # create everything (~20 min), idempotent
./scripts/verify-env.sh     # validate runtime class, Kata v2 nodes, Agent Sandbox APIs
./scripts/destroy-env.sh    # delete the resource group
```

Override example:

```bash
LOCATION=uksouth RG=rg-kata-uks ./scripts/create-env.sh
```

## Running workloads in Kata v2

Use `runtimeClassName: kata-vm-isolation-v2` in pod specs, or the Agent Sandbox `Sandbox` / `SandboxTemplate` / `SandboxWarmPool` / `SandboxClaim` CRDs.

## References

- [Pod sandboxing – Kata VM isolation v2](https://learn.microsoft.com/azure/aks/use-pod-sandboxing?pivots=kata-vm-isolation-v2-preview)
- [Agent Sandbox cluster extension](https://learn.microsoft.com/azure/aks/agent-sandbox-cluster-extension?pivots=sandbox-kata)
