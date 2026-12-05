# How it works: Agent Sandbox, Pod snapshot and the demo

Diagrams: [`snapshot-restore.drawio`](snapshot-restore.drawio) has three editable pages. Open it with the VS Code *Draw.io Integration* extension or at diagrams.net. To regenerate it, run `python docs/gen_drawio.py docs/snapshot-restore.drawio`.

![Components](img/components.png)

## 1. Installing and configuring the extensions

Both extensions are **AKS cluster extensions**. `az k8s-extension create` asks Azure to install a Microsoft-managed Helm release into the cluster. AKS then keeps it upgraded (auto-upgrade minor) and reports its state as `provisioningState`. You don't run Helm yourself.

### Agent Sandbox (`--extension-type Microsoft.AgentSandbox`)

`scripts/platform/create.sh` installs it with no configuration settings.

| Kind | Name | Purpose |
|---|---|---|
| Namespace | `agent-sandbox-system` | Release namespace |
| Deployment | `agent-sandbox-controller` | Reconciles Sandbox, SandboxTemplate, SandboxWarmPool and SandboxClaim into pods |
| Service | `agent-sandbox-controller` :8080 | Controller metrics |
| ServiceAccount | `agent-sandbox-controller` | Identity that **creates the Sandbox pods**. Restore authorization therefore checks this account |
| ConfigMap | `agent-sandbox-config` | Controller configuration |
| ClusterRole/Binding | `agent-sandbox-controller`, `agent-sandbox-controller-extensions` | Rights to manage pods and the CRDs |
| CRD | `sandboxes.agents.x-k8s.io` | `Sandbox`: one isolated, stateful environment backed by one pod |
| CRD | `sandboxtemplates.extensions.agents.x-k8s.io` | Reusable pod template |
| CRD | `sandboxwarmpools.extensions.agents.x-k8s.io` | Keeps N ready Sandboxes from a template |
| CRD | `sandboxclaims.extensions.agents.x-k8s.io` | Takes one Sandbox from a warm pool for a session |

Agent Sandbox doesn't provide isolation itself. Isolation comes from `runtimeClassName: kata-vm-isolation-v2` in the pod template. That RuntimeClass, the `kata-v2` handler and the node label are provided by the **Kata node pool** (`--workload-runtime KataVmIsolation` plus the `KataVMIsolationV2Preview` feature flag).

### Pod snapshot (`--extension-type Microsoft.PodSnapshot`)

`scripts/platform/install-pod-snapshot.sh` (run by `scripts/platform/create.sh`; the extension is shared by both solutions) first prepares Azure:

| Azure resource | Why |
|---|---|
| Storage account `stkatasnap…` with container `pod-snapshots` | Durable snapshot storage. Shared key and public network access are disabled |
| Private Endpoint (blob) in `kata-snet-pe` plus private DNS zone `privatelink.blob.core.windows.net` linked to the VNet | Lets the node workers reach Blob privately. It's required here because policy forces `publicNetworkAccess=Disabled` |
| User-assigned managed identity `pod-snapshot-broker-demo` | Azure identity of the **broker** only |
| Role `Storage Blob Data Contributor` on the storage account | Lets the broker get user-delegation keys and mint SAS tokens |
| Federated credential (issuer = AKS OIDC, subject `system:serviceaccount:pod-snapshot-system:pod-snapshot-broker`) | Workload Identity: the broker's Kubernetes token is exchanged for an Entra token |

It then installs the extension with these settings: `broker.storageAccount`, `azureBlob.workloadIdentity.clientID/tenantID`, and `nodeWorker.nodeSelector.kubernetes.azure.com/agentpool=katapool`.

| Kind | Name | Purpose |
|---|---|---|
| Namespace | `pod-snapshot-system` | Release namespace |
| Deployment | `pod-snapshot-manager` | Brain of the extension. It runs the controllers for Policy, Trigger, PodSnapshot and retention, and serves the admission webhooks |
| Service | `pod-snapshot-webhook` :443 → manager | Endpoint the API server calls for admission |
| MutatingWebhookConfiguration | `pod-snapshot-pod-mutator` | On pod **CREATE** with label `podsnapshot.aks.azure.com/restore=true`: resolves the snapshot, authorizes, validates identity, pins the node SKU and gates the pod |
| ValidatingWebhookConfiguration | `pod-snapshot-pod-restore-validator` | On pod CREATE/UPDATE: protects restore fields from being forged or changed |
| Deployment | `pod-snapshot-broker` (system pool) | The only component with Azure credentials. It gives node workers short-lived, operation-scoped Blob SAS tokens |
| Service | `pod-snapshot-broker` :8443 (mTLS) | Node workers call it. Secrets `pod-snapshot-broker-tls` and configmap `pod-snapshot-broker-ca` hold the TLS material |
| DaemonSet | `pod-snapshot-node-worker`, one per Kata node with 2 containers | `node-worker` executes per-node operations. `runtime-adapter` talks to containerd and the Kata shim through hostPath mounts (`containerd.sock`, `/run/kata`, `/run/vc/sbs`) and stages files in `/var/lib/kata/snapshots` |
| ServiceAccounts / ClusterRoles | `pod-snapshot-manager`, `-broker`, `-node-worker`; ClusterRole `pod-snapshot-restorer` | Least-privilege identities. `pod-snapshot-restorer` defines the custom **`restore`** verb |
| CRD | `podsnapshotstorageconfigs` (cluster) | Which storage account, container and prefix to use |
| CRD | `podsnapshotpolicies` | Which pods (label selector) may be snapshotted, plus the trigger (manual/cron), `postCheckpoint` (resume/stop) and retention |
| CRD | `podsnapshotmanualtriggers` | "Snapshot this pod now under policy X" |
| CRD | `podsnapshots` | The resulting snapshot: source identity, VM SKU, blob location, Ready |
| CRD | `podsnapshotnodeoperations` (internal group) | Work items the manager assigns to a specific node's worker (snapshot or stage). Don't edit them |

`scripts/sandbox-studio/deploy.sh` then creates the demo configuration:

- a `PodSnapshotStorageConfig` and a `PodSnapshotPolicy` (selector `app=code-interpreter`, manual trigger, `postCheckpoint: resume`);
- a Role with the `restore` verb, bound to `agent-sandbox-controller`;
- the `SandboxTemplate` and the `SandboxWarmPool`;
- the portal.

## 2. Snapshot (capture)

![Snapshot sequence](img/snapshot-sequence.png)

1. The portal creates a **PodSnapshotManualTrigger** that names the session's pod and the policy.
2. The **manager** checks that the pod matches the policy selector and resolves the storage configuration. It then creates a **PodSnapshot** (`ps-…`) and a **PodSnapshotNodeOperation** for the node where the pod runs.
3. The **node worker** on that node takes the operation. Its runtime-adapter asks the **Kata v2 shim** to *pause the micro-VM and dump guest RAM plus vCPU and device state*. That is a checkpoint of the whole VM, including every process in it. The checkpoint is written to `/var/lib/kata/snapshots`.
4. Because `postCheckpoint: resume` is set, the VM continues running, so the source session is unaffected. With `stop` it would stay stopped.
5. The worker asks the **broker** for a *write capability*. The broker exchanges its Kubernetes token for an Entra token (Workload Identity), gets a Blob **user-delegation key** and returns a short-lived SAS scoped to that snapshot's path.
6. The worker uploads the artifacts through the Private Endpoint. The manager marks the PodSnapshot **Ready** and sets `trigger.status.snapshotCreated`.

In the portal, **Hibernate** = snapshot, wait for Ready, then delete the Sandbox (or release its claim) to free capacity.

## 3. Restore

![Restore sequence](img/restore-sequence.png)

1. The portal creates a **new Sandbox** whose `podTemplate` carries the label `podsnapshot.aks.azure.com/restore: "true"` and the annotation `podsnapshot.aks.azure.com/restore-from: ps-…`.
2. `agent-sandbox-controller` creates the pod, so the *requester* is the controller's ServiceAccount.
3. The API server calls the **mutating webhook**. It resolves the snapshot, runs an authorization check for the custom **`restore`** verb against the requester, and checks that the container identity matches (names, images, commands, args). It then injects private restore annotations, restricts the pod to nodes with the **exact source VM SKU**, and adds a **scheduling gate**. The **validating webhook** protects those fields.
4. The manager creates a stage operation. The target node's worker gets a *read capability* from the broker, downloads the artifacts from Blob into `/var/lib/kata/snapshots` (event `AKSPodRestoreStaging`), and the gate is removed.
5. The scheduler binds the pod and the kubelet starts it. Instead of booting a kernel and starting Python, the **Kata shim restores the VM from the memory image** (event `AKSPodRestored`). The process continues from the instant of capture.

If authorization or identity checks fail, the pod is rejected. If staging fails, the pod stays gated; it never silently cold-starts.

## 4. The demo workload: what is a "code-interpreter session"?

AI agents (coding assistants, data-analysis agents) often need a **safe place to run code they generate**: an isolated, stateful environment per user or task. OpenAI's code interpreter and Azure Container Apps dynamic sessions are examples. The demo simulates exactly that environment.

**What runs in every session pod.** It is the same image and the same program for every session: `python3 -c <script>`, where the script is [`apps/sandbox-studio/session/session_agent.py`](../apps/sandbox-studio/session/session_agent.py) inlined into `k8s/sandbox-studio/30-code-interpreter-template.yaml` by `deploy.sh` (or baked into the session image, see its [Dockerfile](../apps/sandbox-studio/session/Dockerfile)).

| Part | What it does | Why it matters for snapshot/restore |
|---|---|---|
| **Bootstrap (~30 s)** | Loads a 300,000-entry "knowledge base" into memory (stands in for loading tools, models or indexes). `/healthz` returns 503 until it finishes | Cold start pays this cost; warm pool and restore don't |
| **Identity** | `session id` (random at process start), `pid`, `started` time, `started in pod` | Unchanged after restore, which proves it's the *same process* |
| **Agent task** | A background thread scans for prime numbers and increments `alive_seconds` once per second | Restore continues from the captured count instead of 0. `alive_seconds` doesn't include the frozen time |
| **Memory: notes** | `remember(text)` / *Add note* appends to an in-memory list | Notes added before the snapshot come back; notes added to the source after the snapshot don't |
| **Python variables** | `/exec` runs code in one persistent namespace, like a Jupyter kernel | Variables survive restore |
| **Journal** | Every event goes into RAM, `/var/tmp/journal.log` (container filesystem) and `/scratch/journal.log` (emptyDir `medium: Memory`) | Shows which storage a restore preserves (see section 5) |
| **Freeze detection** | If the wall clock jumps by more than 3 s between two ticks, it logs `FROZEN for Ns, then resumed - now running in pod X` | Visible proof of the restore and of the new pod the process moved to |

**Three provisioning paths:**

| Origin | What happened | Time to ready |
|---|---|---|
| **cold start** | New Sandbox → boot Kata micro-VM → start Python → 30 s bootstrap | ~33 s |
| **warm-pool claim** | The pool did the cold start in advance; the claim hands over a Ready Sandbox | ~0.4 s |
| **restored** | New Sandbox from a snapshot → stage from Blob → VM resumes; no boot, no bootstrap | ~4–6 s |

**Verified chain** (claim, two notes, hibernate, restore, third note, hibernate the *restored* session, restore again):

```
23:21:09 process started in pod code-interpreter-pool-9cznm (session d9fb20be)
23:21:39 agent bootstrap finished after 30.1s - knowledge base loaded
23:22:08 note #1 remembered: step 1: analyzed repo
23:22:09 note #2 remembered: step 2: found failing test
23:22:49 FROZEN for 35s, then resumed - now running in pod agent-r1
23:22:53 note #3 remembered: step 3: fixed test (after resume)
23:23:24 FROZEN for 26s, then resumed - now running in pod agent-r2
```

The final session `agent-r2` still has `session d9fb20be`, all three notes and an unbroken journal.

**Why a restored session can be snapshotted again.** The preview can't snapshot a restored pod that sets resource **limits**, so the template sets only `requests`. Without a memory limit, each Kata v2 VM gets the default 2 GiB guest. The trade-off is larger snapshots and no per-pod memory cap.

**About the old "Set state" button.** It ran `notes = ['agent step 1 …']`, which *re-created* the list. Clicking it after *Append* reset the notes, so the restore was fine and the snippet was misleading. The new console uses `remember()` and *Add note*, which only append.

## 5. What about disks?

There are two layers: what Kata v2 gives the VM in the first place, and what the snapshot captures. Test pod: a Kata v2 pod appended a counter every second to five locations. It was snapshotted at tick ~28, kept running to tick 71, then deleted and restored:

| Storage | After restore | Explanation |
|---|---|---|
| Process memory (RAM) | Resumed at tick ~28 | Captured in the VM memory image |
| Container filesystem (`/var/tmp`) | Lines 1–28, then continues | Captured with the snapshot. Changes the source made *after* the snapshot are gone |
| `emptyDir` with `medium: Memory` | Lines 1–28, then continues | tmpfs in guest RAM, so it's part of the memory image |
| `emptyDir` on disk (default) | **Empty**; only post-restore lines | Not captured. In Kata v2 it is a guest tmpfs that starts empty |
| **PVC (Azure Disk, `managed-csi`)** | **Empty**; only post-restore lines | See the warning below |

**Kata v2 (preview) doesn't connect disk-backed volumes to the VM.** Inside a Kata v2 pod, a PVC mount and a disk-backed emptyDir appear as **`tmpfs`** in guest RAM:
- the volume's existing files are **copied in when the container starts** (a file written by a normal runc pod was visible, and so was `lost+found`);
- **writes never reach the real disk** (files written from a Kata v2 pod were missing when the PVC was mounted by a runc pod).

This matches the docs' advice to use `emptyDir` with `medium: Memory` for Kata v2. For now, treat volumes in Kata v2 as read-at-start inputs, not durable storage.

For comparison, under **Kata v1 (`kata-vm-isolation`)** a PVC is a live `virtiofs` mount and writes reach the Azure Disk (verified). v1, however, doesn't support Pod snapshot. **Today you can have a live PVC (v1) or snapshot/restore (v2), but not both.** The `Sandbox` API itself can declare disks (`spec.volumeClaimTemplates`); the limitation is in the Kata v2 runtime.

**Design guidance:**
- A snapshot is a **point-in-time copy of one pod's memory and container filesystem**. It never includes PVC data. It isn't a volume backup or an application-consistent backup; the docs say so explicitly.
- Keep scratch data in memory (`emptyDir medium: Memory`) if it should travel with the snapshot.
- Put durable data in an **external service** (Blob, database, Azure Files over the network from inside the app) and make the app reconnect after resume. Restore doesn't preserve external connections or leases.
- When v2 supports live volumes, restore will pair **old memory with the volume's current contents**. For a consistent pair you'd quiesce the app, take a CSI `VolumeSnapshot` and a pod snapshot together, then restore both. That orchestration is up to you; the extension doesn't coordinate it.