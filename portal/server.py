"""Sandbox portal - manages Agent Sandbox + Pod snapshot resources for the code-interpreter demo.

Standard library only: talks to the Kubernetes API with the pod's ServiceAccount token and to
session pods over their pod IP. Serves the single-page UI from /app/index.html.
"""
import copy
import json
import os
import ssl
import threading
import time
import traceback
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

NS = os.environ.get("DEMO_NAMESPACE", "sandbox-demo")
TEMPLATE = os.environ.get("SANDBOX_TEMPLATE", "code-interpreter")
WARM_POOL = os.environ.get("WARM_POOL", "code-interpreter-pool")
POLICY = os.environ.get("SNAPSHOT_POLICY", "code-interpreter-policy")
SESSION_PORT = 8080
APP_DIR = os.path.dirname(os.path.abspath(__file__))

SA_DIR = "/var/run/secrets/kubernetes.io/serviceaccount"
API = f"https://{os.environ.get('KUBERNETES_SERVICE_HOST', 'kubernetes.default.svc')}:{os.environ.get('KUBERNETES_SERVICE_PORT', '443')}"
SSL_CTX = ssl.create_default_context(cafile=f"{SA_DIR}/ca.crt") if os.path.exists(f"{SA_DIR}/ca.crt") else None

SBX = f"/apis/agents.x-k8s.io/v1beta1/namespaces/{NS}/sandboxes"
EXT = f"/apis/extensions.agents.x-k8s.io/v1beta1/namespaces/{NS}"
SNAP = f"/apis/podsnapshot.aks.azure.com/v1alpha1/namespaces/{NS}"

RESTORE_LABEL = "podsnapshot.aks.azure.com/restore"
RESTORE_FROM = "podsnapshot.aks.azure.com/restore-from"
KIND_LABEL = "demo.aks.azure.com/kind"
SOURCE_LABEL = "demo.aks.azure.com/source-sandbox"


class ApiError(Exception):
    def __init__(self, code, body):
        super().__init__(f"{code}: {body}")
        self.code = code
        try:
            self.message = json.loads(body).get("message", body)
        except Exception:
            self.message = body


def k8s(method, path, body=None, ctype="application/json"):
    with open(f"{SA_DIR}/token") as f:
        token = f.read().strip()
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(API + path, data=data, method=method, headers={
        "Authorization": f"Bearer {token}", "Accept": "application/json", "Content-Type": ctype})
    try:
        with urllib.request.urlopen(req, context=SSL_CTX, timeout=20) as r:
            raw = r.read()
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        raise ApiError(e.code, e.read().decode(errors="replace"))


def items(path):
    try:
        return k8s("GET", path).get("items", [])
    except ApiError as e:
        if e.code == 404:
            return []
        raise


def session_call(ip, method, path, body=None, timeout=60):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(f"http://{ip}:{SESSION_PORT}{path}", data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        return json.loads(e.read() or b"{}") | {"http_status": e.code}


# ---------- helpers ----------
def ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")) if s else None


def cond(obj, ctype):
    for c in obj.get("status", {}).get("conditions", []) or []:
        if c.get("type") == ctype:
            return c
    return None


def is_true(obj, ctype):
    c = cond(obj, ctype)
    return bool(c and c.get("status") == "True")


def seconds_to_ready(obj):
    c = cond(obj, "Ready")
    if not c or c.get("status") != "True":
        return None
    start, end = ts(obj["metadata"].get("creationTimestamp")), ts(c.get("lastTransitionTime"))
    return round((end - start).total_seconds(), 1) if start and end else None


def template_pod():
    t = k8s("GET", f"{EXT}/sandboxtemplates/{TEMPLATE}")
    return copy.deepcopy(t["spec"]["podTemplate"])


def new_sandbox(name, kind, pod_template, extra_labels=None):
    labels = {KIND_LABEL: kind, **(extra_labels or {})}
    pod_template.setdefault("metadata", {}).setdefault("labels", {})["example"] = name
    return k8s("POST", SBX, {
        "apiVersion": "agents.x-k8s.io/v1beta1", "kind": "Sandbox",
        "metadata": {"name": name, "namespace": NS, "labels": labels},
        "spec": {"podTemplate": pod_template}})


def short_id():
    return uuid.uuid4().hex[:5]


# ---------- background jobs (hibernate) ----------
JOBS = {}
JOBS_LOCK = threading.Lock()


def job_log(jid, msg, status=None):
    with JOBS_LOCK:
        j = JOBS[jid]
        j["steps"].append({"t": time.time(), "msg": msg})
        if status:
            j["status"] = status
            j["finished"] = time.time() if status in ("succeeded", "failed") else None


def snapshot_job(jid, sandbox, delete_after):
    try:
        sbx = k8s("GET", f"{SBX}/{sandbox}")
        pod = find_pod_name(sandbox)
        if not pod:
            raise RuntimeError("session pod not found")
        trig_name = f"{sandbox}-{int(time.time())}"[-63:].lstrip("-")
        k8s("POST", f"{SNAP}/podsnapshotmanualtriggers", {
            "apiVersion": "podsnapshot.aks.azure.com/v1alpha1", "kind": "PodSnapshotManualTrigger",
            "metadata": {"name": trig_name, "namespace": NS, "labels": {SOURCE_LABEL: sandbox}},
            "spec": {"targetPod": pod, "policyName": POLICY}})
        with JOBS_LOCK:
            JOBS[jid]["trigger"] = trig_name
        job_log(jid, f"Trigger {trig_name} created for pod {pod}")
        start, snap_name = time.time(), None
        while time.time() - start < 900:
            trig = k8s("GET", f"{SNAP}/podsnapshotmanualtriggers/{trig_name}")
            snap_name = (trig.get("status", {}).get("snapshotCreated") or {}).get("name")
            if snap_name:
                break
            tc = cond(trig, "Triggered") or cond(trig, "Failed")
            if tc and tc.get("reason") == "Failed":
                raise RuntimeError(f"trigger failed: {tc.get('message')}")
            time.sleep(2)
        if not snap_name:
            raise RuntimeError("timed out waiting for trigger")
        job_log(jid, f"Checkpoint captured -> PodSnapshot {snap_name}, uploading to Blob storage")
        with JOBS_LOCK:
            JOBS[jid]["snapshot"] = snap_name
        while time.time() - start < 900:
            snap = k8s("GET", f"{SNAP}/podsnapshots/{snap_name}")
            if is_true(snap, "Ready"):
                break
            time.sleep(2)
        else:
            raise RuntimeError("timed out waiting for snapshot Ready")
        job_log(jid, f"Snapshot Ready after {round(time.time() - start, 1)}s")
        if delete_after:
            owner_claim = next((c["metadata"]["name"] for c in items(f"{EXT}/sandboxclaims")
                                if (c.get("status", {}).get("sandbox") or {}).get("name") == sandbox), None)
            if owner_claim:
                k8s("DELETE", f"{EXT}/sandboxclaims/{owner_claim}", {"propagationPolicy": "Foreground"})
                job_log(jid, f"Claim {owner_claim} released and session {sandbox} deleted (hibernated)")
            else:
                k8s("DELETE", f"{SBX}/{sandbox}", {"propagationPolicy": "Foreground"})
                job_log(jid, f"Session {sandbox} deleted (hibernated) - resume it from the snapshot")
        job_log(jid, "Done", "succeeded")
    except Exception as e:  # noqa: BLE001
        msg = e.message if isinstance(e, ApiError) else str(e)
        job_log(jid, f"Error: {msg}", "failed")


def start_job(kind, sandbox, delete_after):
    jid = short_id()
    with JOBS_LOCK:
        JOBS[jid] = {"id": jid, "kind": kind, "sandbox": sandbox, "status": "running", "started": time.time(),
                     "finished": None, "steps": [], "trigger": None, "snapshot": None}
    threading.Thread(target=snapshot_job, args=(jid, sandbox, delete_after), daemon=True).start()
    return JOBS[jid]


def find_pod_name(sandbox):
    for p in items(f"/api/v1/namespaces/{NS}/pods"):
        owners = p["metadata"].get("ownerReferences", []) or []
        if any(o.get("kind") == "Sandbox" and o.get("name") == sandbox for o in owners):
            return p["metadata"]["name"]
    return None


# ---------- views ----------
def view_overview():
    nodes = []
    for n in items("/api/v1/nodes"):
        lb = n["metadata"].get("labels", {})
        ready = next((c["status"] for c in n["status"].get("conditions", []) if c["type"] == "Ready"), "Unknown")
        nodes.append({"name": n["metadata"]["name"], "pool": lb.get("kubernetes.azure.com/agentpool"),
                      "vmSize": lb.get("node.kubernetes.io/instance-type"),
                      "kataV2": lb.get("kubernetes.azure.com/kata-vm-isolation-v2") == "true",
                      "kata": lb.get("kubernetes.azure.com/kata-vm-isolation") == "true",
                      "kernel": n["status"]["nodeInfo"]["kernelVersion"], "ready": ready == "True"})
    rcs = [{"name": r["metadata"]["name"], "handler": r.get("handler")} for r in items("/apis/node.k8s.io/v1/runtimeclasses")]
    comps = []
    for ns in ("agent-sandbox-system", "pod-snapshot-system"):
        for kind in ("deployments", "daemonsets"):
            for d in items(f"/apis/apps/v1/namespaces/{ns}/{kind}"):
                st = d.get("status", {})
                desired = st.get("replicas", st.get("desiredNumberScheduled", 0))
                ready = st.get("readyReplicas", st.get("numberReady", 0)) or 0
                comps.append({"namespace": ns, "kind": kind[:-1], "name": d["metadata"]["name"],
                              "ready": ready, "desired": desired})
    policies = [{"name": p["metadata"]["name"], "ready": is_true(p, "Ready"),
                 "trigger": p["spec"].get("triggerConfig", {}).get("type")}
                for p in items(f"{SNAP}/podsnapshotpolicies")]
    return {"namespace": NS, "nodes": nodes, "runtimeClasses": rcs, "components": comps, "policies": policies}


def view_sessions():
    claims = items(f"{EXT}/sandboxclaims")
    claimed = {(c.get("status", {}).get("sandbox") or {}).get("name"): c["metadata"]["name"] for c in claims}
    pods = {}
    for p in items(f"/api/v1/namespaces/{NS}/pods"):
        for o in p["metadata"].get("ownerReferences", []) or []:
            if o.get("kind") == "Sandbox":
                pods[o["name"]] = p
    out = []
    for s in items(SBX):
        md, spec, st = s["metadata"], s.get("spec", {}), s.get("status", {})
        ptm = spec.get("podTemplate", {}).get("metadata", {})
        restore_from = (ptm.get("annotations") or {}).get(RESTORE_FROM)
        is_restore = (ptm.get("labels") or {}).get(RESTORE_LABEL) == "true"
        owners = [o.get("kind") for o in md.get("ownerReferences", []) or []]
        if is_restore:
            origin = "restored"
        elif md["name"] in claimed:
            origin = "claimed"
        elif "SandboxWarmPool" in owners:
            origin = "warm-pool"
        else:
            origin = (md.get("labels") or {}).get(KIND_LABEL, "standalone")
        rc = cond(s, "Ready") or {}
        pod = pods.get(md["name"])
        out.append({
            "name": md["name"], "created": md.get("creationTimestamp"), "origin": origin,
            "claim": claimed.get(md["name"]), "restoreFrom": restore_from,
            "ready": rc.get("status") == "True", "reason": rc.get("reason"), "message": rc.get("message"),
            "secondsToReady": seconds_to_ready(s), "node": st.get("nodeName"),
            "podIP": (st.get("podIPs") or [None])[0], "operatingMode": spec.get("operatingMode"),
            "pod": pod["metadata"]["name"] if pod else None,
            "podPhase": pod["status"].get("phase") if pod else None,
            "runtimeClass": pod["spec"].get("runtimeClassName") if pod else None,
            "deleting": bool(md.get("deletionTimestamp")),
        })
    out.sort(key=lambda x: x["created"] or "", reverse=True)
    return out


def view_warmpool():
    try:
        pool = k8s("GET", f"{EXT}/sandboxwarmpools/{WARM_POOL}")
    except ApiError as e:
        if e.code == 404:
            return {"exists": False, "claims": []}
        raise
    claims = []
    for c in items(f"{EXT}/sandboxclaims"):
        rc = cond(c, "Ready") or {}
        measured = CLAIM_LATENCY.get(c["metadata"]["name"])
        computed = seconds_to_ready(c)
        claims.append({"name": c["metadata"]["name"], "created": c["metadata"].get("creationTimestamp"),
                       "sandbox": (c.get("status", {}).get("sandbox") or {}).get("name"),
                       "ready": rc.get("status") == "True", "reason": rc.get("reason"),
                       # Claim Ready can inherit the pooled Sandbox's transition time, so prefer the
                       # latency the portal measured itself; never report a negative value.
                       "secondsToReady": measured if measured is not None else (max(computed, 0) if computed is not None else None),
                       "deleting": bool(c["metadata"].get("deletionTimestamp"))})
    claims.sort(key=lambda x: x["created"] or "", reverse=True)
    st = pool.get("status", {})
    return {"exists": True, "name": WARM_POOL, "template": pool["spec"]["sandboxTemplateRef"]["name"],
            "replicas": pool["spec"].get("replicas", 0), "readyReplicas": st.get("readyReplicas", 0),
            "status": st, "claims": claims}


def view_snapshots():
    restored_by = {}
    for s in items(SBX):
        ann = (s.get("spec", {}).get("podTemplate", {}).get("metadata", {}).get("annotations") or {})
        if ann.get(RESTORE_FROM):
            restored_by.setdefault(ann[RESTORE_FROM], []).append(s["metadata"]["name"])
    triggers, snap_source = [], {}
    for t in items(f"{SNAP}/podsnapshotmanualtriggers"):
        created = (t.get("status", {}).get("snapshotCreated") or {}).get("name")
        src = (t["metadata"].get("labels") or {}).get(SOURCE_LABEL)
        if created:
            snap_source[created] = {"sandbox": src, "trigger": t["metadata"]["name"], "pod": t["spec"].get("targetPod")}
        tc = cond(t, "Triggered") or {}
        triggers.append({"name": t["metadata"]["name"], "targetPod": t["spec"].get("targetPod"),
                         "sandbox": src, "created": t["metadata"].get("creationTimestamp"),
                         "triggered": is_true(t, "Triggered"), "snapshot": created,
                         "failed": tc.get("message") if tc.get("reason") == "Failed" else None,
                         "conditions": t.get("status", {}).get("conditions", [])})
    snaps = []
    for s in items(f"{SNAP}/podsnapshots"):
        name = s["metadata"]["name"]
        rc = cond(s, "Ready") or {}
        snaps.append({"name": name, "created": s["metadata"].get("creationTimestamp"),
                      "ready": rc.get("status") == "True", "reason": rc.get("reason"), "message": rc.get("message"),
                      "source": snap_source.get(name, {}), "restoredInto": restored_by.get(name, []),
                      "deleting": bool(s["metadata"].get("deletionTimestamp")),
                      "status": s.get("status", {}), "spec": s.get("spec", {})})
    snaps.sort(key=lambda x: x["created"] or "", reverse=True)
    triggers.sort(key=lambda x: x["created"] or "", reverse=True)
    with JOBS_LOCK:
        jobs = sorted(copy.deepcopy(list(JOBS.values())), key=lambda j: j["started"], reverse=True)[:20]
    return {"snapshots": snaps, "triggers": triggers, "jobs": jobs}


def view_events():
    evs = items(f"/api/v1/namespaces/{NS}/events")
    out = [{"time": e.get("lastTimestamp") or e.get("eventTime") or e["metadata"].get("creationTimestamp"),
            "type": e.get("type"), "reason": e.get("reason"), "message": e.get("message"),
            "object": f"{e['involvedObject'].get('kind')}/{e['involvedObject'].get('name')}",
            "count": e.get("count", 1)} for e in evs]
    out.sort(key=lambda x: x["time"] or "", reverse=True)
    return out[:80]


# ---------- actions ----------
def create_session(body):
    name = body.get("name") or f"cold-{short_id()}"
    new_sandbox(name, "cold-start", template_pod())
    return {"name": name}


def restore_session(body):
    snap = body["snapshot"]
    s = k8s("GET", f"{SNAP}/podsnapshots/{snap}")
    if not is_true(s, "Ready"):
        raise ApiError(409, json.dumps({"message": f"snapshot {snap} is not Ready"}))
    name = body.get("name") or f"restored-{short_id()}"
    pt = template_pod()
    md = pt.setdefault("metadata", {})
    md.setdefault("labels", {})[RESTORE_LABEL] = "true"
    md.setdefault("annotations", {})[RESTORE_FROM] = snap
    new_sandbox(name, "restored", pt, {SOURCE_LABEL: body.get("source", "")[:63]} if body.get("source") else None)
    return {"name": name}


CLAIM_LATENCY = {}


def watch_claim(name, started):
    while time.time() - started < 600:
        try:
            if is_true(k8s("GET", f"{EXT}/sandboxclaims/{name}"), "Ready"):
                CLAIM_LATENCY[name] = round(time.time() - started, 1)
                return
        except ApiError as e:
            if e.code == 404:
                return
        time.sleep(0.3)


def claim_session(_body):
    name = f"session-{short_id()}"
    started = time.time()
    k8s("POST", f"{EXT}/sandboxclaims", {
        "apiVersion": "extensions.agents.x-k8s.io/v1beta1", "kind": "SandboxClaim",
        "metadata": {"name": name, "namespace": NS}, "spec": {"warmPoolRef": {"name": WARM_POOL}}})
    threading.Thread(target=watch_claim, args=(name, started), daemon=True).start()
    return {"name": name}


def scale_pool(body):
    replicas = max(0, min(int(body["replicas"]), 10))
    k8s("PATCH", f"{EXT}/sandboxwarmpools/{WARM_POOL}", {"spec": {"replicas": replicas}},
        ctype="application/merge-patch+json")
    return {"replicas": replicas}


def session_for(name):
    s = k8s("GET", f"{SBX}/{name}")
    ip = (s.get("status", {}).get("podIPs") or [None])[0]
    if not ip:
        raise ApiError(409, json.dumps({"message": "session has no pod IP yet"}))
    return ip


# ---------- HTTP ----------
ROUTES = []


def route(method, prefix):
    def deco(fn):
        ROUTES.append((method, prefix, fn))
        return fn
    return deco


@route("GET", "/api/overview")
def _ov(h, rest, body): return view_overview()
@route("GET", "/api/sessions")
def _ls(h, rest, body): return view_sessions()
@route("POST", "/api/sessions")
def _cs(h, rest, body): return create_session(body)
@route("GET", "/api/warmpool")
def _wp(h, rest, body): return view_warmpool()
@route("POST", "/api/warmpool/scale")
def _sp(h, rest, body): return scale_pool(body)
@route("POST", "/api/claims")
def _cc(h, rest, body): return claim_session(body)
@route("GET", "/api/snapshots")
def _lsn(h, rest, body): return view_snapshots()
@route("POST", "/api/restore")
def _rs(h, rest, body): return restore_session(body)
@route("GET", "/api/events")
def _ev(h, rest, body): return view_events()


@route("DELETE", "/api/events")
def _clear_events(h, rest, body):
    before = len(items(f"/api/v1/namespaces/{NS}/events"))
    k8s("DELETE", f"/api/v1/namespaces/{NS}/events")
    return {"deleted": before}


@route("DELETE", "/api/claims/")
def _dc(h, rest, body):
    k8s("DELETE", f"{EXT}/sandboxclaims/{rest}", {"propagationPolicy": "Foreground"})
    return {"deleted": rest}


@route("DELETE", "/api/snapshots/")
def _ds(h, rest, body):
    for t in items(f"{SNAP}/podsnapshotmanualtriggers"):
        if (t.get("status", {}).get("snapshotCreated") or {}).get("name") == rest:
            k8s("DELETE", f"{SNAP}/podsnapshotmanualtriggers/{t['metadata']['name']}")
    k8s("DELETE", f"{SNAP}/podsnapshots/{rest}")
    return {"deleted": rest}


@route("DELETE", "/api/sessions/")
def _ds2(h, rest, body):
    k8s("DELETE", f"{SBX}/{rest}", {"propagationPolicy": "Foreground"})
    return {"deleted": rest}


@route("GET", "/api/sessions/")
def _st(h, rest, body):
    name, _, action = rest.partition("/")
    if action == "state":
        return session_call(session_for(name), "GET", "/state", timeout=5)
    raise ApiError(404, json.dumps({"message": "unknown"}))


@route("POST", "/api/sessions/")
def _act(h, rest, body):
    name, _, action = rest.partition("/")
    if action == "exec":
        return session_call(session_for(name), "POST", "/exec", {"code": body.get("code", "")})
    if action == "note":
        return session_call(session_for(name), "POST", "/note", {"text": body.get("text", "")})
    if action in ("snapshot", "hibernate"):
        return start_job(action, name, action == "hibernate")
    raise ApiError(404, json.dumps({"message": "unknown action"}))


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        if not self.path.startswith(("/api/overview", "/api/sessions", "/api/warmpool", "/api/snapshots", "/api/events", "/healthz")) \
                or self.command != "GET":
            print(f"{self.command} {self.path} -> {args[1] if len(args) > 1 else ''}", flush=True)

    def reply(self, code, obj, ctype="application/json"):
        b = obj if isinstance(obj, bytes) else json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(b)

    def handle_any(self):
        path = self.path.split("?")[0]
        if self.command == "GET" and path in ("/", "/index.html"):
            with open(os.path.join(APP_DIR, "index.html"), "rb") as f:
                return self.reply(200, f.read(), "text/html; charset=utf-8")
        if path == "/healthz":
            return self.reply(200, {"ok": True})
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length) or b"{}") if length else {}
        for method, prefix, fn in ROUTES:
            if method != self.command:
                continue
            if path == prefix or (prefix.endswith("/") and path.startswith(prefix) and len(path) > len(prefix)):
                try:
                    return self.reply(200, fn(self, path[len(prefix):], body))
                except ApiError as e:
                    return self.reply(e.code if 400 <= e.code < 600 else 500, {"error": e.message})
                except Exception as e:  # noqa: BLE001
                    traceback.print_exc()
                    return self.reply(500, {"error": str(e)})
        self.reply(404, {"error": "not found"})

    do_GET = do_POST = do_DELETE = handle_any


if __name__ == "__main__":
    print(f"Sandbox portal for namespace {NS} listening on :8000", flush=True)
    ThreadingHTTPServer(("0.0.0.0", 8000), Handler).serve_forever()
