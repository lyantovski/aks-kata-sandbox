# AKS Kata Sandbox

AKS cluster with **Kata VM Isolation v2 (preview)**, the **Agent Sandbox** and **Pod snapshot** cluster extensions, and a demo web portal, **Kata Sandbox Studio**. Everything is created with the Azure CLI.

![Architecture layers](docs/img/architecture-layers.png)

More diagrams: [Azure deployment](docs/img/architecture-azure.png) · [session lifecycles](docs/img/architecture-lifecycles.png) · editable source [`docs/architecture.drawio`](docs/architecture.drawio) (regenerate with `python docs/gen_architecture.py docs/architecture.drawio`).
The Agent Sandbox and Kata Containers logos belong to their projects ([kubernetes-sigs/agent-sandbox](https://github.com/kubernetes-sigs/agent-sandbox), [kata-containers](https://github.com/kata-containers/kata-containers)) and are used here only to identify them. The Azure and Kubernetes icons come from the draw.io libraries.

## Demo use case: AI code-interpreter sessions

An AI agent needs an isolated place to run generated Python. Each **session** is an Agent Sandbox `Sandbox` running in its own Kata v2 micro-VM (separate guest kernel). The session keeps state such as variables, an execution history and a "knowledge base" in process memory. It also simulates an expensive agent bootstrap (`INIT_SECONDS=30`).

The portal drives every operation:

| Feature | How it is shown in the portal | Kubernetes resources |
|---|---|---|
| **Sandbox (cold start)** | *New cold-start session* boots a micro-VM and runs the 30 s init | `Sandbox` |
| **Warm pool** | Pre-initialized sessions are ready, and *Claim* hands one over in under 1 s. You can scale the pool | `SandboxTemplate`, `SandboxWarmPool`, `SandboxClaim` |
| **Snapshot** | *Snapshot* or *Hibernate* (snapshot, then delete) captures VM memory and process state to Azure Blob | `PodSnapshotPolicy`, `PodSnapshotManualTrigger`, `PodSnapshot` |
| **Restore** | *Restore* creates a new Sandbox from the snapshot. It has the same session id, PID, boot time and variables, with no re-init | `Sandbox` with the `podsnapshot.aks.azure.com/restore-from` annotation |
| **Isolation** | Console snippet shows the guest kernel ≠ host kernel | `runtimeClassName: kata-vm-isolation-v2` |

Measured in this environment: cold start ~33 s, warm-pool claim ~0.4 s, snapshot ~4–8 s, restore ~2–6 s.

**See [docs/how-it-works.md](docs/how-it-works.md)** for what each extension installs, the snapshot and restore sequence diagrams, and what the code-interpreter sessions and console do.

**See [docs/portal-walkthrough.md](docs/portal-walkthrough.md)** for screenshots of the portal covering cold start, warm-pool claim, snapshot (hibernate), restore and data verification, including a restore of a restored session.

## Solution 2: Agent Workspaces (browser, computer-use and coding agents)

This second, independent demo runs in namespace `agent-workspaces` with its own portal at http://localhost:8081. Every agent task gets an **[AIO Sandbox](https://github.com/agent-infra/sandbox)** workspace (Chromium, shell, files, VS Code, VNC, MCP) in its own Kata v2 micro-VM, claimed from a warm pool in about 0.6 s. Azure OpenAI `gpt-4.1` in Foundry drives it, authenticated with Workload Identity.

- **Browser / computer-use agent**: browses, reads and clicks, with a live screenshot and **live VNC** into the VM. You can keep the workspace for a human follow-up.
- **Coding agent, one sandbox per request**: clones the repo, edits the code and runs the tests in the VM. The orchestrator then opens a real PR, using a GitHub token from Key Vault that never enters the VM, and **deletes the workspace**. Example: [lyantovski/aks-store-demo#10](https://github.com/lyantovski/aks-store-demo/pull/10).

```bash
./scripts/install-agent-workspaces.sh && ./scripts/deploy-agent-workspaces.sh && ./scripts/set-github-token.sh
./scripts/workspaces-portal.sh     # http://localhost:8081
```

**See [docs/agent-workspaces.md](docs/agent-workspaces.md)** for the architecture, trust boundary, resources, agent loop and screenshots.

![Agent Workspaces coding task](docs/img/workspaces/03-coding-task.png)

```
┌──────────── AKS (westcentralus) ─────────────────────────────────────────────────────────┐
│ system pool (CriticalAddonsOnly)        katapool (KataVmIsolation, Standard_D4as_v6)     │
│  ├ pod-snapshot-broker ──WI──┐           ├ sandbox-portal (runc)  ← kubectl port-forward │
│  └ system add-ons            │           ├ Sandbox pods (kata-vm-isolation-v2 micro-VMs) │
│                              │           ├ agent-sandbox-controller, pod-snapshot-manager│
│                              │           └ pod-snapshot-node-worker (DaemonSet)          │
└──────────────────────────────┼───────────────────────────────────────────────────────────┘
                               ▼ Private Endpoint (privatelink.blob.core.windows.net)
                     Storage account (no shared key, no public access) ── snapshots
```

## Repository layout

| Path | Purpose |
|---|---|
| `scripts/config.sh` | All names, sizes and CIDRs (override with environment variables) |
| `scripts/create-env.sh` | Resource group, VNet, identity, AKS, Kata v2 pool, Agent Sandbox extension |
| `scripts/install-pod-snapshot.sh` | Storage account, Private Endpoint and DNS, broker identity with federated credential, Pod snapshot extension |
| `scripts/deploy-demo.sh` | Snapshot storage config and policy, restore RBAC, session template and warm pool, portal |
| `scripts/portal.sh` | Opens the portal on http://localhost:8080 (port-forward) |
| `scripts/verify-env.sh` | Checks the runtime class, Kata v2 nodes and Agent Sandbox APIs |
| `scripts/reset-demo.sh` | Deletes sessions, claims and snapshots (keeps the pool and portal) |
| `scripts/destroy-env.sh` | Deletes the whole resource group |
| `k8s/demo/*.yaml` | Demo manifests (rendered with `envsubst`) |
| `portal/` | Portal: `server.py` (Python stdlib, Kubernetes API via ServiceAccount) and `index.html` |
| `scripts/install-agent-workspaces.sh` | Solution 2, Azure side: Key Vault with Private Endpoint, orchestrator managed identity, roles, federated credential |
| `scripts/deploy-agent-workspaces.sh` | Solution 2, cluster side: AIO template, warm pool, pre-pull, orchestrator portal |
| `scripts/set-github-token.sh`, `scripts/workspaces-portal.sh` | Store `gh auth token` in Key Vault; open the portal on http://localhost:8081 |
| `k8s/workspaces/*.yaml`, `workspaces/` | Solution 2 manifests and orchestrator (`server.py`, `index.html`) |

## Prerequisites

- Azure CLI 2.85+ (`az login`, `az account set -s <sub>`), `kubectl`, Bash (Git Bash / WSL / Linux / macOS) with `envsubst`.
- A [region with Kata v2](https://learn.microsoft.com/azure/aks/use-pod-sandboxing?pivots=kata-vm-isolation-v2-preview), Kubernetes 1.35+ and Azure Linux node image `202611.13.0` or later.

## Usage

```bash
./scripts/create-env.sh            # ~20 min, idempotent
./scripts/verify-env.sh
./scripts/install-pod-snapshot.sh  # ~5 min
./scripts/deploy-demo.sh
./scripts/portal.sh                # http://localhost:8080
```

Override example: `LOCATION=uksouth RG=rg-kata-uks ./scripts/create-env.sh`.

### Demo walkthrough

1. **Sessions → New cold-start session**: it takes about 30 s before the session is Ready.
2. **Sessions → Claim from warm pool**: the session is Ready almost instantly, and the pool refills itself.
3. **Console → Add note** (a few times): notes, the background task counter and the journal live in process memory.
4. **Hibernate**: snapshots the session to Blob storage, then deletes it (or releases its claim).
5. **Snapshots & restore → Restore**: the new session shows the same `session id`, notes and task progress. The journal records `FROZEN for Ns, then resumed - now running in pod <new pod>`. You can hibernate the restored session again, and the *Startup time comparison* chart compares the three provisioning paths.

## Security notes

- The portal is **ClusterIP only** and you reach it through `kubectl port-forward`. It has no authentication of its own, so don't expose it publicly.
- Session pods run untrusted code in Kata micro-VMs with `automountServiceAccountToken: false` and no service links.
- The snapshot broker uses **Workload Identity** with `Storage Blob Data Contributor` on a single storage account. Shared keys and public network access are disabled, and access goes through a Private Endpoint.
- Restore authorization: the `agent-sandbox-controller` ServiceAccount gets the custom `restore` verb on all PodSnapshots in `sandbox-demo` only (`k8s/demo/20-restore-rbac.yaml`). As a result, anyone who can create Sandboxes in that namespace can restore any snapshot in it.
- Snapshots contain process memory, which may include secrets. Restrict access to the storage account.

## Preview limitations and gotchas

- A snapshot can be restored into **one** Sandbox (the portal disables Restore after use).
- Restored pods that set memory limits **can't be snapshotted again**. The session template therefore sets **no limits** (each Kata v2 VM gets the default 2 GiB guest), so hibernate → resume → hibernate works.
- Kata v2 does **not** connect disk-backed volumes (PVC, emptyDir without `medium: Memory`) to the VM: their contents are copied into guest RAM at start and writes never reach the real disk. See [docs/how-it-works.md](docs/how-it-works.md#5-what-about-disks).
- Container identity must match exactly between the source and restore pods. Warm-pool pods are created without a ServiceAccount token, so the template sets `automountServiceAccountToken: false` for every session. Otherwise restore fails with `live container identity mismatch`.
- If Azure Policy forces `publicNetworkAccess=Disabled` on storage, the broker fails with `minting write capabilities failed`/`AuthorizationFailure`. The install script therefore always creates a Blob Private Endpoint.
- Kata v2 nodes need the `kubernetes.azure.com/kata-vm-isolation-v2=true` label. `create-env.sh` runs `az aks update` and, if needed, a node-image upgrade.

## References

- [Pod sandboxing – Kata VM isolation v2](https://learn.microsoft.com/azure/aks/use-pod-sandboxing?pivots=kata-vm-isolation-v2-preview)
- [Agent Sandbox cluster extension](https://learn.microsoft.com/azure/aks/agent-sandbox-cluster-extension?pivots=sandbox-kata)
- [Pod snapshot cluster extension](https://learn.microsoft.com/azure/aks/pod-snapshot-cluster-extension?pivots=sandbox-kata)
- [kubernetes-sigs/agent-sandbox](https://github.com/kubernetes-sigs/agent-sandbox)
