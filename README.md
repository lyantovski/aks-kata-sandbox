# AKS Kata Sandbox

<p align="center">
  <img src="docs/img/logos/aks.svg" width="64" height="64" alt="Azure Kubernetes Service">&nbsp;&nbsp;&nbsp;
  <img src="docs/img/logos/kata.svg" height="56" alt="Kata Containers">&nbsp;&nbsp;&nbsp;
  <img src="docs/img/logos/agent-sandbox.svg" height="64" alt="Agent Sandbox">&nbsp;&nbsp;&nbsp;
  <img src="docs/img/logos/aio-logo-sm.png" height="72" alt="AIO Sandbox">
</p>

> [!WARNING]
> **Disclaimer: preview features, for self-learning only.** This is a personal learning repository for exploring and understanding Kata Containers on AKS. It uses **preview** features (Kata VM Isolation v2, the Agent Sandbox and Pod snapshot cluster extensions), which can change, break or be removed at any time and are not covered by SLAs. It is **not** an official Microsoft product, sample or reference architecture, it is not production-ready, and it comes with no support or warranty (see [LICENSE](LICENSE)). The demos create billable Azure resources and run AI-generated code; use a non-production subscription and run `./scripts/platform/delete.sh` when you are done.

This repo runs isolated AI-agent workloads on **Azure Kubernetes Service**. Every sandbox is a **Kata VM Isolation v2** micro-VM with its own guest kernel. The **Agent Sandbox** cluster extension manages the sandboxes and their warm pools, and the **Pod snapshot** cluster extension hibernates and resumes them. Everything is created with the Azure CLI. Two independent demo solutions run on the same cluster, each with its own namespace and web portal.

| | [Solution 1: Kata Sandbox Studio](#solution-1-kata-sandbox-studio) | [Solution 2: Agent Workspaces](#solution-2-agent-workspaces) |
|---|---|---|
| **Use case** | AI code-interpreter sessions (Python) | Browser / computer-use agents and coding agents (one sandbox per request, deleted after the PR) |
| **Sandbox image** | Small Python session agent | [AIO Sandbox](https://github.com/agent-infra/sandbox): Chromium, shell, files, VS Code, VNC, MCP |
| **Shows** | Cold start vs **warm pool**, **snapshot / hibernate** and **restore** with state verification | Warm-pool claim per task, an LLM driving the sandbox, live VNC, a real GitHub PR, the sandbox deleted afterwards |
| **Azure services** | Blob Storage for snapshots (Private Endpoint), Workload Identity | Azure OpenAI in Foundry, Key Vault (Private Endpoint), Workload Identity |
| **Namespace · portal** | `sandbox-demo` · http://localhost:8080 | `agent-workspaces` · http://localhost:8081 |
| **Docs** | [How it works](docs/how-it-works.md) · [Portal walkthrough](docs/portal-walkthrough.md) | [Agent Workspaces](docs/agent-workspaces.md) · [Network egress](docs/network-egress.md) |

**Contents**
1. [Building blocks](#1-building-blocks)
2. [Platform architecture](#2-platform-architecture)
3. [Deploy](#3-deploy)
4. [Solution 1: Kata Sandbox Studio](#solution-1-kata-sandbox-studio)
5. [Solution 2: Agent Workspaces](#solution-2-agent-workspaces)
6. [Repository layout](#6-repository-layout)
7. [Security notes](#7-security-notes)
8. [Preview limitations and gotchas](#8-preview-limitations-and-gotchas)
9. [Clean up](#9-clean-up) · [References](#references)

---

## 1. Building blocks

| Component | What it does here |
|---|---|
| <img src="docs/img/logos/aks.svg" width="32" height="32"><br>**AKS** `sandbox-kata-aks-v2` | Kubernetes 1.36, CNI Overlay, OIDC issuer and Workload Identity. A `system` pool (tainted `CriticalAddonsOnly`) and a `katapool` (`--workload-runtime KataVmIsolation`) |
| <img src="docs/img/logos/kata.svg" width="120"><br>**Kata VM Isolation v2** (preview) | `runtimeClassName: kata-vm-isolation-v2` runs each pod in its own lightweight VM with a separate guest kernel, so untrusted code never shares the host kernel |
| <img src="docs/img/logos/agent-sandbox.svg" width="40"><br>**Agent Sandbox** extension (`Microsoft.AgentSandbox`) | Open-source [kubernetes-sigs/agent-sandbox](https://github.com/kubernetes-sigs/agent-sandbox) APIs: `Sandbox`, `SandboxTemplate`, `SandboxWarmPool` (N pre-booted sandboxes) and `SandboxClaim` (hand one over in under 1 s) |
| <img src="docs/img/logos/azure-storage.svg" width="32" height="32"><br>**Pod snapshot** extension (`Microsoft.PodSnapshot`) | Checkpoints a whole Kata VM (RAM, vCPU and device state) to Azure Blob and restores it into a new pod. The process continues where it stopped |
| <img src="docs/img/logos/aio-icon-sm.png" width="40"><br>**AIO Sandbox** (`ghcr.io/agent-infra/sandbox`) | All-in-one agent workspace: Chromium with a CDP/HTTP API, shell, file API, VS Code Server, VNC desktop and MCP, all on port 8080 behind an API key |
| <img src="docs/img/logos/azure-openai.svg" width="32" height="32"><br>**Azure OpenAI in Foundry** | `gpt-4.1` (`kata-gpt-4-1`) decides every browser or coding action through tool calls |
| <img src="docs/img/logos/azure-managed-identity.svg" width="32" height="32"><br>**Workload Identity**, **Key Vault**, **Private Endpoints** | Credentials live only in trusted pods. Storage and Key Vault are reachable only privately, because Azure Policy forces `publicNetworkAccess=Disabled` |

## 2. Platform architecture

![Architecture layers](docs/img/architecture-layers.png)

The layers diagram reads from top to bottom:
- **API**: the portals create Agent Sandbox and Pod snapshot custom resources.
- **Control plane**: `agent-sandbox-controller` turns them into pods; `pod-snapshot-manager` and its webhooks plan snapshots and restores.
- **Data path**: `pod-snapshot-node-worker` on every Kata node checkpoints or stages VMs. `pod-snapshot-broker` is the only component with Azure credentials and hands out short-lived Blob SAS tokens.
- **Runtime**: Kata v2 micro-VMs.
- **Azure**: Storage, managed identities, Entra ID.

![Azure deployment](docs/img/architecture-azure.png)

Everything runs in resource group `rg-sandbox-kata` (West Central US) inside VNet `kata-vnet`:
- The AKS node subnet hosts both pools.
- Subnet `kata-snet-pe` holds the Private Endpoints (Blob for snapshots, Key Vault for the GitHub token), with private DNS zones linked to the VNet.

![Lifecycles](docs/img/architecture-lifecycles.png)

The four provisioning paths, with times measured on this cluster:
- **Cold start**: ≈33 s (VM boot plus the 30 s agent bootstrap).
- **Warm-pool claim**: ≈0.4–0.6 s.
- **Snapshot / hibernate**: ≈5–10 s.
- **Restore**: ≈5 s, with the same process and no re-initialization.

All diagrams come from one editable file, [`docs/architecture.drawio`](docs/architecture.drawio), with 6 pages: layers, Azure deployment, lifecycles, Agent Workspaces, browser flow and coding flow. Regenerate it with `python docs/gen_architecture.py docs/architecture.drawio`. The snapshot and restore sequences are in [`docs/snapshot-restore.drawio`](docs/snapshot-restore.drawio).

## 3. Deploy

**Prerequisites**
- Azure CLI 2.85+ (`az login`, `az account set -s <sub>`), `kubectl`, and Bash (Git Bash, WSL, Linux or macOS) with `envsubst`.
- A [region with Kata v2](https://learn.microsoft.com/azure/aks/use-pod-sandboxing?pivots=kata-vm-isolation-v2-preview), Kubernetes 1.35+ and Azure Linux node image `202611.13.0` or later.
- Solution 2 also needs an Azure OpenAI deployment in Microsoft Foundry (about 100K TPM) and the `gh` CLI signed in.

Every name, size and CIDR is in [`scripts/config.sh`](scripts/config.sh). Override any of them with environment variables, for example `LOCATION=uksouth RG=rg-kata-uks ./scripts/platform/create.sh`.

Scripts are grouped by scope. Each solution has the same verbs and can be created and deleted independently of the other:

| | `scripts/platform/` (shared) | `scripts/sandbox-studio/` (Solution 1) | `scripts/agent-workspaces/` (Solution 2) |
|---|---|---|---|
| **create** | `create.sh`: RG, VNet, AKS, Kata v2 pool, Agent Sandbox ext., then `install-pod-snapshot.sh` (storage, PE subnet, broker identity, Pod snapshot ext.) | `create.sh`: checks the platform, then `deploy.sh` | `create.sh`: `install-azure.sh` (Key Vault + PE, identity, roles) → `deploy.sh` → `set-github-token.sh` |
| **deploy / update** | n/a | `deploy.sh`: storage config + policy, restore RBAC, template + warm pool, portal (`--render` prints the manifests) | `deploy.sh`: API key, AIO template + warm pool + pre-pull, snapshot policy, orchestrator (`--render`) |
| **run** | n/a | `run.sh`: portal on http://localhost:8080 | `run.sh`: portal on http://localhost:8081 |
| **status** | `status.sh` · `verify.sh` | `status.sh`: template, pool, sessions, claims, snapshots, portal | `status.sh`: pool, task workspaces, orchestrator, Key Vault, identity, Foundry deployment |
| **reset** | n/a | `reset.sh`: deletes claims, sessions, triggers, snapshots | `reset.sh`: releases task workspaces, clears task history |
| **delete** | `delete.sh`: whole resource group | `delete.sh`: namespace + its storage config (platform kept) | `delete.sh`: namespace + storage config; `--azure` also Key Vault, PE, identity, Foundry role |
| **images** | n/a | `build-images.sh`: portal + session | `build-images.sh`: orchestrator (+ `--with-aio`) |

```bash
# Platform (needed by both solutions), ~25 min, idempotent
./scripts/platform/create.sh
./scripts/platform/verify.sh

# Solution 1: Kata Sandbox Studio
./scripts/sandbox-studio/create.sh
./scripts/sandbox-studio/run.sh               # http://localhost:8080

# Solution 2: Agent Workspaces
./scripts/agent-workspaces/create.sh
./scripts/agent-workspaces/run.sh             # http://localhost:8081 (auto-reconnecting port-forward)
```

All delete scripts ask for confirmation (`-y` skips it). Deleting one solution never touches the other one or the platform.

### Container images

**What each container does.** See [apps/README.md](apps/README.md) for the overview. Each container folder also has its own README covering its purpose, runtime, the Kubernetes objects that create it, identity, APIs and build.

| Container | Runtime | What it does |
|---|---|---|
| [Solution 1 portal](apps/sandbox-studio/portal/) | runc (trusted) | Web UI + API: creates `Sandbox`, `SandboxClaim`, `PodSnapshotManualTrigger` and restore Sandboxes; proxies the console to sessions |
| [Solution 1 session](apps/sandbox-studio/session/) | **Kata v2 VM** (untrusted) | The code interpreter: runs Python and keeps notes, variables, a background task and a journal in memory, so snapshot/restore is verifiable |
| [Solution 2 orchestrator](apps/agent-workspaces/orchestrator/) | runc (trusted) | Web UI + agent loop: Azure OpenAI ⇄ AIO API, GitHub PRs with the token from Key Vault, VNC/VS Code proxy. Only holder of credentials |
| [Solution 2 AIO workspace](apps/agent-workspaces/aio-workspace/) | **Kata v2 VM** (untrusted) | The agent's computer: Chromium, shell, files, VS Code, VNC, MCP. One per task, no credentials |

Each container has its own Dockerfile next to its code in `apps/<solution>/<container>/`:

| Image | Dockerfile | Runs | Default deployment (no registry) |
|---|---|---|---|
| `sandbox-studio/portal` | [`apps/sandbox-studio/portal/Dockerfile`](apps/sandbox-studio/portal/Dockerfile) | Solution 1 portal (runc) | stock Azure Linux Python image + code from ConfigMap `sandbox-portal-app` |
| `sandbox-studio/session` | [`apps/sandbox-studio/session/Dockerfile`](apps/sandbox-studio/session/Dockerfile) | code-interpreter session in every Kata VM | same base image, [`session_agent.py`](apps/sandbox-studio/session/session_agent.py) inlined into the SandboxTemplate (`python3 -c`) |
| `agent-workspaces/orchestrator` | [`apps/agent-workspaces/orchestrator/Dockerfile`](apps/agent-workspaces/orchestrator/Dockerfile) | Solution 2 orchestrator + portal (runc) | stock Python image + code from ConfigMap `workspaces-portal-app` |
| `agent-workspaces/aio-workspace` | [`apps/agent-workspaces/aio-workspace/Dockerfile`](apps/agent-workspaces/aio-workspace/Dockerfile) | AIO Sandbox workspace in every Kata VM | upstream `ghcr.io/agent-infra/sandbox:1.11.0` (pinned digest) |

All Python images use the same pinned Azure Linux base, run as uid 65532 and work with a read-only root filesystem. The orchestrator image also installs the full public CA store. The AIO image is a thin layer over upstream: it adds agent-friendly git defaults and a global exclude list for test artifacts, and is the place for organisation tooling.

The default mode needs no registry, so `deploy.sh` stays fast to iterate on. To run the built images instead:

```bash
./scripts/sandbox-studio/build-images.sh --local      # docker build only, to test the Dockerfiles
./scripts/sandbox-studio/build-images.sh --deploy     # az acr build into ACR (created + AcrPull for the cluster), then deploy
./scripts/agent-workspaces/build-images.sh --with-aio --deploy
# or deploy explicit images:
STUDIO_PORTAL_IMAGE=<acr>.azurecr.io/sandbox-studio/portal:<tag> STUDIO_SESSION_IMAGE=... ./scripts/sandbox-studio/deploy.sh
WS_ORCHESTRATOR_IMAGE=... WS_IMAGE=... ./scripts/agent-workspaces/deploy.sh
```

In image mode the code ConfigMaps aren't mounted, and sessions run `/app/session_agent.py` from the image. Changing the session image changes the container identity, so snapshots taken before the switch can't be restored afterwards.

---

## Solution 1: Kata Sandbox Studio

**Scenario:** an AI agent needs an isolated place to run generated Python. Each **session** is an Agent Sandbox `Sandbox` in its own Kata v2 micro-VM. The session keeps its memory in the process: notes, Python variables, a background task and a journal. It also simulates an expensive bootstrap (`INIT_SECONDS=30`). The portal shows how a warm pool removes the bootstrap wait, and how snapshot and restore let a session be hibernated and resumed **with the same process**.

| Feature | In the portal | Kubernetes resources |
|---|---|---|
| **Sandbox (cold start)** | *New cold-start session* boots a micro-VM and runs the 30 s init | `Sandbox` |
| **Warm pool** | Pre-initialized sessions are ready; *Claim* hands one over in under 1 s; the pool is scalable | `SandboxTemplate`, `SandboxWarmPool`, `SandboxClaim` |
| **Snapshot** | *Snapshot* or *Hibernate* (snapshot, then delete) captures VM memory and process state to Azure Blob | `PodSnapshotPolicy`, `PodSnapshotManualTrigger`, `PodSnapshot` |
| **Restore** | *Restore* creates a new Sandbox from the snapshot: same session id, PID, boot time and variables, no re-init | `Sandbox` with the `podsnapshot.aks.azure.com/restore-from` annotation |
| **Isolation** | The console shows guest kernel ≠ host kernel | `runtimeClassName: kata-vm-isolation-v2` |

### What the extensions install

![Components](docs/img/components.png)

[docs/how-it-works.md](docs/how-it-works.md) lists every Deployment, DaemonSet, Service, webhook, CRD and Azure resource that the two extensions and the scripts create.

### Snapshot flow

![Snapshot sequence](docs/img/snapshot-sequence.png)

1. The portal creates a `PodSnapshotManualTrigger` for the session pod.
2. `pod-snapshot-manager` validates it against the policy, then creates a `PodSnapshot` and a node operation.
3. The node worker asks the Kata v2 shim to pause the VM and dump RAM and device state. With `postCheckpoint: resume`, the VM then keeps running.
4. The broker exchanges its Workload Identity token for Entra, and mints a short-lived SAS scoped to this one snapshot.
5. The worker uploads the checkpoint through the Blob Private Endpoint, and the `PodSnapshot` becomes **Ready**.
6. For *Hibernate*, the portal then deletes the session.

### Restore flow

![Restore sequence](docs/img/restore-sequence.png)

1. The portal creates a new `Sandbox` with `restore-from: ps-…`.
2. The mutating webhook authorizes the custom `restore` verb for `agent-sandbox-controller` and checks that the container identity matches. It then pins the exact source VM SKU and adds a scheduling gate.
3. The node worker stages the checkpoint from Blob, and the gate is removed.
4. The Kata shim **resumes the VM from its memory image** instead of booting a kernel. The process continues from the instant of capture.

### Portal walkthrough (live cluster)

| | |
|---|---|
| **1 · Overview**: Kata v2 nodes, Agent Sandbox and Pod snapshot components, runtime classes, snapshot policy<br>![](docs/img/portal/01-overview.png) | **2 · Warm pool**: 2 sessions already booted and past their 30 s bootstrap<br>![](docs/img/portal/02-warm-pool-ready.png) |
| **3 · Cold start**: a new `Sandbox` boots its micro-VM and bootstraps for ~30 s<br>![](docs/img/portal/03-cold-start-booting.png) | **4 · Warm claim vs cold start**: the `SandboxClaim` is Ready in 0.4 s while the cold start still boots<br>![](docs/img/portal/04-warm-claim-vs-cold-start.png) |
| **5 · Startup comparison**: cold start 32 s vs warm-pool claim 0.4 s<br>![](docs/img/portal/05-startup-comparison.png) | **6 · Pool refills**: a replacement boots right after the claim<br>![](docs/img/portal/06-warm-pool-replenishing.png) |
| **7 · Build state**: 3 notes, Python variables, session id `54e3c090`, background task, journal<br>![](docs/img/portal/07-session-state-before-snapshot.png) | **8 · Hibernate**: the VM is checkpointed to Blob through the Private Endpoint<br>![](docs/img/portal/08-hibernate-in-progress.png) |
| **9 · Snapshot Ready** in 4.1 s; the claim is released and the session deleted<br>![](docs/img/portal/09-snapshot-ready.png) | **10 · Restored and verified**: same session id and PID, the same notes and variables, journal says `FROZEN for 16s, then resumed`<br>![](docs/img/portal/10-restored-session-verified.png) |
| **11 · Activity**: `AKSPodSnapshotted` → `AKSPodRestoreStaging` → `AKSPodRestored` → `SandboxReady`<br>![](docs/img/portal/11-activity-restore-events.png) | **12 · Snapshot the restored session**: works because the template sets no limits<br>![](docs/img/portal/12-snapshot-of-restored-session.png) |
| **13 · Restore requested**: the second restore stages; the old console clears<br>![](docs/img/portal/13-restore-requested.png) | **14 · Restored twice**: still session `54e3c090`, all 4 notes, both freezes in the journal<br>![](docs/img/portal/14-restored-twice-verified.png) |

The step-by-step text and a before/after data table are in [docs/portal-walkthrough.md](docs/portal-walkthrough.md).

---

## Solution 2: Agent Workspaces

**Scenario:** an AI agent needs a full computer, not just a Python interpreter: a real browser for computer-use tasks, or a shell, git and Node.js for coding tasks. Each task claims an **[AIO Sandbox](https://github.com/agent-infra/sandbox)** workspace from a warm pool in ≈0.6 s. The workspace runs in its own Kata v2 micro-VM. `gpt-4.1` in Microsoft Foundry drives it through the AIO HTTP API. A trusted **orchestrator** pod holds every credential; the sandbox holds none.

| Scenario | Lifecycle | Result |
|---|---|---|
| **Browser / computer-use agent** | claim → navigate, read, click, fill, screenshots (vision) → answer → keep for a human follow-up (Live VNC, VS Code) or release | Answer with cited URLs, step log, live screenshots |
| **Coding agent: one sandbox per request** | claim → public `git clone` → the agent edits code and runs the tests in the VM → the orchestrator opens a PR → **SandboxClaim deleted**. Optionally the workspace is **kept for review in VS Code** and deleted on *Release* | A real PR, for example [lyantovski/aks-store-demo#10](https://github.com/lyantovski/aks-store-demo/pull/10) (`GET /version` and a tap test, 70 s end to end) or [#11](https://github.com/lyantovski/aks-store-demo/pull/11) (`/hugs` test, reviewed in VS Code) |

### Demo videos

Recorded against the live cluster, with an English voice-over (Azure AI Speech neural voice, Entra ID auth) and on-screen captions. Each video opens with the component drawing and the flow diagram, then lists the Kubernetes resources involved and runs the demo in the portal. Captions explain every step, and a live `kubectl` panel shows the `SandboxWarmPool` → `SandboxClaim` → `Sandbox` → Kata pod lifecycle as it happens.

| Browser / computer-use agent (5:55, narrated) | Coding agent, one sandbox per request (6:51, narrated) |
|---|---|
| [![Browser agent demo](docs/videos/browser-agent-demo.png)](docs/videos/browser-agent-demo.mp4) | [![Coding agent demo](docs/videos/coding-agent-demo.png)](docs/videos/coding-agent-demo.mp4) |
| Warm-pool claim (0.6 s), gpt-4.1 driving Chromium in the micro-VM, answer, **Live VNC** and VS Code into the VM, release → VM destroyed, pool refills | Claim → clone → agent edits and runs tests in the VM → orchestrator opens [PR #15](https://github.com/lyantovski/aks-store-demo/pull/15) → review in **VS Code inside the VM** (tests 11/11, no SA token, guest kernel) → release |

Click a thumbnail to open the MP4. Re-record with [`docs/videos/record_demos.py`](docs/videos/record_demos.py) (Playwright; the header lists its requirements).

### Architecture

![Agent Workspaces architecture](docs/img/architecture-workspaces.png)

- **Inside AKS** (`agent-workspaces` namespace on `katapool`):
  - Agent Sandbox objects: `SandboxTemplate aio-workspace`, `SandboxWarmPool aio-pool`, and one `SandboxClaim` per task.
  - The `aio-api-key` Secret, and the `aio-prepull` DaemonSet that keeps the 3.4 GB image on every Kata node.
  - The **orchestrator** `workspaces-portal`: a runc pod that serves the UI, runs the agent loop and proxies VNC and VS Code.
- **Kata micro-VMs**: one AIO Sandbox per task, plus warm spares. A VM has no ServiceAccount token, no Azure identity and no GitHub token, and is reachable only by pod IP with the API key.
- **Azure**: the orchestrator's managed identity, federated with Entra ID, calls Azure OpenAI and reads the GitHub token from Key Vault over a Private Endpoint. The orchestrator then pushes to GitHub itself.

### Browser / computer-use agent flow

![Browser agent flow](docs/img/flow-browser-agent.png)

| Phase | What happens |
|---|---|
| **A · Claim** (≈0.6 s) | The UI posts the task. The orchestrator creates a `SandboxClaim` (warm pool `aio-pool`, `shutdownTime` = now + 60 min as a safety TTL). The controller binds an **already-running** VM where Chromium is up, and returns the pod IP. The orchestrator checks `GET /v1/sandbox` with `X-AIO-API-Key` |
| **B · Agent loop** (≤25 calls, 420 s) | The orchestrator gets an Entra token through Workload Identity. It then calls chat completions with the browser tools and only the newest screenshot. The model picks a tool, for example `navigate`, `read_page(offset)`, `find_text`, `get_elements(contains)`, `click`, `fill`, `press_key`, `scroll` or `screenshot`. The orchestrator runs it as `/v1/browser/page/*` in the VM, Chromium loads the page, and the markdown, elements or JPEG go back to the model. Older results are truncated, a call repeated 3× gets a hint, and running out of budget forces a final answer |
| **C · Answer and hand-off** | `finish(answer)` returns the answer with sources. With *keep workspace* on, the user opens **Live VNC** or **VS Code** through the orchestrator's reverse proxy (`/s/<sandbox>/vnc`, `/code-server`, HTTP and WebSocket, key injected). **Release** deletes the claim, which destroys the VM |

### Coding agent flow (one sandbox per request)

![Coding agent flow](docs/img/flow-coding-agent.png)

| Phase | What happens |
|---|---|
| **A · Claim** (≈0.6 s) | Same as the browser flow: a warm AIO VM is bound to `SandboxClaim cod-…` |
| **B · Prepare repo** (≈3 s) | `git clone --depth 1` of the public repo inside the VM, with no credentials. Test artifacts (`.tap/`, `coverage/`, `node_modules/` …) are added to `.git/info/exclude`, and the base commit SHA is recorded |
| **C · Agent loop** (≤30 calls, 900 s) | The model uses `run_shell`, `read_file` (1-based numbered lines), `write_file` and `str_replace`. It explores, edits, and runs `npm ci && npm test` inside the VM until the tests pass, then calls `finish(pr_title, pr_body)` |
| **D · Publish PR** | The orchestrator collects `git add -A` / status / changed files / diff from the VM and reads `github-token` from Key Vault. It then uses the GitHub Git Data API: blobs → tree → commit on the base SHA → branch `agent/<task>` → pull request. **The token never enters the VM** |
| **E · Tear down** | By default the `SandboxClaim` is deleted right after the PR, so the Kata VM and its in-RAM clone are destroyed and the warm pool refills. With **keep workspace after the PR (review in VS Code)** on, the VM stays up and **⌨ Review in VS Code** opens code-server on `/home/gem/repo` in that same VM. There a reviewer sees the agent's change in Source Control and re-runs the tests; **Release** then deletes the claim. The 60 min safety TTL still applies |

### Portal screenshots (live cluster)

**Overview and browser agent**

| | |
|---|---|
| **Overview**: warm pool, active workspaces, model, GitHub identity, scenarios, trust boundary<br>![](docs/img/workspaces/01-overview.png) | **Browser task**: live screenshot from the VM, Live VNC / VS Code / Release buttons, answer, timings, tokens, steps<br>![](docs/img/workspaces/02-browser-task.png) |
| **Live VNC**: Chromium desktop inside the Kata micro-VM, proxied with the WebSocket<br>![](docs/img/workspaces/04-live-vnc.png) | **VS Code** (code-server) in the browser workspace<br>![](docs/img/workspaces/05-vscode.png) |

**Coding agent, step by step: PR, review in VS Code, release**

| | |
|---|---|
| **1 · Default run**: claim → clone → agent + tests → PR → workspace deleted, PR link, diff, steps<br>![](docs/img/workspaces/03-coding-task.png) | **2 · Keep for review**: same pipeline, last stage *workspace kept for review*; **⌨ Review in VS Code**, VNC and Release buttons<br>![](docs/img/workspaces/06-coding-keep-for-review.png) |
| **3 · Review in VS Code**: the agent's new `hugs.test.js` (marked **A**) opened in code-server inside the micro-VM; the integrated terminal re-runs `npm test`, **13/13 pass**<br>![](docs/img/workspaces/07-vscode-review-agent-change.png) | **4 · Trust boundary from inside the VM**: Source Control shows the staged change. The terminal shows the guest kernel `6.18.58.mshv1`, 2 vCPU / 3.9 GB, **no ServiceAccount token**, **no GitHub/Azure credentials**, and `git push` **fails**: only the orchestrator can publish<br>![](docs/img/workspaces/08-vscode-trust-boundary.png) |
| **5 · The PR on GitHub**: branch `agent/cod-327f9e`, test output in the body, footer with task and sandbox ids<br>![](docs/img/workspaces/09-github-pr.png) | **6 · Workspaces tab**: one warm VM (`aio-pool-v8hgh`) and the claimed review VM (`cod-327f9e`) with node, IP, safety TTL and VNC / VS Code links<br>![](docs/img/workspaces/10-workspaces-tab.png) |
| **7 · Activity**: `SandboxAdopted` (the claim took the warm VM), then the pool immediately creates and readies a replacement<br>![](docs/img/workspaces/11-activity-tab.png) | **8 · Released**: after review, **Release** deletes the claim. The pipeline ends with *workspace deleted* and the workspace shows `deleted`<br>![](docs/img/workspaces/12-coding-released.png) |

Details, including Kubernetes resources, configuration and token budgets, are in [docs/agent-workspaces.md](docs/agent-workspaces.md).

---

## 6. Repository layout

```
scripts/
  config.sh                      shared settings + helpers (override any value with environment variables)
  platform/                      create · install-pod-snapshot · verify · status · delete
  sandbox-studio/                create · deploy · run · status · reset · delete · build-images      (Solution 1)
  agent-workspaces/              create · install-azure · deploy · set-github-token · run · status · reset · delete · build-images   (Solution 2)
apps/
  sandbox-studio/portal/         server.py · index.html · Dockerfile       portal (Python stdlib)
  sandbox-studio/session/        session_agent.py · Dockerfile             code-interpreter session in each Kata VM
  agent-workspaces/orchestrator/ server.py · index.html · Dockerfile       agent loop, GitHub client, VNC/VS Code proxy, UI
  agent-workspaces/aio-workspace/ Dockerfile · gitignore-agent             AIO Sandbox workspace image (thin layer over upstream)
k8s/
  sandbox-studio/                10 storage + policy · 20 restore RBAC · 30 SandboxTemplate + warm pool · 40 portal
  agent-workspaces/              10 AIO template + warm pool + pre-pull + snapshot policy · 20 orchestrator
docs/
  architecture.drawio · gen_architecture.py     6-page architecture and flow diagrams + generator
  snapshot-restore.drawio · gen_drawio.py       snapshot / restore sequence diagrams + generator
  how-it-works.md · portal-walkthrough.md       Solution 1 explanations and screenshots
  agent-workspaces.md                           Solution 2 architecture, trust boundary, agent loop, screenshots
  img/                                          rendered diagrams, screenshots, logos
```

Manifests in `k8s/` are templates rendered by the solution's `deploy.sh` (envsubst plus image-mode handling). Use `deploy.sh --render` to see the exact YAML.

## 7. Security notes

**Shared**
- Both portals are **ClusterIP only** and you reach them through `kubectl port-forward`. They have no authentication of their own, so don't expose them publicly.
- Sandbox pods run untrusted code in Kata micro-VMs with `automountServiceAccountToken: false` and no Azure identity.
- Azure Policy in this subscription forces `publicNetworkAccess=Disabled` on Storage and Key Vault, so both are reached through Private Endpoints in `kata-snet-pe`.
- Consider adding a NetworkPolicy that restricts sandbox egress for production use.
- **Network boundaries:** the cluster has **no network-policy engine** today, so sandbox egress is unrestricted. Kata isolates the kernel, not the network. See [docs/network-egress.md](docs/network-egress.md) for the threat model, best practices (default deny, block IMDS/API server/private endpoints, per-scenario FQDN allowlists) and options: Calico + allowlist egress proxy on the current CNI, Cilium + ACNS `toFQDNs`/L7 policy, or Azure Firewall.

**Solution 1**
- The snapshot broker uses **Workload Identity** with `Storage Blob Data Contributor` on a single storage account. Shared keys and public network access are disabled.
- Restore authorization: the `agent-sandbox-controller` ServiceAccount gets the custom `restore` verb on all PodSnapshots in `sandbox-demo` only (`k8s/sandbox-studio/20-restore-rbac.yaml`). As a result, anyone who can create Sandboxes in that namespace can restore any snapshot in it.
- Snapshots contain process memory, which may include secrets. Restrict access to the storage account.

**Solution 2**
- Only the orchestrator holds credentials:
  - Entra tokens for Azure OpenAI and Key Vault, through Workload Identity with *Cognitive Services OpenAI User* and *Key Vault Secrets User*;
  - the GitHub token, read from Key Vault only when it opens a PR.
  
  Workspace VMs have no token at all. `set-github-token.sh` grants *Key Vault Secrets Officer* only while it writes the secret.
- The AIO API, VNC, VS Code and MCP are protected by a per-namespace API key (`aio-api-key` Secret). The portal injects the key when it proxies VNC or VS Code.
- `seccomp: Unconfined` (Chromium needs it) applies only inside the Kata guest kernel.

## 8. Preview limitations and gotchas

- A snapshot can be restored into **one** Sandbox (the portal disables Restore after use).
- Restored pods that set memory limits **can't be snapshotted again**. The Solution 1 session template therefore sets **no limits** (each Kata v2 VM gets the default 2 GiB guest), so hibernate → resume → hibernate works. AIO workspaces in Solution 2 do set limits (4 GiB), so they can be hibernated only once.
- Kata v2 does **not** connect disk-backed volumes (PVC, emptyDir without `medium: Memory`) to the VM: their contents are copied into guest RAM at start and writes never reach the real disk. See [docs/how-it-works.md](docs/how-it-works.md#5-what-about-disks).
- Container identity must match exactly between the source and restore pods. Warm-pool pods are created without a ServiceAccount token, so templates set `automountServiceAccountToken: false`. Otherwise restore fails with `live container identity mismatch`.
- `kubectl port-forward` doesn't work *into* Kata v2 pods. The portals reach sandboxes by pod IP from inside the cluster.
- Kata v2 nodes need the `kubernetes.azure.com/kata-vm-isolation-v2=true` label. `scripts/platform/create.sh` runs `az aks update` and, if needed, a node-image upgrade.
- The Azure Linux Python base image ships only a minimal CA set. The Solution 2 orchestrator mounts the Mozilla CA bundle (ConfigMap `ca-bundle`) to reach GitHub.

## 9. Clean up

```bash
./scripts/sandbox-studio/reset.sh                # Solution 1: delete sessions, claims, snapshots (keeps the solution)
./scripts/sandbox-studio/delete.sh               # Solution 1: remove it (platform and Solution 2 untouched)
./scripts/agent-workspaces/reset.sh              # Solution 2: release task workspaces, clear task history
./scripts/agent-workspaces/delete.sh --azure     # Solution 2: remove it incl. Key Vault, PE, identity, Foundry role
./scripts/platform/delete.sh                     # everything: deletes the resource group
```

## References

- [Pod sandboxing – Kata VM isolation v2](https://learn.microsoft.com/azure/aks/use-pod-sandboxing?pivots=kata-vm-isolation-v2-preview)
- [Agent Sandbox cluster extension](https://learn.microsoft.com/azure/aks/agent-sandbox-cluster-extension?pivots=sandbox-kata)
- [Pod snapshot cluster extension](https://learn.microsoft.com/azure/aks/pod-snapshot-cluster-extension?pivots=sandbox-kata)
- [Workload Identity on AKS](https://learn.microsoft.com/azure/aks/workload-identity-overview)
- [kubernetes-sigs/agent-sandbox](https://github.com/kubernetes-sigs/agent-sandbox) · [kata-containers](https://github.com/kata-containers/kata-containers) · [agent-infra/sandbox (AIO Sandbox)](https://github.com/agent-infra/sandbox)

The Agent Sandbox, Kata Containers, AIO Sandbox and GitHub logos belong to their projects and are used only to identify them. The Azure and Kubernetes icons come from the draw.io libraries.

## License

[MIT](LICENSE). Third-party components keep their own licenses: AIO Sandbox ([Apache-2.0](https://github.com/agent-infra/sandbox)), Kata Containers ([Apache-2.0](https://github.com/kata-containers/kata-containers)), Agent Sandbox ([Apache-2.0](https://github.com/kubernetes-sigs/agent-sandbox)). Logos belong to their respective projects.
