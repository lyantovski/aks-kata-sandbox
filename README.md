# AKS Kata Sandbox

This repo builds one AKS cluster with **Kata VM Isolation v2 (preview)** and the **Agent Sandbox** and **Pod snapshot** cluster extensions. Everything is created with the Azure CLI. Two independent demo solutions run on top of it, each in its own namespace with its own web portal.

| | [Solution 1: Kata Sandbox Studio](#solution-1-kata-sandbox-studio-code-interpreter-sessions) | [Solution 2: Agent Workspaces](#solution-2-agent-workspaces-browser-computer-use-and-coding-agents) |
|---|---|---|
| **Use case** | AI code-interpreter sessions (Python) | Browser / computer-use agents and coding agents (one sandbox per request, deleted after the PR) |
| **Sandbox image** | Small Python session agent | [AIO Sandbox](https://github.com/agent-infra/sandbox): Chromium, shell, files, VS Code, VNC, MCP |
| **Shows** | Cold start vs **warm pool**, **snapshot / hibernate** and **restore** with state verification | Warm-pool claim per task, an LLM driving the sandbox, live VNC, a real GitHub PR, sandbox deleted afterwards |
| **Azure services** | Storage account for snapshots (Private Endpoint) | Azure OpenAI in Foundry, Key Vault (Private Endpoint), Workload Identity |
| **Namespace · portal** | `sandbox-demo` · http://localhost:8080 | `agent-workspaces` · http://localhost:8081 |
| **Deploy** | `install-pod-snapshot.sh` → `deploy-demo.sh` → `portal.sh` | `install-agent-workspaces.sh` → `deploy-agent-workspaces.sh` → `set-github-token.sh` → `workspaces-portal.sh` |
| **Docs** | [How it works](docs/how-it-works.md) · [Portal walkthrough](docs/portal-walkthrough.md) | [Agent Workspaces](docs/agent-workspaces.md) |

**Contents:** [Shared platform](#shared-platform) · [Solution 1](#solution-1-kata-sandbox-studio-code-interpreter-sessions) · [Solution 2](#solution-2-agent-workspaces-browser-computer-use-and-coding-agents) · [Repository layout](#repository-layout) · [Security notes](#security-notes) · [Preview limitations](#preview-limitations-and-gotchas) · [Clean up](#clean-up) · [References](#references)

## Shared platform

![Architecture layers](docs/img/architecture-layers.png)

More diagrams: [Azure deployment](docs/img/architecture-azure.png) · [session lifecycles](docs/img/architecture-lifecycles.png) · [Agent Workspaces](docs/img/architecture-workspaces.png). The editable source is [`docs/architecture.drawio`](docs/architecture.drawio) (4 pages); regenerate it with `python docs/gen_architecture.py docs/architecture.drawio`.
The Agent Sandbox, Kata Containers and GitHub logos belong to their projects ([kubernetes-sigs/agent-sandbox](https://github.com/kubernetes-sigs/agent-sandbox), [kata-containers](https://github.com/kata-containers/kata-containers), [GitHub](https://github.com/logos)) and are used only to identify them. The Azure and Kubernetes icons come from the draw.io libraries.

**Prerequisites**
- Azure CLI 2.85+ (`az login`, `az account set -s <sub>`), `kubectl`, and Bash (Git Bash, WSL, Linux or macOS) with `envsubst`.
- A [region with Kata v2](https://learn.microsoft.com/azure/aks/use-pod-sandboxing?pivots=kata-vm-isolation-v2-preview), Kubernetes 1.35+ and Azure Linux node image `202611.13.0` or later.
- Solution 2 also needs an Azure OpenAI deployment in Microsoft Foundry (about 100K TPM) and the `gh` CLI signed in.

**Create the cluster** (required by both solutions):

```bash
./scripts/create-env.sh            # ~20 min, idempotent: RG, VNet, identity, AKS, Kata v2 pool, Agent Sandbox extension
./scripts/verify-env.sh            # runtime class, Kata v2 nodes, Agent Sandbox APIs
```

Every name, size and CIDR is in [`scripts/config.sh`](scripts/config.sh). Override any of them with environment variables, for example `LOCATION=uksouth RG=rg-kata-uks ./scripts/create-env.sh`.

## Solution 1: Kata Sandbox Studio (code-interpreter sessions)

An AI agent needs an isolated place to run generated Python. Each **session** is an Agent Sandbox `Sandbox` running in its own Kata v2 micro-VM with a separate guest kernel. The session keeps state such as variables, an execution history and a "knowledge base" in process memory. It also simulates an expensive agent bootstrap (`INIT_SECONDS=30`).

```bash
./scripts/install-pod-snapshot.sh  # ~5 min: storage + Private Endpoint, broker identity, Pod snapshot extension
./scripts/deploy-demo.sh           # snapshot policy, restore RBAC, session template, warm pool, portal
./scripts/portal.sh                # http://localhost:8080
```

| Feature | How it is shown in the portal | Kubernetes resources |
|---|---|---|
| **Sandbox (cold start)** | *New cold-start session* boots a micro-VM and runs the 30 s init | `Sandbox` |
| **Warm pool** | Pre-initialized sessions are ready, and *Claim* hands one over in under 1 s. You can scale the pool | `SandboxTemplate`, `SandboxWarmPool`, `SandboxClaim` |
| **Snapshot** | *Snapshot* or *Hibernate* (snapshot, then delete) captures VM memory and process state to Azure Blob | `PodSnapshotPolicy`, `PodSnapshotManualTrigger`, `PodSnapshot` |
| **Restore** | *Restore* creates a new Sandbox from the snapshot. It has the same session id, PID, boot time and variables, with no re-init | `Sandbox` with the `podsnapshot.aks.azure.com/restore-from` annotation |
| **Isolation** | Console snippet shows the guest kernel ≠ host kernel | `runtimeClassName: kata-vm-isolation-v2` |

Measured in this environment: cold start ~33 s, warm-pool claim ~0.4 s, snapshot ~4–8 s, restore ~2–6 s.

**Walkthrough**
1. **Sessions → New cold-start session**: it takes about 30 s before the session is Ready.
2. **Sessions → Claim from warm pool**: the session is Ready almost instantly, and the pool refills itself.
3. **Console → Add note** (a few times): notes, the background task counter and the journal live in process memory.
4. **Hibernate**: snapshots the session to Blob storage, then deletes it (or releases its claim).
5. **Snapshots & restore → Restore**: the new session shows the same `session id`, notes and task progress. The journal records `FROZEN for Ns, then resumed - now running in pod <new pod>`. You can hibernate the restored session again, and the *Startup time comparison* chart compares the three provisioning paths.

**Read more:** [docs/how-it-works.md](docs/how-it-works.md) covers what each extension installs, the snapshot and restore sequence diagrams, and disks. [docs/portal-walkthrough.md](docs/portal-walkthrough.md) has screenshots of every step, including data verification after restore.

## Solution 2: Agent Workspaces (browser, computer-use and coding agents)

Every agent task gets an **[AIO Sandbox](https://github.com/agent-infra/sandbox)** workspace (Chromium, shell, files, VS Code, VNC, MCP) in its own Kata v2 micro-VM, claimed from a warm pool in about 0.6 s. Azure OpenAI `gpt-4.1` in Foundry drives it through the AIO API; the orchestrator authenticates with Workload Identity.

![Agent Workspaces architecture](docs/img/architecture-workspaces.png)

- **Browser / computer-use agent**: browses, reads and clicks, with a live screenshot and **live VNC** into the VM. You can keep the workspace for a human follow-up.
- **Coding agent, one sandbox per request**: clones the repo, edits code and runs the tests in the VM. The orchestrator then opens a real PR, using a GitHub token from Key Vault that never enters the VM, and **deletes the workspace**. Example: [lyantovski/aks-store-demo#10](https://github.com/lyantovski/aks-store-demo/pull/10).

```bash
./scripts/install-agent-workspaces.sh   # Key Vault + Private Endpoint, orchestrator identity, roles, federated credential
./scripts/deploy-agent-workspaces.sh    # AIO template, warm pool, image pre-pull, orchestrator portal
./scripts/set-github-token.sh           # stores `gh auth token` in Key Vault
./scripts/workspaces-portal.sh          # http://localhost:8081 (auto-reconnecting port-forward)
```

Measured: warm-pool claim ≈0.6 s, browser task 50–65 s, coding task including the PR ≈70 s.

**Read more:** [docs/agent-workspaces.md](docs/agent-workspaces.md) covers the trust boundary, the Kubernetes resources, the agent loop and portal screenshots (browser task, live VNC, VS Code, coding task with PR).

![Agent Workspaces coding task](docs/img/workspaces/03-coding-task.png)

## Repository layout

| Path | Purpose |
|---|---|
| **Shared** | |
| `scripts/config.sh` | All names, sizes and CIDRs (override with environment variables) |
| `scripts/create-env.sh` | Resource group, VNet, identity, AKS, Kata v2 pool, Agent Sandbox extension |
| `scripts/verify-env.sh` | Checks the runtime class, Kata v2 nodes and Agent Sandbox APIs |
| `scripts/destroy-env.sh` | Deletes the whole resource group |
| `docs/architecture.drawio`, `docs/gen_architecture.py` | Architecture diagrams (4 pages) and their generator |
| **Solution 1: Kata Sandbox Studio** | |
| `scripts/install-pod-snapshot.sh` | Storage account, Private Endpoint and DNS, broker identity with federated credential, Pod snapshot extension |
| `scripts/deploy-demo.sh` | Snapshot storage config and policy, restore RBAC, session template and warm pool, portal |
| `scripts/portal.sh`, `scripts/reset-demo.sh` | Open the portal on http://localhost:8080; delete sessions, claims and snapshots (keeps the pool and portal) |
| `k8s/demo/*.yaml`, `portal/` | Manifests (rendered with `envsubst`); portal `server.py` (Python stdlib) and `index.html` |
| `docs/how-it-works.md`, `docs/portal-walkthrough.md` | Explanations, sequence diagrams, screenshots |
| **Solution 2: Agent Workspaces** | |
| `scripts/install-agent-workspaces.sh` | Key Vault with Private Endpoint, orchestrator managed identity, roles, federated credential |
| `scripts/deploy-agent-workspaces.sh` | AIO template, warm pool, pre-pull, orchestrator portal |
| `scripts/set-github-token.sh`, `scripts/workspaces-portal.sh` | Store `gh auth token` in Key Vault; open the portal on http://localhost:8081 |
| `k8s/workspaces/*.yaml`, `workspaces/` | Manifests; orchestrator `server.py` (Python stdlib) and `index.html` |
| `docs/agent-workspaces.md` | Architecture, trust boundary, agent loop, screenshots |

## Security notes

**Shared**
- Both portals are **ClusterIP only** and you reach them through `kubectl port-forward`. They have no authentication of their own, so don't expose them publicly.
- Sandbox pods run untrusted code in Kata micro-VMs with `automountServiceAccountToken: false` and no Azure identity.
- Azure Policy in this subscription forces `publicNetworkAccess=Disabled` on Storage and Key Vault, so both are reached through Private Endpoints in `kata-snet-pe`.

**Solution 1**
- The snapshot broker uses **Workload Identity** with `Storage Blob Data Contributor` on a single storage account. Shared keys and public network access are disabled.
- Restore authorization: the `agent-sandbox-controller` ServiceAccount gets the custom `restore` verb on all PodSnapshots in `sandbox-demo` only (`k8s/demo/20-restore-rbac.yaml`). As a result, anyone who can create Sandboxes in that namespace can restore any snapshot in it.
- Snapshots contain process memory, which may include secrets. Restrict access to the storage account.

**Solution 2**
- Only the orchestrator holds credentials: Entra tokens for Azure OpenAI and Key Vault through Workload Identity, and the GitHub token read from Key Vault when it opens a PR. Workspace VMs have no token at all.
- The AIO API, VNC, VS Code and MCP are protected by a per-namespace API key (`aio-api-key` Secret). The portal injects the key when it proxies VNC or VS Code.
- `seccomp: Unconfined` (Chromium needs it) applies only inside the Kata guest kernel.

## Preview limitations and gotchas

- A snapshot can be restored into **one** Sandbox (the portal disables Restore after use).
- Restored pods that set memory limits **can't be snapshotted again**. The solution 1 session template therefore sets **no limits** (each Kata v2 VM gets the default 2 GiB guest), so hibernate → resume → hibernate works. AIO workspaces in solution 2 do set limits (4 GiB), so they can be hibernated only once.
- Kata v2 does **not** connect disk-backed volumes (PVC, emptyDir without `medium: Memory`) to the VM: their contents are copied into guest RAM at start and writes never reach the real disk. See [docs/how-it-works.md](docs/how-it-works.md#5-what-about-disks).
- Container identity must match exactly between the source and restore pods. Warm-pool pods are created without a ServiceAccount token, so templates set `automountServiceAccountToken: false`. Otherwise restore fails with `live container identity mismatch`.
- `kubectl port-forward` doesn't work *into* Kata v2 pods. The portals reach sandboxes by pod IP from inside the cluster.
- Kata v2 nodes need the `kubernetes.azure.com/kata-vm-isolation-v2=true` label. `create-env.sh` runs `az aks update` and, if needed, a node-image upgrade.

## Clean up

```bash
./scripts/reset-demo.sh                          # solution 1: delete sessions, claims, snapshots
kubectl delete namespace agent-workspaces        # solution 2: remove workspaces and portal (Azure resources stay)
./scripts/destroy-env.sh                         # everything: deletes the resource group
```

## References

- [Pod sandboxing – Kata VM isolation v2](https://learn.microsoft.com/azure/aks/use-pod-sandboxing?pivots=kata-vm-isolation-v2-preview)
- [Agent Sandbox cluster extension](https://learn.microsoft.com/azure/aks/agent-sandbox-cluster-extension?pivots=sandbox-kata)
- [Pod snapshot cluster extension](https://learn.microsoft.com/azure/aks/pod-snapshot-cluster-extension?pivots=sandbox-kata)
- [kubernetes-sigs/agent-sandbox](https://github.com/kubernetes-sigs/agent-sandbox)
- [agent-infra/sandbox (AIO Sandbox)](https://github.com/agent-infra/sandbox)
- [Workload Identity on AKS](https://learn.microsoft.com/azure/aks/workload-identity-overview)
