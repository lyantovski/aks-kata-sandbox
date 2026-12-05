# `sandbox-studio/portal`: Kata Sandbox Studio portal (Solution 1)

**What it is:** the web UI and REST API of Solution 1. It is the *control plane* of the demo: it never runs untrusted code itself. It creates, claims, snapshots and restores code-interpreter sessions through the Kubernetes API, and shows what happens.

| | |
|---|---|
| Runtime | `runc` (normal pod) on `katapool`, non-root uid 65532, read-only root filesystem, all capabilities dropped |
| Created by | `Deployment sandbox-portal` + `Service sandbox-portal` (ClusterIP :80 → 8000) in `sandbox-demo` ([k8s/sandbox-studio/40-portal.yaml](../../../k8s/sandbox-studio/40-portal.yaml)) |
| Identity | `ServiceAccount sandbox-portal` with a namespaced Role (below). No Azure identity |
| Code | [`server.py`](server.py) (Python stdlib: HTTP server + Kubernetes REST client), [`index.html`](index.html) (single-page UI) |
| Reach it | `./scripts/sandbox-studio/run.sh` → http://localhost:8080 |

## What it does

| Portal action | API | Kubernetes resources it creates or changes |
|---|---|---|
| **New cold-start session** | `POST /api/sessions` | `Sandbox` (pod template copied from `SandboxTemplate code-interpreter`) → the controller creates a Kata v2 pod |
| **Claim from warm pool** | `POST /api/claims` | `SandboxClaim` with `warmPoolRef: code-interpreter-pool` → adopts a pre-booted Sandbox |
| **Scale warm pool** | `POST /api/warmpool/scale` | patches `SandboxWarmPool.spec.replicas` |
| **Console** (state, Run Python, Add note) | `GET/POST /api/sessions/<name>/…` | none; proxies HTTP to the session pod IP :8080 (`/state`, `/exec`, `/note`) |
| **Snapshot / Hibernate** | `POST /api/sessions/<name>/snapshot` · `/hibernate` | `PodSnapshotManualTrigger` → `PodSnapshot`; *Hibernate* then deletes the Sandbox or releases the claim |
| **Restore** | `POST /api/restore` | new `Sandbox` with label `podsnapshot.aks.azure.com/restore: "true"` + annotation `restore-from: ps-…` |
| **Delete** | `DELETE /api/sessions/<name>`, `/api/claims/<name>`, `/api/snapshots/<name>` | deletes the Sandbox, claim, or trigger + snapshot (Blob data removed by finalizers) |
| **Activity / Clear activity** | `GET/DELETE /api/events` | reads and deletes namespace `Events` |
| **Overview** | `GET /api/overview` | reads nodes, RuntimeClasses, extension Deployments/DaemonSets, policy |

The SandboxTemplate is the single source of truth. The portal copies its `podTemplate` for cold-start and restored Sandboxes, so container identity (image, command, args) always matches, which restore requires.

**RBAC (Role `sandbox-portal`):** sandboxes (create/delete/patch), sandboxclaims (create/delete), sandboxtemplates (read), sandboxwarmpools (patch), podsnapshotmanualtriggers (create/delete), podsnapshots (read/delete), podsnapshotpolicies (read), pods/events (read), events (delete). Cluster-wide read-only: nodes, runtimeclasses, deployments/daemonsets.

## Build

```bash
docker build -t sandbox-studio/portal apps/sandbox-studio/portal          # local
./scripts/sandbox-studio/build-images.sh [--deploy]                          # ACR
```
Default deployment (no registry): stock Python image + this code from ConfigMap `sandbox-portal-app`.
