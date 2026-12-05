# Solution 2: Agent Workspaces (browser, computer-use and coding agents)

Agent Workspaces is a second, independent demo that runs next to Kata Sandbox Studio, in namespace `agent-workspaces` with its own portal. Each agent **task** gets a full **[AIO Sandbox](https://github.com/agent-infra/sandbox)** workspace inside a Kata VM Isolation v2 micro-VM. The workspace bundles Chromium, a shell, a file API, VS Code Server, VNC and MCP. An LLM (Azure OpenAI `gpt-4.1` in Microsoft Foundry) drives it through the AIO HTTP API.

| Scenario | Lifecycle | What you see |
|---|---|---|
| **Browser / computer-use agent** | Claim from the warm pool (~0.6 s) → the agent browses (navigate, read, elements, click, fill, keys, screenshots/vision) → answer → release. *Keep workspace* leaves it running for a human follow-up | Live screenshot, **live VNC** of the VM desktop, VS Code, agent steps, token usage |
| **Coding agent: one sandbox per request** | Claim → `git clone` → the agent edits code and runs tests → the **orchestrator** opens a GitHub PR → **SandboxClaim deleted**, which destroys the micro-VM | Pipeline `claim → clone → agent + tests → PR → workspace deleted`, PR link, diff, steps |

Example result: [lyantovski/aks-store-demo#10](https://github.com/lyantovski/aks-store-demo/pull/10). The agent added `GET /version` and a tap test to `order-service`, and the tests passed inside the sandbox. The whole task took 70 s, including the PR.

## Architecture

```mermaid
flowchart LR
  user((User)) -- port-forward --> portal
  subgraph AKS["AKS · namespace agent-workspaces"]
    portal["workspaces-portal<br/>orchestrator (runc)<br/>Workload Identity"]
    pool["SandboxWarmPool aio-pool<br/>(SandboxTemplate aio-workspace)"]
    subgraph vm1["Kata v2 micro-VM"]
      aio1["AIO Sandbox<br/>Chromium · shell · files<br/>VNC · VS Code · MCP"]
    end
    portal -- "SandboxClaim (per task)" --> pool
    pool -. adopts pre-booted pod .-> vm1
    portal -- "AIO API + X-AIO-API-Key<br/>(pod IP, in-cluster)" --> aio1
    portal -- "/s/&lt;sandbox&gt;/vnc, /code-server<br/>reverse proxy (HTTP + WebSocket)" --> aio1
  end
  portal -- "Entra ID token" --> aoai["Azure OpenAI (Foundry)<br/>kata-gpt-4-1"]
  portal -- "Entra ID token · Private Endpoint" --> kv["Key Vault<br/>github-token"]
  portal -- "PR via REST (token never enters VM)" --> gh["GitHub<br/>lyantovski/aks-store-demo"]
  aio1 -- "public clone / browsing" --> internet((Internet))
```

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
./scripts/install-agent-workspaces.sh   # Key Vault + PE + DNS, managed identity, roles, federated credential
./scripts/deploy-agent-workspaces.sh    # namespace, AIO template + warm pool, orchestrator portal
./scripts/set-github-token.sh           # stores `gh auth token` in Key Vault (temporary Secrets Officer role, removed after)
./scripts/workspaces-portal.sh          # http://localhost:8081 (auto-reconnecting port-forward)
```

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

The **Workspaces** tab lists every AIO sandbox (warm, claimed, task), lets you scale the pool and delete workspaces. **Activity** shows Kubernetes events for the namespace and has a **Clear activity** button.

## How the agent loop works (`workspaces/server.py`)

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
- **`kubectl port-forward`** to the portal can drop when a long-lived VNC or VS Code websocket closes abruptly. `workspaces-portal.sh` reconnects automatically.
- Task history is in memory. Restarting the portal forgets tasks and releases their workspaces.
- Image size: about 3.4 GB compressed. Keep the pre-pull DaemonSet so new Kata nodes are ready before the first claim.
