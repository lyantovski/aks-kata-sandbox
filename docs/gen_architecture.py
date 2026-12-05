"""Generates docs/architecture.drawio - clean layered architecture with product logos and Azure icons.

Usage: python docs/gen_architecture.py docs/architecture.drawio
Pages: 1 Layers (API / control plane / data path / runtime / Azure), 2 Azure deployment, 3 Lifecycles,
4 Agent Workspaces (solution 2), 5 Browser agent flow, 6 Coding agent flow.
Logos (embedded as data URIs): docs/img/logos/agent-sandbox.svg (kubernetes-sigs/agent-sandbox),
docs/img/logos/kata.svg (Kata Containers), docs/img/logos/github.svg (GitHub mark), docs/img/logos/aio-*.png (agent-infra/sandbox). Azure / Kubernetes icons come from the draw.io libraries.
"""
import base64
import html
import os
import sys

OUT = sys.argv[1]
HERE = os.path.dirname(os.path.abspath(__file__))
AZ = "https://app.diagrams.net/img/lib/azure2/"
FONT = "fontFamily=Segoe UI;"

BAND_FILL, BAND_STROKE = "#f3f4f6", "#9ca3af"
CARD_FILL, CARD_STROKE = "#dbeafe", "#93b4dc"
POD_FILL, POD_STROKE = "#fed7aa", "#f97316"
GREEN, RED, PURPLE, AMBER, BLUE, GREY = "#16a34a", "#dc2626", "#7c3aed", "#d97706", "#0078d4", "#4b5563"


def logo(name):
    with open(os.path.join(HERE, "img", "logos", name), "rb") as f:
        mime = "image/png" if name.endswith(".png") else "image/svg+xml"
        # draw.io style strings use ';' as separator, so the data URI must not contain one
        return f"data:{mime}," + base64.b64encode(f.read()).decode()


AS_LOGO, KATA_LOGO = logo("agent-sandbox.svg"), logo("kata.svg")
AIO_ICON, AIO_LOGO = logo("aio-icon-sm.png"), logo("aio-logo-sm.png")


def k8s_style(icon):
    return f"aspect=fixed;html=1;dashed=0;fillColor=#326CE5;strokeColor=#ffffff;shape=mxgraph.kubernetes.icon2;prIcon={icon};"


def img_style(url):
    return f"image;aspect=fixed;html=1;image={url};"


class Page:
    def __init__(self, name, w, h):
        self.name, self.w, self.h, self.cells, self.n = name, w, h, [], 1

    def _id(self):
        self.n += 1
        return f"c{self.n}"

    def raw(self, style, x, y, w, h, value="", parent="1"):
        i = self._id()
        self.cells.append(f'<mxCell id="{i}" value="{html.escape(value)}" style="{style}{FONT}" vertex="1" parent="{parent}">'
                          f'<mxGeometry x="{x}" y="{y}" width="{w}" height="{h}" as="geometry"/></mxCell>')
        return i

    def band(self, x, y, w, h, title, icon_style, subtitle="", fill=BAND_FILL, stroke=BAND_STROKE, dashed=False, fs=20):
        b = self.raw(f"rounded=1;arcSize=2;html=1;fillColor={fill};strokeColor={stroke};dashed={int(dashed)};", x, y, w, h)
        if icon_style:
            self.raw(icon_style, x + 16, y + 14, 40, 40)
        sub = f'<br><span style="font-size:13px;font-weight:normal;font-family:Consolas,monospace">{html.escape(subtitle)}</span>' if subtitle else ""
        self.raw(f"text;html=1;align=left;verticalAlign=top;fontSize={fs};fontStyle=1;fontColor=#111827;",
                 x + (66 if icon_style else 16), y + 14, w - 90, 52, f"{html.escape(title)}{sub}")
        return b

    def card(self, x, y, w, h, title, subtitle="", icon_style=None, fill=CARD_FILL, stroke=CARD_STROKE, badge=None, fs=14, dashed=False):
        c = self.raw(f"rounded=1;arcSize=8;html=1;fillColor={fill};strokeColor={stroke};dashed={int(dashed)};", x, y, w, h)
        ix = x + 14
        if icon_style:
            isz = min(36, h - 16)
            self.raw(icon_style, ix, y + (h - isz) / 2, isz, isz)
            ix += isz + 12
        sub = f'<br><span style="font-size:{fs - 3}px;font-weight:normal;color:#374151">{subtitle}</span>' if subtitle else ""
        self.raw(f"text;html=1;align=left;verticalAlign=middle;fontSize={fs};fontStyle=1;fontColor=#111827;whiteSpace=wrap;",
                 ix, y + 2, x + w - ix - (78 if badge else 6), h - 4, f"{html.escape(title)}{sub}")
        if badge:
            text, color = badge
            self.raw(f"rounded=1;arcSize=40;html=1;fillColor={color};strokeColor=none;fontColor=#ffffff;fontSize=11;",
                     x + w - 82, y + 6, 74, 20, text)
        return c

    def group(self, x, y, w, h, title, color=GREEN, icon_style=None, fill="#ffffff"):
        g = self.raw(f"rounded=1;arcSize=4;html=1;fillColor={fill};strokeColor={color};dashed=1;strokeWidth=2;", x, y, w, h)
        tx = x + 10
        if icon_style:
            self.raw(icon_style, x + 10, y + 8, 22, 22)
            tx += 28
        self.raw(f"text;html=1;align=left;verticalAlign=middle;fontSize=14;fontStyle=1;fontColor={color};", tx, y + 6, w - 40, 26, html.escape(title))
        return g

    def text(self, x, y, w, h, value, fs=12, color="#374151", bold=False, align="left"):
        return self.raw(f"text;html=1;whiteSpace=wrap;align={align};verticalAlign=top;fontSize={fs};fontColor={color};"
                        + ("fontStyle=1;" if bold else ""), x, y, w, h, value)

    def icon(self, style, x, y, w, h):
        return self.raw(style, x, y, w, h)

    def edge(self, a, b, label="", color="#111827", dashed=False, width=2, both=False, ex=None, en=None, pts=None, fs=12):
        i = self._id()
        st = (f"edgeStyle=orthogonalEdgeStyle;rounded=0;html=1;strokeColor={color};strokeWidth={width};fontSize={fs};"
              f"fontColor={color};labelBackgroundColor=#ffffff;endArrow=block;endFill=1;{FONT}"
              + ("startArrow=block;startFill=1;" if both else "") + ("dashed=1;" if dashed else ""))
        if ex:
            st += f"exitX={ex[0]};exitY={ex[1]};exitDx=0;exitDy=0;"
        if en:
            st += f"entryX={en[0]};entryY={en[1]};entryDx=0;entryDy=0;"
        points = ('<Array as="points">' + "".join(f'<mxPoint x="{px}" y="{py}"/>' for px, py in pts) + "</Array>") if pts else ""
        self.cells.append(f'<mxCell id="{i}" value="{html.escape(label)}" style="{st}" edge="1" parent="1" source="{a}" target="{b}">'
                          f'<mxGeometry relative="1" as="geometry">{points}</mxGeometry></mxCell>')

    def arrow(self, x1, y1, x2, y2, label="", color="#111827", dashed=False, width=2, fs=11, end="block"):
        """Free-standing straight arrow (sequence-diagram message) with the label just above the line."""
        i = self._id()
        st = (f"html=1;endArrow={end};endFill=1;strokeColor={color};strokeWidth={width};fontSize={fs};fontColor={color};"
              f"labelBackgroundColor=#ffffff;{FONT}" + ("dashed=1;" if dashed else ""))
        self.cells.append(f'<mxCell id="{i}" value="{html.escape(html.escape(label, quote=False))}" style="{st}" edge="1" parent="1">'
                          f'<mxGeometry relative="1" as="geometry"><mxPoint x="{x1}" y="{y1}" as="sourcePoint"/>'
                          f'<mxPoint x="{x2}" y="{y2}" as="targetPoint"/><mxPoint y="-10" as="offset"/></mxGeometry></mxCell>')

    def xml(self, pid):
        return (f'<diagram id="{pid}" name="{html.escape(self.name)}"><mxGraphModel dx="{self.w}" dy="{self.h}" grid="1" gridSize="10" '
                f'guides="1" tooltips="1" connect="1" arrows="1" fold="1" page="1" pageScale="1" pageWidth="{self.w}" '
                f'pageHeight="{self.h}" math="0" shadow="0" background="#ffffff"><root><mxCell id="0"/><mxCell id="1" parent="0"/>'
                f'{"".join(self.cells)}</root></mxGraphModel></diagram>')


DOC = k8s_style("crd")
CORE, EXT, AKSX = ("core", "#1d72f3"), ("extension", "#8b5cf6"), ("AKS ext.", "#0f766e")


# ======================================================================== page 1: layers
def layers():
    p = Page("1 - Layers", 1720, 1210)
    p.text(20, 8, 1400, 40, "Agent sandboxes on AKS: how the layers fit together", fs=24, color="#111827", bold=True)
    p.icon(img_style(AZ + "containers/Kubernetes_Services.svg"), 1330, 8, 44, 40)
    p.icon(img_style(KATA_LOGO), 1390, 12, 150, 36)
    p.icon(img_style(AS_LOGO), 1560, 2, 80, 52)
    p.text(1645, 14, 80, 40, "Agent<br>Sandbox", fs=11, color="#4c1d95", bold=True)

    # Kubernetes API
    api = p.band(170, 60, 1530, 270, "Kubernetes API", k8s_style("api"), "CRDs  agents.x-k8s.io  ·  extensions.agents.x-k8s.io  ·  podsnapshot.aks.azure.com")
    p.icon(img_style(AS_LOGO), 1612, 70, 70, 46)
    for i, (t, s, b) in enumerate([("Sandbox", "1 isolated pod / VM", CORE), ("SandboxTemplate", "image, runtimeClass, resources", EXT),
                                   ("SandboxClaim", "take a session from a pool", EXT), ("SandboxWarmPool", "keep N sandboxes ready", EXT)]):
        p.card(190 + i * 375, 140, 355, 76, t, s, DOC, badge=b)
    snap_cards = []
    for i, (t, s) in enumerate([("PodSnapshotStorageConfig", "Blob account / container"), ("PodSnapshotPolicy", "selector, manual / cron, retention"),
                                ("PodSnapshotManualTrigger", "“snapshot this pod now”"), ("PodSnapshot", "ps-… Ready (in Azure Blob)")]):
        snap_cards.append(p.card(190 + i * 375, 232, 355, 76, t, s, DOC, badge=AKSX, fill="#ede9fe", stroke="#c4b5fd"))

    # Control plane
    p.band(170, 350, 1530, 170, "Control plane: lifecycle", k8s_style("control_plane"), "AKS cluster extensions (managed Helm releases)")
    asc = p.card(190, 425, 470, 76, "agent-sandbox-controller", "Sandbox / WarmPool / Claim → micro-VM pods", k8s_style("deploy"))
    mgr = p.card(680, 425, 500, 76, "pod-snapshot-manager", "triggers → snapshots · restore admission webhooks", k8s_style("deploy"), fill="#ede9fe", stroke="#c4b5fd")
    brk = p.card(1200, 425, 480, 76, "pod-snapshot-broker", "Workload Identity → short-lived Blob SAS", k8s_style("pod"), fill="#ede9fe", stroke="#c4b5fd")
    p.edge(asc, api, "watches", ex=(0.9, 0), en=(0.25, 1), pts=[(613, 340), (552, 340)])
    p.edge(mgr, api, "watches + admits", ex=(0.5, 0), en=(0.55, 1), pts=[(930, 340)])

    # Data path
    p.band(270, 540, 1430, 130, "Data path: access", k8s_style("svc"))
    laptop = p.raw(img_style(AZ + "general/Browser.svg"), 30, 575, 64, 52)
    p.text(10, 630, 130, 50, "AI agent / user<br>(browser)", fs=12, align="center", color="#111827")
    portal = p.card(700, 575, 560, 76, "sandbox-portal  (Kata Sandbox Studio)", "HTTP → session pod IP :8080  ·  /exec  /state  /note", k8s_style("deploy"))
    p.edge(laptop, portal, "agent requests  (port-forward :8080)", ex=(1, 0.5), en=(0, 0.5), pts=[(400, 601), (400, 613)])


    # Runtime
    rt = p.band(170, 690, 1530, 320, "Runtime: isolation", img_style(AZ + "compute/VM_Scale_Sets.svg"), "node pool katapool  ·  --workload-runtime KataVmIsolation")
    p.icon(img_style(KATA_LOGO), 1520, 702, 160, 38)
    rc = p.card(190, 790, 300, 76, "RuntimeClass", "kata-vm-isolation-v2  (handler kata-v2)", img_style(AZ + "compute/Container_Instances.svg"))
    nw = p.card(190, 900, 300, 86, "pod-snapshot-node-worker", "DaemonSet: checkpoint / stage<br>via the Kata shim", k8s_style("ds"), fill="#ede9fe", stroke="#c4b5fd")

    vm1 = p.group(530, 760, 260, 230, "micro-VM", GREEN, k8s_style("pod"))
    p.card(545, 800, 230, 70, "warm sandbox", "idle, pre-initialized", k8s_style("pod"), POD_FILL, POD_STROKE, fs=13)
    p.text(545, 880, 230, 100, "SandboxWarmPool keeps N of these booted and past the 30 s agent bootstrap", fs=11)
    vm2 = p.group(810, 760, 280, 230, "micro-VM", GREEN, k8s_style("pod"))
    sess = p.card(825, 800, 250, 80, "sandbox pod (session)", "python agent · own guest kernel<br>RAM: notes, task, journal", k8s_style("pod"), POD_FILL, POD_STROKE, fs=13)
    p.text(825, 890, 250, 90, "Snapshot captures guest RAM + vCPU state<br>+ container filesystem + emptyDir(Memory)", fs=11)
    vm3 = p.group(1110, 760, 290, 230, "micro-VM (restored)", PURPLE, k8s_style("pod"))
    rest = p.card(1125, 800, 260, 80, "restored sandbox pod", "same process · same session id<br>Ready in ≈5 s (no boot, no init)", k8s_style("pod"), "#e9d5ff", PURPLE, fs=13)
    p.text(1125, 890, 260, 90, "Sandbox with label<br>podsnapshot.aks.azure.com/restore=true<br>+ restore-from: ps-…", fs=11)
    p.text(1410, 760, 190, 230, "<b>Locked-down sandbox</b><br>✔ own Kata v2 micro-VM & kernel<br>✔ no service-account token<br>✔ no service links<br>"
           "✔ runs only on katapool<br>✔ restore needs RBAC verb <i>restore</i><br>✘ PVC / disk emptyDir not live<br>&nbsp;&nbsp;&nbsp;in Kata v2 (preview)<br>"
           "➜ add NetworkPolicy egress lock", fs=12)
    p.edge(rc, vm1, "", ex=(1, 0.5), en=(0, 0.3))
    p.edge(vm1, vm2, "② claim (≈0.4 s)", AMBER, width=3, ex=(1, 0.2), en=(0, 0.2))
    p.edge(portal, sess, "proxies requests", ex=(0.55, 1), en=(0.5, 0), pts=[(1008, 720)])

    # Azure
    az = p.band(170, 1030, 1530, 165, "Azure", img_style(AZ + "general/Resource_Groups.svg"), "rg-sandbox-kata  ·  West Central US")
    pe = p.card(560, 1100, 280, 76, "Private Endpoint (blob)", "subnet kata-snet-pe · private DNS", img_style(AZ + "networking/Private_Endpoint.svg"))
    st = p.card(870, 1100, 300, 76, "Storage account", "container pod-snapshots · no shared key<br>public network access disabled", img_style(AZ + "storage/Storage_Accounts.svg"))
    mi = p.card(1200, 1100, 245, 76, "Managed identity", "broker · federated credential", img_style(AZ + "identity/Managed_Identities.svg"))
    en = p.card(1465, 1100, 220, 76, "Microsoft Entra ID", "OIDC token exchange", img_style(AZ + "identity/Azure_Active_Directory.svg"))
    p.edge(nw, pe, "③ snapshot upload  /  ④ restore download", RED, width=3, ex=(1, 0.75), en=(0, 0.5), pts=[(520, 965), (520, 1138)])
    p.edge(pe, st, "", RED, width=3, both=True)
    p.edge(st, rest, "④ restore", RED, width=3, ex=(0.85, 0), en=(0.5, 1), pts=[(1125, 1010), (1255, 1010)])
    p.edge(sess, nw, "③ checkpoint", RED, dashed=True, ex=(0, 0.85), en=(1, 0.3), pts=[(800, 868), (800, 926)])
    p.edge(brk, mi, "Workload Identity", PURPLE, dashed=True, ex=(0.85, 1), en=(0.5, 0), pts=[(1608, 520), (1608, 1050), (1322, 1050)])
    p.edge(mi, en, "", PURPLE, dashed=True)
    p.edge(nw, brk, "SAS (mTLS)", PURPLE, dashed=True, ex=(0, 0.5), en=(0.5, 1), pts=[(180, 943), (180, 525), (1440, 525)])
    p.text(30, 410, 130, 120, "<b>① create</b><br>Sandbox or<br>SandboxClaim<br>via the API", fs=12, color="#111827", align="center")
    return p


# ======================================================================== page 2: Azure deployment
def deployment():
    p = Page("2 - Azure deployment", 1720, 1000)
    p.text(20, 8, 1300, 40, "Azure deployment  ·  sandbox-kata-aks-v2", fs=24, color="#111827", bold=True)
    p.icon(img_style(AZ + "containers/Kubernetes_Services.svg"), 1330, 8, 44, 40)
    p.icon(img_style(KATA_LOGO), 1390, 12, 150, 36)
    p.icon(img_style(AS_LOGO), 1560, 2, 80, 52)

    # left column
    arm = p.card(20, 150, 230, 96, "Azure Resource Manager", "az aks / az k8s-extension<br>(scripts/*.sh)", img_style(AZ + "general/Management_Portal.svg"))
    lap = p.card(20, 560, 230, 110, "Laptop", "browser + kubectl<br>port-forward :8080", img_style(AZ + "general/Dev_Console.svg"))

    region = p.band(280, 60, 1420, 920, "Azure region: West Central US", img_style(AZ + "general/Resource_Groups.svg"), "resource group rg-sandbox-kata", fill="#f0f7ff", stroke="#7aa7d9")
    vnet = p.band(300, 140, 1060, 820, "VNet kata-vnet", img_style(AZ + "networking/Virtual_Networks.svg"), "172.16.0.0/16", fill="#f8fafc", stroke="#a5b4c8", fs=16)
    aks = p.band(320, 215, 1020, 610, "AKS cluster  sandbox-kata-aks-v2", img_style(AZ + "containers/Kubernetes_Services.svg"),
                 "K8s 1.36 · CNI Overlay · OIDC + Workload Identity", fill="#ffffff", stroke="#a5b4c8", fs=16)
    cp = p.card(1010, 228, 310, 64, "AKS control plane", "(Azure managed)", k8s_style("control_plane"))

    sysg = p.band(340, 310, 330, 495, "Node pool: system", img_style(AZ + "compute/VM_Scale_Sets.svg"), "2 × D4ads_v6 · CriticalAddonsOnly", fill="#eef5ff", stroke="#93b4dc", fs=15)
    p.card(360, 395, 290, 64, "CoreDNS, konnectivity …", "AKS add-ons", k8s_style("deploy"))
    brk = p.card(360, 475, 290, 80, "pod-snapshot-broker", "Pod snapshot ext. · Workload Identity<br>mints scoped Blob SAS", k8s_style("pod"), fill="#ede9fe", stroke="#c4b5fd")

    kp = p.band(690, 310, 630, 495, "Node pool: katapool", img_style(AZ + "compute/VM_Scale_Sets.svg"), "2 × D4as_v6 · KataVmIsolation · kata-vm-isolation-v2", fill="#eef5ff", stroke="#93b4dc", fs=15)
    p.icon(img_style(KATA_LOGO), 1190, 322, 116, 28)
    asc = p.card(710, 390, 290, 64, "agent-sandbox-controller", "Agent Sandbox ext.", k8s_style("deploy"))
    mgr = p.card(1015, 390, 290, 64, "pod-snapshot-manager", "controllers + webhooks", k8s_style("deploy"), fill="#ede9fe", stroke="#c4b5fd")
    nw = p.card(710, 480, 290, 64, "pod-snapshot-node-worker", "DaemonSet (per Kata node)", k8s_style("ds"), fill="#ede9fe", stroke="#c4b5fd")
    portal = p.card(1015, 480, 290, 64, "sandbox-portal", "demo UI + API (runc)", k8s_style("deploy"))
    vm = p.group(710, 565, 595, 232, "Kata micro-VMs (Sandboxes)", GREEN, k8s_style("pod"), fill="#ffffff")
    sess = p.card(725, 603, 280, 78, "Sandbox session", "python agent :8080<br>own guest kernel", k8s_style("pod"), POD_FILL, POD_STROKE, fs=13)
    rest = p.card(1015, 603, 275, 78, "Restored sandbox", "restore-from: ps-…<br>same process", k8s_style("pod"), "#e9d5ff", PURPLE, fs=13)
    w1 = p.card(725, 700, 135, 82, "warm", "idle", k8s_style("pod"), POD_FILL, POD_STROKE, fs=13, dashed=True)
    w2 = p.card(870, 700, 135, 82, "warm", "idle", k8s_style("pod"), POD_FILL, POD_STROKE, fs=13, dashed=True)
    p.text(1015, 700, 280, 90, "<b>SandboxWarmPool</b> replicas=2<br>claim hands over a ready VM in ≈0.4 s; the pool boots a replacement", fs=11)

    pesub = p.band(320, 845, 1020, 100, "subnet kata-snet-pe", img_style(AZ + "networking/Subnet.svg"), "172.16.2.0/24", fill="#ffffff", stroke="#a5b4c8", fs=14)
    pe = p.card(720, 860, 300, 70, "Private Endpoint (blob)", "172.16.2.4", img_style(AZ + "networking/Private_Endpoint.svg"))

    # right column inside region
    st = p.card(1380, 820, 300, 100, "Storage account", "stkatasnap… · pod-snapshots<br>no shared key · no public access", img_style(AZ + "storage/Storage_Accounts.svg"))
    dns = p.card(1380, 690, 300, 76, "Private DNS zone", "privatelink.blob.core.windows.net", img_style(AZ + "networking/DNS_Zones.svg"))
    bmi = p.card(1380, 480, 300, 90, "Managed identity", "pod-snapshot-broker-demo<br>Storage Blob Data Contributor", img_style(AZ + "identity/Managed_Identities.svg"))
    ami = p.card(1380, 230, 300, 90, "Managed identity", "kata-sandbox-aks-mi (cluster)<br>Network Contributor on VNet", img_style(AZ + "identity/Managed_Identities.svg"))
    entra = p.card(1380, 345, 300, 90, "Microsoft Entra ID", "federated credential<br>(AKS OIDC issuer) · global", img_style(AZ + "identity/Azure_Active_Directory.svg"))
    lck = p.raw("rounded=1;arcSize=6;html=1;fillColor=#f9fafb;strokeColor=#d1d5db;", 20, 330, 230, 150)
    p.text(30, 336, 215, 140, "<b>🔒 Locked-down sandbox</b><br>✔ no service-account token<br>✔ no service links · Kata VM<br>✔ restore only via RBAC verb<br>"
           "➜ add NetworkPolicy egress lock", fs=12, color="#111827")

    p.edge(lap, portal, "port-forward :8080", ex=(1, 0.5), en=(0.5, 0), pts=[(678, 615), (678, 467), (1160, 467)])
    p.edge(portal, rest, "HTTP :8080", ex=(0.5, 1), en=(0.5, 0))
    p.edge(arm, cp, "installs extensions", GREY, dashed=True, ex=(1, 0.6), en=(0.5, 0), pts=[(1165, 208)])
    p.edge(nw, pe, "snapshot ↑ / restore ↓", RED, width=3, ex=(0, 0.5), en=(0, 0.5), pts=[(698, 512), (698, 895)])
    p.edge(pe, st, "private link", RED, width=3, both=True, ex=(1, 0.5), en=(0, 0.5), pts=[(1360, 895), (1360, 870)])
    p.edge(pe, dns, "", BLUE, dashed=True, width=1, ex=(1, 0.2), en=(0, 0.5), pts=[(1350, 874), (1350, 728)])
    p.edge(brk, bmi, "Workload Identity", PURPLE, dashed=True, ex=(0.5, 1), en=(0, 0.75), pts=[(505, 815), (1370, 815), (1370, 547)])
    p.edge(bmi, entra, "token exchange", PURPLE, dashed=True, ex=(0.5, 0), en=(0.5, 1))
    p.edge(w2, sess, "claim", AMBER, width=3, ex=(0.5, 0), en=(0.75, 1))
    return p


# ======================================================================== page 3: lifecycles
def lifecycles():
    p = Page("3 - Lifecycles", 1720, 560)
    p.text(20, 8, 1300, 40, "Session lifecycles: cold start · warm pool · hibernate / resume", fs=24, color="#111827", bold=True)
    p.icon(img_style(AS_LOGO), 1560, 2, 80, 52)
    lanes = [
        ("Cold start", "≈33 s", "#dbeafe", "#1d4ed8",
         ["Sandbox created", "pod scheduled on katapool", "Kata v2 micro-VM boots", "agent bootstrap (30 s)", "Ready"]),
        ("Warm pool claim", "≈0.4 s", "#fef3c7", AMBER,
         ["SandboxWarmPool keeps N Ready", "SandboxClaim created", "Ready Sandbox handed over", "pool boots a replacement"]),
        ("Snapshot (hibernate)", "≈5-10 s", "#fee2e2", RED,
         ["PodSnapshotManualTrigger", "manager → NodeOperation", "VM paused + checkpoint", "upload to Blob via broker SAS", "PodSnapshot Ready", "delete Sandbox"]),
        ("Restore (resume)", "≈5 s", "#ede9fe", PURPLE,
         ["Sandbox restore-from: ps-…", "webhook: RBAC restore + identity", "pin same VM SKU, gate pod", "stage from Blob to node", "VM resumes: same process", "Ready"]),
    ]
    for li, (name, t, fill, stroke, steps) in enumerate(lanes):
        y = 80 + li * 115
        p.card(20, y, 210, 80, name, f"<b>{t}</b>", None, fill, stroke, fs=16)
        prev = None
        for si, s in enumerate(steps):
            b = p.card(255 + si * 245, y + 8, 225, 64, s, "", None, "#ffffff", stroke, fs=13)
            if prev:
                p.edge(prev, b, "", stroke)
            prev = b
    return p


# ======================================================================== page 4: Agent Workspaces (solution 2)
GH_LOGO = logo("github.svg")


def workspaces():
    p = Page("4 - Agent Workspaces", 1900, 1080)
    p.text(20, 8, 1400, 40, "Solution 2 · Agent Workspaces: browser & coding agents in AIO Sandbox micro-VMs", fs=24, color="#111827", bold=True)
    p.icon(img_style(AZ + "containers/Kubernetes_Services.svg"), 1530, 8, 44, 40)
    p.icon(img_style(KATA_LOGO), 1585, 12, 130, 32)
    p.icon(img_style(AS_LOGO), 1725, 2, 70, 46)
    p.icon(img_style(AIO_ICON), 1810, 2, 50, 50)

    # left column
    lap = p.card(20, 230, 230, 100, "Laptop", "browser → portal<br>port-forward :8081", img_style(AZ + "general/Dev_Console.svg"))
    p.raw("rounded=1;arcSize=6;html=1;fillColor=#f9fafb;strokeColor=#d1d5db;", 20, 380, 230, 250)
    p.text(30, 388, 215, 240, "<b>🔒 Trust boundary</b><br><b>Orchestrator</b> holds every credential: Entra tokens (Workload Identity) and the GitHub token (Key Vault).<br><br>"
           "<b>Workspace VM</b> has none: no SA token, no Azure identity, no GitHub token. API, VNC, VS Code and MCP need the per-namespace API key.<br><br>"
           "Prompt injection can only damage a disposable VM.", fs=11, color="#111827")
    p.raw("rounded=1;arcSize=6;html=1;fillColor=#f9fafb;strokeColor=#d1d5db;", 20, 660, 230, 170)
    p.text(30, 668, 215, 160, "<b>⏱ Measured</b><br>warm-pool claim ≈0.6 s<br>browser task 50–65 s<br>coding task + PR ≈70 s<br>50–110K prompt tokens / task<br>safety TTL 60 min per claim",
           fs=12, color="#111827")

    region = p.band(280, 60, 1290, 1000, "Azure region: West Central US", img_style(AZ + "general/Resource_Groups.svg"), "resource group rg-sandbox-kata", fill="#f0f7ff", stroke="#7aa7d9")
    p.band(300, 140, 1000, 900, "VNet kata-vnet", img_style(AZ + "networking/Virtual_Networks.svg"), "172.16.0.0/16", fill="#f8fafc", stroke="#a5b4c8", fs=16)
    p.band(320, 210, 960, 640, "AKS sandbox-kata-aks-v2 · namespace agent-workspaces", img_style(AZ + "containers/Kubernetes_Services.svg"),
           "node pool katapool (KataVmIsolation)", fill="#ffffff", stroke="#a5b4c8", fs=16)
    p.icon(img_style(KATA_LOGO), 1150, 222, 116, 28)

    # col A: Agent Sandbox API objects
    p.card(340, 290, 280, 44, "SandboxTemplate aio-workspace", "", DOC, badge=CORE, fs=12)
    p.card(340, 342, 280, 44, "SandboxWarmPool aio-pool", "", DOC, badge=EXT, fs=12)
    claim = p.card(340, 394, 280, 44, "SandboxClaim (one per task)", "", DOC, badge=EXT, fs=12)
    p.card(340, 446, 280, 44, "agent-sandbox-controller", "", k8s_style("deploy"), fs=12)
    # col B: supporting objects
    p.card(650, 290, 280, 50, "Secret aio-api-key", "SANDBOX_API_KEY for AIO", k8s_style("secret"), fs=12)
    p.card(650, 350, 280, 50, "DaemonSet aio-prepull", "3.4 GB image on every Kata node", k8s_style("ds"), fs=12)
    # col C: orchestrator
    orch = p.card(960, 290, 300, 200, "workspaces-portal (orchestrator)",
                  "runc pod · Python stdlib<br>portal UI + agent loop<br>LLM tool calls → AIO HTTP API<br>reverse proxy for VNC / VS Code<br>Workload Identity · Recreate",
                  k8s_style("deploy"), fs=14)

    # Kata micro-VMs
    vms = p.group(340, 510, 920, 290, "Kata v2 micro-VMs · AIO Sandbox (one per task)", GREEN, k8s_style("pod"))
    warm = p.card(360, 555, 135, 120, "warm", "pre-booted<br>aio-pool", img_style(AIO_ICON), "#fff7ed", POD_STROKE, fs=13, dashed=True)
    bro = p.card(525, 555, 300, 120, "Browser workspace", "Chromium · VNC desktop<br>VS Code · MCP · :8080 API<br>kept for follow-up or released", img_style(AIO_ICON), "#fff7ed", POD_STROKE, fs=14)
    cod = p.card(840, 555, 300, 120, "Coding workspace", "git clone · edit · npm test<br>no credentials inside<br>deleted right after the PR", img_style(AIO_ICON), "#fff7ed", POD_STROKE, fs=14)
    p.text(360, 690, 600, 24, "<b>Coding task: one sandbox per request</b>", fs=13, color=GREEN)
    steps = ["SandboxClaim ≈0.6 s", "public git clone", "LLM ⇄ AIO API: edit + run tests", "collect diff", "orchestrator opens PR", "claim deleted → VM gone"]
    prev = None
    for i, s in enumerate(steps):
        b = p.card(360 + i * 147, 722, 135, 56, s, "", None, "#ffffff", GREEN, fs=11)
        if prev:
            p.edge(prev, b, "", GREEN, width=1)
        prev = b

    # private endpoint subnet
    p.band(320, 880, 960, 130, "subnet kata-snet-pe", img_style(AZ + "networking/Subnet.svg"), "172.16.2.0/24", fill="#ffffff", stroke="#a5b4c8", fs=14)
    pe = p.card(900, 925, 300, 64, "Private Endpoint (vault)", "", img_style(AZ + "networking/Private_Endpoint.svg"))

    # right column inside the region
    mi = p.card(1320, 180, 235, 90, "Managed identity", "workspaces-orchestrator-mi<br>OpenAI User · KV Secrets User", img_style(AZ + "identity/Managed_Identities.svg"), fs=13)
    dns = p.card(1320, 760, 235, 76, "Private DNS zone", "privatelink.vaultcore.azure.net", img_style(AZ + "networking/DNS_Zones.svg"), fs=13)
    kv = p.card(1320, 900, 235, 100, "Key Vault", "github-token<br>RBAC · public access off", img_style(AZ + "security/Key_Vaults.svg"), fs=13)

    # outside the VNet
    p.band(1595, 120, 290, 580, "Outside the VNet", None, "", fill="#fafafa", stroke="#d1d5db", fs=16)
    entra = p.card(1610, 180, 260, 90, "Microsoft Entra ID", "federated credential<br>(AKS OIDC issuer)", img_style(AZ + "identity/Azure_Active_Directory.svg"), fs=13)
    aoai = p.card(1610, 300, 260, 90, "Azure OpenAI in Foundry", "ly-foundry · Sweden Central<br>kata-gpt-4-1 (gpt-4.1)", img_style(AZ + "ai_machine_learning/Azure_OpenAI.svg"), fs=13)
    gh = p.card(1610, 410, 260, 90, "GitHub", "lyantovski/aks-store-demo<br>branch agent/&lt;task&gt; + PR", img_style(GH_LOGO), fs=13)
    web = p.card(1610, 570, 260, 90, "Internet", "web pages for the browser agent<br>public clone · npm registry", img_style(AZ + "general/Browser.svg"), fs=13)

    # edges
    p.edge(lap, orch, "port-forward :8081", ex=(1, 0.5), en=(0.5, 0), pts=[(1110, 280)])
    p.edge(orch, claim, "create / delete SandboxClaim", AMBER, width=2, ex=(0, 0.63), en=(1, 0.5))
    p.edge(warm, bro, "", AMBER, width=3, ex=(1, 0.5), en=(0, 0.5))
    p.edge(orch, cod, "AIO API (pod IP) + X-AIO-API-Key", BLUE, width=3, ex=(0.2, 1), en=(0.6, 0))
    p.edge(orch, bro, "", BLUE, width=3, ex=(0.05, 1), en=(0.78, 0), pts=[(975, 500), (759, 500)])
    p.edge(orch, mi, "Workload Identity", PURPLE, dashed=True, ex=(1, 0.1), en=(0, 0.5), pts=[(1290, 310), (1290, 225)])
    p.edge(mi, entra, "token exchange", PURPLE, dashed=True, ex=(1, 0.5), en=(0, 0.5))
    p.edge(orch, aoai, "chat completions + tools", BLUE, width=3, ex=(1, 0.35), en=(0, 0.667))
    p.edge(orch, gh, "push branch · open PR", GREEN, width=3, ex=(1, 0.75), en=(0, 0.333))
    p.edge(vms, web, "browse · clone · npm", GREY, dashed=True, ex=(1, 0.4), en=(0, 0.75))
    p.edge(orch, pe, "", RED, width=2, ex=(1, 0.9), en=(0.5, 0), pts=[(1290, 470), (1290, 868), (1050, 868)])
    p.edge(pe, kv, "github-token", RED, width=2, both=True, ex=(1, 0.5), en=(0, 0.57))
    p.edge(pe, dns, "", BLUE, dashed=True, width=1, ex=(0.95, 0), en=(0, 0.72), pts=[(1185, 815)])
    return p


# ======================================================================== pages 5-6: sequence flows
def sequence(name, title, cols, steps, cards):
    """cols: (title, subtitle, [icon styles], fill, stroke). steps: ('phase', label, sub, color) | ('msg', a, b, text, color[, kind])
    | ('note', col, text, color[, width]) | ('loop', text) | ('endloop',)."""
    W, LEFT = 1900, 250
    colw = (W - 20 - LEFT) / len(cols)
    cx = [LEFT + colw * (i + 0.5) for i in range(len(cols))]
    p = Page(name, W, 100)
    p.text(20, 8, 1500, 40, title, fs=24, color="#111827", bold=True)
    p.icon(img_style(AZ + "containers/Kubernetes_Services.svg"), 1530, 8, 44, 40)
    p.icon(img_style(KATA_LOGO), 1585, 12, 130, 32)
    p.icon(img_style(AS_LOGO), 1725, 2, 70, 46)
    p.icon(img_style(AIO_ICON), 1810, 2, 50, 50)

    # --- layout pass
    y, phases, loops, items = 222, [], [], []
    for s in steps:
        k = s[0]
        if k == "phase":
            if phases:
                phases[-1][1] = y + 14
            y += 22
            phases.append([y, None, s[1], s[2], s[3]])
            y += 6
        elif k == "msg":
            y += 38
            items.append(("msg", y) + s[1:])
        elif k == "note":
            y += 14
            items.append(("note", y) + s[1:])
            y += 40
        elif k == "loop":
            y += 12
            loops.append([y, None, s[1]])
            y += 18
        elif k == "endloop":
            y += 22
            loops[-1][1] = y
            y += 4
    phases[-1][1] = y + 24
    end = y + 30

    # --- draw: phase bands, loop frames, lifelines, headers, messages
    for y0, y1, label, sub, color in phases:
        p.raw(f"rounded=0;html=1;fillColor={color};strokeColor=none;opacity=35;", 20, y0, W - 40, y1 - y0)
        p.raw(f"rounded=1;arcSize=6;html=1;fillColor=#ffffff;strokeColor={BAND_STROKE};", 28, y0 + 8, LEFT - 48, min(96, y1 - y0 - 16))
        p.text(36, y0 + 14, LEFT - 64, 90, f"<b>{label}</b><br><span style='color:#4b5563'>{sub}</span>", fs=13, color="#111827")
    for y0, y1, label in loops:
        p.raw("rounded=0;html=1;fillColor=none;strokeColor=#6b7280;dashed=1;strokeWidth=1.5;", LEFT + 6, y0, W - LEFT - 40, y1 - y0)
        p.raw("shape=card;size=10;html=1;fillColor=#f3f4f6;strokeColor=#6b7280;fontSize=11;fontStyle=1;align=left;spacingLeft=6;",
              LEFT + 6, y0, 300, 20, html.escape(label))
    for x in cx:
        p.raw("html=1;strokeColor=#9ca3af;dashed=1;strokeWidth=1.5;endArrow=none;shape=line;direction=south;", x - 1, 205, 2, end - 205)
    for i, (t, sub, icons, fill, stroke) in enumerate(cols):
        x0 = cx[i] - colw / 2 + 10
        p.raw(f"rounded=1;arcSize=8;html=1;fillColor={fill};strokeColor={stroke};strokeWidth=1.5;", x0, 70, colw - 20, 135)
        sizes = [ic if isinstance(ic, tuple) else (ic, 44) for ic in icons]
        ix = cx[i] - (sum(w for _, w in sizes) + 8 * (len(sizes) - 1)) / 2
        for st, w in sizes:
            p.icon(st, ix, 80, w, 44)
            ix += w + 8
        p.text(x0 + 4, 128, colw - 28, 74, f"<b>{t}</b><br><span style='font-size:11px;color:#374151'>{sub}</span>", fs=13, color="#111827", align="center")
    for it in items:
        if it[0] == "msg":
            _, yy, a, b, text, color, *rest = it
            reply = bool(rest and rest[0] == "reply")
            x1 = cx[a] + (6 if b > a else -6)
            x2 = cx[b] + (-6 if b > a else 6)
            p.arrow(x1, yy, x2, yy, text, color, dashed=reply, width=1.5 if reply else 2, end="open" if reply else "block")
        else:
            _, yy, col, text, color, *rest = it
            w = rest[0] if rest else 300
            x0 = min(max(cx[col] - w / 2, LEFT + 10), W - 30 - w)
            p.raw(f"rounded=1;arcSize=12;html=1;fillColor=#ffffff;strokeColor={color};strokeWidth=1.5;whiteSpace=wrap;fontSize=11;fontColor=#111827;",
                  x0, yy, w, 34, html.escape(text, quote=False))

    # --- explanation cards
    cw = (W - 40 - 20 * (len(cards) - 1)) / len(cards)
    for i, (t, body) in enumerate(cards):
        x0 = 20 + i * (cw + 20)
        p.raw(f"rounded=1;arcSize=4;html=1;fillColor=#f9fafb;strokeColor=#d1d5db;", x0, end + 20, cw, 115)
        p.text(x0 + 12, end + 28, cw - 24, 160, f"<b style='font-size:14px'>{t}</b><br>{body}", fs=12, color="#111827")
    p.h = end + 150
    return p


USER = ("User · portal UI", "browser on the laptop<br>port-forward :8081", [img_style(AZ + "general/Dev_Console.svg")], "#f3f4f6", "#9ca3af")
ORCH = ("Orchestrator", "workspaces-portal (runc)<br>agent loop · holds credentials", [k8s_style("deploy")], CARD_FILL, CARD_STROKE)
K8S = ("Kubernetes API + Agent Sandbox", "SandboxClaim → warm pool<br>agent-sandbox-controller",
       [img_style(AZ + "containers/Kubernetes_Services.svg"), img_style(AS_LOGO)], "#ede9fe", "#c4b5fd")
AIO = ("AIO Sandbox workspace", "Kata v2 micro-VM · own kernel<br>API :8080 + X-AIO-API-Key", [img_style(AIO_ICON), (img_style(KATA_LOGO), 120)], "#fff7ed", POD_STROKE)
ENTRA = ("Microsoft Entra ID", "Workload Identity<br>federated credential", [img_style(AZ + "identity/Azure_Active_Directory.svg")], "#e0f2fe", "#7dd3fc")
AOAI = ("Azure OpenAI in Foundry", "kata-gpt-4-1 (gpt-4.1)<br>chat completions + tools", [img_style(AZ + "ai_machine_learning/Azure_OpenAI.svg")], "#e0f2fe", "#7dd3fc")
WEB = ("Internet", "web sites the agent<br>browses", [img_style(AZ + "general/Browser.svg")], "#f3f4f6", "#9ca3af")
KV = ("Key Vault", "github-token<br>via Private Endpoint", [img_style(AZ + "security/Key_Vaults.svg")], "#fee2e2", "#fca5a5")
GH = ("GitHub", "lyantovski/aks-store-demo<br>REST API", [img_style(GH_LOGO)], "#dcfce7", "#86efac")

PH_CLAIM, PH_LOOP, PH_OUT, PH_PREP, PH_PR, PH_END = "#fef3c7", "#dbeafe", "#dcfce7", "#ffedd5", "#fce7f3", "#e5e7eb"


def browser_flow():
    U, O, K, A, E, L, I = range(7)
    steps = [
        ("phase", "A · Claim a workspace", "≈0.6 s from the warm pool", PH_CLAIM),
        ("msg", U, O, "1  POST /api/tasks {kind: browser, prompt, keep_workspace}", "#111827"),
        ("msg", O, K, "2  create SandboxClaim bro-…", AMBER),
        ("note", K, "warmPoolRef: aio-pool · shutdownPolicy: Delete · shutdownTime: now + 60 min (safety TTL)", AMBER, 380),
        ("note", K, "controller binds an already-running warm Sandbox: the Kata VM is booted and AIO is up, so nothing waits for a boot", PURPLE, 380),
        ("msg", K, O, "3  Sandbox Ready + pod IP", AMBER, "reply"),
        ("msg", O, A, "4  GET /v1/sandbox  (X-AIO-API-Key)", BLUE),
        ("msg", A, O, "ready", BLUE, "reply"),
        ("phase", "B · Agent loop", "≤25 tool calls<br>420 s time budget", PH_LOOP),
        ("msg", O, E, "5  projected SA token → Entra access token (cached)", PURPLE),
        ("msg", E, O, "token for cognitiveservices.azure.com", PURPLE, "reply"),
        ("loop", "loop · until the model calls finish()"),
        ("msg", O, L, "6  chat completions: system prompt + task + browser tools + newest screenshot", PURPLE),
        ("msg", L, O, "7  tool_call: navigate · read_page · find_text · get_elements · click · fill · press_key · scroll · screenshot", PURPLE, "reply"),
        ("msg", O, A, "8  /v1/browser/page/*  (pod IP, API key)", BLUE),
        ("note", A, "Chromium inside the micro-VM performs the action (visible live on the VNC desktop)", BLUE, 330),
        ("msg", A, I, "9  HTTPS page load", GREY),
        ("msg", I, A, "HTML", GREY, "reply"),
        ("msg", A, O, "10  result: markdown slice · indexed elements · JPEG screenshot", BLUE, "reply"),
        ("note", O, "context control: older results truncated · only newest image kept · same call 3× → hint · budget → forced finish", BLUE, 400),
        ("msg", O, U, "11  live step + screenshot (UI polls /api/tasks/{id})", "#111827", "reply"),
        ("endloop",),
        ("phase", "C · Answer and hand-off", "keep the workspace<br>or release it", PH_OUT),
        ("msg", L, O, "12  finish(answer with cited URLs)", PURPLE, "reply"),
        ("msg", O, U, "13  answer · steps · token usage", "#111827", "reply"),
        ("msg", U, O, "14  Live VNC / VS Code:  /s/<sandbox>/vnc · /code-server", "#111827"),
        ("msg", O, A, "15  reverse proxy HTTP + WebSocket (key injected)", BLUE),
        ("msg", U, O, "16  Release workspace (automatic if keep is off or the task failed)", "#111827"),
        ("msg", O, K, "17  delete SandboxClaim", AMBER),
        ("note", K, "Sandbox and pod deleted → Kata VM destroyed · warm pool already holds the next VM", AMBER, 380),
    ]
    cards = [
        ("What the user sees", "Browser agent tab: live screenshot from the VM after every step, the tool-call log, the final answer with sources, timings and token usage. "
                               "Buttons open Live VNC and VS Code of the same micro-VM."),
        ("Why it is safe", "The model only ever talks to the orchestrator. The VM has no ServiceAccount token, no Azure identity and no GitHub token, so a "
                           "prompt-injected page can at most misuse its own disposable browser."),
        ("Why it is fast", "Warm pool: the claim adopts a VM that already booted Chromium, so the first navigate runs ≈1 s after the request. "
                           "The pre-pull DaemonSet keeps the 3.4 GB image on every Kata node."),
        ("Why it is cheap", "Context control keeps a task at 50–110K prompt tokens instead of ~850K: paginated read_page, find_text, filtered "
                            "get_elements, a single screenshot in context and a loop guard."),
    ]
    return sequence("5 - Browser agent flow", "Browser / computer-use agent: end-to-end flow", [USER, ORCH, K8S, AIO, ENTRA, AOAI, WEB], steps, cards)


def coding_flow():
    U, O, K, A, L, V, G = range(7)
    steps = [
        ("phase", "A · Claim a workspace", "≈0.6 s from the warm pool", PH_CLAIM),
        ("msg", U, O, "1  POST /api/tasks {kind: coding, prompt}", "#111827"),
        ("msg", O, K, "2  create SandboxClaim cod-…", AMBER),
        ("note", K, "binds a pre-booted AIO Sandbox from aio-pool · shutdownTime now + 60 min", AMBER, 380),
        ("msg", K, O, "3  Sandbox Ready + pod IP", AMBER, "reply"),
        ("phase", "B · Prepare the repo", "≈3 s", PH_PREP),
        ("msg", O, A, "4  /v1/shell/exec: git clone --depth 1 …/aks-store-demo", BLUE),
        ("msg", A, G, "5  public HTTPS clone, no credentials", GREY),
        ("msg", G, A, "repository", GREY, "reply"),
        ("note", A, ".tap/ coverage/ node_modules/ … added to .git/info/exclude", BLUE, 330),
        ("msg", A, O, "6  base commit SHA", BLUE, "reply"),
        ("phase", "C · Agent loop", "≤30 tool calls<br>900 s time budget", PH_LOOP),
        ("note", O, "Entra token for Azure OpenAI via Workload Identity (cached)", PURPLE, 330),
        ("loop", "loop · until the model calls finish()"),
        ("msg", O, L, "7  chat completions: system prompt + task + coding tools", PURPLE),
        ("msg", L, O, "8  tool_call: run_shell · read_file · write_file · str_replace", PURPLE, "reply"),
        ("msg", O, A, "9  /v1/shell/exec · /v1/file/*", BLUE),
        ("note", A, "inside the VM: ls · grep · edit routes/version.js · add test · npm ci && npm test", BLUE, 360),
        ("msg", A, O, "10  output + exit code (e.g. 12/12 tests pass)", BLUE, "reply"),
        ("msg", O, U, "11  live steps", "#111827", "reply"),
        ("endloop",),
        ("msg", L, O, "12  finish(pr_title, pr_body)", PURPLE, "reply"),
        ("phase", "D · Publish the pull request", "done by the orchestrator,<br>not by the sandbox", PH_PR),
        ("msg", O, A, "13  git add -A · status · read changed files · git diff", BLUE),
        ("msg", A, O, "changed files + diff", BLUE, "reply"),
        ("msg", O, V, "14  GET secret github-token (Entra token, Private Endpoint)", RED),
        ("msg", V, O, "token: stays in the orchestrator, never sent to the VM", RED, "reply"),
        ("msg", O, G, "15  Git Data API: blobs → tree → commit (parent = base SHA) → ref agent/<task> → POST /pulls", GREEN),
        ("msg", G, O, "16  PR #N URL", GREEN, "reply"),
        ("phase", "E · Tear down", "one sandbox per request<br>(optional human review)", PH_END),
        ("note", A, "optional keep_workspace: reviewer opens VS Code in the same VM (/s/<sandbox>/code-server/?folder=/home/gem/repo), "
                    "inspects the change and re-runs the tests, then clicks Release", BLUE, 520),
        ("msg", O, K, "17  delete SandboxClaim (right after the PR, or on Release)", AMBER),
        ("note", K, "Sandbox + pod deleted → Kata VM and its in-RAM repo copy destroyed · warm pool refills", AMBER, 380),
        ("msg", O, U, "18  PR link · diff · pipeline claim → clone → agent + tests → PR → deleted", "#111827", "reply"),
    ]
    cards = [
        ("What the user sees", "Coding agent tab: pipeline badges, the PR link (for example aks-store-demo#10), the full diff, the agent's summary "
                               "and every shell command with its output."),
        ("Credential split", "The sandbox clones a public repo and runs untrusted code and tests. Only the orchestrator reads the GitHub token "
                             "(Key Vault over a Private Endpoint) and pushes the diff through the GitHub REST API."),
        ("One sandbox per request", "Each task gets a fresh micro-VM with a clean clone. The claim is deleted right after the PR, and if the "
                                    "orchestrator dies, shutdownTime deletes it after 60 min. Orphaned claims are released on restart."),
        ("Real result", "The orchestrator commits on top of the cloned base SHA to branch agent/&lt;task&gt; and opens the PR, so reviewers see "
                        "only the agent's change. Test artifacts are excluded via .git/info/exclude."),
    ]
    return sequence("6 - Coding agent flow", "Coding agent (one sandbox per request): end-to-end flow", [USER, ORCH, K8S, AIO, AOAI, KV, GH], steps, cards)


pages = [layers(), deployment(), lifecycles(), workspaces(), browser_flow(), coding_flow()]
with open(OUT, "w", encoding="utf-8", newline="\n") as f:
    f.write('<mxfile host="app.diagrams.net" type="device">' + "".join(pg.xml(f"arch{i}") for i, pg in enumerate(pages)) + "</mxfile>\n")
print("wrote", OUT)
