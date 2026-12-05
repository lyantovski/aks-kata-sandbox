"""Code-interpreter session agent (Solution 1 - Kata Sandbox Studio).

Runs inside each Kata v2 micro-VM. Keeps visible in-memory state (notes, Python variables, a background
agent task and a journal) so snapshot/restore can be verified. HTTP API on :8080: GET /healthz, GET /state,
POST /exec {code}, POST /note {text}.

Deployed two ways (scripts/sandbox-studio/deploy.sh):
  * default: inlined into the SandboxTemplate as `python3 -u -c <this file>` on the stock Python image
  * STUDIO_SESSION_IMAGE set: built into an image (Dockerfile next to this file), run as /app/session_agent.py
"""
import contextlib, io, json, os, socket, threading, time, traceback, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
SESSION = uuid.uuid4().hex[:8]
STARTED_AT = time.time()
STARTED_IN = socket.gethostname()
INIT_SECONDS = int(os.environ.get("INIT_SECONDS", "30"))
FILES = {"container filesystem": "/var/tmp/journal.log", "emptyDir (medium: Memory)": "/scratch/journal.log"}
S = {"ready": False, "init_seconds": None, "exec_count": 0, "alive_seconds": 0,
     "primes_found": 0, "last_prime": None, "freezes": []}
JOURNAL, NOTES, LOCK = [], [], threading.Lock()
def log(event):
    t = time.time()
    with LOCK:
        JOURNAL.append({"t": t, "event": event})
    for p in FILES.values():
        try:
            with open(p, "a") as f:
                f.write(time.strftime("%H:%M:%S ", time.gmtime(t)) + event + "\n")
        except OSError:
            pass
    print(event, flush=True)
def remember(text):
    with LOCK:
        NOTES.append({"n": len(NOTES) + 1, "t": time.time(), "text": str(text)[:200]})
        n = len(NOTES)
    log(f"note #{n} remembered: {str(text)[:60]}")
    return n
G = {"__name__": "__sandbox__", "remember": remember, "NOTES": NOTES}
def is_prime(n):
    if n < 2:
        return False
    i = 2
    while i * i <= n:
        if n % i == 0:
            return False
        i += 1
    return True
def agent_task():
    candidate, last = 1, time.time()
    while True:
        time.sleep(1)
        now = time.time()
        gap, last = now - last, now
        if gap > 3:
            pod = socket.gethostname()
            S["freezes"].append({"t": now, "seconds": round(gap, 1), "pod": pod})
            log(f"FROZEN for {round(gap)}s, then resumed - now running in pod {pod}")
        S["alive_seconds"] += 1
        for _ in range(300):
            candidate += 1
            if is_prime(candidate):
                S["primes_found"] += 1
                S["last_prime"] = candidate
def bootstrap():
    log(f"process started in pod {STARTED_IN} (session {SESSION})")
    G["kb"] = {f"doc-{i}": (i * 2654435761) % 4294967296 for i in range(300000)}
    time.sleep(INIT_SECONDS)
    S["init_seconds"] = round(time.time() - STARTED_AT, 1)
    S["ready"] = True
    log(f"agent bootstrap finished after {S['init_seconds']}s - knowledge base loaded")
    agent_task()
def state():
    files = {}
    for k, p in FILES.items():
        try:
            lines = open(p).read().splitlines()
            files[k] = {"path": p, "lines": len(lines), "last": lines[-1] if lines else None}
        except OSError:
            files[k] = {"path": p, "lines": 0, "last": None}
    skip = ("kb", "remember", "NOTES")
    user = {k: repr(v)[:120] for k, v in G.items() if not k.startswith("__") and k not in skip
            and not callable(v) and type(v).__name__ != "module"}
    with LOCK:
        journal, notes = JOURNAL[-25:], list(NOTES)
    return {"session_id": SESSION, "started_in_pod": STARTED_IN, "current_pod": socket.gethostname(),
            "pid": os.getpid(), "kernel": os.uname().release, "started_at": STARTED_AT,
            "wall_seconds": round(time.time() - STARTED_AT, 1), "ready": S["ready"],
            "init_seconds": S["init_seconds"], "alive_seconds": S["alive_seconds"],
            "primes_found": S["primes_found"], "last_prime": S["last_prime"], "freezes": S["freezes"][-10:],
            "exec_count": S["exec_count"], "kb_docs": len(G.get("kb", {})), "notes": notes,
            "variables": user, "files": files, "journal": journal}
class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass
    def send(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)
    def body(self):
        return json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
    def do_GET(self):
        if self.path == "/healthz":
            return self.send(200 if S["ready"] else 503, {"ready": S["ready"]})
        if self.path == "/state":
            return self.send(200, state())
        self.send(404, {"error": "not found"})
    def do_POST(self):
        if not S["ready"]:
            return self.send(503, {"error": "session still bootstrapping"})
        if self.path == "/note":
            return self.send(200, {"n": remember(self.body().get("text", ""))})
        if self.path != "/exec":
            return self.send(404, {"error": "not found"})
        code = self.body().get("code", "")
        out, err = io.StringIO(), None
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                exec(compile(code, "<session>", "exec"), G)
        except Exception:
            err = traceback.format_exc(limit=2)
        S["exec_count"] += 1
        log(f"python exec #{S['exec_count']}: {code.strip().splitlines()[0][:60] if code.strip() else ''}")
        self.send(200, {"n": S["exec_count"], "output": out.getvalue(), "error": err})
threading.Thread(target=bootstrap, daemon=True).start()
ThreadingHTTPServer(("0.0.0.0", 8080), H).serve_forever()
