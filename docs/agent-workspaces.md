# Solution 2: Agent Workspaces (browser, computer-use and coding agents)

Agent Workspaces is a second, independent demo that runs next to Kata Sandbox Studio, in namespace `agent-workspaces` with its own portal. Each agent **task** gets a full **[AIO Sandbox](https://github.com/agent-infra/sandbox)** workspace inside a Kata VM Isolation v2 micro-VM. The workspace bundles Chromium, a shell, a file API, VS Code Server, VNC and MCP. An LLM (Azure OpenAI `gpt-4.1` in Microsoft Foundry) drives it through the AIO HTTP API.

| Scenario | Lifecycle | What you see |
|---|---|---|
| **Browser / computer-use agent** | Claim from the warm pool (~0.6 s) → the agent browses (navigate, read, elements, click, fill, keys, screenshots/vision) → answer → release. *Keep workspace* leaves it running for a human follow-up | Live screenshot, **live VNC** of the VM desktop, VS Code, agent steps, token usage |
| **Coding agent: one sandbox per request** | Claim → `git clone` → the agent edits code and runs tests → the **orchestrator** opens a GitHub PR → **SandboxClaim deleted**, which destroys the micro-VM. Optional *keep workspace after the PR* leaves it running for review in VS Code until **Release** | Pipeline `claim → clone → agent + tests → PR → workspace deleted` (or *kept for review*), PR link, diff, steps, **⌨ Review in VS Code** |

Example result: [lyantovski/aks-store-demo#10](https://github.com/lyantovski/aks-store-demo/pull/10). The agent added `GET /version` and a tap test to `order-service`, and the tests passed inside the sandbox. The whole task took 70 s, including the PR.

## Demo videos

| Browser / computer-use agent (5:55, narrated) | Coding agent, one sandbox per request (6:51, narrated) |
|---|---|
| [![Browser agent demo](videos/browser-agent-demo.png)](videos/browser-agent-demo.mp4) | [![Coding agent demo](videos/coding-agent-demo.png)](videos/coding-agent-demo.mp4) |

Each narrated video walks through the architecture and the flow diagram, lists the Kubernetes resources, and then runs the task live in the portal. A live `kubectl` panel shows the warm pool, claim, sandbox and Kata pod as they change. What each container does is described in [apps/README.md](../apps/README.md). To re-record: [`videos/record_demos.py`](videos/record_demos.py).

## Containers

| Container | Runtime | Role |
|---|---|---|
| [orchestrator](../apps/agent-workspaces/orchestrator/) (`Deployment workspaces-portal`) | runc, trusted | UI + agent loop; Azure OpenAI, Key Vault and GitHub via its credentials; proxies VNC and VS Code |
| [aio-workspace](../apps/agent-workspaces/aio-workspace/) (`SandboxTemplate aio-workspace` → one `SandboxClaim` per task) | Kata v2 VM, untrusted | Chromium, shell, files, VS Code, VNC, MCP on :8080 behind the API key; no credentials |
| `aio-prepull` (`DaemonSet`) | runc | Keeps the 3.4 GB AIO image cached on every Kata node |

## Architecture

![Agent Workspaces architecture](img/architecture-workspaces.png)

Editable source: page **4 - Agent Workspaces** in [`architecture.drawio`](architecture.drawio). Regenerate it with `python docs/gen_architecture.py docs/architecture.drawio`.

### Browser / computer-use agent flow

![Browser agent flow](img/flow-browser-agent.png)

### Coding agent flow (one sandbox per request)

![Coding agent flow](img/flow-coding-agent.png)

Both flows are pages 5 and 6 of the same draw.io file. The [README](../README.md#solution-2-agent-workspaces) explains each phase.

### Trust boundary

| | Orchestrator (`workspaces-portal`, runc) | Workspace (AIO in a Kata v2 micro-VM) |
|---|---|---|
| Identity | Workload Identity `workspaces-orchestrator-mi`: *Cognitive Services OpenAI User* on Foundry, *Key Vault Secrets User* on the vault | **None**: `automountServiceAccountToken: false`, no Azure identity |
| Secrets | Reads the GitHub token from Key Vault (Private Endpoint) only when it opens a PR | No GitHub token. It clones a public repo, and the orchestrator reads the diff and pushes it through the GitHub Git Data API |
| Kernel | Host kernel | Its own guest kernel. `seccomp: Unconfined` (Chromium needs it) applies only *inside* the VM |
| Exposure | ClusterIP, reached through `kubectl port-forward` | AIO API, VNC, VS Code and MCP are protected by a per-namespace API key (`aio-api-key` Secret) and reachable only inside the cluster. The portal injects the key when proxying |

The model never gets credentials. A prompt-injected page or repository can, at worst, damage its own disposable VM. That VM is deleted after the task, or by the claim's safety TTL (`shutdownTime`, 60 min) if the orchestrator dies.

### Kubernetes resources

| Resource | Purpose |
|---|---|
| `SandboxTemplate aio-workspace` | `ghcr.io/agent-infra/sandbox:1.11.0` pinned by digest, `runtimeClassName: kata-vm-isolation-v2`, requests 500m/3Gi, limits 2 CPU/4Gi (a 3.9 GB guest), `/dev/shm` memory emptyDir, `SANDBOX_API_KEY` from a Secret |
| `SandboxWarmPool aio-pool` | Pre-booted workspaces (default 1, scalable in the portal) |
| `SandboxClaim <kind>-<id>` | One per task. `warmPoolRef: aio-pool`, `lifecycle.shutdownPolicy: Delete`, `shutdownTime` = now + 60 min. Labels `ws.aks.azure.com/task` and `kind` |
| `DaemonSet aio-prepull` | Pre-pulls the ~3.4 GB image on every Kata node so cold starts don't wait for the pull |
| `PodSnapshotPolicy aio-workspace-policy` + restore RBAC | Lets you snapshot a workspace with the Pod snapshot extension (see the limits below) |
| `Deployment workspaces-portal` | Orchestrator plus UI (Python stdlib), `strategy: Recreate`. On start it releases claims left by a previous instance, because task state is in memory |
| ConfigMaps `workspaces-portal-app`, `ca-bundle` | App code; Mozilla CA bundle (the Azure Linux base image ships only a minimal root set and can't verify GitHub's chain) |

## Deploy

```bash
./scripts/agent-workspaces/create.sh          # = install-azure.sh + deploy.sh + set-github-token.sh
./scripts/agent-workspaces/run.sh             # http://localhost:8081 (auto-reconnecting port-forward)
./scripts/agent-workspaces/status.sh          # pool, task workspaces, orchestrator, Azure dependencies
./scripts/agent-workspaces/reset.sh           # release all task workspaces, clear task history
./scripts/agent-workspaces/delete.sh --azure  # remove the solution incl. Key Vault, PE, identity, Foundry role
```

The individual steps: `install-azure.sh` creates Key Vault + PE + DNS, the managed identity, roles and the federated credential. `deploy.sh` creates the namespace, AIO template, warm pool and orchestrator; re-run it after code changes. `set-github-token.sh` stores `gh auth token` in Key Vault, using a temporary Secrets Officer role that it removes afterwards. Container images are in `apps/agent-workspaces/{orchestrator,aio-workspace}/Dockerfile`. By default the orchestrator code is mounted from a ConfigMap; `build-images.sh` builds the images into ACR (see the [README](../README.md#container-images)).

Configuration lives in `scripts/config.sh`: `FOUNDRY_*` (account, resource group, deployment), `GITHUB_REPO`, and `WS_*` (namespace, image, pool size, port). The Foundry deployment needs enough TPM. A browser task uses about 50–110K prompt tokens, so this demo raised `kata-gpt-4-1` to 100K TPM.

## Portal

**Overview**: pool, active workspaces, model, GitHub identity, scenarios and the trust boundary.

![Overview](img/workspaces/01-overview.png)

**Browser agent**: the live screenshot from the VM, buttons for **Live VNC**, **VS Code** and **Release workspace**, then the answer and every tool call.

![Browser task](img/workspaces/02-browser-task.png)

**Live VNC**: the Chromium desktop inside the Kata micro-VM, proxied through the orchestrator (`/s/<sandbox>/vnc/…`, websocket included):

![Live VNC](img/workspaces/04-live-vnc.png)

**VS Code** (code-server) in the same workspace (`/s/<sandbox>/code-server/`):

![VS Code](img/workspaces/05-vscode.png)

**Coding agent**: the pipeline, PR link, diff, and steps. The workspace is deleted right after the PR.

![Coding task](img/workspaces/03-coding-task.png)

### Reviewing a coding task in VS Code

Tick **keep workspace after the PR (review in VS Code)** before **Run coding task**. The PR is still opened by the orchestrator, but the micro-VM stays up. The last pipeline stage becomes *workspace kept for review*, and **⌨ Review in VS Code** opens code-server on `/home/gem/repo` in the same VM.

![Coding task kept for review](img/workspaces/06-coding-keep-for-review.png)

The reviewer sees the agent's change (here a new `hugs.test.js`, marked **A**) and can re-run the tests in the integrated terminal. The result is 13/13 passing, inside the Kata VM:

![VS Code review of the agent change](img/workspaces/07-vscode-review-agent-change.png)

The same terminal shows the trust boundary from inside the sandbox:
- the guest kernel (`6.18.58.mshv1…`), with 2 vCPU and 3.9 GB of RAM;
- no ServiceAccount token, and no GitHub or Azure credentials;
- `git push` fails.

Only the orchestrator can publish, and it already did:

![Trust boundary from inside the VM](img/workspaces/08-vscode-trust-boundary.png)

The PR the orchestrator opened ([lyantovski/aks-store-demo#11](https://github.com/lyantovski/aks-store-demo/pull/11)):

![GitHub PR](img/workspaces/09-github-pr.png)

The **Workspaces** tab lists every AIO sandbox (warm, claimed with its task, node, IP and safety TTL), lets you scale the pool, and opens VNC or VS Code. For coding workspaces, VS Code opens the repo folder.

![Workspaces tab](img/workspaces/10-workspaces-tab.png)

**Activity** shows the Kubernetes events: `SandboxAdopted` when a claim takes a warm VM, then the pool creating its replacement. It also has a **Clear activity** button.

![Activity tab](img/workspaces/11-activity-tab.png)

After review, **Release** deletes the claim and the pipeline ends with *workspace deleted*:

![Released](img/workspaces/12-coding-released.png)

## How the agent loop works ([`apps/agent-workspaces/orchestrator/server.py`](../apps/agent-workspaces/orchestrator/server.py))

1. `claim_workspace` creates the SandboxClaim, waits for the Sandbox to be Ready, and reads the pod IP. Kata v2 pods can't be reached with `kubectl port-forward`, so everything goes through the pod IP from inside the cluster.
2. `run_agent` calls Azure OpenAI chat completions with tools, using an Entra ID token from the federated Workload Identity token. Each tool call becomes an AIO API call, for example `/v1/browser/page/navigate`, `/v1/browser/page/markdown`, `/v1/shell/exec` or `/v1/file/str_replace_editor`.
3. Context control keeps tasks cheap and avoids 429s:
   - Only the newest screenshot is sent.
   - Older tool results are truncated.
   - `read_page` is paginated, and `find_text` and `get_elements(contains)` are filtered.
   - A loop guard stops the same call repeated 3×.
   - A time budget forces a final answer (420 s for browser tasks, 900 s for coding).
4. Coding: after `finish`, `collect_changes` runs `git add -A` and reads the changed files. Test artifacts such as `.tap/`, `coverage/` and `node_modules/` are excluded through `.git/info/exclude`. The orchestrator then creates the branch `agent/<task>`, the commit, and the PR through the GitHub REST API, and deletes the claim.
5. Shell commands run with `GIT_PAGER=cat PAGER=cat GIT_TERMINAL_PROMPT=0`. AIO runs commands in a PTY, so `git diff` would otherwise wait on `less` until AIO's nginx returns a 504.

## Limits and gotchas

- **Snapshots**: restored pods that set resource limits can't be snapshotted again, and the AIO template sets limits (4Gi). A workspace can therefore be hibernated and restored **once**. The policy and RBAC are deployed, but the portal doesn't expose hibernate for workspaces.
- **Disks**: as in solution 1, Kata v2 copies disk-backed volumes into guest RAM, so the cloned repo lives in the VM's memory. That's fine for disposable per-request workspaces. Push results out (as the PR does) before the VM is deleted.
- **`kubectl port-forward`** to the portal can drop when a long-lived VNC or VS Code websocket closes abruptly. `scripts/agent-workspaces/run.sh` reconnects automatically.
- Task history is in memory. Restarting the portal forgets tasks and releases their workspaces.
- **Egress is unrestricted.** The cluster has no network-policy engine, so a browser or coding agent can reach any host. See [network-egress.md](network-egress.md) for per-scenario allowlists (Calico + egress proxy, Cilium FQDN/L7, Azure Firewall) and best practices.
- Image size: about 3.4 GB compressed. Keep the pre-pull DaemonSet so new Kata nodes are ready before the first claim.
