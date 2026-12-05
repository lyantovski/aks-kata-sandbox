"""Agent Workspaces orchestrator + portal.

Runs AI agents (Azure OpenAI in Microsoft Foundry) against AIO Sandbox workspaces
(ghcr.io/agent-infra/sandbox) - one Kata v2 micro-VM per task, provisioned with Agent Sandbox.

  * Browser / computer-use agent: claims a workspace from the warm pool and drives Chromium
    through the AIO browser API (navigate, read, elements, click, fill, keys, screenshots).
  * Coding agent: one workspace per request -> clone repo -> edit + run tests -> the orchestrator
    (not the sandbox) commits the diff and opens a GitHub PR -> the workspace is deleted.

Credentials live only here: Workload Identity -> Entra ID tokens for Azure OpenAI and Key Vault
(GitHub token). Sandboxes get no Kubernetes token and no cloud / GitHub credentials.
Standard library only.
"""
import base64
import http.client
import json
import os
import shlex
import socket
import ssl
import sys
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

NS = os.environ.get("WS_NAMESPACE", "agent-workspaces")
FOUNDRY = os.environ.get("FOUNDRY_ENDPOINT", "").rstrip("/") + "/"
DEPLOYMENT = os.environ.get("FOUNDRY_DEPLOYMENT", "kata-gpt-4-1")
KV_URI = os.environ.get("KEYVAULT_URI", "").rstrip("/") + "/"
REPO = os.environ.get("GITHUB_REPO", "lyantovski/aks-store-demo")
AIO_KEY = os.environ.get("AIO_API_KEY", "")
TEMPLATE, POOL, POLICY = "aio-workspace", "aio-pool", "aio-workspace-policy"
AIO_PORT = 8080
APP_DIR = os.path.dirname(os.path.abspath(__file__))
TTL_MINUTES = 60

SA_DIR = "/var/run/secrets/kubernetes.io/serviceaccount"
API = f"https://{os.environ.get('KUBERNETES_SERVICE_HOST', 'kubernetes.default.svc')}:{os.environ.get('KUBERNETES_SERVICE_PORT', '443')}"
SSL_CTX = ssl.create_default_context(cafile=f"{SA_DIR}/ca.crt") if os.path.exists(f"{SA_DIR}/ca.crt") else None
SBX = f"/apis/agents.x-k8s.io/v1beta1/namespaces/{NS}/sandboxes"
EXT = f"/apis/extensions.agents.x-k8s.io/v1beta1/namespaces/{NS}"
SNAP = f"/apis/podsnapshot.aks.azure.com/v1alpha1/namespaces/{NS}"


class ApiError(Exception):
    def __init__(self, code, body):
        super().__init__(f"{code}: {body[:500]}")
        self.code = code
        try:
            j = json.loads(body)
            self.message = j.get("message") or (j.get("error") or {}).get("message") or body
        except Exception:
            self.message = body[:500]


# ------------------------------------------------------------------ generic HTTP
def http_json(method, url, body=None, headers=None, timeout=60, form=False, raw=False, ctx=None):
    hdrs = dict(headers or {})
    data = None
    if body is not None:
        if form:
            data = urllib.parse.urlencode(body).encode()
            hdrs["Content-Type"] = "application/x-www-form-urlencoded"
        else:
            data = json.dumps(body).encode()
            hdrs.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, method=method, headers=hdrs)
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
            payload = r.read()
            return payload if raw else (json.loads(payload) if payload else {})
    except urllib.error.HTTPError as e:
        raise ApiError(e.code, e.read().decode(errors="replace"))


def k8s(method, path, body=None, ctype="application/json"):
    with open(f"{SA_DIR}/token") as f:
        token = f.read().strip()
    return http_json(method, API + path, body, {"Authorization": f"Bearer {token}", "Content-Type": ctype}, 30, ctx=SSL_CTX)


def items(path):
    try:
        return k8s("GET", path).get("items", [])
    except ApiError as e:
        if e.code == 404:
            return []
        raise


def cond(obj, ctype):
    for c in (obj.get("status") or {}).get("conditions") or []:
        if c.get("type") == ctype:
            return c
    return None


def is_true(obj, ctype):
    c = cond(obj, ctype)
    return bool(c and c.get("status") == "True")


# ------------------------------------------------------------------ Entra ID (Workload Identity)
_TOKENS, _TOKENS_LOCK = {}, threading.Lock()


def aad_token(scope):
    with _TOKENS_LOCK:
        cached = _TOKENS.get(scope)
        if cached and cached[1] - 300 > time.time():
            return cached[0]
    authority = os.environ.get("AZURE_AUTHORITY_HOST", "https://login.microsoftonline.com/").rstrip("/")
    with open(os.environ["AZURE_FEDERATED_TOKEN_FILE"]) as f:
        assertion = f.read().strip()
    r = http_json("POST", f"{authority}/{os.environ['AZURE_TENANT_ID']}/oauth2/v2.0/token", {
        "client_id": os.environ["AZURE_CLIENT_ID"], "scope": scope, "grant_type": "client_credentials",
        "client_assertion_type": "urn:ietf:params:oauth:client-assertion-type:jwt-bearer", "client_assertion": assertion},
        form=True, timeout=30)
    with _TOKENS_LOCK:
        _TOKENS[scope] = (r["access_token"], time.time() + int(r.get("expires_in", 3600)))
    return r["access_token"]


# ------------------------------------------------------------------ Key Vault + GitHub
_SECRETS = {}


def kv_get(name, max_age=600):
    c = _SECRETS.get(name)
    if c and time.time() - c[1] < max_age:
        return c[0]
    r = http_json("GET", f"{KV_URI}secrets/{name}?api-version=7.4",
                  headers={"Authorization": f"Bearer {aad_token('https://vault.azure.net/.default')}"})
    _SECRETS[name] = (r["value"], time.time())
    return r["value"]


def kv_set(name, value):
    http_json("PUT", f"{KV_URI}secrets/{name}?api-version=7.4", {"value": value, "contentType": "text/plain"},
              headers={"Authorization": f"Bearer {aad_token('https://vault.azure.net/.default')}"})


def gh(method, path, body=None):
    return http_json(method, f"https://api.github.com{path}", body, {
        "Authorization": f"Bearer {kv_get('github-token')}", "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "aks-kata-agent-workspaces"}, timeout=60)


def create_pull_request(task_id, base_sha, changes, title, body):
    """changes: list of (status, path, content|None). Builds tree/commit/ref/PR via the Git Data API."""
    repo = gh("GET", f"/repos/{REPO}")
    base_tree = gh("GET", f"/repos/{REPO}/git/commits/{base_sha}")["tree"]["sha"]
    entries = []
    for status, path, content in changes:
        if status == "D":
            entries.append({"path": path, "mode": "100644", "type": "blob", "sha": None})
        else:
            entries.append({"path": path, "mode": "100644", "type": "blob", "content": content})
    tree = gh("POST", f"/repos/{REPO}/git/trees", {"base_tree": base_tree, "tree": entries})
    commit = gh("POST", f"/repos/{REPO}/git/commits", {"message": title, "tree": tree["sha"], "parents": [base_sha]})
    branch = f"agent/{task_id}"
    gh("POST", f"/repos/{REPO}/git/refs", {"ref": f"refs/heads/{branch}", "sha": commit["sha"]})
    owner = REPO.split("/")[0]
    for attempt in range(5):  # GitHub sometimes returns 5xx right after a new ref is created
        try:
            pr = gh("POST", f"/repos/{REPO}/pulls", {"title": title, "head": branch, "base": repo["default_branch"], "body": body})
            break
        except ApiError as e:
            existing = gh("GET", f"/repos/{REPO}/pulls?head={owner}:{branch}&state=open") if e.code >= 500 or e.code == 422 else []
            if existing:
                pr = existing[0]
                break
            if e.code < 500 or attempt == 4:
                raise
            time.sleep(3 * (attempt + 1))
    return pr["html_url"], pr["number"], branch


# ------------------------------------------------------------------ Azure OpenAI (Foundry)
def compact_history(messages, keep=3, limit=900):
    """Keep only the newest tool results in full; older ones are truncated to save tokens."""
    tool_idx = [i for i, m in enumerate(messages) if m["role"] == "tool"]
    for i in tool_idx[:-keep]:
        c = messages[i]["content"]
        if len(c) > limit:
            messages[i]["content"] = c[:limit] + f"\n[... truncated {len(c) - limit} chars from an earlier step]"


def chat(messages, tools, usage):
    url = f"{FOUNDRY}openai/deployments/{DEPLOYMENT}/chat/completions?api-version=2024-10-21"
    compact_history(messages)
    for attempt in range(8):
        try:
            r = http_json("POST", url, {"messages": messages, "tools": tools, "tool_choice": "auto", "parallel_tool_calls": False,
                                        "temperature": 0.2, "max_tokens": 1500},
                          {"Authorization": f"Bearer {aad_token('https://cognitiveservices.azure.com/.default')}"}, timeout=180)
            u = r.get("usage") or {}
            usage["prompt"] += u.get("prompt_tokens", 0)
            usage["completion"] += u.get("completion_tokens", 0)
            usage["calls"] += 1
            return r["choices"][0]["message"]
        except ApiError as e:
            if e.code in (429, 500, 503) and attempt < 7:
                time.sleep(min(60, 8 * (attempt + 1)))
                continue
            raise


# ------------------------------------------------------------------ AIO sandbox client
def aio(ip, method, path, body=None, timeout=120, raw=False):
    r = http_json(method, f"http://{ip}:{AIO_PORT}{path}", body, {"X-AIO-API-Key": AIO_KEY}, timeout=timeout, raw=raw)
    if not raw and isinstance(r, dict) and r.get("success") is False:
        raise RuntimeError(r.get("message") or "AIO call failed")
    return r


def aio_shell(ip, command, cwd=None, timeout=300):
    # AIO runs commands in a PTY: disable pagers/prompts so git & co. never block waiting for input
    body = {"command": "export GIT_PAGER=cat PAGER=cat GIT_TERMINAL_PROMPT=0 CI=1; " + command, "timeout": timeout}
    if cwd:
        body["exec_dir"] = cwd
    d = aio(ip, "POST", "/v1/shell/exec", body, timeout=timeout + 30).get("data") or {}
    return d.get("output", ""), d.get("exit_code"), d.get("status")


def wait_aio(ip, timeout=180):
    start = time.time()
    while time.time() - start < timeout:
        try:
            aio(ip, "GET", "/v1/sandbox", timeout=10)
            return round(time.time() - start, 1)
        except Exception:
            time.sleep(2)
    raise RuntimeError("AIO sandbox API did not become ready")


def screenshot(ip, quality=55):
    return aio(ip, "GET", f"/v1/browser/page/screenshot?format=jpeg&quality={quality}", raw=True, timeout=60)


# ------------------------------------------------------------------ workspaces (Agent Sandbox)
CLAIM_LATENCY = {}


def claim_workspace(name, labels):
    started = time.time()
    shutdown = (datetime.now(timezone.utc) + timedelta(minutes=TTL_MINUTES)).strftime("%Y-%m-%dT%H:%M:%SZ")
    k8s("POST", f"{EXT}/sandboxclaims", {
        "apiVersion": "extensions.agents.x-k8s.io/v1beta1", "kind": "SandboxClaim",
        "metadata": {"name": name, "namespace": NS, "labels": labels},
        "spec": {"warmPoolRef": {"name": POOL},
                 "lifecycle": {"shutdownPolicy": "Delete", "shutdownTime": shutdown}}})
    while time.time() - started < 600:
        c = k8s("GET", f"{EXT}/sandboxclaims/{name}")
        sb = (c.get("status") or {}).get("sandbox") or {}
        if is_true(c, "Ready") and sb.get("name"):
            s = k8s("GET", f"{SBX}/{sb['name']}")
            ip = ((s.get("status") or {}).get("podIPs") or [None])[0]
            if ip:
                CLAIM_LATENCY[name] = round(time.time() - started, 1)
                return sb["name"], ip, CLAIM_LATENCY[name], shutdown
        time.sleep(0.5)
    raise RuntimeError("timed out waiting for a workspace from the warm pool")


def release_claim(name):
    try:
        k8s("DELETE", f"{EXT}/sandboxclaims/{name}", {"propagationPolicy": "Foreground"})
    except ApiError as e:
        if e.code != 404:
            raise


# ------------------------------------------------------------------ tasks
TASKS, SHOTS, LOCK = {}, {}, threading.Lock()


def new_task(kind, prompt, keep):
    tid = f"{kind[:3]}-{uuid.uuid4().hex[:6]}"
    t = {"id": tid, "kind": kind, "prompt": prompt, "keep_workspace": keep, "status": "queued", "created": time.time(),
         "claim": None, "sandbox": None, "ip": None, "steps": [], "result": None, "error": None,
         "pr_url": None, "pr_number": None, "branch": None, "diff": None, "diffstat": None, "base_sha": None,
         "usage": {"prompt": 0, "completion": 0, "calls": 0}, "timings": {}, "ttl": None,
         "workspace_deleted": None, "finished": None, "shots": 0}
    with LOCK:
        TASKS[tid] = t
        SHOTS[tid] = []
    return t


def step(t, kind, text, **extra):
    with LOCK:
        t["steps"].append({"t": time.time(), "kind": kind, "text": str(text)[:4000], **extra})


def add_shot(t, data):
    with LOCK:
        SHOTS[t["id"]].append(data)
        if len(SHOTS[t["id"]]) > 40:
            SHOTS[t["id"]].pop(0)
        t["shots"] += 1
        return t["shots"]


def short_args(args):
    s = json.dumps(args, ensure_ascii=False)
    return s if len(s) < 300 else s[:300] + "…"


def compact(md):
    """Collapse whitespace / empty lines so page text fits the model context."""
    lines = [" ".join(line.split()) for line in md.splitlines()]
    return "\n".join(line for line in lines if line)


def run_agent(t, system, user, tools, execute, max_steps, budget_s=420):
    messages = [{"role": "system", "content": system + f" You have at most {max_steps} tool calls."},
                {"role": "user", "content": user}]
    started, history = time.time(), []
    for n in range(max_steps):
        if time.time() - started > budget_s or n == max_steps - 1:
            messages.append({"role": "user", "content": "Time/step budget reached. Call finish now with the best result you have."})
        msg = chat(messages, tools, t["usage"])
        if msg.get("content"):
            step(t, "thought", msg["content"])
        calls = msg.get("tool_calls") or []
        if not calls:
            return {"answer": msg.get("content") or ""}
        messages.append({"role": "assistant", "content": msg.get("content"), "tool_calls": calls})
        images = []
        for c in calls:
            name = c["function"]["name"]
            try:
                args = json.loads(c["function"].get("arguments") or "{}")
            except json.JSONDecodeError:
                args = {}
            if name == "finish":
                step(t, "tool", f"finish({short_args(args)})")
                return args
            step(t, "tool", f"{name}({short_args(args)})")
            key = (name, json.dumps(args, sort_keys=True))
            history.append(key)
            if history[-3:] == [key] * 3:
                out = ("You already called this 3 times with the same arguments and got the same result. "
                       "Change approach (another tool, offset, navigate to a more specific URL) or call finish.")
                step(t, "result", out)
                messages.append({"role": "tool", "tool_call_id": c["id"], "content": out})
                continue
            try:
                out = execute(name, args)
            except Exception as e:  # noqa: BLE001 - errors are returned to the model
                out = f"ERROR: {e}"
            if isinstance(out, tuple):  # (text, jpeg) -> attach image for the model
                out, img = out
                images.append(img)
            step(t, "result", out[:1500])
            messages.append({"role": "tool", "tool_call_id": c["id"], "content": out[:8000]})
        if images:
            for m in messages:  # keep only the newest screenshot in context
                if m["role"] == "user" and isinstance(m["content"], list):
                    m["content"] = "[older screenshot removed]"
            messages.append({"role": "user", "content": [
                {"type": "text", "text": "Screenshot of the current browser viewport:"},
                {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(images[-1]).decode()}}]})
    return {"answer": "Stopped: maximum number of steps reached."}


def fn(name, desc, props=None, required=None):
    return {"type": "function", "function": {"name": name, "description": desc, "parameters": {
        "type": "object", "properties": props or {}, "required": required or []}}}


# ---------- browser / computer-use agent
BROWSER_TOOLS = [
    fn("navigate", "Open a URL in the browser.", {"url": {"type": "string"}}, ["url"]),
    fn("read_page", "Return the current page as compact markdown, 6000 characters at a time. Use offset to read further.",
       {"offset": {"type": "integer", "description": "character offset, default 0"}}),
    fn("find_text", "Search the current page text for a phrase; returns matching lines with context.", {"text": {"type": "string"}}, ["text"]),
    fn("get_elements", "List visible interactive elements (index, tag, text, href, placeholder). Use contains to filter by text/href.",
       {"contains": {"type": "string", "description": "optional case-insensitive filter"}}),
    fn("click", "Click an interactive element by index (from get_elements).", {"index": {"type": "integer"}}, ["index"]),
    fn("fill", "Fill an input element (by index) with text.", {"index": {"type": "integer"}, "text": {"type": "string"}}, ["index", "text"]),
    fn("press_key", "Press a keyboard key, e.g. Enter, Escape, PageDown.", {"key": {"type": "string"}}, ["key"]),
    fn("scroll", "Scroll the page.", {"direction": {"type": "string", "enum": ["up", "down"]}}, ["direction"]),
    fn("screenshot", "Look at the current viewport (image). Use when layout or visuals matter."),
    fn("finish", "Finish the task with the final answer.", {"answer": {"type": "string", "description": "Markdown answer, cite URLs used."}}, ["answer"]),
]
BROWSER_SYSTEM = (
    "You are a browser / computer-use agent operating a real Chromium browser (one tab) inside an isolated sandbox VM. "
    "Complete the user's task with the tools, one tool call at a time. Prefer read_page (paginate with offset) or find_text "
    "to read content and get_elements + click/fill to interact; use screenshot when visual layout matters. "
    "Navigate directly to specific URLs when you can infer them. Be efficient. "
    "When done call finish with a concise markdown answer that cites the URLs you used.")


def browser_execute(t):
    ip = t["ip"]

    def snap():
        try:
            add_shot(t, screenshot(ip))
        except Exception:
            pass

    def execute(name, a):
        if name == "navigate":
            d = aio(ip, "POST", "/v1/browser/page/navigate", {"url": a["url"]}, timeout=90)["data"]
            snap()
            return f"Loaded {d.get('url')} (status {d.get('status')}) title: {d.get('title')}"
        if name == "read_page":
            d = aio(ip, "GET", "/v1/browser/page/markdown", timeout=60)["data"]
            md = compact(d.get("markdown") or "")
            off = max(0, int(a.get("offset") or 0))
            chunk = md[off:off + 6000]
            more = f"; call read_page with offset={off + 6000} for more" if off + 6000 < len(md) else " (end of page)"
            return f"[chars {off}-{off + len(chunk)} of {len(md)}{more}]\n{chunk}"
        if name == "find_text":
            d = aio(ip, "GET", "/v1/browser/page/markdown", timeout=60)["data"]
            lines = compact(d.get("markdown") or "").splitlines()
            needle = a["text"].lower()
            hits = [i for i, line in enumerate(lines) if needle in line.lower()][:20]
            return "\n---\n".join("\n".join(lines[max(0, i - 2):i + 3]) for i in hits) or f"'{a['text']}' not found on the page"
        if name == "get_elements":
            els = aio(ip, "GET", "/v1/browser/page/elements", timeout=60)["data"]
            flt = (a.get("contains") or "").lower()
            lines = []
            for e in els:
                if not e.get("is_visible"):
                    continue
                desc = " ".join(x for x in [e.get("tag") or "", (e.get("text") or "").strip()[:70],
                                             f"href={e['href'][:80]}" if e.get("href") else "",
                                             f"placeholder={e['placeholder']}" if e.get("placeholder") else ""] if x)
                if flt and flt not in desc.lower():
                    continue
                lines.append(f"[{e['index']}] {desc}")
                if len(lines) >= 120:
                    break
            return "\n".join(lines) or "no matching visible interactive elements"
        if name == "click":
            aio(ip, "POST", "/v1/browser/page/click", {"index": int(a["index"])}, timeout=60)
            time.sleep(1.5)
            snap()
            return "clicked"
        if name == "fill":
            aio(ip, "POST", "/v1/browser/page/fill", {"index": int(a["index"]), "text": a["text"]}, timeout=60)
            snap()
            return "filled"
        if name == "press_key":
            aio(ip, "POST", "/v1/browser/page/press_key", {"key": a["key"]}, timeout=60)
            time.sleep(1.5)
            snap()
            return f"pressed {a['key']}"
        if name == "scroll":
            aio(ip, "POST", "/v1/browser/page/scroll", {"direction": a.get("direction", "down"), "amount": 700}, timeout=60)
            snap()
            return "scrolled"
        if name == "screenshot":
            img = screenshot(ip, 60)
            add_shot(t, img)
            return ("screenshot attached", img)
        return f"unknown tool {name}"
    return execute


# ---------- coding agent
WORKDIR = "/home/gem/repo"
CODING_TOOLS = [
    fn("run_shell", "Run a shell command in the repository (cwd = /home/gem/repo). Returns combined output.",
       {"command": {"type": "string"}, "timeout_seconds": {"type": "integer"}}, ["command"]),
    fn("read_file", "Read a file. Lines are 1-based and inclusive (default: first 400 lines). "
                    "Output is prefixed with '<line>| ' - the prefix is NOT part of the file content.",
       {"path": {"type": "string"}, "start_line": {"type": "integer"}, "end_line": {"type": "integer"}}, ["path"]),
    fn("write_file", "Create or overwrite a file with the given content.", {"path": {"type": "string"}, "content": {"type": "string"}}, ["path", "content"]),
    fn("str_replace", "Replace an exact, unique string in a file.",
       {"path": {"type": "string"}, "old_str": {"type": "string"}, "new_str": {"type": "string"}}, ["path", "old_str", "new_str"]),
    fn("finish", "Finish: the orchestrator will open a pull request with your changes.",
       {"pr_title": {"type": "string"}, "pr_body": {"type": "string", "description": "Markdown: what changed and test results."},
        "summary": {"type": "string"}}, ["pr_title", "pr_body"]),
]


def coding_system():
    return (f"You are a coding agent in an isolated sandbox VM. A fresh shallow clone of github.com/{REPO} is at {WORKDIR}. "
            "Make the smallest correct change that completes the task, following the repository's existing style. "
            "Never remove or weaken existing behaviour or tests; if part of the request already exists, keep it and only add what is missing. "
            "Explore with run_shell (ls, cat, grep) and read_file; edit with str_replace or write_file. "
            "Run the relevant tests and make sure they pass, e.g. for order-service: "
            "`cd /home/gem/repo/src/order-service && npm ci --no-audit --no-fund && npm test`. "
            "Do NOT commit, push or create branches - you have no credentials; the orchestrator opens the pull request. "
            "When done call finish with a PR title and a markdown PR description that includes the test results.")


def abs_path(p):
    return p if p.startswith("/") else f"{WORKDIR}/{p}"


def coding_execute(t):
    ip = t["ip"]

    def execute(name, a):
        if name == "run_shell":
            out, code, status = aio_shell(ip, a["command"], WORKDIR, min(int(a.get("timeout_seconds") or 300), 600))
            return f"[exit {code}, {status}]\n{out[-6000:]}"
        if name == "read_file":
            # 1-based, inclusive, numbered lines (AIO's /v1/file/read is 0-based which confused the model)
            s = max(1, int(a.get("start_line") or 1))
            e = int(a["end_line"]) if a.get("end_line") is not None else s + 399
            out, code, _ = aio_shell(ip, f"awk -v s={s} -v e={e} 'NR>=s && NR<=e {{printf \"%5d| %s\\n\", NR, $0}}' "
                                         f"{shlex.quote(abs_path(a['path']))}; echo \"[total lines: $(wc -l < {shlex.quote(abs_path(a['path']))})]\"",
                                     WORKDIR, 60)
            return out[:9000]
        if name == "write_file":
            aio(ip, "POST", "/v1/file/write", {"file": abs_path(a["path"]), "content": a["content"]})
            return f"wrote {a['path']} ({len(a['content'])} chars)"
        if name == "str_replace":
            r = aio(ip, "POST", "/v1/file/str_replace_editor",
                    {"command": "str_replace", "path": abs_path(a["path"]), "old_str": a["old_str"], "new_str": a["new_str"]})
            return str(r.get("message") or "replaced")[:500]
        return f"unknown tool {name}"
    return execute


def collect_changes(ip):
    out, _, _ = aio_shell(ip, "git add -A && git status --porcelain=v1 --no-renames", WORKDIR, 60)
    changes = []
    for line in out.splitlines():
        if len(line) < 4:
            continue
        status, path = line[:2].strip(), line[3:].strip().strip('"')
        if status.startswith("D"):
            changes.append(("D", path, None))
        else:
            content = aio(ip, "POST", "/v1/file/read", {"file": f"{WORKDIR}/{path}"})["data"].get("content") or ""
            changes.append(("M" if status.startswith("M") else "A", path, content))
    diff, _, _ = aio_shell(ip, "git --no-pager diff --cached --stat && echo && git --no-pager diff --cached | head -c 60000", WORKDIR, 60)
    return changes, diff


# ---------- task runner
def run_task(t):
    try:
        t["status"] = "claiming"
        step(t, "platform", "SandboxClaim -> warm pool aio-pool (Kata v2 micro-VM)")
        claim = f"{t['kind'][:3]}-{t['id'].split('-')[1]}"
        sb, ip, latency, ttl = claim_workspace(claim, {"ws.aks.azure.com/kind": t["kind"], "ws.aks.azure.com/task": t["id"]})
        t.update({"claim": claim, "sandbox": sb, "ip": ip, "ttl": ttl})
        t["timings"]["claim_s"] = latency
        step(t, "platform", f"workspace {sb} ready in {latency}s (ip {ip}); safety TTL {ttl}")
        t["timings"]["aio_api_s"] = wait_aio(ip)
        t["status"] = "running"
        started = time.time()
        if t["kind"] == "browser":
            result = run_agent(t, BROWSER_SYSTEM, t["prompt"], BROWSER_TOOLS, browser_execute(t), 25)
            t["result"] = result.get("answer")
            try:
                add_shot(t, screenshot(ip))
            except Exception:
                pass
        else:
            out, code, _ = aio_shell(ip, f"rm -rf {WORKDIR} && git clone --depth 1 https://github.com/{REPO}.git {WORKDIR} "
                                         f"&& cd {WORKDIR} && printf '%s\\n' .tap/ coverage/ .nyc_output/ __pycache__/ '*.pyc' "
                                         f"node_modules/ target/ >> .git/info/exclude && git rev-parse HEAD", None, 300)
            t["base_sha"] = out.strip().splitlines()[-1]
            step(t, "platform", f"cloned github.com/{REPO} @ {t['base_sha'][:10]} (public clone, no credentials in sandbox)")
            result = run_agent(t, coding_system(), t["prompt"], CODING_TOOLS, coding_execute(t), 30, budget_s=900)
            t["result"] = result.get("summary") or result.get("pr_body") or result.get("answer")
            changes, diff = collect_changes(ip)
            t["diff"] = diff[-20000:]
            t["diffstat"] = [f"{s} {p}" for s, p, _ in changes]
            if not changes:
                step(t, "platform", "no file changes - no pull request")
            elif not result.get("pr_title"):
                step(t, "platform", "agent did not finish with a PR title - no pull request")
            else:
                t["status"] = "creating-pr"
                url, num, branch = create_pull_request(t["id"], t["base_sha"], changes, result["pr_title"],
                                                       result.get("pr_body", "") + f"\n\n---\n_Opened by the Agent Workspaces orchestrator "
                                                       f"(task `{t['id']}`, sandbox `{sb}`, Kata VM isolation v2 on AKS)._")
                t.update({"pr_url": url, "pr_number": num, "branch": branch})
                step(t, "platform", f"PR #{num} opened by the orchestrator: {url}")
        t["timings"]["agent_s"] = round(time.time() - started, 1)
        t["status"] = "done"
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        t["error"] = getattr(e, "message", None) or str(e)
        t["status"] = "failed"
        step(t, "error", t["error"])
    finally:
        t["finished"] = time.time()
        if t["claim"] and (not t["keep_workspace"] or t["status"] == "failed"):
            release_claim(t["claim"])
            t["workspace_deleted"] = time.time()
            step(t, "platform", f"SandboxClaim {t['claim']} deleted -> workspace {t['sandbox']} destroyed")
        elif t["claim"]:
            where = f"VS Code /s/{t['sandbox']}/code-server/?folder={WORKDIR}" if t["kind"] == "coding" else f"VNC /s/{t['sandbox']}/vnc/"
            step(t, "platform", f"workspace {t['sandbox']} kept for human review ({where}); Release deletes it, safety TTL {t.get('ttl')}")


def start_task(body):
    kind = body.get("kind")
    if kind not in ("browser", "coding"):
        raise ApiError(400, json.dumps({"message": "kind must be browser or coding"}))
    prompt = (body.get("prompt") or "").strip()
    if not prompt:
        raise ApiError(400, json.dumps({"message": "prompt is required"}))
    t = new_task(kind, prompt[:4000], bool(body.get("keep_workspace", kind == "browser")))
    threading.Thread(target=run_task, args=(t,), daemon=True).start()
    return {"id": t["id"]}


def task_view(t, full=False):
    with LOCK:
        v = {k: v for k, v in t.items() if k not in ("steps", "diff") or full}
    v["elapsed"] = round((t["finished"] or time.time()) - t["created"], 1)
    return v


# ------------------------------------------------------------------ overview
def view_overview():
    claims = {((c.get("status") or {}).get("sandbox") or {}).get("name"): c for c in items(f"{EXT}/sandboxclaims")}
    by_sandbox = {t["sandbox"]: t for t in TASKS.values() if t.get("sandbox")}
    sbs = []
    for s in items(SBX):
        md, st = s["metadata"], s.get("status") or {}
        c = claims.get(md["name"])
        owners = [o.get("kind") for o in md.get("ownerReferences") or []]
        t = by_sandbox.get(md["name"])
        sbs.append({"name": md["name"], "created": md.get("creationTimestamp"), "ready": is_true(s, "Ready"),
                    "node": st.get("nodeName"), "ip": (st.get("podIPs") or [None])[0],
                    "state": "claimed" if c else ("warm (idle)" if "SandboxWarmPool" in owners else "standalone"),
                    "claim": c["metadata"]["name"] if c else None,
                    "ttl": ((c or {}).get("spec") or {}).get("lifecycle", {}).get("shutdownTime"),
                    "task": t["id"] if t else None, "kind": t["kind"] if t else None,
                    "deleting": bool(md.get("deletionTimestamp"))})
    sbs.sort(key=lambda x: x["created"] or "", reverse=True)
    try:
        pool = k8s("GET", f"{EXT}/sandboxwarmpools/{POOL}")
        pool_v = {"replicas": pool["spec"].get("replicas", 0), "ready": (pool.get("status") or {}).get("readyReplicas", 0)}
    except ApiError:
        pool_v = {"replicas": 0, "ready": 0}
    return {"namespace": NS, "repo": REPO, "model": DEPLOYMENT, "foundry": FOUNDRY, "keyvault": KV_URI,
            "pool": pool_v, "sandboxes": sbs, "github": github_status()}


_GH_STATUS = {"t": 0, "v": None}


def github_status():
    if time.time() - _GH_STATUS["t"] < 300 and _GH_STATUS["v"]:
        return _GH_STATUS["v"]
    try:
        u = gh("GET", "/user")
        v = {"ok": True, "login": u.get("login")}
    except Exception as e:  # noqa: BLE001
        v = {"ok": False, "error": (getattr(e, "message", None) or str(e))[:200]}
    _GH_STATUS.update(t=time.time(), v=v)
    return v


def view_events():
    evs = items(f"/api/v1/namespaces/{NS}/events")
    out = [{"time": e.get("lastTimestamp") or e.get("eventTime") or e["metadata"].get("creationTimestamp"),
            "type": e.get("type"), "reason": e.get("reason"), "message": e.get("message"),
            "object": f"{e['involvedObject'].get('kind')}/{e['involvedObject'].get('name')}", "count": e.get("count", 1)} for e in evs]
    out.sort(key=lambda x: x["time"] or "", reverse=True)
    return out[:100]


# ------------------------------------------------------------------ HTTP
HOP = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailers", "transfer-encoding", "upgrade", "host"}


def sandbox_ip(name):
    s = k8s("GET", f"{SBX}/{name}")
    ip = ((s.get("status") or {}).get("podIPs") or [None])[0]
    if not ip:
        raise ApiError(409, json.dumps({"message": "workspace has no IP"}))
    return ip


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        if self.command != "GET" or not self.path.startswith(("/api/", "/healthz", "/s/")):
            print(f"{self.command} {self.path[:120]} -> {args[1] if len(args) > 1 else ''}", flush=True)

    def reply(self, code, obj, ctype="application/json"):
        b = obj if isinstance(obj, bytes) else json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(b)

    # ---- reverse proxy to a workspace: /s/<sandbox>/<path>  (VNC, VS Code, docs) - API key injected here
    def proxy(self, path):
        _, _, rest = path.partition("/s/")
        name, _, sub = rest.partition("/")
        ip = sandbox_ip(name)
        target = "/" + sub
        if self.headers.get("Upgrade", "").lower() == "websocket":
            return self.ws_relay(ip, target)
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else None
        conn = http.client.HTTPConnection(ip, AIO_PORT, timeout=120)
        hdrs = {k: v for k, v in self.headers.items() if k.lower() not in HOP and k.lower() != "cookie"}
        hdrs["X-AIO-API-Key"] = AIO_KEY
        conn.request(self.command, target, body=body, headers=hdrs)
        r = conn.getresponse()
        data = r.read()
        self.send_response(r.status)
        for k, v in r.getheaders():
            if k.lower() in HOP or k.lower() == "content-length":
                continue
            if k.lower() == "location" and v.startswith("/"):
                v = f"/s/{name}{v}"
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)
        conn.close()

    def ws_relay(self, ip, target):
        up = socket.create_connection((ip, AIO_PORT), timeout=30)
        lines = [f"{self.command} {target} HTTP/1.1", f"Host: {ip}:{AIO_PORT}", f"X-AIO-API-Key: {AIO_KEY}"]
        lines += [f"{k}: {v}" for k, v in self.headers.items() if k.lower() not in ("host", "cookie", "origin")]
        up.sendall(("\r\n".join(lines) + "\r\n\r\n").encode())
        up.settimeout(None)
        self.connection.settimeout(None)
        self.close_connection = True

        def pipe(src, dst):
            try:
                while True:
                    b = src.recv(65536)
                    if not b:
                        break
                    dst.sendall(b)
            except OSError:
                pass
            finally:
                for s in (src, dst):
                    try:
                        s.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass

        th = threading.Thread(target=pipe, args=(up, self.connection), daemon=True)
        th.start()
        pipe(self.connection, up)
        th.join(5)
        up.close()

    def handle_any(self):
        path = self.path.split("?")[0]
        try:
            if path.startswith("/s/"):
                return self.proxy(self.path)
            if self.command == "GET" and path in ("/", "/index.html"):
                with open(os.path.join(APP_DIR, "index.html"), "rb") as f:
                    return self.reply(200, f.read(), "text/html; charset=utf-8")
            if path == "/healthz":
                return self.reply(200, {"ok": True})
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length) or b"{}") if length else {}
            parts = path.strip("/").split("/")
            if parts[:2] == ["api", "overview"]:
                return self.reply(200, view_overview())
            if parts[:2] == ["api", "events"]:
                if self.command == "DELETE":
                    n = len(items(f"/api/v1/namespaces/{NS}/events"))
                    k8s("DELETE", f"/api/v1/namespaces/{NS}/events")
                    return self.reply(200, {"deleted": n})
                return self.reply(200, view_events())
            if parts[:3] == ["api", "pool", "scale"] and self.command == "POST":
                r = max(0, min(int(body.get("replicas", 1)), 4))
                k8s("PATCH", f"{EXT}/sandboxwarmpools/{POOL}", {"spec": {"replicas": r}}, "application/merge-patch+json")
                return self.reply(200, {"replicas": r})
            if parts[:2] == ["api", "tasks"]:
                if len(parts) == 2:
                    if self.command == "POST":
                        return self.reply(200, start_task(body))
                    with LOCK:
                        ts = sorted(TASKS.values(), key=lambda x: x["created"], reverse=True)
                    return self.reply(200, [task_view(t) for t in ts])
                t = TASKS.get(parts[2])
                if not t:
                    return self.reply(404, {"error": "unknown task"})
                if len(parts) == 3:
                    return self.reply(200, task_view(t, True))
                if parts[3] == "shot":
                    with LOCK:
                        shots = SHOTS.get(t["id"]) or []
                        img = shots[-1] if shots else None
                    return self.reply(200, img, "image/jpeg") if img else self.reply(404, {"error": "no screenshot"})
                if parts[3] == "release" and self.command == "POST":
                    if t["claim"] and not t["workspace_deleted"]:
                        release_claim(t["claim"])
                        t["workspace_deleted"] = time.time()
                        step(t, "platform", f"SandboxClaim {t['claim']} deleted by user -> workspace destroyed")
                    return self.reply(200, {"released": t["claim"]})
            if parts[:2] == ["api", "sandboxes"] and len(parts) == 3 and self.command == "DELETE":
                k8s("DELETE", f"{SBX}/{parts[2]}", {"propagationPolicy": "Foreground"})
                return self.reply(200, {"deleted": parts[2]})
            return self.reply(404, {"error": "not found"})
        except ApiError as e:
            return self.reply(e.code if 400 <= e.code < 600 else 500, {"error": e.message})
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            return self.reply(500, {"error": str(e)})

    do_GET = do_POST = do_DELETE = do_PUT = do_PATCH = handle_any


if __name__ == "__main__":
    if "--store-github-token" in sys.argv:
        token = sys.stdin.read().strip()
        if not token:
            sys.exit("no token on stdin")
        kv_set("github-token", token)
        print("github-token stored in Key Vault", flush=True)
        sys.exit(0)
    print(f"Agent Workspaces orchestrator for namespace {NS} (model {DEPLOYMENT}, repo {REPO}) on :8000", flush=True)
    # Task state lives in memory: claims left by a previous orchestrator instance have no owner any more.
    try:
        for c in k8s("GET", f"{EXT}/sandboxclaims?labelSelector=ws.aks.azure.com%2Ftask").get("items", []):
            print(f"releasing orphaned workspace claim {c['metadata']['name']}", flush=True)
            release_claim(c["metadata"]["name"])
    except Exception as e:  # noqa: BLE001
        print(f"orphan cleanup skipped: {e}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", 8000), Handler).serve_forever()
