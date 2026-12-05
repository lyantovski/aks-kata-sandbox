"""Records the narrated Agent Workspaces demo videos (browser agent + coding agent) against the live cluster.

Each video: title card -> architecture diagram (components highlighted) -> flow diagram (phase by phase)
-> Kubernetes resources -> live portal run with captions, a live kubectl panel and voice-over -> end card.

Voice-over: Azure AI Speech neural voice (Entra ID auth through `az`, no keys) on the Foundry / AI Services
resource FOUNDRY_ACCOUNT. Every spoken line is held on screen until it finishes. After recording, blank frames
(pages still loading) are detected and cut, and the narration is re-timed to the cut video.

Requirements: portal reachable on PORTAL (./scripts/agent-workspaces/run.sh), kubectl context on the cluster,
`az login` with Cognitive Services access to the Foundry resource, and
`pip install playwright imageio-ffmpeg numpy` + `python -m playwright install chromium`.
Usage: PORTAL=http://localhost:8081 python docs/videos/record_demos.py [browser|coding|all]
       -> docs/videos/<name>.mp4 + poster .png. The coding run opens a real PR on GITHUB_REPO.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

import imageio_ffmpeg
import numpy as np
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
IMG = ROOT / "docs" / "img"
OUT = ROOT / "docs" / "videos"
PORTAL = os.environ.get("PORTAL", "http://localhost:8081")
NS = os.environ.get("WS_NAMESPACE", "agent-workspaces")
FOUNDRY_ACCOUNT = os.environ.get("FOUNDRY_ACCOUNT", "ly-foundry")
FOUNDRY_RG = os.environ.get("FOUNDRY_RG", "ly-swedencentral-rg")
VOICE = os.environ.get("TTS_VOICE", "en-US-AndrewMultilingualNeural")
W, H, FPS = 1600, 900, 25
FF = imageio_ffmpeg.get_ffmpeg_exe()
AZ = shutil.which("az") or shutil.which("az.cmd") or "az"


# ------------------------------------------------------------------ voice-over (Azure AI Speech, Entra ID)
SPOKEN = [  # written form -> how the voice should say it
    (r"\bkubectl\b", "kube control"), (r"\bgpt-4\.1\b", "G P T 4.1"), (r"\bAIO\b", "A I O"), (r"\bVNC\b", "V N C"),
    (r"\bVMs\b", "V Ms"), (r"\bVM\b", "V M"), (r"\bAKS\b", "A K S"), (r"\bAPI\b", "A P I"), (r"\bPR\b", "pull request"),
    (r"\bUI\b", "U I"), (r"\bIP\b", "I P"), (r"\bMCP\b", "M C P"), (r"\bSA\b", "service account"), (r"\bTTL\b", "T T L"),
    (r"SandboxWarmPool", "Sandbox Warm Pool"), (r"SandboxClaim", "Sandbox Claim"), (r"SandboxTemplate", "Sandbox Template"),
    (r"DaemonSet", "Daemon Set"), (r"ServiceAccount", "Service Account"), (r"runc", "run C"), (r"≈", "about "),
    (r"(\d)\.(\d)\s?s\b", r"\1 point \2 seconds"), (r"(\d+)\s?s\b", r"\1 seconds"), (r"→", ", then "), (r"·", ","),
    (r"\bdocs\b", "docs"), (r"aio-pool", "A I O pool"), (r"aio-workspace", "A I O workspace"), (r"#(\d+)", r"number \1"),
]


def spoken(text):
    t = re.sub(r"<[^>]+>", "", text).replace("&lt;", "").replace("&gt;", "").replace("&amp;", "and")
    for a, b in SPOKEN:
        t = re.sub(a, b, t)
    return re.sub(r"\s+", " ", t).strip()


class Voice:
    def __init__(self, cache):
        self.cache = cache
        self.cache.mkdir(parents=True, exist_ok=True)
        q = lambda *a: subprocess.run([AZ, *a, "-o", "tsv"], capture_output=True, text=True, check=True).stdout.strip()
        acct = json.loads(subprocess.run([AZ, "cognitiveservices", "account", "show", "-g", FOUNDRY_RG, "-n", FOUNDRY_ACCOUNT, "-o", "json"],
                                         capture_output=True, text=True, check=True).stdout)
        self.rid, self.region = acct["id"], acct["location"]
        self.token = q("account", "get-access-token", "--resource", "https://cognitiveservices.azure.com", "--query", "accessToken")

    def synth(self, text):
        """-> (mp3 path, seconds)"""
        say = spoken(text)
        f = self.cache / (hashlib.sha1(f"{VOICE}|{say}".encode()).hexdigest()[:16] + ".mp3")
        if not f.exists():
            ssml = (f'<speak version="1.0" xmlns="http://www.w3.org/2001/10/synthesis" xml:lang="en-US"><voice name="{VOICE}">'
                    f'<prosody rate="+6%">{say.replace("&", "and").replace("<", "").replace(">", "")}</prosody></voice></speak>')
            req = urllib.request.Request(f"https://{self.region}.tts.speech.microsoft.com/cognitiveservices/v1", data=ssml.encode(),
                                         method="POST", headers={"Authorization": f"Bearer aad#{self.rid}#{self.token}",
                                                                 "Content-Type": "application/ssml+xml", "User-Agent": "aks-kata-demo",
                                                                 "X-Microsoft-OutputFormat": "audio-24khz-96kbitrate-mono-mp3"})
            for attempt in range(4):
                try:
                    with urllib.request.urlopen(req, timeout=60) as r:
                        f.write_bytes(r.read())
                    break
                except Exception:  # noqa: BLE001
                    if attempt == 3:
                        raise
                    time.sleep(3)
        return f, media_seconds(f)


def media_seconds(path):
    err = subprocess.run([FF, "-i", str(path)], capture_output=True, text=True).stderr
    h, m, s = re.search(r"Duration: (\d+):(\d+):([\d.]+)", err).groups()
    return int(h) * 3600 + int(m) * 60 + float(s)


# ------------------------------------------------------------------ overlay injected into every page
OVERLAY = r"""
(() => {
  if (window.__recInit) return; window.__recInit = true;
  const css = `
  #rec-cap{position:fixed;left:24px;right:24px;bottom:18px;z-index:2147483646;background:rgba(15,23,42,.93);color:#f8fafc;
    font:500 19px/1.45 'Segoe UI',system-ui,sans-serif;padding:14px 20px;border-radius:12px;border-left:6px solid #38bdf8;
    box-shadow:0 8px 30px rgba(0,0,0,.35);display:none}
  #rec-cap b{color:#7dd3fc;font-weight:700;margin-right:8px} #rec-cap code{color:#fbbf24;font-family:Consolas,monospace}
  #rec-step{position:fixed;top:10px;left:50%;transform:translateX(-50%);z-index:2147483646;background:#0ea5e9;color:#fff;
    font:700 14px 'Segoe UI',sans-serif;padding:6px 12px;border-radius:999px;display:none;box-shadow:0 4px 14px rgba(0,0,0,.25)}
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
    def __init__(self, page, watch, voice, slides_dir):
        self.page, self.watch, self.voice, self.dir = page, watch, voice, slides_dir
        self.state = {"cap": None, "step": "", "k8s": ""}
        self.k8s_on = False
        self.t0 = time.time()
        self.speech = []          # (t, mp3, seconds) relative to video start
        self.busy_until = 0.0

    # --- overlay
    def _apply(self):
        try:
            self.page.evaluate("(s) => { if (!window.__cap) return; s.cap ? __cap(s.cap[0], s.cap[1]) : __cap(); __step(s.step); __k8s(s.k8s); }",
                               self.state)
        except Exception:  # noqa: BLE001  (page navigating)
            pass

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

    # --- caption + voice
    def _speak(self, text):
        mp3, secs = self.voice.synth(text)
        now = time.time()
        start = max(now, self.busy_until)
        if start > now:
            time.sleep(start - now)
        self.speech.append((start - self.t0, mp3, secs))
        self.busy_until = start + secs + 0.25
        return secs

    def show(self, title, text, say=None, min_hold=2.5):
        """Caption + narration; holds until the narration has finished (and at least min_hold)."""
        self.state["cap"] = [title, text]
        self._apply()
        secs = self._speak(say if say is not None else f"{title}. {text}")
        self.hold(max(secs + 0.6, min_hold))

    def show_async(self, title, text, say=None):
        """Caption now; narration only if the voice is free (used while a live task is running)."""
        self.state["cap"] = [title, text]
        self._apply()
        if say and time.time() >= self.busy_until:
            self._speak(say)

    def quiet(self):
        """Wait until the current narration has finished."""
        left = self.busy_until - time.time()
        if left > 0:
            self.hold(left)

    # --- navigation
    def goto(self, url, ready=None):
        self.quiet()
        for attempt in range(10):  # kubectl port-forward may be reconnecting
            try:
                self.page.goto(url, wait_until="load")
                break
            except Exception:  # noqa: BLE001
                if attempt == 9:
                    raise
                time.sleep(3)
        if ready:
            try:
                ready(self.page)
            except Exception as e:  # noqa: BLE001
                print("ready check failed:", e)
        self._apply()

    def slide(self, name, html):
        p = self.dir / f"{name}.html"
        p.write_text(html, encoding="utf-8")
        self.goto(p.as_uri(), ready=lambda pg: pg.wait_for_function("() => [...document.images].every(i => i.complete)", timeout=10000))

    def hl(self, rects):
        self.page.evaluate("(r) => __hl('#d', r)", rects)

    def scroll_to(self, y):
        self.page.evaluate(f"window.scrollTo({{top:{y},behavior:'smooth'}})")
        time.sleep(1.0)


def vscode_ready(page):
    page.wait_for_selector(".monaco-workbench .part.editor", timeout=60000)
    time.sleep(5)


def vnc_ready(page):
    page.wait_for_function("() => document.title.includes('gem@') || document.title.includes('aio')", timeout=30000)
    time.sleep(3)


def api(path):
    with urllib.request.urlopen(PORTAL + path, timeout=30) as r:
        return json.loads(r.read())


TOOL_SPEECH = {
    "navigate": "The agent opens a page in Chromium inside the micro V M.", "read_page": "It reads the page text.",
    "find_text": "It searches the page for the relevant text.", "get_elements": "It lists the clickable elements.",
    "click": "It clicks an element.", "fill": "It types into a field.", "screenshot": "It takes a screenshot to look at the page.",
    "scroll": "It scrolls the page.", "run_shell": "It runs a shell command inside the micro V M.", "read_file": "It reads a file.",
    "write_file": "It writes a file.", "str_replace": "It edits the code.", "finish": "It finishes the task.",
}


def wait_task(r, label, timeout=900):
    """Follow the task the portal just started, with captions and narration."""
    time.sleep(1.0)
    tid = r.page.evaluate("() => sel[document.querySelector('#tabs button.active').dataset.tab]")
    r.show_async("Claim", "The orchestrator creates a <code>SandboxClaim</code> on warm pool <code>aio-pool</code>; the Agent Sandbox "
                 "controller hands over an already-running Kata VM - watch the panel: claim → Sandbox → Kata pod.",
                 "The orchestrator creates a Sandbox Claim. The Agent Sandbox controller hands over a micro V M from the warm pool "
                 "that is already running. Watch the Kubernetes panel on the right.")
    last, start, said_ready, last_tool_said = None, time.time(), False, ""
    while time.time() - start < timeout:
        t = api(f"/api/tasks/{tid}")
        st = t["status"]
        tools = [s["text"] for s in t["steps"] if s["kind"] == "tool"]
        if st == "running":
            tool = tools[-1].split("(")[0] if tools else ""
            r.show_async(f"{label} agent · step {len(tools)}",
                         f"Workspace <code>{t.get('sandbox')}</code> ready in <b style='color:#86efac'>{t['timings'].get('claim_s')}s</b>. "
                         f"gpt-4.1 chose <code>{tool or '…'}</code> → the orchestrator runs it through the AIO API inside the micro-VM "
                         f"({t['usage']['calls']} model calls, {t['usage']['prompt']:,} prompt tokens so far).")
            if not said_ready and t["timings"].get("claim_s") is not None:
                said_ready = True   # queued after the claim narration
                r._speak(f"The workspace was ready in {t['timings']['claim_s']} seconds. Now G P T 4.1 decides every step, and the "
                         "orchestrator executes each tool call inside the micro V M through the A I O A P I.")
            elif tool and tool != last_tool_said and tool in TOOL_SPEECH and time.time() >= r.busy_until + 2:
                last_tool_said = tool
                r._speak(TOOL_SPEECH[tool])
        elif st == "creating-pr" and last != "creating-pr":
            r.quiet()
            r.show_async("Publishing the PR", "The model called <code>finish</code>. The orchestrator collects the diff from the VM, reads the "
                         "GitHub token from Key Vault (Workload Identity, private endpoint) and opens the pull request - the token never "
                         "enters the sandbox.", "The model is done. The orchestrator collects the diff from the V M, reads the GitHub token "
                         "from Key Vault, and opens the pull request. The token never enters the sandbox.")
        if st in ("done", "failed"):
            r.quiet()
            return t
        last = st
        r.hold(1.5)
    raise TimeoutError("task did not finish")


# regions of docs/img/architecture-workspaces.png (natural pixels)
ARCH = [
    ([[8, 236, 232, 102]], "User", "The demo portal is reached with kubectl port-forward - ClusterIP only, nothing is exposed publicly.",
     "On the left, the user. The portal is only reachable through kube control port forward; nothing is exposed publicly."),
    ([[946, 288, 306, 212]], "Orchestrator (runc pod)", "workspaces-portal: web UI + agent loop. It is the ONLY component with credentials: "
     "Workload Identity for Azure OpenAI and Key Vault, and the GitHub token.",
     "The orchestrator is a normal pod. It serves the web U I and runs the agent loop, and it is the only component with credentials: "
     "workload identity for Azure OpenAI and Key Vault, and the GitHub token."),
    ([[326, 288, 286, 212]], "Agent Sandbox API", "SandboxTemplate aio-workspace (Kata v2 pod spec) → SandboxWarmPool aio-pool keeps pre-booted "
     "VMs → one SandboxClaim per task adopts one. agent-sandbox-controller reconciles them into pods.",
     "The Agent Sandbox extension adds these resources. The Sandbox Template describes the workspace pod with the Kata runtime. The Sandbox "
     "Warm Pool keeps workspaces booted and ready, and every task creates a Sandbox Claim that adopts one of them."),
    ([[636, 288, 286, 124]], "Supporting objects", "Secret aio-api-key protects the AIO API; DaemonSet aio-prepull keeps the 3.4 GB image on "
     "every Kata node.", "A secret holds the A P I key of the workspaces, and a Daemon Set keeps the large workspace image cached on every "
     "Kata node."),
    ([[326, 508, 928, 302]], "Kata v2 micro-VMs (untrusted)", "Each AIO workspace has its own guest kernel, no ServiceAccount token, no Azure "
     "identity and no GitHub token. Warm VMs wait in the pool.",
     "Here is the untrusted side. Every A I O workspace runs in its own Kata micro V M with its own kernel, and has no Kubernetes token, "
     "no Azure identity and no GitHub token."),
    ([[1306, 176, 242, 102], [876, 756, 674, 256]], "Azure resources", "Managed identity federated to the orchestrator's ServiceAccount; Key Vault "
     "behind a Private Endpoint with private DNS (public access disabled).",
     "In Azure: a managed identity federated with the orchestrator's service account, and Key Vault reachable only through a private endpoint."),
    ([[1583, 120, 296, 592]], "Outside the VNet", "Entra ID (token exchange), Azure OpenAI gpt-4.1 in Foundry, GitHub and the public Internet.",
     "Outside the virtual network: Entra I D for the token exchange, G P T 4.1 in Azure AI Foundry, GitHub, and the public internet."),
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
RESOURCES_SPEECH = ("These are the Kubernetes resources involved. The Sandbox Template and the Sandbox Warm Pool define and pre-boot the "
                    "workspaces. Each task creates a Sandbox Claim, which binds a Sandbox and its Kata pod. The secret holds the A P I key, the "
                    "Daemon Set pre-pulls the image, and the orchestrator deployment with its service account and role drives everything, "
                    "using workload identity for Azure.")


def intro(r):
    r.step("1 · Architecture")
    r.slide("arch", image_slide("architecture-workspaces.png"))
    r.show("Agent Workspaces on AKS", "Every agent task gets its own AIO Sandbox (browser, shell, files, VS Code, VNC) inside a Kata VM "
           "Isolation v2 micro-VM, managed by the Agent Sandbox extension.",
           "This is the architecture. Every agent task gets its own A I O sandbox, with a browser, a shell, files, V S Code and V N C, "
           "inside a Kata micro V M on A K S, managed by the Agent Sandbox extension.")
    for rects, title, text, say in ARCH:
        r.hl(rects)
        r.show(title, text, say)
    r.hl(None)


def flow(r, png, phases):
    r.step("2 · End-to-end flow")
    r.slide("flow", image_slide(png))
    for y, rect, title, text, say in phases:
        r.scroll_to(int(y * W / 1880))
        r.hl([rect])
        r.show(title, text, say)
    r.hl(None)


def resources(r, title, rows):
    r.step("3 · Kubernetes resources")
    r.slide("res", resources_slide(title, rows))
    r.show("Kubernetes resources", "The objects that take part. During the live demo the panel on the right shows the claim, sandbox and Kata "
           "pod objects changing in real time.", RESOURCES_SPEECH)


def scroll_detail(r, n, secs):
    r.page.mouse.move(1000, 500)
    for _ in range(n):
        r.page.mouse.wheel(0, 420)
        r.hold(secs)


def release_and_watch(r, tab):
    r.goto(PORTAL + "/")
    r.page.click(f"button[data-tab={tab}]")
    r.page.click(f"#{'b' if tab == 'browser' else 'c'}Tasks .task >> nth=0")
    r.hold(1.5)
    r.show("Release", "Release deletes the SandboxClaim → the Sandbox and its Kata VM are destroyed (watch the panel). "
           "The warm pool already holds the next VM.",
           "Finally we release the workspace. Deleting the Sandbox Claim destroys the Sandbox and its Kata micro V M.")
    r.page.click("text=Release workspace")
    r.hold(2)
    r.page.click("button[data-tab=workspaces]")
    r.show("Release", "The claimed workspace is deleting; the warm pool keeps a ready VM for the next task.",
           "In the panel you can see the claim and its pod terminating, while the warm pool already holds a ready V M for the next task.",
           min_hold=10)


def end_card(r, name, pills, say):
    r.k8s(False)
    r.step("")
    r.slide("end", title_slide(f"{name} · done", "Kata VM isolation v2 · Agent Sandbox warm pool · AIO Sandbox · Azure OpenAI · Workload Identity",
                               pills))
    r.show("Learn more", "github.com/lyantovski/aks-kata-sandbox · docs/agent-workspaces.md · apps/README.md", say, min_hold=5)


def browser_demo(r):
    r.step("Browser / computer-use agent")
    r.slide("title", title_slide("Browser / computer-use agent", "AIO Sandbox in a Kata VM Isolation v2 micro-VM on AKS · Agent Sandbox warm pool · "
                                 "Azure OpenAI", ["one micro-VM per task", "warm pool ≈0.6 s", "live VNC", "no credentials in the VM"]))
    r.show("Demo", "A gpt-4.1 agent browses the web inside an isolated micro-VM while we watch it live, then hands the workspace over to a human.",
           "Welcome. In this demo a G P T 4.1 agent browses the web inside an isolated Kata micro V M on A K S. We watch it live, and then "
           "hand the workspace over to a human.", min_hold=4)
    intro(r)
    flow(r, "flow-browser-agent.png", [
        (180, [8, 238, 1862, 320], "Phase A · Claim (≈0.6 s)", "POST /api/tasks → the orchestrator creates a SandboxClaim; the controller binds a "
         "pre-booted VM from the warm pool and returns its pod IP; the orchestrator checks the AIO API with the API key.",
         "This is the browser agent flow. Phase A, claim: the orchestrator creates a Sandbox Claim, the controller binds a pre-booted V M from "
         "the warm pool in about half a second, and the orchestrator checks the workspace A P I with its key."),
        (560, [8, 566, 1862, 535], "Phase B · Agent loop", "Entra token via Workload Identity → chat completions with browser tools → each tool call "
         "runs as /v1/browser/page/* inside the VM → page text, elements or a screenshot go back to the model.",
         "Phase B, the agent loop: the orchestrator gets an Entra token through workload identity and calls G P T 4.1 with browser tools. Each "
         "tool call runs in Chromium inside the V M, and the page text or a screenshot goes back to the model."),
        (1100, [8, 1100, 1862, 324], "Phase C · Answer and hand-off", "finish(answer). Keep the workspace to open Live VNC / VS Code through the "
         "orchestrator's proxy - or Release it: deleting the claim destroys the VM.",
         "Phase C: the model returns its answer. We can keep the workspace and open live V N C or V S Code through the orchestrator, or release it, "
         "which destroys the V M."),
    ])
    resources(r, "Kubernetes resources · browser agent", COMMON_ROWS + [
        ("PodSnapshotPolicy", "aio-workspace-policy", "Optional: hibernate/resume a kept workspace with Pod snapshot")])

    r.step("4 · Live demo")
    r.goto(PORTAL + "/", ready=lambda p: p.wait_for_selector("#ovCards .card, #ovCards div", timeout=15000))
    r.show("The portal", "Overview: warm pool ready, model kata-gpt-4-1 in Foundry, GitHub identity from Key Vault, and the trust boundary.",
           "Now the live demo. The portal overview shows the warm pool, the model in Azure AI Foundry, and the trust boundary.")
    r.page.click("button[data-tab=workspaces]")
    r.k8s(True)
    r.show("Workspaces", "One AIO workspace is pre-booted in the warm pool (state: warm). The panel shows the live Kubernetes objects.",
           "In the workspaces tab, one A I O workspace is already booted in the warm pool. The panel on the right shows the live Kubernetes objects.")
    r.page.click("button[data-tab=browser]")
    r.page.click("#bPresets button >> nth=1")
    if not r.page.is_checked("#bKeep"):
        r.page.check("#bKeep")
    r.show("Browser task", "Task: open the Kata VM isolation v2 docs and summarize its limitations. 'Keep workspace' is on, so we can open the VM afterwards.",
           "Our task: open the Kata V M isolation documentation and summarize its limitations. Keep workspace is on, so we can open the V M afterwards.")
    r.page.click("text=Run browser task")
    t = wait_task(r, "Browser")
    r.show("Answer", f"Done in {t['elapsed']}s with {t['usage']['calls']} model calls. Above: the last screenshot taken inside the VM; below: "
           "the answer and every tool call.", f"Done in {round(t['elapsed'])} seconds, with {t['usage']['calls']} model calls. We see the last "
           "screenshot from inside the V M, the answer, and every tool call the agent made.")
    scroll_detail(r, 2, 2.2)
    r.show("Answer and steps", "The model's answer with its source, then every tool call and its result.",
           "Scrolling down, we see the model's answer with its source, and below it the full log of tool calls: navigate, find text, "
           "and read page, each with the result that went back to the model.")
    scroll_detail(r, 2, 2.2)
    sb = t["sandbox"]
    r.goto(f"{PORTAL}/s/{sb}/vnc/index.html?autoconnect=true&resize=scale&path=s/{sb}/websockify", ready=vnc_ready)
    r.show("Live VNC", f"The desktop of micro-VM <code>{sb}</code>, proxied by the orchestrator over WebSocket (it injects the API key). "
           "A human can take over the agent's browser here.",
           "This is the live desktop of the micro V M, proxied by the orchestrator, which injects the A P I key. A human can take over "
           "the agent's browser right here.", min_hold=8)
    r.goto(f"{PORTAL}/s/{sb}/code-server/", ready=vscode_ready)
    r.show("VS Code in the same VM", "code-server runs in the same Kata VM - files and a terminal next to the agent's browser.",
           "And V S Code runs in the same micro V M, with the files and a terminal next to the agent's browser.", min_hold=6)
    release_and_watch(r, "browser")
    end_card(r, "Browser agent", ["claim from warm pool ≈0.6 s", f"task {t['elapsed']}s", "live VNC + VS Code", "VM destroyed on release"],
             "That's the browser agent: a micro V M per task in under a second, live V N C, and no credentials inside the sandbox. Thanks for watching.")


def coding_demo(r):
    r.step("Coding agent")
    r.slide("title", title_slide("Coding agent · one sandbox per request", "AIO Sandbox in a Kata VM Isolation v2 micro-VM on AKS · real GitHub pull request",
                                 ["fresh micro-VM per request", "tests run inside the VM", "orchestrator opens the PR", "VM deleted after review"]))
    r.show("Demo", "A gpt-4.1 coding agent edits lyantovski/aks-store-demo and runs its tests inside an isolated micro-VM. The orchestrator "
           "opens the PR; we review it in VS Code inside the same VM, then release it.",
           "Welcome. In this demo a G P T 4.1 coding agent changes a real repository and runs its tests inside an isolated Kata micro V M. "
           "The orchestrator opens the pull request, we review it in V S Code inside the same V M, and then release it.", min_hold=4)
    intro(r)
    flow(r, "flow-coding-agent.png", [
        (180, [8, 238, 1862, 200], "Phase A · Claim (≈0.6 s)", "A SandboxClaim adopts a pre-booted AIO VM from the warm pool.",
         "This is the coding agent flow. Phase A: a Sandbox Claim adopts a pre-booted V M from the warm pool."),
        (420, [8, 434, 1862, 240], "Phase B · Prepare the repo", "Public git clone inside the VM - no credentials. Test artifacts are excluded via "
         ".git/info/exclude; the base commit SHA is recorded.",
         "Phase B: the repository is cloned inside the V M, without any credentials, and the base commit is recorded."),
        (660, [8, 676, 1862, 416], "Phase C · Agent loop", "gpt-4.1 uses run_shell / read_file / write_file / str_replace; every command runs in "
         "the VM (npm ci && npm test) until the tests pass, then finish(pr_title, pr_body).",
         "Phase C, the agent loop: the model reads and edits files and runs shell commands, including the tests, all inside the V M, until "
         "the tests pass."),
        (1080, [8, 1096, 1862, 252], "Phase D · Publish the PR", "The orchestrator collects the diff, reads the GitHub token from Key Vault and "
         "creates blobs → tree → commit → branch agent/&lt;task&gt; → pull request. The token never enters the VM.",
         "Phase D: the orchestrator collects the diff, reads the GitHub token from Key Vault, and creates the branch and the pull request. "
         "The token never enters the V M."),
        (1340, [8, 1352, 1862, 222], "Phase E · Tear down", "The SandboxClaim is deleted right after the PR - or kept for human review in VS Code "
         "and deleted on Release.",
         "Phase E: the Sandbox Claim is deleted right after the pull request, or kept for a human review in V S Code and deleted on release."),
    ])
    resources(r, "Kubernetes resources · coding agent", COMMON_ROWS + [
        ("Key Vault (Azure)", "kv-ws-… + Private Endpoint", "github-token - read only by the orchestrator when it opens the PR")])

    r.step("4 · Live demo")
    r.goto(PORTAL + "/", ready=lambda p: p.wait_for_selector("button[data-tab=workspaces]", timeout=15000))
    r.page.click("button[data-tab=workspaces]")
    r.k8s(True)
    r.show("Before the task", "The warm pool holds one pre-booted AIO workspace; no claims yet.",
           "Now the live demo. The warm pool holds one pre-booted workspace, and there are no claims yet.")
    r.page.click("button[data-tab=coding]")
    r.page.click("#cPresets button >> nth=1")
    if not r.page.is_checked("#cKeep"):
        r.page.check("#cKeep")
    r.show("Coding task", "Task: document how to run the order-service tests in its README and verify they pass. 'Keep workspace after the PR' "
           "lets us review the change in VS Code inside the same VM.",
           "Our task: document how to run the order service tests in its read me, and verify that they pass. We keep the workspace after the "
           "pull request, so we can review the change in V S Code.")
    r.page.click("text=Run coding task")
    t = wait_task(r, "Coding")
    r.show("Pull request opened", f"Done in {t['elapsed']}s: claim → clone → agent + tests → PR #{t.get('pr_number')}. The workspace is kept for "
           "review (last pipeline stage).", f"Done in {round(t['elapsed'])} seconds. Claim, clone, agent and tests, and pull request number "
           f"{t.get('pr_number')}. The workspace is kept for review.")
    scroll_detail(r, 3, 2.2)
    r.show("Diff and steps", "The diff collected from the VM, and every shell command the agent ran with its output.",
           "Here is the diff collected from the V M, and every command the agent ran, with its output.")
    if t.get("pr_url"):
        r.goto(t["pr_url"], ready=lambda p: p.wait_for_selector(".markdown-body, .js-comment-body", timeout=30000))
        r.show(f"PR #{t['pr_number']} on GitHub", f"Branch agent/{t['id']} opened by the orchestrator; the body contains the test results and the "
               "task / sandbox ids.", "This is the pull request on GitHub, opened by the orchestrator, with the test results in its description.",
               min_hold=6)
    sb = t["sandbox"]
    r.goto(f"{PORTAL}/s/{sb}/code-server/?folder=/home/gem/repo", ready=vscode_ready)
    r.show("Review in VS Code", f"code-server inside micro-VM <code>{sb}</code>, opened on the cloned repo with the agent's change.",
           "Now we review the change in V S Code, running inside the same micro V M, on the repository the agent worked on.")
    vs_review(r)
    release_and_watch(r, "coding")
    end_card(r, "Coding agent", ["fresh micro-VM per request", f"PR #{t.get('pr_number')} in {t['elapsed']}s", "token never in the VM",
                                 "VM deleted after review"],
             "That's the coding agent: a fresh micro V M per request, tests run inside the sandbox, and the GitHub token never leaves the "
             "orchestrator. Thanks for watching.")


def vs_review(r):
    p = r.page
    try:
        p.mouse.click(800, 400)
        p.keyboard.press("Escape")
        for name in ("src", "order-service"):
            p.click(f".explorer-folders-view .monaco-list-row >> text=/^{name}$/", timeout=8000)
            time.sleep(1.2)
        p.locator(".explorer-folders-view .monaco-list-row", has_text="README.md").last.click(timeout=8000)
        time.sleep(2)
        r.show("The agent's change", "order-service README.md with the new 'Running the tests' section, edited by the agent inside the VM "
               "(M = modified in Source Control).", "This is the read me with the new section the agent wrote. The M marks it as modified.")
        p.keyboard.press("Control+Backquote")
        time.sleep(3.5)
        term = p.locator("textarea.xterm-helper-textarea").last
        term.fill("cd src/order-service && git status --short && npm test 2>&1 | grep -E '^# \\{|^# (pass|fail)|^ok [0-9]+ - test' | tail -6; "
                  "ls /var/run/secrets/kubernetes.io 2>&1 | head -1; echo guest kernel: $(uname -r)")
        term.press("Enter")
        r.show("Verify inside the VM", "Re-running the tests in the VM's terminal. Also visible: no Kubernetes token in the VM, and its own guest kernel.",
               "In the terminal we run the tests again inside the V M. They pass. We can also see that there is no Kubernetes token in the V M, "
               "and that it runs its own guest kernel.", min_hold=14)
    except Exception as e:  # noqa: BLE001
        print("VS Code review step skipped:", e)
        r.hold(3)


# ------------------------------------------------------------------ post-processing
def blank_runs(video, min_len=0.08):
    """Time ranges whose main area (above the caption band) is a single flat colour (loading page)."""
    w, h, fps = 160, 90, 10
    raw = subprocess.run([FF, "-loglevel", "error", "-i", str(video), "-vf", f"fps={fps},scale={w}:{h}", "-f", "rawvideo",
                          "-pix_fmt", "gray", "-"], capture_output=True).stdout
    frames = np.frombuffer(raw, np.uint8).reshape(-1, h, w)
    flat = frames[:, : int(h * 0.78), :].astype(np.float32).std(axis=(1, 2)) < 6
    runs, start = [], None
    for i, b in enumerate(list(flat) + [False]):
        if b and start is None:
            start = i
        if not b and start is not None:
            if (i - start) / fps >= min_len:
                runs.append((max(0.0, start / fps - 0.1), i / fps + 0.1))
            start = None
    return runs


def finish_video(raw_video, speech, mp4, poster, tmp):
    cuts = blank_runs(raw_video)
    print("cutting blank ranges:", [(round(a, 1), round(b, 1)) for a, b in cuts])
    shift = lambda t: t - sum(max(0.0, min(t, b) - a) for a, b in cuts if t > a)
    keep = "+".join(f"between(t,{a:.2f},{b:.2f})" for a, b in cuts)
    vf = f"fps={FPS}" + (f",select='not({keep})'" if cuts else "") + f",setpts=N/{FPS}/TB"
    silent = tmp / "cut.mp4"
    subprocess.run([FF, "-y", "-loglevel", "error", "-i", str(raw_video), "-vf", vf, "-an", "-c:v", "libx264", "-preset", "slow",
                    "-crf", "28", "-pix_fmt", "yuv420p", str(silent)], check=True)
    # place narration on the cut timeline (never overlapping)
    inputs, parts, prev_end = [], [], 0.0
    for i, (t, mp3, secs) in enumerate(speech):
        start = max(shift(t), prev_end + 0.15)
        prev_end = start + secs
        inputs += ["-i", str(mp3)]
        ms = int(start * 1000)
        parts.append(f"[{i + 1}:a]adelay={ms}|{ms}[a{i}]")
    mix = ";".join(parts) + ";" + "".join(f"[a{i}]" for i in range(len(speech))) + \
        f"amix=inputs={len(speech)}:normalize=0:dropout_transition=0,apad[aout]"
    subprocess.run([FF, "-y", "-loglevel", "error", "-i", str(silent), *inputs, "-filter_complex", mix, "-map", "0:v", "-map", "[aout]",
                    "-c:v", "copy", "-c:a", "aac", "-b:a", "96k", "-shortest", "-movflags", "+faststart", str(mp4)], check=True)
    subprocess.run([FF, "-y", "-loglevel", "error", "-ss", "3", "-i", str(mp4), "-frames:v", "1", str(poster)], check=True)


def record(name, fn):
    OUT.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="rec-"))
    voice = Voice(OUT.parent.parent / ".tts-cache" if os.environ.get("TTS_CACHE") else tmp / "tts")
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
        rec = Rec(page, watch, voice, tmp)
        try:
            fn(rec)
            rec.quiet()
        finally:
            video = page.video.path()
            ctx.close()
            browser.close()
            watch.stop = True
    mp4, poster = OUT / f"{name}.mp4", OUT / f"{name}.png"
    finish_video(Path(video), rec.speech, mp4, poster, tmp)
    shutil.rmtree(tmp, ignore_errors=True)
    print(f"{mp4}  ({mp4.stat().st_size / 1e6:.1f} MB, {media_seconds(mp4):.0f}s, {len(rec.speech)} narration clips)")


if __name__ == "__main__":
    which = sys.argv[1] if len(sys.argv) > 1 else "all"
    if which in ("browser", "all"):
        record("browser-agent-demo", browser_demo)
    if which in ("coding", "all"):
        record("coding-agent-demo", coding_demo)
