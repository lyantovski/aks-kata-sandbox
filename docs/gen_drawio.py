"""Generates docs/snapshot-restore.drawio
Page 1: installed components. Page 2: snapshot sequence. Page 3: restore sequence."""
import html
import sys

OUT = sys.argv[1]
C = {
    "user": ("#dae8fc", "#6c8ebf"), "api": ("#fff2cc", "#d6b656"), "asb": ("#d5e8d4", "#82b366"),
    "snap": ("#e1d5e7", "#9673a6"), "node": ("#f5f5f5", "#666666"), "vm": ("#f8cecc", "#b85450"),
    "azure": ("#dae8fc", "#0078d4"), "hook": ("#ffe6cc", "#d79b00"), "note": ("#ffffff", "#999999"),
}


def lab(t):
    return html.escape(html.escape(t, quote=False)).replace("\n", "&lt;br&gt;")


class Page:
    def __init__(self, name, w=1700, h=1150):
        self.name, self.cells, self.n, self.w, self.h = name, [], 1, w, h

    def _id(self):
        self.n += 1
        return f"c{self.n}"

    def box(self, x, y, w, h, text, kind, parent="1", bold=False, container=False, fs=11, align="center", dashed=False):
        i = self._id()
        f, s = C[kind]
        style = (f"rounded=1;arcSize=8;whiteSpace=wrap;html=1;fillColor={f};strokeColor={s};fontSize={fs};align={align};"
                 f"verticalAlign={'top' if container else 'middle'};spacingLeft=6;spacingRight=6;"
                 + ("fontStyle=1;" if bold else "") + ("container=1;collapsible=0;" if container else "")
                 + ("dashed=1;" if dashed or container else ""))
        self.cells.append(f'<mxCell id="{i}" value="{lab(text)}" style="{style}" vertex="1" parent="{parent}">'
                          f'<mxGeometry x="{x}" y="{y}" width="{w}" height="{h}" as="geometry"/></mxCell>')
        return i

    def text(self, x, y, w, h, text, fs=12, bold=False, align="left", color="#000000"):
        i = self._id()
        style = f"text;html=1;whiteSpace=wrap;align={align};verticalAlign=top;fontSize={fs};fontColor={color};" + ("fontStyle=1;" if bold else "")
        self.cells.append(f'<mxCell id="{i}" value="{lab(text)}" style="{style}" vertex="1" parent="1">'
                          f'<mxGeometry x="{x}" y="{y}" width="{w}" height="{h}" as="geometry"/></mxCell>')

    def line(self, x1, y1, x2, y2, label="", color="#333333", dashed=False, width=2, arrow=True, fs=11, lx=0, ly=-10):
        i = self._id()
        style = (f"html=1;strokeColor={color};strokeWidth={width};fontSize={fs};fontColor={color};labelBackgroundColor=#ffffff;"
                 f"endArrow={'block' if arrow else 'none'};endFill=1;" + ("dashed=1;" if dashed else ""))
        self.cells.append(
            f'<mxCell id="{i}" value="{lab(label)}" style="{style}" edge="1" parent="1"><mxGeometry relative="1" as="geometry">'
            f'<mxPoint x="{x1}" y="{y1}" as="sourcePoint"/><mxPoint x="{x2}" y="{y2}" as="targetPoint"/>'
            f'<mxPoint x="{lx}" y="{ly}" as="offset"/></mxGeometry></mxCell>')

    def edge(self, a, b, label="", color="#333333", dashed=False, width=2):
        i = self._id()
        style = (f"edgeStyle=none;html=1;strokeColor={color};strokeWidth={width};fontSize=10;fontColor={color};"
                 f"labelBackgroundColor=#ffffff;endArrow=block;endFill=1;" + ("dashed=1;" if dashed else ""))
        self.cells.append(f'<mxCell id="{i}" value="{lab(label)}" style="{style}" edge="1" parent="1" source="{a}" target="{b}">'
                          f'<mxGeometry relative="1" as="geometry"/></mxCell>')

    def xml(self, pid):
        return (f'<diagram id="{pid}" name="{html.escape(self.name)}"><mxGraphModel dx="1600" dy="1000" grid="1" gridSize="10" '
                f'guides="1" tooltips="1" connect="1" arrows="1" fold="1" page="1" pageScale="1" pageWidth="{self.w}" '
                f'pageHeight="{self.h}" math="0" shadow="0"><root><mxCell id="0"/><mxCell id="1" parent="0"/>'
                f'{"".join(self.cells)}</root></mxGraphModel></diagram>')


# ---------------------------------------------------------------- page 1
def components():
    p = Page("1 - Components", 1700, 1060)
    p.text(20, 10, 1600, 30, "What the extensions install - AKS (Kata VM Isolation v2) + Agent Sandbox + Pod snapshot", fs=18, bold=True)

    cp = p.box(20, 50, 1660, 210, "AKS control plane (managed by Azure)", "api", container=True, bold=True)
    api = p.box(20, 35, 200, 150, "kube-apiserver\n+ etcd\n+ kube-scheduler", "api", parent=cp, bold=True)
    p.box(240, 35, 420, 150, "Agent Sandbox CRDs\n\nagents.x-k8s.io/v1beta1\n• Sandbox\n\nextensions.agents.x-k8s.io/v1beta1\n• SandboxTemplate • SandboxWarmPool • SandboxClaim",
          "asb", parent=cp, fs=11, align="left")
    p.box(680, 35, 470, 150, "Pod snapshot CRDs\n\npodsnapshot.aks.azure.com/v1alpha1\n• PodSnapshotStorageConfig (cluster)\n• PodSnapshotPolicy • PodSnapshotManualTrigger • PodSnapshot\n\n"
          "internal.podsnapshot.aks.azure.com\n• PodSnapshotNodeOperation (per-node work item)", "snap", parent=cp, fs=11, align="left")
    p.box(1170, 35, 470, 70, "MutatingWebhookConfiguration pod-snapshot-pod-mutator\npods CREATE where label podsnapshot.aks.azure.com/restore=true",
          "hook", parent=cp, fs=10)
    p.box(1170, 115, 470, 70, "ValidatingWebhookConfiguration pod-snapshot-pod-restore-validator\npods CREATE/UPDATE (protects restore fields)\nRBAC custom verb: restore on podsnapshots",
          "hook", parent=cp, fs=10)

    # system pool
    sp = p.box(20, 290, 420, 300, "System pool  aks-system-*  (taint CriticalAddonsOnly)", "node", container=True, bold=True)
    broker = p.box(15, 40, 390, 140, "pod-snapshot-broker  (Deployment)\nns pod-snapshot-system\nService pod-snapshot-broker :8443 (mTLS, TLS secret + CA configmap)\n"
                   "SA pod-snapshot-broker  ↔  Workload Identity\nMints short-lived, operation-scoped Blob SAS\n(user-delegation key) for node workers",
                   "snap", parent=sp, fs=10)
    p.box(15, 200, 390, 80, "Only component holding Azure identity.\nNode workers never get the managed identity -\nthey get per-operation capabilities from the broker.",
          "note", parent=sp, fs=10)

    # kata pool
    kp = p.box(470, 290, 1210, 740, "Kata pool  katapool  (Standard_D4as_v6, label kubernetes.azure.com/kata-vm-isolation-v2=true) - one node shown", "node", container=True, bold=True)
    asc = p.box(15, 40, 370, 110, "agent-sandbox-controller  (Deployment)\nns agent-sandbox-system · Svc :8080 (metrics)\nWatches Sandbox / WarmPool / Claim\n→ creates one Pod per Sandbox (optional Service)",
                "asb", parent=kp, fs=10)
    mgr = p.box(400, 40, 390, 110, "pod-snapshot-manager  (Deployment)\nns pod-snapshot-system · Svc pod-snapshot-webhook :443\nControllers: Policy, Trigger, PodSnapshot, retention\nServes mutating + validating webhooks",
                "snap", parent=kp, fs=10)
    portal = p.box(805, 40, 390, 110, "sandbox-portal  (demo, runc)\nns sandbox-demo · ClusterIP :80 (port-forward)\nCreates Sandbox / Claim / Trigger via K8s API\nHTTP :8080 to session pods (/state, /exec)",
                   "user", parent=kp, fs=10)
    nw = p.box(15, 180, 370, 150, "pod-snapshot-node-worker  (DaemonSet, 1 per Kata node)\n• node-worker: runs PodSnapshotNodeOperations\n• runtime-adapter: drives containerd / kata shim\n"
               "hostPath: /run/containerd/containerd.sock, /run/kata,\n/run/vc/sbs, /var/lib/kata/snapshots", "snap", parent=kp, fs=10, align="left")
    stage = p.box(15, 350, 370, 60, "/var/lib/kata/snapshots\nnode-local staging (not durable)", "node", parent=kp, fs=10)
    kub = p.box(400, 180, 390, 50, "kubelet → containerd", "node", parent=kp)
    shim = p.box(400, 250, 390, 60, "containerd-shim-kata-v2\nRuntimeClass kata-vm-isolation-v2 (handler kata-v2)", "node", parent=kp, fs=10)
    vm = p.box(400, 340, 795, 380, "Kata micro-VM  =  one Sandbox pod  (own guest kernel 6.18.58.mshv1)", "vm", parent=kp, container=True, bold=True)
    p.box(20, 40, 755, 150, "code-interpreter session process  (python3, PID 1)  - simulates an AI agent's code-execution environment\n"
          "• bootstrap (~30 s): load a 300k-doc 'knowledge base' into memory, warm caches\n"
          "• HTTP :8080   /healthz (readiness)   /state (introspection)   /exec (run Python sent by the agent)\n"
          "• state lives only in RAM: session_id, PID, variables, exec history", "vm", parent=vm, fs=10, align="left")
    p.box(20, 210, 365, 150, "Snapshot captures:\nguest RAM + vCPU + device state\n(the whole micro-VM, incl. the process)", "vm", parent=vm, fs=11)
    p.box(410, 210, 365, 150, "Restore = VM resumes from the memory image\nno kernel boot, no Python start, no 30 s init\n→ same session_id / PID / variables", "vm", parent=vm, fs=11)

    # azure
    az = p.box(20, 620, 420, 410, "Azure resources (rg-sandbox-kata)", "azure", container=True, bold=True)
    entra = p.box(15, 40, 390, 80, "Managed identity pod-snapshot-broker-demo\nfederated credential → SA pod-snapshot-system/pod-snapshot-broker\n(AKS OIDC issuer)", "azure", parent=az, fs=10)
    pe = p.box(15, 140, 390, 70, "Private Endpoint (blob) · subnet kata-snet-pe\nprivate DNS privatelink.blob.core.windows.net", "azure", parent=az, fs=10)
    blob = p.box(15, 230, 390, 160, "Storage account stkatasnap…\ncontainer pod-snapshots / prefix sandbox-demo\nShared key OFF · public network OFF\nRBAC: Storage Blob Data Contributor → broker MI\n\n"
                 "Blobs = snapshot artifacts (≈ guest memory size)", "azure", parent=az, fs=10)

    p.edge(asc, api, "watch / create Pods", "#82b366", dashed=True)
    p.edge(mgr, api, "watch CRs, webhooks", "#9673a6", dashed=True)
    p.edge(portal, api, "CRUD", "#6c8ebf", dashed=True)
    p.edge(nw, broker, "capability request", "#9673a6")
    p.edge(broker, entra, "WI token", "#0078d4")
    p.edge(nw, pe, "upload / download (SAS)", "#0078d4")
    p.edge(pe, blob, "", "#0078d4")
    p.edge(nw, shim, "checkpoint / restore", "#9673a6")
    p.edge(nw, stage, "", "#9673a6")
    p.edge(kub, shim, "", "#666666")
    return p


# ---------------------------------------------------------------- sequence helper
def sequence(name, title, lanes, steps, footer, color, h):
    p = Page(name, 1700, h)
    p.text(20, 10, 1660, 30, title, fs=18, bold=True)
    n = len(lanes)
    left, right = 20, 1680
    gap = (right - left) / n
    xs = []
    top, bottom = 60, h - 90
    for i, (label, kind) in enumerate(lanes):
        cx = left + gap * i + gap / 2
        xs.append(cx)
        p.box(cx - gap / 2 + 6, top, gap - 12, 64, label, kind, fs=10, bold=True)
        p.line(cx, top + 64, cx, bottom, color="#bbbbbb", dashed=True, width=1, arrow=False)
    y = top + 100
    for st in steps:
        kind = st[0]
        if kind == "msg":
            _, a, b, label, dashed = st
            p.line(xs[a], y, xs[b], y, label, color, dashed=dashed, fs=10, ly=-12)
            y += 58
        elif kind == "self":
            _, a, label = st
            p.box(xs[a] - gap / 2 + 14, y - 14, gap - 28, 46, label, "note", fs=10)
            y += 60
        elif kind == "phase":
            _, label = st
            p.box(left, y - 14, right - left, 24, label, "api", fs=11, bold=True, align="left")
            y += 40
    p.text(20, bottom + 10, 1660, 70, footer, fs=11)
    return p


def snapshot():
    lanes = [("Portal / user\n(sandbox-demo)", "user"), ("kube-apiserver\n(CRDs in etcd)", "api"), ("pod-snapshot-manager", "snap"),
             ("node-worker + runtime-adapter\n(source node)", "snap"), ("kata-v2 shim + micro-VM\n(session pod)", "vm"),
             ("pod-snapshot-broker\n(system pool)", "snap"), ("Entra ID\n(Workload Identity)", "azure"), ("Blob storage\n(via Private Endpoint)", "azure")]
    steps = [
        ("phase", "One-time setup: PodSnapshotStorageConfig (account/container/prefix) + PodSnapshotPolicy (selector app=code-interpreter, trigger manual, postCheckpoint resume)"),
        ("msg", 0, 1, "1  create PodSnapshotManualTrigger {targetPod: <session pod>, policyName}", False),
        ("msg", 1, 2, "2  watch: new trigger", True),
        ("self", 2, "3  check pod matches policy selector,\nresolve StorageConfig"),
        ("msg", 2, 1, "4  create PodSnapshot (ps-…) + PodSnapshotNodeOperation for source node", False),
        ("msg", 1, 3, "5  watch: NodeOperation assigned to this node", True),
        ("msg", 3, 4, "6  checkpoint: pause VM, dump guest RAM + vCPU/device state", False),
        ("self", 3, "7  write checkpoint to\n/var/lib/kata/snapshots"),
        ("msg", 3, 4, "8  postCheckpoint=resume → VM continues (source keeps serving)", False),
        ("msg", 3, 5, "9  request write capability for this operation (mTLS :8443)", False),
        ("msg", 5, 6, "10  SA token → AAD token (federated credential)", False),
        ("msg", 5, 7, "11  get user-delegation key", False),
        ("msg", 5, 3, "12  short-lived SAS scoped to the snapshot path", True),
        ("msg", 3, 7, "13  upload snapshot artifacts (prefix sandbox-demo/…)", False),
        ("msg", 3, 1, "14  NodeOperation completed", True),
        ("msg", 2, 1, "15  PodSnapshot Ready=True; Trigger status.snapshotCreated = ps-…", False),
        ("msg", 1, 0, "16  portal sees snapshot Ready (Hibernate: now deletes the Sandbox / releases claim)", True),
    ]
    footer = ("Measured: trigger → PodSnapshot Ready in ~4–8 s for a 1–2 GiB guest. Failure seen in this subscription: storage with public access disabled "
              "and no Private Endpoint → broker 403 AuthorizationFailure ('minting write capabilities failed').\n"
              "Snapshots contain the VM's memory (may include secrets) - protect the storage account.")
    return sequence("2 - Snapshot sequence", "Snapshot (capture) - who does what", lanes, steps, footer, "#c0392b", 1250)


def restore():
    lanes = [("Portal / user", "user"), ("kube-apiserver\n+ scheduler", "api"), ("agent-sandbox-controller", "asb"),
             ("pod-snapshot webhooks\n(mutator / validator)", "hook"), ("pod-snapshot-manager", "snap"), ("node-worker\n(target node)", "snap"),
             ("broker → Entra → Blob", "azure"), ("kubelet + kata-v2 shim\n+ micro-VM", "vm")]
    steps = [
        ("phase", "Prereq: Role with custom verb 'restore' on podsnapshots bound to SA agent-sandbox-system/agent-sandbox-controller (the controller creates the Pod)"),
        ("msg", 0, 1, "1  create Sandbox: podTemplate label restore=true + annotation restore-from=ps-…", False),
        ("msg", 1, 2, "2  watch: new Sandbox", True),
        ("msg", 2, 1, "3  create Pod from podTemplate (requester = controller SA)", False),
        ("msg", 1, 3, "4  admission: mutating webhook (label restore=true)", False),
        ("self", 3, "5  resolve snapshot, SubjectAccessReview\n'restore', match container identity"),
        ("msg", 3, 1, "6  inject private restore annotations, pin exact VM SKU, scheduling gate", True),
        ("msg", 1, 3, "7  validating webhook: restore fields consistent / immutable", False),
        ("msg", 1, 4, "8  watch: gated restore Pod", True),
        ("msg", 4, 5, "9  NodeOperation: stage snapshot on a node with same VM SKU", False),
        ("msg", 5, 6, "10  read capability (broker) → download artifacts from Blob", False),
        ("self", 5, "11  write to /var/lib/kata/snapshots\nevent AKSPodRestoreStaging"),
        ("msg", 4, 1, "12  remove scheduling gate ('releasing Pod for scheduling')", False),
        ("msg", 1, 7, "13  scheduler binds Pod to staged node → kubelet starts it", False),
        ("self", 7, "14  shim restores VM from memory\nimage (no boot) · AKSPodRestored"),
        ("msg", 7, 1, "15  readiness /healthz OK immediately (init already done)", True),
        ("msg", 2, 1, "16  Sandbox Ready", False),
        ("msg", 1, 0, "17  same session_id / PID / variables; ~2–6 s vs ~33 s cold start", True),
    ]
    footer = ("If authorization or identity checks fail the Pod is rejected; if staging fails the Pod stays gated (never silently cold-starts).\n"
              "Container identity = names, images, commands, args (+ volume mounts in practice: warm-pool pods have no SA token, so the template sets "
              "automountServiceAccountToken: false). Preview: one snapshot → one Sandbox.")
    return sequence("3 - Restore sequence", "Restore - Sandbox with restore-from → admission → staging → VM resume", lanes, steps, footer, "#1e8449", 1300)


pages = [components(), snapshot(), restore()]
with open(OUT, "w", encoding="utf-8", newline="\n") as f:
    f.write('<mxfile host="app.diagrams.net" type="device">' + "".join(pg.xml(f"p{i}") for i, pg in enumerate(pages)) + "</mxfile>\n")
print("wrote", OUT)
