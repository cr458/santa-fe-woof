#!/usr/bin/env python3
"""Ephemeral RunPod GPU pod runner for Santa Fe WOOF operational forecasts.

Security & reliability guarantees:
  - Uses a throwaway per-run Ed25519 SSH keypair in /tmp (no static SSH keys).
  - Never places permanent Source Coop API keys on the pod; passes fresh post-sim
    1-hour STS credentials over SSH stdin ONLY for the ~5 s `--publish-only` upload.
  - Enforces a hard hourly price cap (`max_price_usd`, default $0.95/hr) and checks
    account balance before deploying.
  - Always calls `DELETE /v2/pods/{id}` (RunPod REST API v2) in `finally:` so pods are never leaked.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import shlex
import shutil
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable

RUNPOD_REST = "https://api.runpod.io/v2"
DEFAULT_IMAGE = "runpod/pytorch:2.4.0-py3.11-cuda12.4.1-devel-ubuntu22.04"
DEFAULT_KEY_FILE = Path.home() / ".config" / "runpod" / "api_key"
# Use local container disk instead of RunPod's /workspace network volume (whose rename metadata trips woof's OutputChangedError).
REMOTE_ROOT = "/tmp/sf_runpod"

# Cost-first RunPod GPU ladder (verified Ampere/Ada >=16 GB CUDA 12.4+ catalog IDs)
DEFAULT_GPU_LADDER: list[tuple[str, str]] = [
    ("NVIDIA RTX A5000", "SECURE"),
    ("NVIDIA RTX 4000 Ada Generation", "SECURE"),
    ("NVIDIA RTX A4500", "SECURE"),
    ("NVIDIA RTX A4000", "SECURE"),
    ("NVIDIA RTX 2000 Ada Generation", "SECURE"),
    ("NVIDIA RTX A5000", "COMMUNITY"),
    ("NVIDIA RTX 4000 Ada Generation", "COMMUNITY"),
    ("NVIDIA RTX A4500", "COMMUNITY"),
    ("NVIDIA RTX A4000", "COMMUNITY"),
    ("NVIDIA GeForce RTX 3090", "COMMUNITY"),
    ("NVIDIA GeForce RTX 3090 Ti", "COMMUNITY"),
    ("NVIDIA GeForce RTX 4080", "COMMUNITY"),
    ("NVIDIA GeForce RTX 4080 SUPER", "COMMUNITY"),
    ("NVIDIA GeForce RTX 4090", "COMMUNITY"),
    ("NVIDIA RTX A6000", "COMMUNITY"),
    ("NVIDIA RTX 5000 Ada Generation", "COMMUNITY"),
    ("NVIDIA GeForce RTX 3090", "SECURE"),
    ("NVIDIA A40", "SECURE"),
    ("NVIDIA L4", "SECURE"),
    ("NVIDIA RTX A6000", "SECURE"),
    ("NVIDIA L40", "COMMUNITY"),
    ("NVIDIA RTX 6000 Ada Generation", "COMMUNITY"),
    ("NVIDIA L40S", "COMMUNITY"),
    ("NVIDIA L40", "SECURE"),
    ("NVIDIA GeForce RTX 4090", "SECURE"),
]


def _log(msg: str) -> None:
    print(f"[{dt.datetime.now(dt.timezone.utc):%H:%M:%S}Z] [runpod] {msg}", flush=True)


def get_api_key() -> str | None:
    key = os.environ.get("RUNPOD_API_KEY", "").strip()
    if key:
        return key
    if DEFAULT_KEY_FILE.exists():
        k = DEFAULT_KEY_FILE.read_text().strip()
        if k:
            return k
    return None


class _RunPodHTTPError(RuntimeError):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


RETRYABLE_HTTP_STATUS = frozenset({429, 500, 502, 503, 504, 520, 522, 524})


def rest_request(
    api_key: str,
    method: str,
    path: str,
    body: dict | None = None,
    *,
    timeout: int = 30,
    retries: int = 3,
    backoff_s: tuple[int, ...] = (2, 5, 10),
) -> dict | list | None:
    url = f"{RUNPOD_REST}/{path.lstrip('/')}"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Accept": "application/json",
        "User-Agent": "sf-woof-runpod/2.0",
    }
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body).encode("utf-8")
    max_attempts = max(1, 1 + retries)
    for attempt in range(max_attempts):
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read()
                if r.status == 204 or not raw:
                    return None
                return json.loads(raw)
        except urllib.error.HTTPError as e:
            err_body = e.read().decode("utf-8", errors="replace")[:400]
            err = _RunPodHTTPError(e.code, f"RunPod REST {method} {path} HTTP {e.code}: {err_body}")
            if e.code not in RETRYABLE_HTTP_STATUS or attempt + 1 >= max_attempts:
                raise err from e
            wait = backoff_s[min(attempt, len(backoff_s) - 1)]
            _log(f"REST {method} {path} HTTP {e.code}; retry {attempt + 1}/{max_attempts - 1} in {wait}s")
            time.sleep(wait)
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            if attempt + 1 >= max_attempts:
                raise
            wait = backoff_s[min(attempt, len(backoff_s) - 1)]
            _log(f"REST {method} {path} error ({str(e)[:120]}); retry {attempt + 1}/{max_attempts - 1} in {wait}s")
            time.sleep(wait)
    return None


def get_account_balance(api_key: str) -> float:
    d = rest_request(api_key, "GET", "/billing/balance")
    return float((d or {}).get("balanceAmount") or 0.0)


def get_gpu_catalog(api_key: str) -> dict[str, dict[str, object]]:
    d = rest_request(api_key, "GET", "/catalog/gpus?count=1&include=AVAILABILITY&product=POD")
    out: dict[str, dict[str, object]] = {}
    for g in (d or {}).get("gpus") or []:
        pr = g.get("price") or {}
        out[g["id"]] = {
            "COMMUNITY": float(pr["community"]) if g.get("community") and pr.get("community") is not None else 999.0,
            "SECURE": float(pr["secure"]) if g.get("secure") and pr.get("secure") is not None else 999.0,
            "availability": str(g.get("availability") or "UNKNOWN").upper(),
        }
    return out


def get_gpu_prices(api_key: str) -> dict[str, dict[str, float]]:
    return {
        gid: {"COMMUNITY": float(v["COMMUNITY"]), "SECURE": float(v["SECURE"])}
        for gid, v in get_gpu_catalog(api_key).items()
    }


def terminate_pod(api_key: str, pod_id: str) -> None:
    backoff_s = (2, 5, 10, 20)
    for attempt in range(5):
        try:
            rest_request(api_key, "DELETE", f"/pods/{pod_id}", timeout=30, retries=0)
            _log(f"Terminated pod {pod_id}")
            return
        except _RunPodHTTPError as e:
            if e.status == 404:
                _log(f"Pod {pod_id} already terminated (404)")
                return
            if attempt >= len(backoff_s):
                _log(f"WARNING: terminate pod {pod_id} failed after 5 attempts: {e}")
                return
            wait = backoff_s[attempt]
            _log(f"terminate pod {pod_id} attempt {attempt + 1}/5 failed ({e}); sleeping {wait}s...")
            time.sleep(wait)
        except Exception as e:
            if attempt >= len(backoff_s):
                _log(f"WARNING: terminate pod {pod_id} failed after 5 attempts: {e}")
                return
            wait = backoff_s[attempt]
            _log(f"terminate pod {pod_id} attempt {attempt + 1}/5 failed ({e}); sleeping {wait}s...")
            time.sleep(wait)


def _pod_age_seconds(pod: dict, now_ts: float) -> float | None:
    up = pod.get("uptimeSeconds")
    if isinstance(up, (int, float)) and up >= 0:
        return float(up)
    for key in ("createdAt", "lastStatusChange"):
        raw = pod.get(key)
        if not raw or not isinstance(raw, str):
            continue
        try:
            ts = dt.datetime.fromisoformat(raw.replace("Z", "+00:00"))
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=dt.timezone.utc)
            return max(0.0, now_ts - ts.timestamp())
        except Exception:
            continue
    return None


def sweep_stale_pods(
    api_key: str,
    *,
    max_age_s: int = 12600,
    name_prefix: str = "sf-woof-",
) -> list[str]:
    """Terminate orphaned RunPod pods matching `name_prefix` older than `max_age_s` (default 3.5 h)."""
    resp = rest_request(api_key, "GET", "/pods", timeout=30)
    pods = resp if isinstance(resp, list) else (resp or {}).get("pods") or []
    now_ts = time.time()
    swept: list[str] = []
    for pod in pods:
        if not isinstance(pod, dict):
            continue
        pid = str(pod.get("id") or "")
        pname = str(pod.get("name") or "")
        status = str(pod.get("status") or "").upper()
        if not pid or not pname.startswith(name_prefix) or status in ("TERMINATED", "EXITED"):
            continue
        age_s = _pod_age_seconds(pod, now_ts)
        if age_s is not None and age_s > max_age_s:
            _log(f"Sweeping stale pod {pid} ({pname}, status={status}, age={age_s/3600:.2f}h > {max_age_s/3600:.2f}h)")
            terminate_pod(api_key, pid)
            swept.append(pid)
    return swept


def deploy_pod(
    api_key: str,
    *,
    name: str,
    pub_key: str,
    gpu_ladder: list[tuple[str, str]] | None = None,
    max_price_usd: float = 0.95,
    image: str = DEFAULT_IMAGE,
    exclude_tiers: set[tuple[str, str]] | None = None,
    wait_timeout_s: int = 300,
    poll_wait_s: int = 30,
) -> tuple[str, str, str, float]:
    """Try each (gpu_id, cloud_type) within `max_price_usd`, polling for stock up to `wait_timeout_s`."""
    ladder = gpu_ladder or DEFAULT_GPU_LADDER
    if exclude_tiers:
        filtered = [t for t in ladder if t not in exclude_tiers]
        if filtered:
            ladder = filtered

    t0 = time.time()
    wave = 0
    while wave == 0 or (time.time() - t0) < wait_timeout_s:
        wave += 1
        catalog = get_gpu_catalog(api_key)
        eligible: list[tuple[str, str, float, str]] = []
        for gpu_id, cloud in ladder:
            entry = catalog.get(gpu_id) or {}
            price = float(entry.get(cloud, 999.0))
            if price > max_price_usd:
                if wave == 1:
                    _log(f"Skipping {gpu_id} ({cloud}) at ${price:.2f}/hr > max ${max_price_usd:.2f}/hr")
                continue
            avail = str(entry.get("availability") or "UNKNOWN").upper()
            eligible.append((gpu_id, cloud, price, avail))

        in_stock = [x for x in eligible if x[3] != "NONE"]
        oos = [x for x in eligible if x[3] == "NONE"]
        candidates = in_stock + oos[:6] if wave == 1 else in_stock

        for gpu_id, cloud, price, _avail in candidates:
            payload = {
                "name": name,
                "image": image,
                "cloud": cloud,
                "gpu": {
                    "id": gpu_id,
                    "count": 1,
                    "minCudaVersion": "12.4",
                },
                "disk": 75,
                "ports": ["22/tcp"],
                "env": {"PUBLIC_KEY": pub_key},
                "startSsh": True,
                "startJupyter": False,
            }
            try:
                pod = rest_request(api_key, "POST", "/pods", payload, timeout=45, retries=2)
                if isinstance(pod, dict) and pod.get("id"):
                    pod_id = str(pod["id"])
                    real_price = float(pod["cost"]) if pod.get("cost") is not None else price
                    _log(f"Deployed pod {pod_id} ({gpu_id}, {cloud}, ${real_price:.2f}/hr, dc={pod.get('dataCenterId')})")
                    return pod_id, gpu_id, cloud, real_price
            except Exception as e:
                _log(f"Deploy {gpu_id} ({cloud}) unavailable: {str(e)[:220]}")

        remaining = wait_timeout_s - (time.time() - t0)
        if remaining <= 0:
            break
        sleep_s = min(poll_wait_s, max(1, int(remaining)))
        _log(f"Wave {wave}: no ladder GPU deployed (in-stock candidates={len(in_stock)}); retrying in {sleep_s}s...")
        time.sleep(sleep_s)

    raise RuntimeError("All RunPod GPU ladder tiers unavailable or above max_price_usd.")


def wait_for_ssh(api_key: str, pod_id: str, key_path: Path, timeout_s: int = 240) -> tuple[str, int]:
    """Wait until RunPod exposes public SSH port 22 and accepts a real SSH handshake."""
    t0 = time.time()
    while time.time() - t0 < timeout_s:
        pod = rest_request(api_key, "GET", f"/pods/{pod_id}", timeout=20) or {}
        status = str(pod.get("status") or "").upper()
        if status in ("ERROR", "TERMINATED", "EXITED"):
            raise RuntimeError(f"RunPod pod {pod_id} entered status={status} before SSH became ready")
        host, port = None, None
        if status == "RUNNING":
            direct = (pod.get("ssh") or {}).get("direct") or {}
            if direct.get("host") and direct.get("port"):
                host, port = str(direct["host"]), int(direct["port"])
            else:
                for p in (pod.get("runtime") or {}).get("ports") or []:
                    if p.get("private") == 22 and p.get("ip") and p.get("public"):
                        host, port = str(p["ip"]), int(p["public"])
                        break
        if host and port:
            r = _ssh_run(host, port, key_path, "echo SSH_READY", timeout_s=20, catch_timeout=True)
            if r.returncode == 0 and "SSH_READY" in r.stdout:
                _log(f"SSH ready on {host}:{port} ({time.time()-t0:.1f}s)")
                return host, port
        time.sleep(8)
    raise RuntimeError(f"RunPod pod {pod_id} SSH did not become ready within {timeout_s}s")


def _ssh_base(port: int, key_path: Path) -> list[str]:
    return [
        "ssh",
        "-o", "StrictHostKeyChecking=no",
        "-o", "UserKnownHostsFile=/dev/null",
        "-o", "ConnectTimeout=15",
        "-o", "ServerAliveInterval=30",
        "-p", str(port),
        "-i", str(key_path),
    ]


def _ssh_run(
    host: str,
    port: int,
    key_path: Path,
    remote_cmd: str,
    *,
    stdin_text: str | None = None,
    timeout_s: int = 60,
    catch_timeout: bool = False,
) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(
            _ssh_base(port, key_path) + [f"root@{host}", remote_cmd],
            input=stdin_text, capture_output=True, text=True, timeout=timeout_s,
        )
    except subprocess.TimeoutExpired:
        if not catch_timeout:
            raise
        return subprocess.CompletedProcess([], 124, "", f"SSH timeout after {timeout_s}s")


def _scp_file(host: str, port: int, key_path: Path, local_path: Path, remote_path: str) -> None:
    cmd = [
        "scp",
        "-o", "StrictHostKeyChecking=no",
        "-o", "UserKnownHostsFile=/dev/null",
        "-o", "ConnectTimeout=15",
        "-P", str(port),
        "-i", str(key_path),
        str(local_path),
        f"root@{host}:{remote_path}",
    ]
    backoff_s = (3, 8)
    for attempt in range(3):
        try:
            subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=60)
            return
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as e:
            if attempt >= len(backoff_s):
                raise
            wait = backoff_s[attempt]
            _log(f"SCP {local_path.name} attempt {attempt + 1}/3 failed ({e}); sleeping {wait}s...")
            time.sleep(wait)


def _build_fs_preflight_py() -> str:
    """Test woof.output_identity.PublicationFile.published() rename invariant on REMOTE_ROOT."""
    return (
        "import os, pathlib, shutil, subprocess\n"
        f"root = pathlib.Path({REMOTE_ROOT!r})\n"
        "root.mkdir(parents=True, exist_ok=True)\n"
        "free_gb = shutil.disk_usage(root).free / (1024 ** 3)\n"
        "if free_gb < 42.0:\n"
        "    raise SystemExit(f'FS_PREFLIGHT_FAIL: insufficient free disk {free_gb:.1f} GB < 42.0 GB on {root}')\n"
        "src = root / '.woof_fs_preflight_src'\n"
        "dst = root / '.woof_fs_preflight_dst'\n"
        "try:\n"
        "    src.write_bytes(b'woof-fs-check')\n"
        "    with src.open('rb') as h1:\n"
        "        w = os.fstat(h1.fileno())\n"
        "        os.replace(src, dst)\n"
        "        c = os.fstat(h1.fileno())\n"
        "        if (w.st_size, w.st_mtime_ns) != (c.st_size, c.st_mtime_ns):\n"
        "            raise SystemExit(f'FS_PREFLIGHT_FAIL: rename changed size/mtime {(w.st_size, w.st_mtime_ns)} != {(c.st_size, c.st_mtime_ns)}')\n"
        "        rev_h1 = (c.st_dev, c.st_ino, c.st_size, c.st_mtime_ns, c.st_ctime_ns)\n"
        "        with dst.open('rb') as h2:\n"
        "            d = os.fstat(h2.fileno())\n"
        "            rev_h2 = (d.st_dev, d.st_ino, d.st_size, d.st_mtime_ns, d.st_ctime_ns)\n"
        "        if rev_h1 != rev_h2:\n"
        "            raise SystemExit(f'FS_PREFLIGHT_FAIL: handle vs renamed path mismatch {rev_h1} != {rev_h2}')\n"
        "    fstype = 'unknown'\n"
        "    try:\n"
        "        df_out = subprocess.check_output(['df', '-T', str(root)], text=True).splitlines()\n"
        "        if len(df_out) >= 2:\n"
        "            fstype = df_out[1].split()[1]\n"
        "    except Exception:\n"
        "        pass\n"
        "    print(f'FS_PREFLIGHT_OK fstype={fstype} free_gb={free_gb:.1f} root={root}')\n"
        "finally:\n"
        "    for p in (src, dst):\n"
        "        try: p.unlink(missing_ok=True)\n"
        "        except Exception: pass\n"
    )


def _collect_runpod_failure_diagnostics(
    host: str,
    port: int,
    key_path: Path,
    *,
    cycle: str,
    hours: int,
    mint_fresh_sts_fn: Callable[[str], dict[str, str]],
    tail_lines: int = 80,
) -> str:
    """Dump RunPod failure log tails over SSH and best-effort upload crash bundle via fresh STS."""
    dump_py = (
        "import pathlib\n"
        f"out_dir = pathlib.Path('{REMOTE_ROOT}/sf_live/out')\n"
        "if out_dir.is_dir():\n"
        "    print('=== OUT DIR ===')\n"
        "    for p in sorted(out_dir.rglob('*')):\n"
        "        if p.is_file():\n"
        "            print(f'  {p.relative_to(out_dir).as_posix()} ({p.stat().st_size} B)')\n"
        "def show_tail(path, n):\n"
        "    p = pathlib.Path(path)\n"
        "    if not p.is_file(): return\n"
        "    data = p.read_bytes()\n"
        "    lines = data.decode('utf-8', errors='replace').splitlines()\n"
        "    print(f'=== FAILURE TAIL: {path} (total {len(lines)} lines, {len(data)} bytes) ===')\n"
        "    for ln in lines[-n:]:\n"
        "        print(ln)\n"
        f"go_out = pathlib.Path('{REMOTE_ROOT}/sf_live/out/go.log')\n"
        f"show_tail(str(go_out) if go_out.is_file() else '{REMOTE_ROOT}/sf_live/go.log', {tail_lines})\n"
        f"show_tail('{REMOTE_ROOT}/sf_live/out/launch.log', {min(40, tail_lines)})\n"
        f"qa_p = pathlib.Path('{REMOTE_ROOT}/sf_live/out/qa.json')\n"
        "if qa_p.is_file():\n"
        "    txt = qa_p.read_text(errors='replace')\n"
        "    print(f'=== FAILURE TAIL: {qa_p} ({len(txt)} chars) ===')\n"
        "    print(txt[:4096])\n"
        f"show_tail('{REMOTE_ROOT}/live_job.log', {min(60, tail_lines)})\n"
    )
    tail_text = ""
    try:
        dump_r = _ssh_run(host, port, key_path, "python3 -", stdin_text=dump_py, timeout_s=45)
        if dump_r.returncode != 0:
            _log(f"WARNING: RunPod unreachable for failure log dump (rc={dump_r.returncode}): {dump_r.stderr.strip()[-200:]}")
            return ""
        tail_text = dump_r.stdout.rstrip()
        if tail_text:
            _log("Dumping RunPod failure diagnostics:")
            print(tail_text, flush=True)
    except Exception as e:
        _log(f"WARNING: RunPod failure log dump failed ({e})")
        return ""

    try:
        sts_fail = mint_fresh_sts_fn(f"sf-rp-fail-{cycle.replace(':', '')}")
        hc = os.environ.get("SF_WOOF_HEALTHCHECK_URL")
        env_inject = dict(sts_fail)
        if hc:
            env_inject["SF_WOOF_HEALTHCHECK_URL"] = hc
        fail_cmd_args = [
            f"{REMOTE_ROOT}/live_job.py",
            "--publish-failed-only", "--mode", "live",
            "--cycle", cycle, "--hours", str(hours),
            "--work-dir", f"{REMOTE_ROOT}/sf_live",
            "--venv-dir", f"{REMOTE_ROOT}/woof-env",
            "--job-log", f"{REMOTE_ROOT}/live_job.log",
        ]
        upload_py = (
            "import json, os, pathlib, subprocess, sys\n"
            f"py = '{REMOTE_ROOT}/woof-env/bin/python' if pathlib.Path('{REMOTE_ROOT}/woof-env/bin/python').exists() else sys.executable\n"
            "env = dict(os.environ, **json.loads(sys.stdin.readline()))\n"
            f"r = subprocess.run([py] + {fail_cmd_args!r}, env=env, capture_output=True, text=True)\n"
            "print(r.stdout[-1200:])\n"
            "if r.returncode != 0:\n"
            "    print('ERR:', r.stderr[-600:])\n"
            "    raise SystemExit(r.returncode)\n"
        )
        rp = _ssh_run(
            host, port, key_path,
            f"python3 -c {shlex.quote(upload_py)}",
            stdin_text=json.dumps(env_inject) + "\n",
            timeout_s=180,
        )
        if rp.returncode == 0 and "PUBLISH_FAILED_ONLY COMPLETE" in rp.stdout:
            _log(rp.stdout.strip()[-400:])
        else:
            _log(f"WARNING: RunPod failed-run crash bundle upload did not complete (rc={rp.returncode}): {rp.stdout[-300:]} {rp.stderr[-300:]}")
    except Exception as e:
        _log(f"WARNING: RunPod failed-run crash bundle upload error ({e})")

    return tail_text[-3000:]


def run_forecast_on_runpod(
    *,
    root_dir: Path,
    cycle: str,
    hours: int,
    profile: str,
    physics_choices: str = "",
    pbl: str,
    speed_tier: str,
    buffer_km: str,
    prep_bundle_url: str,
    mint_fresh_sts_fn: Callable[[str], dict[str, str]],
    clock: str = "adaptive",
    restart_interval_s: int = 3600,
    max_price_usd: float = 0.95,
    min_balance_usd: float = 0.75,
    gpu_ladder: list[tuple[str, str]] | None = None,
    poll_interval_s: int = 45,
    timeout_s: int = 10800,
) -> None:
    """Full RunPod GPU sim lifecycle: deploy -> upload scripts -> detached sim -> fresh STS publish -> terminate."""
    api_key = get_api_key()
    if not api_key:
        raise RuntimeError("RUNPOD_API_KEY not set and ~/.config/runpod/api_key missing.")
    bal = get_account_balance(api_key)
    _log(f"Account balance: ${bal:.2f} (floor ${min_balance_usd:.2f}, max ${max_price_usd:.2f}/hr)")
    if bal < min_balance_usd:
        raise RuntimeError(f"RunPod balance ${bal:.2f} below floor ${min_balance_usd:.2f}")

    try:
        sweep_stale_pods(api_key)
    except Exception as e:
        _log(f"WARNING: stale pod sweep failed: {e}")

    key_dir = Path(tempfile.mkdtemp(prefix="sf_rp_ssh_"))
    pod_id = None
    try:
        key_path = key_dir / "id_ed25519"
        subprocess.run(
            ["ssh-keygen", "-t", "ed25519", "-N", "", "-f", str(key_path)],
            check=True, capture_output=True,
        )
        pub_key = (key_dir / "id_ed25519.pub").read_text().strip()

        # Retry pod startup once on a fresh pod if SSH, FS preflight, SCP, or launch fails
        bad_tiers: set[tuple[str, str]] = set()
        gpu_id = cloud = host = ""
        port = 0
        price = 0.0
        for start_att in range(1, 3):
            pod_id = None
            tier: tuple[str, str] | None = None
            try:
                pod_id, gpu_id, cloud, price = deploy_pod(
                    api_key,
                    name=f"sf-woof-{cycle.replace(':', '')}",
                    pub_key=pub_key,
                    gpu_ladder=gpu_ladder,
                    max_price_usd=max_price_usd,
                    exclude_tiers=bad_tiers or None,
                )
                tier = (gpu_id, cloud)
                host, port = wait_for_ssh(api_key, pod_id, key_path)

                # Preflight check: verify REMOTE_ROOT keeps POSIX rename identity (avoids OutputChangedError)
                pf = _ssh_run(host, port, key_path, "python3 -", stdin_text=_build_fs_preflight_py(), timeout_s=30)
                if pf.returncode != 0 or "FS_PREFLIGHT_OK" not in pf.stdout:
                    raise RuntimeError(f"RunPod filesystem preflight failed: {pf.stdout.strip()} {pf.stderr.strip()}")
                _log(pf.stdout.strip().splitlines()[-1])

                # Upload live_job.py + apply_woof_speed_patches.py cleanly via ephemeral SSH
                _scp_file(host, port, key_path, root_dir / "ops" / "live_job.py", f"{REMOTE_ROOT}/live_job.py")
                _scp_file(host, port, key_path, root_dir / "patches" / "apply_woof_speed_patches.py", f"{REMOTE_ROOT}/apply_woof_speed_patches.py")
                _log("Uploaded live_job.py + apply_woof_speed_patches.py")

                # Launch detached sim_only run on local container disk (no STS secrets on pod during compute!)
                cmd = [
                    "python3", "-u", f"{REMOTE_ROOT}/live_job.py",
                    "--mode", "live", "--cycle", cycle, "--hours", str(hours),
                    "--profile", profile, "--pbl", pbl,
                    "--clock", clock, "--restart-interval-s", str(restart_interval_s),
                    "--speed-tier", speed_tier,
                    "--buffer-km", buffer_km,
                    "--work-dir", f"{REMOTE_ROOT}/sf_live",
                    "--venv-dir", f"{REMOTE_ROOT}/woof-env",
                    "--patch-script", f"{REMOTE_ROOT}/apply_woof_speed_patches.py",
                ]
                if physics_choices:
                    cmd += ["--physics-choices", physics_choices]
                if prep_bundle_url:
                    cmd += ["--prepared-bundle-url", prep_bundle_url]
                launch_py = (
                    "import subprocess\n"
                    f"lf = open('{REMOTE_ROOT}/live_job.log', 'w')\n"
                    f"p = subprocess.Popen({cmd!r}, stdin=subprocess.DEVNULL, stdout=lf, stderr=subprocess.STDOUT, start_new_session=True, close_fds=True)\n"
                    f"open('{REMOTE_ROOT}/.live_pid', 'w').write(str(p.pid))\n"
                    "print('LAUNCH_PID', p.pid)\n"
                )
                rl = _ssh_run(host, port, key_path, "python3 -", stdin_text=launch_py, timeout_s=45)
                if rl.returncode != 0 or "LAUNCH_PID" not in rl.stdout:
                    raise RuntimeError(f"RunPod launch failed: {rl.stdout[-300:]} {rl.stderr[-300:]}")
                _log(rl.stdout.strip().splitlines()[-1])
                break
            except Exception as e:
                if pod_id:
                    terminate_pod(api_key, pod_id)
                    pod_id = None
                if tier is not None:
                    bad_tiers.add(tier)
                if tier is None or start_att >= 2:
                    raise
                _log(f"Startup attempt {start_att}/2 failed ({e}); retrying with a fresh pod...")

        # Poll until completion
        t0 = time.time()
        consec_fail = 0
        sim_ok = False
        while time.time() - t0 < timeout_s:
            time.sleep(poll_interval_s)
            poll_py = (
                f"import os, pathlib; pid=int(pathlib.Path('{REMOTE_ROOT}/.live_pid').read_text().strip()); alive=True\n"
                "try:\n"
                "  os.kill(pid, 0)\n"
                "  if ') Z ' in pathlib.Path(f'/proc/{pid}/stat').read_text(): alive=False\n"
                "except Exception: alive=False\n"
                f"txt=pathlib.Path('{REMOTE_ROOT}/live_job.log').read_text(errors='replace').splitlines()\n"
                "print('STATE:' + ('ALIVE' if alive else 'DONE'))\n"
                "for l in txt[-4:]: print('LOG:', l[:180])\n"
                f"go=pathlib.Path('{REMOTE_ROOT}/sf_live/go.log')\n"
                "if alive and go.is_file():\n"
                "  with go.open('rb') as gf:\n"
                "    gf.seek(0, 2); sz=gf.tell(); gf.seek(max(0, sz-4096))\n"
                "    glines=[x.strip() for x in gf.read().decode('utf-8', errors='replace').splitlines() if x.strip()]\n"
                "    if glines: print('GO:', glines[-1][:180])\n"
            )
            pr = _ssh_run(host, port, key_path, "python3 -", stdin_text=poll_py, timeout_s=45, catch_timeout=True)
            if pr.returncode != 0:
                consec_fail += 1
                _log(f"Poll warning #{consec_fail}: {pr.stderr.strip()[-140:]}")
                if consec_fail >= 2 and pod_id:
                    try:
                        pinfo = rest_request(api_key, "GET", f"/pods/{pod_id}", timeout=20, retries=1) or {}
                        pstatus = str((pinfo if isinstance(pinfo, dict) else {}).get("status") or "").upper()
                        if pstatus in ("TERMINATED", "EXITED", "ERROR"):
                            raise RuntimeError(f"RunPod pod {pod_id} died mid-run with status={pstatus}")
                    except _RunPodHTTPError as e:
                        if e.status == 404:
                            raise RuntimeError(f"RunPod pod {pod_id} vanished (404) mid-run") from e
                    except RuntimeError:
                        raise
                    except Exception as e:
                        _log(f"Pod status check warning: {e}")
                if consec_fail >= 5:
                    raise RuntimeError("Lost SSH connectivity to RunPod pod")
                continue
            consec_fail = 0
            for ln in pr.stdout.splitlines():
                if ln.startswith(("LOG:", "GO:")):
                    _log(ln)
            if "STATE:DONE" in pr.stdout:
                sim_ok = "COMPLETE total=" in pr.stdout
                break
        if not sim_ok:
            tail = _collect_runpod_failure_diagnostics(
                host, port, key_path,
                cycle=cycle,
                hours=hours,
                mint_fresh_sts_fn=mint_fresh_sts_fn,
                tail_lines=80,
            )
            raise RuntimeError(f"RunPod live_job failed:\n{tail}")

        # Fresh post-sim 1-h STS token #2 passed ONLY via SSH stdin (never in argv or disk!)
        hc = os.environ.get("SF_WOOF_HEALTHCHECK_URL")
        pub_cmd = [
            f"{REMOTE_ROOT}/woof-env/bin/python", f"{REMOTE_ROOT}/live_job.py",
            "--publish-only", "--mode", "live",
            "--cycle", cycle, "--hours", str(hours),
            "--work-dir", f"{REMOTE_ROOT}/sf_live",
            "--venv-dir", f"{REMOTE_ROOT}/woof-env",
        ]
        pub_py = (
            "import json, os, subprocess, sys\n"
            "env = dict(os.environ, **json.loads(sys.stdin.readline()))\n"
            f"r = subprocess.run({pub_cmd!r}, env=env, capture_output=True, text=True)\n"
            "print(r.stdout[-1200:])\n"
            "if r.returncode != 0:\n"
            "    print('ERR:', r.stderr[-600:])\n"
            "    raise SystemExit(r.returncode)\n"
        )
        rp = None
        for pub_att in range(1, 4):
            sts_pub = mint_fresh_sts_fn(f"sf-rp-pub-{cycle.replace(':', '')}-a{pub_att}")
            env_inject = dict(sts_pub)
            if hc:
                env_inject["SF_WOOF_HEALTHCHECK_URL"] = hc
            rp = _ssh_run(
                host, port, key_path,
                f"python3 -c {shlex.quote(pub_py)}",
                stdin_text=json.dumps(env_inject) + "\n",
                timeout_s=300,
            )
            _log(rp.stdout.strip()[-500:])
            if rp.returncode == 0 and "PUBLISH_ONLY COMPLETE" in rp.stdout:
                break
            _log(f"Post-sim publish attempt {pub_att}/3 failed (rc={rp.returncode}): {(rp.stderr or rp.stdout).strip()[-300:]}")
            if pub_att < 3:
                time.sleep(15 * pub_att)
        if rp is None or rp.returncode != 0 or "PUBLISH_ONLY COMPLETE" not in rp.stdout:
            raise RuntimeError(f"RunPod post-sim publish failed: {(rp.stdout if rp else '')[-400:]} {(rp.stderr if rp else '')[-400:]}")
        est_usd = ((time.time() - t0) / 3600.0) * price
        _log(f"RunPod cycle complete ({gpu_id}, {cloud}, est ~${est_usd:.2f})")
    finally:
        if pod_id:
            terminate_pod(api_key, pod_id)
        shutil.rmtree(key_dir, ignore_errors=True)


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser(description="RunPod runner utilities")
    ap.add_argument("--sweep-stale", action="store_true", help="Terminate sf-woof-* pods older than --max-age-s")
    ap.add_argument("--max-age-s", type=int, default=12600)
    args = ap.parse_args()
    if args.sweep_stale:
        key = get_api_key()
        if not key:
            _log("No RUNPOD_API_KEY configured; skipping stale pod sweep.")
        else:
            swept = sweep_stale_pods(key, max_age_s=args.max_age_s)
            _log(f"Stale pod sweep complete: terminated={len(swept)} {swept}")
