# `agent-workspaces/aio-workspace`: AIO Sandbox workspace (Solution 2)

**What it is:** the computer an agent works on. Each agent task gets one [AIO Sandbox](https://github.com/agent-infra/sandbox) (Apache-2.0) running in its **own Kata VM Isolation v2 micro-VM**. One container bundles:

| Service in the VM | Used for | Reached through |
|---|---|---|
| **Chromium** (CDP + HTTP browser API) | browser / computer-use agent: navigate, read markdown, list elements, click, fill, keys, scroll, screenshots | orchestrator → `/v1/browser/page/*` |
| **Shell** | coding agent: `git clone`, `grep`, `npm ci && npm test` | orchestrator → `/v1/shell/exec` |
| **File API** | read, write, `str_replace` edits | orchestrator → `/v1/file/*` |
| **VNC desktop** (noVNC) | watch the agent's browser live, take over | portal **Live VNC** → `/s/<sandbox>/vnc/` |
| **VS Code** (code-server) | review the agent's change, re-run tests | portal **VS Code** / **Review in VS Code** → `/s/<sandbox>/code-server/` |
| **MCP server** | tools for MCP-capable agents (not used by this orchestrator) | `/mcp` |

All of it is on port **8080** and protected by `SANDBOX_API_KEY` (Secret `aio-api-key`). The orchestrator sends it as `X-AIO-API-Key`. The pod is reachable only by pod IP from inside the cluster.

| | |
|---|---|
| Runtime | `runtimeClassName: kata-vm-isolation-v2`, `seccompProfile: Unconfined` (Chromium needs it, and it applies only inside the guest kernel), requests 500m/3Gi, limits 2 CPU/4Gi (3.9 GB guest), `/dev/shm` memory emptyDir |
| Created by | `SandboxTemplate aio-workspace` ([k8s/agent-workspaces/10-aio-workspace.yaml](../../../k8s/agent-workspaces/10-aio-workspace.yaml)) → `SandboxWarmPool aio-pool` keeps pre-booted VMs → one `SandboxClaim` per task adopts one |
| Lifetime | the claim is deleted after the task (coding: right after the PR; browser: unless *keep workspace*), or by `shutdownTime` (60 min) |
| Identity | **none**: `automountServiceAccountToken: false`, no Azure identity, no GitHub token. `git push` fails by design; only the orchestrator publishes |
| Image cache | `DaemonSet aio-prepull` keeps the ~3.4 GB image on every Kata node |

## This Dockerfile

By default the cluster runs the **upstream image** (`WS_IMAGE` in `scripts/config.sh`, pinned by digest). This [Dockerfile](Dockerfile) is a thin layer for organisation-specific needs. It already adds agent-friendly git defaults:
- a global exclude list ([`gitignore-agent`](gitignore-agent)), so `node_modules/`, `.tap/`, `coverage/` and similar never land in an agent PR;
- `core.pager=cat`, because AIO runs commands in a PTY and a pager would hang.

Add internal CAs, CLIs or runtimes there.

```bash
docker build -t agent-workspaces/aio-workspace apps/agent-workspaces/aio-workspace
./scripts/agent-workspaces/build-images.sh --with-aio --deploy      # ACR, then WS_IMAGE=<acr>/... deploy
```
