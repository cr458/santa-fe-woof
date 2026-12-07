#!/usr/bin/env python3
"""Host-side live forecast scheduler: manages Colab GPU fallback ladder & short-lived STS handoff.

Fallback order:
  1. Preferred Colab GPU (e.g. L4) with retry/backoff
  2. Secondary Colab GPU (e.g. T4 --high-mem, then T4 standard) if --allow-t4-fallback
  3. Optional RunPod fallback (disabled unless --allow-runpod and RUNPOD_API_KEY_FILE present)
  4. Optional previous-cycle fallback (--forecast-start-hour 6) if current HRRR cycle not posted (exit 75)

Never copies the permanent Source Cooperative API key onto Colab; mints a fresh 1-h STS
token via `mint_source_coop_sts.py` right before launching.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ALLOC_LOG = ROOT / "ops" / "alloc_probe_log.jsonl"


def log_alloc(entry: dict) -> None:
    entry["ts_utc"] = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with ALLOC_LOG.open("a") as f:
        f.write(json.dumps(entry) + "\n")


def colab_balance() -> float:
    p = subprocess.run(["colab", "usage"], capture_output=True, text=True, timeout=60)
    m = re.search(r"Current balance:\s*([0-9]+(?:\.[0-9]+)?)\s*compute units", p.stdout)
    if not m:
        raise RuntimeError(f"Cannot parse colab usage: {p.stdout} {p.stderr}")
    return float(m.group(1))


def try_allocate(cfg: str, session: str, gpu: str, high_mem: bool = False) -> bool:
    t0 = time.time()
    cmd = ["colab", "--config", cfg, "new", "-s", session, "--gpu", gpu]
    if high_mem:
        cmd.append("--high-mem")
    env = os.environ.copy()
    env.setdefault("COLAB_CLI_RETRIES", "1")
    p = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=180)
    ok = p.returncode == 0
    log_alloc({
        "gpu": f"{gpu}-hm" if high_mem else gpu,
        "session": session,
        "ok": ok,
        "duration_s": round(time.time() - t0, 1),
        "error": None if ok else (p.stderr or p.stdout).strip().splitlines()[-1][:200],
    })
    return ok


def run_detached_and_poll(cfg: str, session: str, remote_cmd: list[str], env_vars: dict[str, str], log_file: str, timeout_s: int = 10800) -> int:
    """Launch remote job with start_new_session=True so websocket drops cannot kill WOOF!"""
    launcher = (
        "import os, subprocess, json\n"
        "env = os.environ.copy()\n"
        f"env.update({env_vars!r})\n"
        f"with open({log_file!r}, 'w') as lf:\n"
        f"    p = subprocess.Popen({remote_cmd!r}, env=env, stdout=lf, stderr=subprocess.STDOUT, start_new_session=True)\n"
        "with open('/content/.live_pid', 'w') as pf: pf.write(str(p.pid))\n"
        "print('PID', p.pid)\n"
    )
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as tf:
        tf.write(launcher)
        os.chmod(tf.name, 0o600)
        lpath = tf.name
    try:
        subprocess.run(["colab", "--config", cfg, "exec", "-s", session, "-f", lpath], check=True, timeout=60)
    finally:
        Path(lpath).unlink(missing_ok=True)

    t0 = time.time()
    while time.time() - t0 < timeout_s:
        time.sleep(30)
        poll_code = (
            "import os, pathlib\n"
            "pid = int(pathlib.Path('/content/.live_pid').read_text().strip())\n"
            "alive = True\n"
            "try:\n"
            "    os.kill(pid, 0)\n"
            "    st = pathlib.Path(f'/proc/{pid}/stat').read_text()\n"
            "    if ') Z ' in st: alive = False\n"
            "except Exception: alive = False\n"
            f"txt = pathlib.Path({log_file!r}).read_text(errors='replace').splitlines()\n"
            "print('ALIVE' if alive else 'DONE')\n"
            "for l in txt[-3:]: print('LOG:', l[:140])\n"
        )
        pr = subprocess.run(["colab", "--config", cfg, "exec", "-s", session], input=poll_code, text=True, capture_output=True, timeout=60)
        if pr.returncode != 0:
            print(f"[poll] exec warning: {pr.stderr.strip()[-120:]}", flush=True)
            continue
        if "DONE" in pr.stdout.splitlines():
            return 0 if "COMPLETE total=" in pr.stdout else 1
    return 124


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cycle", default="latest")
    ap.add_argument("--hours", type=int, default=48)
    ap.add_argument("--gpu", default="L4")
    ap.add_argument("--allow-t4-fallback", action="store_true", default=True)
    ap.add_argument("--min-cu-balance", type=float, default=10.0)
    ap.add_argument("--profile", default="thompson-mp8-ysu-mm5-noah-rte-rrtmgp-v1")
    ap.add_argument("--clock", default="adaptive")
    ap.add_argument("--flip-latest", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    bal = colab_balance()
    print(f"Colab balance: {bal:.2f} CU (floor {args.min_cu_balance:.2f} CU)")
    if bal <= args.min_cu_balance:
        sys.exit(2)

    ladder = [(args.gpu, False)]
    if args.allow_t4_fallback and args.gpu.upper() != "T4":
        ladder += [("T4", True), ("T4", False)]

    if args.dry_run:
        print(f"DRY RUN: cycle={args.cycle} hours={args.hours} ladder={ladder} profile={args.profile} clock={args.clock}")
        return

    cfg = f"/tmp/sf_live_{int(time.time())}.json"
    sname = f"sf-live-{int(time.time()) % 10000}"
    chosen = None
    for gpu, hm in ladder:
        if try_allocate(cfg, sname, gpu, hm):
            chosen = (gpu, hm)
            break
    if chosen is None:
        print("ERROR: All Colab GPU tiers returned unavailable; invoke RunPod fallback if configured.", file=sys.stderr)
        sys.exit(75)

    try:
        subprocess.run(["colab", "--config", cfg, "upload", "-s", sname, str(ROOT / "ops" / "live_job.py"), "/content/live_job.py"], check=True, timeout=60)
        sys.path.insert(0, str(ROOT / "ops"))
        from mint_source_coop_sts import mint_sts
        sts = mint_sts(session_name=f"sf-live-{sname}")
        sts_env = {k: v for k, v in sts.items() if k != "EXPIRATION"}
        if os.environ.get("SF_WOOF_HEALTHCHECK_URL"):
            sts_env["SF_WOOF_HEALTHCHECK_URL"] = os.environ["SF_WOOF_HEALTHCHECK_URL"]
        cmd = [
            "python3", "/content/live_job.py",
            "--mode", "live", "--cycle", args.cycle, "--hours", str(args.hours),
            "--profile", args.profile, "--clock", args.clock, "--upload",
        ]
        if args.flip_latest:
            cmd.append("--flip-latest")
        rc = run_detached_and_poll(cfg, sname, cmd, sts_env, "/content/live_job.log")
        sys.exit(rc)
    finally:
        subprocess.run(["colab", "--config", cfg, "stop", "-s", sname], capture_output=True, timeout=60)
        Path(cfg).unlink(missing_ok=True)


if __name__ == "__main__":
    main()
