# Portal walkthrough: cold start, warm pool, snapshot, restore

Screenshots of **Kata Sandbox Studio** (`./scripts/sandbox-studio/run.sh`) on the live `sandbox-kata-aks-v2` cluster. The scenario is an AI agent working on a CI failure in a code-interpreter session.

The agent's memory (notes, Python variables, background task progress, journal) is hibernated to Azure Blob and resumed twice. Each resume continues the **same process**.

## 1. Overview

Kata v2 nodes, the Agent Sandbox and Pod snapshot components, the runtime classes and the snapshot policy.

![Overview](img/portal/01-overview.png)

## 2. Warm pool

The `SandboxWarmPool` keeps 2 sessions booted and past their 30 s bootstrap.

![Warm pool ready](img/portal/02-warm-pool-ready.png)

## 3. Cold start

**New cold-start session** creates a `Sandbox`. The Kata micro-VM boots and the agent bootstraps, so the session is `DependenciesNotReady` for ~30 s.

![Cold start booting](img/portal/03-cold-start-booting.png)

## 4. Warm-pool claim vs. cold start

**Claim from warm pool** creates a `SandboxClaim` and is **Ready in 0.4 s**, while the cold start is still booting.

![Warm claim vs cold start](img/portal/04-warm-claim-vs-cold-start.png)

The startup chart compares the two paths: cold start 32 s, warm-pool claim 0.4 s.

![Startup comparison](img/portal/05-startup-comparison.png)

The pool immediately boots a replacement to get back to 2 ready sessions:

![Warm pool replenishing](img/portal/06-warm-pool-replenishing.png)

## 5. Build state in the session

The console on the claimed session (`code-interpreter-pool-d7svg`):
- 3 notes added with **Add note**, plus Python variables (`plan`, `counter`) through **Run Python**;
- **session id `54e3c090`**, the background task counters, and the journal (written to RAM, the container filesystem and an emptyDir in memory).

![State before snapshot](img/portal/07-session-state-before-snapshot.png)

## 6. Hibernate = snapshot + delete

**Hibernate** creates a `PodSnapshotManualTrigger`. The node worker checkpoints the micro-VM and uploads it to Azure Blob through the Private Endpoint. Then the portal releases the claim, which deletes the session.

![Hibernate in progress](img/portal/08-hibernate-in-progress.png)

Snapshot Ready in 4.1 s; the claim is released and the session deleted:

![Snapshot ready](img/portal/09-snapshot-ready.png)

## 7. Restore and verify the data

**Restore** creates a new `Sandbox` `ci-agent-resumed` with `podsnapshot.aks.azure.com/restore-from`. It is **Ready in 5 s** (no boot, no 30 s bootstrap). The data matches step 5:

| | Before snapshot (step 5) | After restore |
|---|---|---|
| session id / pid | `54e3c090` / 1 | `54e3c090` / 1 |
| started | 11:22:05 PM in pod `code-interpreter-pool-d7svg` | same (*moved by restore* → `ci-agent-resumed`) |
| notes | 3 | the same 3 |
| Python variables | `plan`, `counter = 1` | the same |
| journal | 6 entries | 6 entries + `FROZEN for 16s, then resumed - now running in pod ci-agent-resumed` |

![Restored session verified](img/portal/10-restored-session-verified.png)

The Activity tab shows the platform events: `AKSPodSnapshotted` → `SandboxPodCreated` → `AKSPodRestoreStaging` (staged on the node) → `AKSPodRestored` → `SandboxReady`.

![Activity events](img/portal/11-activity-restore-events.png)

## 8. Snapshot the restored session again (chain)

On `ci-agent-resumed`, a 4th note ("step 3: fixed token expiry …") is added, then it is hibernated again. This works because the session template sets no resource limits.

![Snapshot of a restored session](img/portal/12-snapshot-of-restored-session.png)

Restore into `ci-agent-resumed-2`. While it stages, the old console clears itself:

![Restore requested](img/portal/13-restore-requested.png)

The second-generation restore is Ready in 10 s. It still has **session id `54e3c090`**, all **4 notes** and the variables, and the journal shows **both** freezes (16 s and 27 s) with the pods the process moved through:

![Restored twice verified](img/portal/14-restored-twice-verified.png)
