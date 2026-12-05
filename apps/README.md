# Containers

Each folder is one container image: code, Dockerfile and a README explaining what it does. Two run as **trusted control-plane pods** on the normal `runc` runtime. Two run **untrusted workloads**, each pod inside its own **Kata VM Isolation v2 micro-VM** with a separate guest kernel.

| Container | Solution | Runtime | Created by (Kubernetes) | One instance per… | What it does |
|---|---|---|---|---|---|
| [`sandbox-studio/portal`](sandbox-studio/portal/) | 1 · Kata Sandbox Studio | runc | `Deployment sandbox-portal` | cluster (1 replica) | Web UI + API for sessions: cold start, warm-pool claim, snapshot/hibernate, restore, activity |
| [`sandbox-studio/session`](sandbox-studio/session/) | 1 · Kata Sandbox Studio | **Kata v2 VM** | `SandboxTemplate code-interpreter` → `SandboxWarmPool` / `Sandbox` / `SandboxClaim` | code-interpreter session | The "AI code interpreter": runs Python, keeps notes/variables/journal in memory so snapshot/restore can be verified |
| [`agent-workspaces/orchestrator`](agent-workspaces/orchestrator/) | 2 · Agent Workspaces | runc | `Deployment workspaces-portal` | cluster (1 replica) | Web UI + **agent loop**: talks to Azure OpenAI, drives AIO workspaces, opens GitHub PRs, proxies VNC/VS Code. Holds all credentials |
| [`agent-workspaces/aio-workspace`](agent-workspaces/aio-workspace/) | 2 · Agent Workspaces | **Kata v2 VM** | `SandboxTemplate aio-workspace` → `SandboxWarmPool aio-pool` / `SandboxClaim` per task | agent task | Full computer for the agent: Chromium, shell, files, VS Code, VNC, MCP (upstream AIO Sandbox). Holds **no** credentials |

```
             trusted (runc)                                   untrusted (Kata v2 micro-VM per pod)
 ┌──────────────────────────────────┐   pod IP :8080    ┌─────────────────────────────────────────────┐
 │ sandbox-studio/portal            │ ───────────────▶  │ sandbox-studio/session   (one per session)  │
 │  ServiceAccount + RBAC           │  /state /exec     │  python agent, in-memory state, no SA token │
 │  creates Sandbox / Claim /       │  /note            └─────────────────────────────────────────────┘
 │  PodSnapshotManualTrigger        │
 └──────────────────────────────────┘
 ┌──────────────────────────────────┐   pod IP :8080    ┌─────────────────────────────────────────────┐
 │ agent-workspaces/orchestrator    │ ───────────────▶  │ agent-workspaces/aio-workspace (one / task) │
 │  ServiceAccount + RBAC           │  X-AIO-API-Key    │  Chromium · shell · files · VS Code · VNC   │
 │  Workload Identity → AOAI, KV    │  /v1/browser/*    │  no SA token, no Azure identity, no GitHub  │
 │  GitHub token (from Key Vault)   │  /v1/shell/exec   │  token                                      │
 └──────────────────────────────────┘                   └─────────────────────────────────────────────┘
```

Supporting containers that are not built from this repo:

| Container | Where | Why |
|---|---|---|
| `aio-prepull` (DaemonSet, image = AIO workspace, command `true`, then `pause`) | `agent-workspaces` namespace, every Kata node | Keeps the ~3.4 GB AIO image cached on each Kata node, so a new workspace never waits for a registry pull |
| `agent-sandbox-controller` | `agent-sandbox-system` (Agent Sandbox extension) | Reconciles Sandbox / SandboxTemplate / SandboxWarmPool / SandboxClaim into pods |
| `pod-snapshot-manager`, `pod-snapshot-broker`, `pod-snapshot-node-worker` | `pod-snapshot-system` (Pod snapshot extension) | Plan, authorize and execute snapshots and restores of Kata VMs (see [docs/how-it-works.md](../docs/how-it-works.md)) |

**Build and deploy:** by default no registry is needed. The portal and orchestrator run the pinned Azure Linux Python base image with their code mounted from a ConfigMap, and the session code is inlined into its SandboxTemplate. `scripts/<solution>/build-images.sh` builds these Dockerfiles into ACR and redeploys with them. See the [README](../README.md#container-images).
