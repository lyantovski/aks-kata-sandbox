# `sandbox-studio/session`: code-interpreter session (Solution 1)

**What it is:** the untrusted workload of Solution 1, a small "AI code interpreter" agent. Every session is one pod running in its **own Kata VM Isolation v2 micro-VM**, so code executed here never shares the host kernel. Its state is deliberately visible, so you can see that snapshot and restore keep the **same process** running: same session id, PID, variables and notes.

| | |
|---|---|
| Runtime | `runtimeClassName: kata-vm-isolation-v2` on `katapool`; no CPU/memory limits (the default 2 GiB guest), so a restored session can be snapshotted again |
| Created by | `SandboxTemplate code-interpreter` ([k8s/sandbox-studio/30-code-interpreter-template.yaml](../../../k8s/sandbox-studio/30-code-interpreter-template.yaml)), instantiated by the warm pool (`SandboxWarmPool code-interpreter-pool`), a `SandboxClaim`, a cold-start `Sandbox` or a restored `Sandbox` |
| Identity | **none**: `automountServiceAccountToken: false`, no service links, no Azure identity |
| Code | [`session_agent.py`](session_agent.py) (Python stdlib) |
| Volumes | `/scratch`: `emptyDir` with `medium: Memory` (lives in guest RAM, so snapshots capture it) |
| Snapshot policy | `PodSnapshotPolicy code-interpreter-policy` selects `app=code-interpreter` (manual trigger, `postCheckpoint: resume`) |

## What runs inside

1. **Bootstrap** (`INIT_SECONDS`, default 30 s): loads a 300k-entry "knowledge base" into memory to simulate an expensive agent start. This is what the warm pool removes from the user's wait.
2. **Background agent task:** a prime scan that increments `alive_seconds` and only advances while the process runs. It detects freezes: a wall-clock jump of more than 3 s is logged as `FROZEN for Ns, then resumed - now running in pod <pod>`, which is the visible proof of snapshot and restore.
3. **Memory:** `NOTES` (`remember()`), Python variables from `/exec`, and a journal kept in RAM, in the container filesystem and in the memory-backed emptyDir.
4. **HTTP API on :8080**, called only by the portal through the pod IP:
   - `GET /healthz`: readiness (503 until the bootstrap finishes)
   - `GET /state`: session id, pod, PID, kernel, counters, freezes, notes, variables, journal
   - `POST /exec {code}`: run Python in the session's globals
   - `POST /note {text}`: remember a note

## Two ways it is deployed

| Mode | How |
|---|---|
| default (no registry) | `scripts/sandbox-studio/deploy.sh` inlines this file into the SandboxTemplate as `python3 -u -c <code>` on the stock Azure Linux Python image |
| image | `STUDIO_SESSION_IMAGE=<acr>/sandbox-studio/session:<tag>`: the template runs `/app/session_agent.py` from the image built by the [Dockerfile](Dockerfile) |

Changing the mode or image changes the container identity, so snapshots taken before the switch can't be restored afterwards.

```bash
docker build -t sandbox-studio/session apps/sandbox-studio/session
docker run --rm -p 8080:8080 -e INIT_SECONDS=3 sandbox-studio/session   # then: curl localhost:8080/state
```
