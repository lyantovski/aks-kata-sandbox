"""Records the Agent Workspaces demo videos (browser agent + coding agent) against the live cluster.

Each video: title card -> architecture diagram (components highlighted) -> flow diagram (phase by phase)
-> Kubernetes resources -> live portal run with captions and a live kubectl panel -> end card.

Requirements: the portal reachable on PORTAL (./scripts/agent-workspaces/run.sh), kubectl context on the
cluster, `pip install playwright imageio-ffmpeg` + `python -m playwright install chromium`.
Usage: PORTAL=http://localhost:8081 python docs/videos/record_demos.py [browser|coding|all]
       -> docs/videos/<name>.mp4 + poster .png. Coding runs open a real PR on GITHUB_REPO.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
IMG = ROOT / "docs" / "img"
OUT = ROOT / "docs" / "videos"
PORTAL = os.environ.get("PORTAL", "http://localhost:8081")
NS = os.environ.get("WS_NAMESPACE", "agent-workspaces")
W, H = 1600, 900

# ------------------------------------------------------------------ overlay injected into every page
OVERLAY = r"""
(() => {
  if (window.__recInit) return; window.__recInit = true;
  const css = `
  #rec-cap{position:fixed;left:24px;right:24px;bottom:18px;z-index:2147483646;background:rgba(15,23,42,.93);color:#f8fafc;
    font:500 19px/1.45 'Segoe UI',system-ui,sans-serif;padding:14px 20px;border-radius:12px;border-left:6px solid #38bdf8;
    box-shadow:0 8px 30px rgba(0,0,0,.35);display:none}
  #rec-cap b{color:#7dd3fc;font-weight:700;margin-right:8px} #rec-cap code{color:#fbbf24;font-family:Consolas,monospace}
  #rec-step{position:fixed;top:10px;left:50%;transform:translateX(-50%);z-index:2147483646;background:#0ea5e9;color:#fff;font:700 14px 'Segoe UI',sans-serif;
    padding:6px 12px;border-radius:999px;display:none;box-shadow:0 4px 14px rgba(0,0,0,.25)}
  #rec-k8s{position:fixed;top:56px;right:16px;width:590px;z-index:2147483645;background:rgba(2,6,23,.93);color:#d1fae5;
    font:12.5px/1.45 Consolas,'Cascadia Mono',monospace;padding:12px 14px;border-radius:10px;border:1px solid #334155;
    white-space:pre;display:none;box-shadow:0 8px 30px rgba(0,0,0,.4)}
  #rec-k8s .h{color:#fbbf24;font-weight:700}
  .rec-hl{position:absolute;z-index:2147483640;border:4px solid #f43f5e;border-radius:10px;
    box-shadow:0 0 0 9999px rgba(15,23,42,.45);pointer-events:none}`;
  window.__cap = (t, x) => { const e = document.getElementById('rec-cap'); if (!e) return; if (!t && !x) { e.style.display = 'none'; return; }
    e.innerHTML = (t ? `<b>${t}</b>` : '') + (x || ''); e.style.display = 'block'; };
  window.__step = (t) => { const e = document.getElementById('rec-step'); if (!e) return; e.textContent = t || ''; e.style.display = t ? 'block' : 'none'; };
  window.__k8s = (h) => { const e = document.getElementById('rec-k8s'); if (!e) return; e.innerHTML = h || ''; e.style.display = h ? 'block' : 'none'; };
  window.__hl = (sel, rects) => {   // rects in natural image pixels: [x, y, w, h]
    document.querySelectorAll('.rec-hl').forEach(n => n.remove());
    const img = document.querySelector(sel); if (!img || !rects) return;
    const r = img.getBoundingClientRect(), k = r.width / img.naturalWidth;
    for (const [x, y, w, h] of rects) { const d = document.createElement('div'); d.className = 'rec-hl';
      Object.assign(d.style, {left: (r.left + scrollX + x * k) + 'px', top: (r.top + scrollY + y * k) + 'px', width: (w * k) + 'px', height: (h * k) + 'px'});
      document.body.appendChild(d); }
  };
  const add = () => {
    if (!document.body || !document.head) return setTimeout(add, 50);
    const s = document.createElement('style'); s.textContent = css; document.head.appendChild(s);
    for (const id of ['rec-cap', 'rec-step', 'rec-k8s']) { const d = document.createElement('div'); d.id = id; document.body.appendChild(d); }
  };
  add();
})();
"""


# ------------------------------------------------------------------ live kubectl panel
class K8sWatch(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True)
        self.text, self.stop = "", False

    def run(self):
        while not self.stop:
            try:
                self.text = self.snapshot()
            except Exception as e:  # noqa: BLE001
                self.text = f"kubectl error: {e}"
            time.sleep(2)

    @staticmethod
    def kget(kind):
        out = subprocess.run(["kubectl", "-n", NS, "get", kind, "-o", "json"], capture_output=True, text=True, timeout=30)
        return json.loads(out.stdout or "{}").get("items", [])

    @staticmethod
    def ready(obj):
        return next((x["status"] for x in obj.get("status", {}).get("conditions", []) if x["type"] == "Ready"), "?")

    def snapshot(self):
        esc = lambda s: str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        lines = []
        for p in self.kget("sandboxwarmpools"):
            lines.append(f"SandboxWarmPool {p['metadata']['name']:<15} ready {p.get('status', {}).get('readyReplicas', 0)}/{p['spec'].get('replicas')}")
        claims = self.kget("sandboxclaims")
        for c in claims:
            sb = (c.get("status", {}).get("sandbox") or {}).get("name") or "-"
            gone = "  deleting" if c["metadata"].get("deletionTimestamp") else ""
            lines.append(f"SandboxClaim    {c['metadata']['name']:<15} -> {sb:<15} Ready={self.ready(c)}{gone}")
        if not claims:
            lines.append("SandboxClaim    (none)")
        for s in self.kget("sandboxes"):
            owner = (s["metadata"].get("ownerReferences") or [{}])[0].get("kind", "")
            role = "claimed" if owner == "SandboxClaim" else "warm"
            gone = "  deleting" if s["metadata"].get("deletionTimestamp") else ""
            lines.append(f"Sandbox         {s['metadata']['name']:<15} Ready={self.ready(s):<5} {role}{gone}")
        for p in self.kget("pods"):
            if p["spec"].get("runtimeClassName") != "kata-vm-isolation-v2":
                continue
            node = (p["spec"].get("nodeName") or "-").replace("aks-katapool-", "")
            phase = "Terminating" if p["metadata"].get("deletionTimestamp") else p["status"].get("phase", "?")
            lines.append(f"Pod             {p['metadata']['name']:<15} {phase:<11} Kata v2 VM  {node}")
        head = f"<span class='h'>$ kubectl -n {NS} get sandboxwarmpool,sandboxclaim,sandbox,pod</span>\n\n"
        return head + esc("\n".join(lines))


# ------------------------------------------------------------------ slides
def logo_uri(name):
    return (IMG / "logos" / name).as_uri()


def slide_html(body, extra_css=""):
    return f"""<!doctype html><html><head><meta charset="utf-8"><style>
    html,body{{margin:0;background:#0b1220;color:#e2e8f0;font-family:'Segoe UI',system-ui,sans-serif}}
    .center{{height:{H}px;display:flex;flex-direction:column;align-items:center;justify-content:center;text-align:center}}
    h1{{font-size:46px;margin:28px 0 10px;color:#f8fafc}} h2{{font-size:23px;font-weight:400;color:#94a3b8;margin:0}}
    .logos{{display:flex;gap:46px;align-items:center;background:#fff;padding:18px 34px;border-radius:16px}}
    .logos img{{height:64px}} .pill{{display:inline-block;background:#0ea5e9;color:#fff;border-radius:999px;padding:6px 16px;margin:6px;font-size:17px}}
    .diag img{{width:{W}px;display:block}}
    table{{border-collapse:collapse;font-size:16.5px;margin:0 auto}} td,th{{border-bottom:1px solid #1e293b;padding:8px 14px;text-align:left;vertical-align:top}}
    th{{color:#7dd3fc}} code{{color:#fbbf24;font-family:Consolas,monospace}} {extra_css}</style></head><body>{body}</body></html>"""


def title_slide(title, subtitle, pills):
    logos = "".join(f'<img src="{logo_uri(n)}">' for n in ("aks.svg", "kata.svg", "agent-sandbox.svg", "aio-logo-sm.png"))
    return slide_html(f"""<div class="center"><div class="logos">{logos}</div><h1>{title}</h1><h2>{subtitle}</h2>
      <div style="margin-top:26px">{''.join(f'<span class="pill">{p}</span>' for p in pills)}</div></div>""")


def image_slide(png):
    return slide_html(f'<div class="diag"><img id="d" src="{(IMG / png).as_uri()}"></div>', "html,body{background:#fff}")


def resources_slide(title, rows):
    trs = "".join(f"<tr><td><code>{k}</code></td><td>{n}</td><td>{w}</td></tr>" for k, n, w in rows)
    return slide_html(f"""<div style="padding:34px 60px"><h1 style="font-size:34px;margin:0 0 18px">{title}</h1>
      <table><tr><th>Kind</th><th>Name</th><th>Role in this demo</th></tr>{trs}</table></div>""")


# ------------------------------------------------------------------ recorder
class Rec:
    def __init__(self, page, watch, slides_dir):
        self.page, self.watch, self.dir = page, watch, slides_dir
        self.state = {"cap": None, "step": "", "k8s": ""}
        self.k8s_on = False

    def _apply(self):
        try:
            self.page.evaluate("(s) => { if (!window.__cap) return; s.cap ? __cap(s.cap[0], s.cap[1]) : __cap(); __step(s.step); __k8s(s.k8s); }",
                               self.state)
        except Exception:  # noqa: BLE001  (page navigating)
            pass

    def cap(self, title, text=""):
        self.state["cap"] = [title, text]
        self._apply()

    def step(self, label):
        self.state["step"] = label
        self._apply()

    def k8s(self, on):
        self.k8s_on = on
        self.state["k8s"] = self.watch.text if on else ""
        self._apply()

    def hold(self, secs):
        end = time.time() + secs
        while True:
            if self.k8s_on:
                self.state["k8s"] = self.watch.text
            self._apply()
            left = end - time.time()
            if left <= 0:
                break
            time.sleep(min(1, left))

    def goto(self, url):
        for attempt in range(10):  # kubectl port-forward may be reconnecting
            try:
                self.page.goto(url, wait_until="load")
                break
            except Exception:  # noqa: BLE001
                if attempt == 9:
                    raise
                time.sleep(3)
        if "/code-server/" in url:
            try:
                self.page.wait_for_selector(".monaco-workbench", timeout=40000)
                time.sleep(4)
            except Exception:  # noqa: BLE001
                pass
        time.sleep(0.3)
        self._apply()

    def slide(self, name, html):
        p = self.dir / f"{name}.html"
        p.write_text(html, encoding="utf-8")
        self.goto(p.as_uri())

    def hl(self, rects):
        self.page.evaluate("(r) => __hl('#d', r)", rects)

    def scroll_to(self, y):
        self.page.evaluate(f"window.scrollTo({{top:{y},behavior:'smooth'}})")
        time.sleep(1.0)


def api(path):
    with urllib.request.urlopen(PORTAL + path, timeout=30) as r:
        return json.loads(r.read())


def wait_task(r, label, timeout=900):
    """Follow the task the portal just started, captioning its progress."""
    time.sleep(1.5)
    tid = r.page.evaluate("() => sel[document.querySelector('#tabs button.active').dataset.tab]")
    last, start = None, time.time()
    while time.time() - start < timeout:
        t = api(f"/api/tasks/{tid}")
        st = t["status"]
        tools = [s["text"] for s in t["steps"] if s["kind"] == "tool"]
        if st in ("queued", "claiming") and last not in ("queued", "claiming"):
            r.cap("Claim", "The orchestrator creates a <code>SandboxClaim</code> on warm pool <code>aio-pool</code>; the Agent Sandbox controller "
                           "hands over an already-running Kata VM - watch the panel: claim → Sandbox → Kata pod.")
        elif st == "running":
            tool = tools[-1].split("(")[0] if tools else "…"
            r.cap(f"{label} agent · step {len(tools)}",
                  f"Workspace <code>{t.get('sandbox')}</code> ready in <b style='color:#86efac'>{t['timings'].get('claim_s')}s</b>. "
                  f"gpt-4.1 chose <code>{tool}</code> → the orchestrator runs it through the AIO API inside the micro-VM "
                  f"({t['usage']['calls']} model calls, {t['usage']['prompt']:,} prompt tokens so far).")
        elif st == "creating-pr" and last != "creating-pr":
            r.cap("Publishing the PR", "The model called <code>finish</code>. The orchestrator collects the diff from the VM, reads the GitHub token "
                  "from Key Vault (Workload Identity, private endpoint) and opens the pull request - the token never enters the sandbox.")
        if st in ("done", "failed"):
            return t
        last = st
        r.hold(2)
    raise TimeoutError("task did not finish")


# regions of docs/img/architecture-workspaces.png (natural pixels)
ARCH = [
    ([[8, 236, 232, 102]], "User", "The demo portal is reached with kubectl port-forward - ClusterIP only, nothing is exposed publicly."),
    ([[946, 288, 306, 212]], "Orchestrator (runc pod)", "workspaces-portal: web UI + agent loop. It is the ONLY component with credentials: "
     "Workload Identity for Azure OpenAI and Key Vault, and the GitHub token."),
    ([[326, 288, 286, 212]], "Agent Sandbox API", "SandboxTemplate aio-workspace (Kata v2 pod spec) → SandboxWarmPool aio-pool keeps pre-booted "
     "VMs → one SandboxClaim per task adopts one. agent-sandbox-controller reconciles them into pods."),
    ([[636, 288, 286, 124]], "Supporting objects", "Secret aio-api-key protects the AIO API; DaemonSet aio-prepull keeps the 3.4 GB image on "
     "every Kata node."),
    ([[326, 508, 928, 302]], "Kata v2 micro-VMs (untrusted)", "Each AIO workspace has its own guest kernel, no ServiceAccount token, no Azure "
     "identity and no GitHub token. Warm VMs wait in the pool."),
    ([[1306, 176, 242, 102], [876, 756, 674, 256]], "Azure resources", "Managed identity federated to the orchestrator's ServiceAccount; Key Vault "
     "behind a Private Endpoint with private DNS (public access disabled)."),
    ([[1583, 120, 296, 592]], "Outside the VNet", "Entra ID (token exchange), Azure OpenAI gpt-4.1 in Foundry, GitHub and the public Internet."),
]

COMMON_ROWS = [
    ("SandboxTemplate", "aio-workspace", "Pod spec: AIO image, <code>runtimeClassName: kata-vm-isolation-v2</code>, API key env, no SA token"),
    ("SandboxWarmPool", "aio-pool", "Keeps N pre-booted workspaces (Kata VM + Chromium already running)"),
    ("SandboxClaim", "&lt;kind&gt;-&lt;task&gt;", "One per task; adopts a warm Sandbox; <code>shutdownTime</code> = safety TTL; deleted when done"),
    ("Sandbox · Pod", "aio-pool-xxxxx", "The workspace: one Kata v2 micro-VM with its own guest kernel"),
    ("Secret", "aio-api-key", "SANDBOX_API_KEY - the orchestrator sends it as X-AIO-API-Key"),
    ("DaemonSet", "aio-prepull", "Caches the 3.4 GB AIO image on every Kata node"),
    ("Deployment · Service", "workspaces-portal", "Orchestrator + UI on runc, ClusterIP, reached by port-forward"),
    ("ServiceAccount · Role", "workspaces-portal", "Create/delete claims, read sandboxes/pods; Workload Identity enabled"),
    ("Managed identity (Azure)", "workspaces-orchestrator-mi", "Federated credential → Azure OpenAI (OpenAI User), Key Vault (Secrets User)"),
]


def intro(r):
    r.step("1 · Architecture")
    r.slide("arch", image_slide("architecture-workspaces.png"))
    r.cap("Agent Workspaces on AKS", "Every agent task gets its own AIO Sandbox (browser, shell, files, VS Code, VNC) inside a Kata VM "
          "Isolation v2 micro-VM, managed by the Agent Sandbox extension. The components:")
    r.hold(6)
    for rects, title, text in ARCH:
        r.hl(rects)
        r.cap(title, text)
        r.hold(6.5)
    r.hl(None)


def flow(r, png, phases):
    r.step("2 · End-to-end flow")
    r.slide("flow", image_slide(png))
    for y, rect, title, text in phases:
        r.scroll_to(int(y * W / 1880))
        r.hl([rect])
        r.cap(title, text)
        r.hold(7.5)
    r.hl(None)


def resources(r, title, rows):
    r.step("3 · Kubernetes resources")
    r.slide("res", resources_slide(title, rows))
    r.cap("Kubernetes resources", "The objects that take part. During the live demo the panel on the right shows the claim, sandbox and Kata "
          "pod objects changing in real time.")
    r.hold(10)


def scroll_detail(r, n, secs):
    r.page.mouse.move(1000, 500)
    for _ in range(n):
        r.page.mouse.wheel(0, 420)
        r.hold(secs)


def release_and_watch(r, tab):
    r.goto(PORTAL + "/")
    r.page.click(f"button[data-tab={tab}]")
    r.page.click(f"#{'b' if tab == 'browser' else 'c'}Tasks .task >> nth=0")
    r.hold(2)
    r.cap("Release", "Release deletes the SandboxClaim → the Sandbox and its Kata VM are destroyed (watch the panel). "
          "The warm pool already holds the next VM.")
    r.hold(3)
    r.page.click("text=Release workspace")
    r.hold(4)
    r.page.click("button[data-tab=workspaces]")
    r.hold(12)


def end_card(r, name, pills):
    r.k8s(False)
    r.step("")
    r.slide("end", title_slide(f"{name} · done", "Kata VM isolation v2 · Agent Sandbox warm pool · AIO Sandbox · Azure OpenAI · Workload Identity",
                               pills))
    r.cap("Learn more", "github.com/lyantovski/aks-kata-sandbox · docs/agent-workspaces.md · apps/README.md")
    r.hold(6)


def browser_demo(r):
    r.step("Browser / computer-use agent")
    r.slide("title", title_slide("Browser / computer-use agent", "AIO Sandbox in a Kata VM Isolation v2 micro-VM on AKS · Agent Sandbox warm pool · "
                                 "Azure OpenAI", ["one micro-VM per task", "warm pool ≈0.6 s", "live VNC", "no credentials in the VM"]))
    r.cap("Demo", "A gpt-4.1 agent browses the web inside an isolated micro-VM while we watch it live, then hands the workspace over to a human.")
    r.hold(6)
    intro(r)
    flow(r, "flow-browser-agent.png", [
        (180, [8, 238, 1862, 320], "Phase A · Claim (≈0.6 s)", "POST /api/tasks → the orchestrator creates a SandboxClaim; the controller binds a "
         "pre-booted VM from the warm pool and returns its pod IP; the orchestrator checks the AIO API with the API key."),
        (560, [8, 566, 1862, 535], "Phase B · Agent loop", "Entra token via Workload Identity → chat completions with browser tools → each tool call "
         "runs as /v1/browser/page/* inside the VM → page text, elements or a screenshot go back to the model."),
        (1100, [8, 1100, 1862, 324], "Phase C · Answer and hand-off", "finish(answer). Keep the workspace to open Live VNC / VS Code through the "
         "orchestrator's proxy - or Release it: deleting the claim destroys the VM."),
    ])
    resources(r, "Kubernetes resources · browser agent", COMMON_ROWS + [
        ("PodSnapshotPolicy", "aio-workspace-policy", "Optional: hibernate/resume a kept workspace with Pod snapshot")])

    r.step("4 · Live demo")
    r.goto(PORTAL + "/")
    r.cap("The portal", "Overview: warm pool ready, model kata-gpt-4-1 in Foundry, GitHub identity from Key Vault, and the trust boundary.")
    r.hold(6)
    r.page.click("button[data-tab=workspaces]")
    r.k8s(True)
    r.cap("Workspaces", "One AIO workspace is pre-booted in the warm pool (state: warm). The panel shows the live Kubernetes objects.")
    r.hold(7)
    r.page.click("button[data-tab=browser]")
    r.page.click("#bPresets button >> nth=1")
    if not r.page.is_checked("#bKeep"):
        r.page.check("#bKeep")
    r.cap("Browser task", "Task: open the Kata VM isolation v2 docs and summarize its limitations. 'Keep workspace' is on, so we can open the VM afterwards.")
    r.hold(5)
    r.page.click("text=Run browser task")
    t = wait_task(r, "Browser")
    r.cap("Answer", f"Done in {t['elapsed']}s with {t['usage']['calls']} model calls. Above: the last screenshot taken inside the VM; below: "
          "the answer and every tool call.")
    r.hold(6)
    scroll_detail(r, 4, 2.5)
    sb = t["sandbox"]
    r.goto(f"{PORTAL}/s/{sb}/vnc/index.html?autoconnect=true&resize=scale&path=s/{sb}/websockify")
    r.cap("Live VNC", f"The desktop of micro-VM <code>{sb}</code>, proxied by the orchestrator over WebSocket (it injects the API key). "
          "A human can take over the agent's browser here.")
    r.hold(10)
    r.goto(f"{PORTAL}/s/{sb}/code-server/")
    r.cap("VS Code in the same VM", "code-server runs in the same Kata VM - files and a terminal next to the agent's browser.")
    r.hold(8)
    release_and_watch(r, "browser")
    end_card(r, "Browser agent", ["claim from warm pool ≈0.6 s", f"task {t['elapsed']}s", "live VNC + VS Code", "VM destroyed on release"])


def coding_demo(r):
    r.step("Coding agent")
    r.slide("title", title_slide("Coding agent · one sandbox per request", "AIO Sandbox in a Kata VM Isolation v2 micro-VM on AKS · real GitHub pull request",
                                 ["fresh micro-VM per request", "tests run inside the VM", "orchestrator opens the PR", "VM deleted after review"]))
    r.cap("Demo", "A gpt-4.1 coding agent edits lyantovski/aks-store-demo and runs its tests inside an isolated micro-VM. The orchestrator "
          "opens the PR; we review it in VS Code inside the same VM, then release it.")
    r.hold(7)
    intro(r)
    flow(r, "flow-coding-agent.png", [
        (180, [8, 238, 1862, 200], "Phase A · Claim (≈0.6 s)", "A SandboxClaim adopts a pre-booted AIO VM from the warm pool."),
        (420, [8, 434, 1862, 240], "Phase B · Prepare the repo", "Public git clone inside the VM - no credentials. Test artifacts are excluded via "
         ".git/info/exclude; the base commit SHA is recorded."),
        (660, [8, 676, 1862, 416], "Phase C · Agent loop", "gpt-4.1 uses run_shell / read_file / write_file / str_replace; every command runs in "
         "the VM (npm ci && npm test) until the tests pass, then finish(pr_title, pr_body)."),
        (1080, [8, 1096, 1862, 252], "Phase D · Publish the PR", "The orchestrator collects the diff, reads the GitHub token from Key Vault and "
         "creates blobs → tree → commit → branch agent/&lt;task&gt; → pull request. The token never enters the VM."),
        (1340, [8, 1352, 1862, 222], "Phase E · Tear down", "The SandboxClaim is deleted right after the PR - or kept for human review in VS Code "
         "and deleted on Release."),
    ])
    resources(r, "Kubernetes resources · coding agent", COMMON_ROWS + [
        ("Key Vault (Azure)", "kv-ws-… + Private Endpoint", "github-token - read only by the orchestrator when it opens the PR")])

    r.step("4 · Live demo")
    r.goto(PORTAL + "/")
    r.page.click("button[data-tab=workspaces]")
    r.k8s(True)
    r.cap("Before the task", "The warm pool holds one pre-booted AIO workspace; no claims yet.")
    r.hold(7)
    r.page.click("button[data-tab=coding]")
    r.page.click("#cPresets button >> nth=1")
    if not r.page.is_checked("#cKeep"):
        r.page.check("#cKeep")
    r.cap("Coding task", "Task: document how to run the order-service tests in its README and verify they pass. 'Keep workspace after the PR' "
          "lets us review the change in VS Code inside the same VM.")
    r.hold(6)
    r.page.click("text=Run coding task")
    t = wait_task(r, "Coding")
    r.cap("Pull request opened", f"Done in {t['elapsed']}s: claim → clone → agent + tests → PR #{t.get('pr_number')}. The workspace is kept for "
          "review (last pipeline stage).")
    r.hold(7)
    scroll_detail(r, 3, 2.6)
    r.cap("Diff and steps", "The diff collected from the VM, and every shell command the agent ran with its output.")
    r.hold(4)
    if t.get("pr_url"):
        r.goto(t["pr_url"])
        r.cap(f"PR #{t['pr_number']} on GitHub", f"Branch agent/{t['id']} opened by the orchestrator; the body contains the test results and the "
              "task / sandbox ids.")
        r.hold(9)
    sb = t["sandbox"]
    r.goto(f"{PORTAL}/s/{sb}/code-server/?folder=/home/gem/repo")
    r.cap("Review in VS Code", f"code-server inside micro-VM <code>{sb}</code>, opened on the cloned repo with the agent's change.")
    r.hold(8)
    vs_review(r)
    release_and_watch(r, "coding")
    end_card(r, "Coding agent", ["fresh micro-VM per request", f"PR #{t.get('pr_number')} in {t['elapsed']}s", "token never in the VM",
                                 "VM deleted after review"])


def vs_review(r):
    p = r.page
    try:
        p.wait_for_selector(".explorer-folders-view .monaco-list-row", timeout=25000)
        p.mouse.click(800, 400)
        p.keyboard.press("Escape")
        for name in ("src", "order-service"):
            p.click(f".explorer-folders-view .monaco-list-row >> text=/^{name}$/", timeout=8000)
            time.sleep(1.2)
        p.locator(".explorer-folders-view .monaco-list-row", has_text="README.md").last.click(timeout=8000)
        r.cap("The agent's change", "order-service README.md with the new 'Running the tests' section, edited by the agent inside the VM "
              "(M = modified in Source Control).")
        r.hold(8)
        p.keyboard.press("Control+Backquote")
        time.sleep(3.5)
        term = p.locator("textarea.xterm-helper-textarea").last
        term.fill("cd src/order-service && git status --short && npm test 2>&1 | grep -E '^# \\{|^# (pass|fail)|^ok [0-9]+ - test' | tail -6; "
                  "ls /var/run/secrets/kubernetes.io 2>&1 | head -1; echo guest kernel: $(uname -r)")
        term.press("Enter")
        r.cap("Verify inside the VM", "Re-running the tests in the VM's terminal. Also visible: no Kubernetes token in the VM, and its own guest kernel.")
        r.hold(18)
    except Exception as e:  # noqa: BLE001
        print("VS Code review step skipped:", e)
        r.hold(4)


def record(name, fn):
    OUT.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="rec-"))
    watch = K8sWatch()
    watch.text = watch.snapshot()
    watch.start()
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        ctx = browser.new_context(viewport={"width": W, "height": H}, record_video_dir=str(tmp / "v"),
                                  record_video_size={"width": W, "height": H})
        ctx.add_init_script(OVERLAY)
        page = ctx.new_page()
        page.on("dialog", lambda d: d.accept())
        try:
            fn(Rec(page, watch, tmp))
        finally:
            video = page.video.path()
            ctx.close()
            browser.close()
            watch.stop = True
    import imageio_ffmpeg
    ff = imageio_ffmpeg.get_ffmpeg_exe()
    mp4, poster = OUT / f"{name}.mp4", OUT / f"{name}.png"
    subprocess.run([ff, "-y", "-loglevel", "error", "-i", str(video), "-c:v", "libx264", "-preset", "slow", "-crf", "30",
                    "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(mp4)], check=True)
    subprocess.run([ff, "-y", "-loglevel", "error", "-ss", "3", "-i", str(mp4), "-frames:v", "1", str(poster)], check=True)
    shutil.rmtree(tmp, ignore_errors=True)
    print(f"{mp4}  ({mp4.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    which = sys.argv[1] if len(sys.argv) > 1 else "all"
    if which in ("browser", "all"):
        record("browser-agent-demo", browser_demo)
    if which in ("coding", "all"):
        record("coding-agent-demo", coding_demo)
