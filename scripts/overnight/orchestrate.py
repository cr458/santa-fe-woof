"""Overnight physics tests on RunPod: create a pod per test, upload, run, collect over the HTTP proxy, delete.

    python3 -u orchestrate.py [t1-bref t2-bmynn ...]     (default: all seven; t1 runs first as the canary)

Status: pilot/overnight/status.json and pilot/overnight/orchestrator.log. Results: pilot/overnight/<tag>/.
Key from ~/.config/runpod/api_key (never printed). Caps: each pod is deleted 150 min after creation at the latest;
nothing new is created once the estimated spend passes SPEND_CAP.
"""
import base64
import html.parser
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path("/home/christopherren/santa_fe_woof")
OUT = Path(os.environ.get("SFW_OUT", ROOT / "pilot" / "overnight"))
SCR = ROOT / "scripts" / "overnight"
KEY = Path("~/.config/runpod/api_key").expanduser().read_text().strip()
PUB = Path("~/.ssh/runpod_sfwoof.pub").expanduser().read_text().strip()
SSH_KEY = str(Path("~/.ssh/runpod_sfwoof").expanduser())
KNOWN = "/tmp/claude-1001/-home-christopherren/5e487f96-4338-47a8-b64c-09be8273faa5/scratchpad/rp_known_hosts"
GPUS = [("NVIDIA GeForce RTX 3090", 0.50), ("NVIDIA A40", 0.59), ("NVIDIA RTX A6000", 0.69),
        ("NVIDIA RTX PRO 4500 Blackwell", 0.72), ("NVIDIA GeForce RTX 4090", 0.89)]
IMAGE = "runpod/pytorch:1.0.2-cu1281-torch280-ubuntu2404"
POD_CAP_S = int(os.environ.get("SFW_POD_CAP_MIN", "150")) * 60
SPEND_CAP = 7.0
TAGS = sys.argv[1:] or ["t1-bref", "t2-bmynn", "t3-bmyj", "t4-hrrrstd", "t5-crash", "t6-bstd", "t7-burban"]
UPLOAD = {"pod_run.sh": SCR / "pod_run.sh", "extract_diag.py": SCR / "extract_diag.py",
          "pick_choices.py": SCR / "pick_choices.py", "patch_toml.py": SCR / "patch_toml.py", "pack_full.py": SCR / "pack_full.py",
          "sf_nest333_box.geojson": ROOT / "config" / "sf_nest333_box.geojson"}
OUT.mkdir(parents=True, exist_ok=True)
LOG = open(OUT / "orchestrator.log", "a", buffering=1)
STATUS = OUT / ("status.json" if not sys.argv[1:] else "status_" + "_".join(TAGS) + ".json")


def log(*a):
    LOG.write(time.strftime("%H:%M:%S", time.gmtime()) + "Z " + " ".join(str(x) for x in a) + "\n")


def api(method, path, body=None):
    req = urllib.request.Request("https://api.runpod.io/v2" + path, method=method,
                                 data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", "Authorization": f"Bearer {KEY}"})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                t = r.read().decode()
                return r.status, (json.loads(t) if t.strip() else {})
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode()[:400]
        except Exception as e:  # network hiccup
            log("api retry", method, path, type(e).__name__)
            time.sleep(10 * (attempt + 1))
    return 0, "unreachable"


def create(tag):
    for gpu, price in GPUS:
        body = {"name": f"sfwoof-{tag}", "image": IMAGE, "cloud": "SECURE", "disk": 150,
                "gpu": {"id": gpu, "count": 1, "minRamPerGpu": 30, "minVcpuCountPerGpu": 8},
                "ports": ["22/tcp", "8888/http"], "env": {"PUBLIC_KEY": PUB}}
        code, d = api("POST", "/pods", body)
        if code in (200, 201) and isinstance(d, dict) and d.get("id"):
            log(tag, "created", d["id"], gpu, d.get("cost"), d.get("dataCenterId"))
            return d, price
        log(tag, "no", gpu, code, str(d)[:160])
    return None, 0


def pty(user, lines, wait=8, timeout=120):
    script = "\n".join(["stty -echo; echo __BEGIN__"] + lines + ["echo __END__"])
    p = subprocess.Popen(["ssh", "-tt", "-i", SSH_KEY, "-o", f"UserKnownHostsFile={KNOWN}", "-o", "StrictHostKeyChecking=accept-new",
                          "-o", "ConnectTimeout=20", "-o", "BatchMode=yes", "-o", "LogLevel=ERROR", f"{user}@ssh.runpod.io"],
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    try:
        time.sleep(5)
        p.stdin.write((script + "\n").encode()); p.stdin.flush()
        time.sleep(wait)
        p.stdin.write(b"exit\n"); p.stdin.flush()
        out, _ = p.communicate(timeout=timeout)
    except Exception as e:
        p.kill(); return f"PTY_ERROR {type(e).__name__}"
    t = out.decode(errors="replace").replace("\r", "")
    if "__BEGIN__" not in t:
        return "PTY_NO_BEGIN " + t[-300:]
    return t.split("__BEGIN__", 1)[1].split("__END__", 1)[0]


def upload_and_start(tag, user):
    lines = ["mkdir -p /workspace && cd /workspace"]
    for name, src in UPLOAD.items():
        b = base64.b64encode(src.read_bytes()).decode()
        lines.append(f"rm -f {name}.b64")
        lines += [f"echo '{b[i:i + 900]}' >> {name}.b64" for i in range(0, len(b), 900)]
        lines.append(f"base64 -d {name}.b64 > {name} && md5sum {name}")
    lines.append(f"setsid nohup bash /workspace/pod_run.sh {tag} > /workspace/pod_run.out 2>&1 < /dev/null &")
    lines.append("sleep 3; cat /workspace/out/hello.txt 2>/dev/null; head -3 /workspace/out/run.log 2>/dev/null")
    return pty(user, lines, wait=15, timeout=180)


def http_get(pod, path, dest=None, timeout=120):
    url = f"https://{pod}-8888.proxy.runpod.net/{path}"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "sfwoof-orchestrator"}), timeout=timeout) as r:
            if dest is None:
                return r.read().decode(errors="replace")
            with open(dest, "wb") as f:
                while True:
                    chunk = r.read(1 << 20)
                    if not chunk:
                        break
                    f.write(chunk)
            return os.path.getsize(dest)
    except Exception as e:
        return None


class Links(html.parser.HTMLParser):
    def __init__(self):
        super().__init__(); self.files = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            h = dict(attrs).get("href", "")
            if h and not h.startswith("?") and not h.endswith("/"):
                self.files.append(h)


def collect(tag, pod):
    dest = OUT / tag; dest.mkdir(exist_ok=True)
    idx = http_get(pod, "")
    if not idx:
        log(tag, "collect: no index"); return False
    lp = Links(); lp.feed(idx)
    ok = True
    for f in lp.files:
        if shutil.disk_usage(dest).free < 2e9:
            log(tag, "DISK_LOW: stopped collecting with < 2 GB free; pod left for the next check"); return "disk_low"
        n = http_get(pod, f, dest / urllib.request.url2pathname(f), timeout=900)
        log(tag, "got", f, n)
        ok &= n is not None
    return ok


def main():
    state = {}
    spend = 0.0
    queue = list(TAGS)
    canary = queue.pop(0)
    active = {}

    def launch(tag):
        nonlocal spend
        if spend > SPEND_CAP:
            log(tag, "skipped: spend cap"); state[tag] = {"status": "skipped_cap"}; return
        d, price = create(tag)
        if not d:
            state[tag] = {"status": "no_gpu"}; return
        pod = d["id"]; user = (d.get("ssh") or {}).get("proxy", {}).get("username")
        active[tag] = {"pod": pod, "user": user, "t0": time.time(), "price": d.get("cost") or price, "gpu": d.get("gpu", {}).get("id"),
                       "started": False, "proxy_ok": False}
        state[tag] = {"status": "created", "pod": pod, "gpu": active[tag]["gpu"], "dc": d.get("dataCenterId")}

    launch(canary)
    canary_ok = False
    while active or queue:
        now = time.time()
        for tag in list(active):
            a = active[tag]; pod = a["pod"]
            age = now - a["t0"]
            if not a["started"]:
                code, d = api("GET", f"/pods/{pod}")
                if code == 200 and d.get("status") == "RUNNING" and age > 20:
                    r = upload_and_start(tag, a["user"])
                    log(tag, "upload/start:", r.strip()[-300:].replace("\n", " | "))
                    if "PTY_" not in r and "started" in r:
                        a["started"] = True; state[tag]["status"] = "running"
                if age > 1200 and not a["started"]:
                    log(tag, "never started; deleting"); api("DELETE", f"/pods/{pod}"); state[tag]["status"] = "start_failed"
                    spend += a["price"] * age / 3600; del active[tag]; continue
            else:
                rl = http_get(pod, "run.log") or ""
                if rl and not a["proxy_ok"]:
                    a["proxy_ok"] = True; log(tag, "proxy ok:", " | ".join(rl.strip().splitlines()[:4])[:300])
                last = rl.strip().splitlines()[-1] if rl.strip() else "(no log yet)"
                state[tag]["last"] = last[:200]
                if "] END" in rl:
                    ok = collect(tag, pod)
                    if ok == "disk_low":
                        state[tag]["status"] = "disk_low"; continue
                    state[tag]["status"] = ("done" if "RESULTS_READY" in rl else "ended_early") + ("" if ok else "_partial")
                    for k in ("must be finite", "FAILED", "SUCCESS"):
                        if k in rl:
                            state[tag].setdefault("flags", []).append(k)
                    api("DELETE", f"/pods/{pod}"); log(tag, "deleted", pod, "age", int(age), "s")
                    spend += a["price"] * age / 3600; state[tag]["cost"] = round(a["price"] * age / 3600, 3); del active[tag]; continue
            if age > POD_CAP_S:
                log(tag, "CAP reached; collecting what exists, then deleting"); collect(tag, pod)
                api("DELETE", f"/pods/{pod}"); state[tag]["status"] = "capped"
                spend += a["price"] * age / 3600; state[tag]["cost"] = round(a["price"] * age / 3600, 3); del active[tag]
        if not canary_ok and canary in active and active[canary]["proxy_ok"]:
            canary_ok = True; log("canary proxy path OK; launching the rest")
            for t in queue:
                launch(t)
            queue = []
        elif not canary_ok and canary not in active:
            log("canary ended before proxy check; launching the rest anyway")
            canary_ok = True
            for t in queue:
                launch(t)
            queue = []
        live = sum(a["price"] * (time.time() - a["t0"]) / 3600 for a in active.values())
        json.dump({"updated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "spend_closed": round(spend, 3),
                   "spend_live": round(live, 3), "tests": state}, open(STATUS, "w"), indent=1)
        time.sleep(60 if any(not a["started"] for a in active.values()) else 150)
    log("ALL DONE; spend about", round(spend, 2))
    json.dump({"updated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "spend_closed": round(spend, 3),
               "spend_live": 0, "tests": state, "all_done": True}, open(STATUS, "w"), indent=1)


if __name__ == "__main__":
    main()
