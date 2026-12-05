# `agent-workspaces/orchestrator`: Agent Workspaces orchestrator and portal (Solution 2)

**What it is:** the trusted brain of Solution 2. It serves the web UI and runs the **agent loop**: it asks Azure OpenAI what to do next and executes each tool call in the task's AIO workspace over HTTP. For coding tasks it also opens the GitHub pull request. It is the **only** component with credentials. The workspaces it drives have none.

| | |
|---|---|
| Runtime | `runc` (normal pod) on `katapool`, non-root uid 65532, read-only root filesystem, all capabilities dropped; `strategy: Recreate` (single in-memory orchestrator) |
| Created by | `Deployment workspaces-portal` + `Service workspaces-portal` (ClusterIP :80 → 8000) in `agent-workspaces` ([k8s/agent-workspaces/20-portal.yaml](../../../k8s/agent-workspaces/20-portal.yaml)) |
| Kubernetes identity | `ServiceAccount workspaces-portal` + Role: sandboxes, sandboxclaims (create/delete), sandboxtemplates (read), sandboxwarmpools (patch), snapshot triggers/snapshots, pods/events (read), events (delete) |
| Azure identity | **Workload Identity** → managed identity `workspaces-orchestrator-mi`: *Cognitive Services OpenAI User* on Foundry, *Key Vault Secrets User* on the vault. No API keys |
| Secrets | `AIO_API_KEY` (from Secret `aio-api-key`), GitHub token read from Key Vault over the Private Endpoint only when it opens a PR |
| Code | [`server.py`](server.py) (Python stdlib: K8s client, Entra token exchange, Azure OpenAI client, AIO client, GitHub Git Data API client, HTTP/WebSocket reverse proxy), [`index.html`](index.html) |
| Reach it | `./scripts/agent-workspaces/run.sh` → http://localhost:8081 |

## What it does for one task

1. **Claim:** creates a `SandboxClaim <kind>-<id>` (warm pool `aio-pool`, `shutdownTime` = now + 60 min), waits for the `Sandbox`, reads the pod IP (≈0.6 s).
2. **Agent loop:** gets an Entra token through the projected ServiceAccount token, then calls chat completions with the tools. Each tool call becomes an AIO API call:
   - browser tasks: `/v1/browser/page/navigate|markdown|elements|click|fill|press_key|scroll|screenshot`
   - coding tasks: `/v1/shell/exec`, `/v1/file/write`, `/v1/file/str_replace_editor` (`read_file` runs `awk` for 1-based numbered lines)

   Context control keeps tasks cheap: older results are truncated, only the newest screenshot is kept, a call repeated 3× gets a hint, and running out of budget forces a final answer.
3. **Coding only:** `git clone` in the workspace, then after `finish` it collects `git add -A` and the diff, reads `github-token` from Key Vault and creates blobs → tree → commit → branch `agent/<task>` → pull request through the GitHub API. **The token never enters the workspace.**
4. **Release:** deletes the `SandboxClaim`, which destroys the Kata VM. This happens right after the task, or on **Release** when *keep workspace* is on. On start-up it also releases claims left by a previous instance.
5. **Proxy:** `/s/<sandbox>/vnc/…` and `/s/<sandbox>/code-server/…` relay HTTP and WebSocket to the workspace and inject `X-AIO-API-Key`, so the browser never sees the key.

**API:** `GET /api/overview`, `GET/POST /api/tasks`, `GET /api/tasks/<id>`, `GET /api/tasks/<id>/shot`, `POST /api/tasks/<id>/release`, `POST /api/pool/scale`, `DELETE /api/sandboxes/<name>`, `GET/DELETE /api/events`. CLI: `python3 server.py --store-github-token` (used by `set-github-token.sh`).

## Build

```bash
docker build -t agent-workspaces/orchestrator apps/agent-workspaces/orchestrator
./scripts/agent-workspaces/build-images.sh [--deploy]
```
The image installs the full public CA store (the base image only has Microsoft roots). The Deployment also mounts a pinned Mozilla bundle (`SSL_CERT_FILE`). Default deployment (no registry): stock Python image + this code from ConfigMap `workspaces-portal-app`.
