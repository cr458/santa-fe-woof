#!/usr/bin/env python3
"""Resumable HRRRv4 backfill orchestrator for Colab workers + single-writer Icechunk commits.

Features:
  - Generates `queue.jsonl` newest -> oldest across HRRRv4 (2020-12-02 .. target end date).
  - Enforces a strict `--min-cu-balance` floor (checked via `colab usage` before every claim).
  - Isolates each worker with its own `colab --config /tmp/sf_worker_N.json`.
  - Auto-recovers from Colab 503 allocation rejections (exponential backoff) and 12-24 h VM recycles.
  - Passes ONLY short-lived 1-h STS credentials via `mint_source_coop_sts.py` (never the API key!).
  - Single-writer sequential Icechunk commit step after each cycle uploads, preventing conflicts.
  - Streams & deletes local staging immediately to respect tight host disk (~29 GB free).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_QUEUE = ROOT / "ops" / "backfill_queue.jsonl"
DEFAULT_PROFILE = "thompson-mp8-ysu-mm5-noah-rte-rrtmgp-v1"


def get_colab_balance() -> float:
    p = subprocess.run(["colab", "usage"], capture_output=True, text=True, timeout=60)
    m = re.search(r"Current balance:\s*([0-9]+(?:\.[0-9]+)?)\s*compute units", p.stdout)
    if not m:
        raise RuntimeError(f"Could not parse colab usage output: {p.stdout} {p.stderr}")
    return float(m.group(1))


def init_queue(queue_path: Path, start: str, end: str, cycle_hour: int, lead_hours: int, step_days: int = 1) -> int:
    d0 = dt.date.fromisoformat(start)
    d1 = dt.date.fromisoformat(end)
    existing = {}
    if queue_path.exists():
        for ln in queue_path.read_text().splitlines():
            if ln.strip():
                r = json.loads(ln)
                existing[r["cycle"]] = r
    rows = []
    cur = d1
    while cur >= d0:  # newest -> oldest!
        cyc = f"{cur.isoformat()}T{cycle_hour:02d}"
        if cyc in existing:
            rows.append(existing[cyc])
        else:
            rows.append({
                "cycle": cyc,
                "hours": lead_hours,
                "era": 4 if cur >= dt.date(2020, 12, 2) else (3 if cur >= dt.date(2018, 7, 12) else 2),
                "status": "pending",
                "attempts": 0,
                "wall_s": None,
                "cu_delta": None,
                "snapshot_id": None,
                "last_error": None,
            })
        cur -= dt.timedelta(days=step_days)
    queue_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = queue_path.with_suffix(".jsonl.tmp")
    tmp.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    tmp.replace(queue_path)
    return len(rows)


def load_queue(queue_path: Path) -> list[dict]:
    return [json.loads(ln) for ln in queue_path.read_text().splitlines() if ln.strip()]


def save_queue(queue_path: Path, rows: list[dict]) -> None:
    tmp = queue_path.with_suffix(".jsonl.tmp")
    tmp.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    tmp.replace(queue_path)


def status_summary(queue_path: Path) -> dict:
    rows = load_queue(queue_path)
    counts: dict[str, int] = {}
    for r in rows:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    done_cu = sum(r["cu_delta"] for r in rows if r["status"] == "done" and isinstance(r.get("cu_delta"), (int, float)))
    done_s = sum(r["wall_s"] for r in rows if r["status"] == "done" and isinstance(r.get("wall_s"), (int, float)))
    return {"total": len(rows), "counts": counts, "total_cu_spent": round(done_cu, 2), "total_wall_h": round(done_s / 3600.0, 2)}


def run_worker_loop(
    queue_path: Path,
    gpu: str,
    min_cu_balance: float,
    max_runs: int,
    max_attempts: int,
    profile: str,
    clock: str,
    worker_id: int,
    commit_icechunk: bool,
    icechunk_python: str,
) -> None:
    cfg = f"/tmp/sf_bf_worker_{worker_id}.json"
    sname = f"sf-bf-{worker_id}"
    session_ready = False
    completed_here = 0

    def ensure_session() -> bool:
        nonlocal session_ready
        if session_ready:
            chk = subprocess.run(["colab", "--config", cfg, "status", "-s", sname], capture_output=True, text=True, timeout=30)
            if chk.returncode == 0:
                return True
            session_ready = False
        for backoff in (0, 30, 60, 120, 300):
            if backoff:
                print(f"[w{worker_id}] Backing off {backoff}s after allocation failure...", flush=True)
                time.sleep(backoff)
            cmd = ["colab", "--config", cfg, "new", "-s", sname, "--gpu", gpu]
            if gpu.upper() == "T4":
                cmd.append("--high-mem")
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=240)
            if p.returncode == 0:
                subprocess.run(["colab", "--config", cfg, "upload", "-s", sname, str(ROOT / "ops" / "live_job.py"), "/content/live_job.py"], check=True, timeout=60)
                session_ready = True
                return True
            print(f"[w{worker_id}] Allocation failed: {(p.stderr or p.stdout).strip()[-200:]}", flush=True)
        return False

    try:
        while completed_here < max_runs:
            bal_before = get_colab_balance()
            if bal_before <= min_cu_balance:
                print(f"[w{worker_id}] STOP: Colab balance {bal_before:.2f} <= floor {min_cu_balance:.2f} CU", flush=True)
                break
            rows = load_queue(queue_path)
            cand = next((r for r in rows if r["status"] in ("pending", "retry") and r["attempts"] < max_attempts), None)
            if cand is None:
                print(f"[w{worker_id}] Queue exhausted.", flush=True)
                break
            cand["status"] = "running"
            cand["attempts"] += 1
            save_queue(queue_path, rows)
            cyc = cand["cycle"]
            hrs = cand["hours"]
            print(f"[w{worker_id}] Claimed {cyc} ({hrs}h), attempt {cand['attempts']}, balance={bal_before:.2f} CU", flush=True)

            if not ensure_session():
                cand["status"] = "retry"
                cand["last_error"] = f"Colab {gpu} allocation unavailable"
                save_queue(queue_path, rows)
                break

            # Mint fresh 1-h temporary STS credentials (never send permanent token!)
            sys.path.insert(0, str(ROOT / "ops"))
            from mint_source_coop_sts import mint_sts
            sts = mint_sts(session_name=f"sf-bf-w{worker_id}-{cyc.replace(':','')}")

            t0 = time.time()
            runner = (
                "import os, subprocess, sys\n"
                f"env = os.environ.copy()\n"
                f"env['AWS_ACCESS_KEY_ID'] = {sts['AWS_ACCESS_KEY_ID']!r}\n"
                f"env['AWS_SECRET_ACCESS_KEY'] = {sts['AWS_SECRET_ACCESS_KEY']!r}\n"
                f"env['AWS_SESSION_TOKEN'] = {sts['AWS_SESSION_TOKEN']!r}\n"
                f"env['AWS_ENDPOINT_URL_S3'] = {sts['AWS_ENDPOINT_URL_S3']!r}\n"
                f"env['AWS_REGION'] = {sts['AWS_REGION']!r}\n"
                f"cmd = ['python3', '/content/live_job.py', '--mode', 'backfill', '--cycle', {cyc!r}, "
                f"'--hours', {str(hrs)!r}, '--profile', {profile!r}, '--clock', {clock!r}, "
                f"'--restart-interval-s', '0', '--d02-history-s', '3600', '--upload', '--work-dir', '/content/sf_bf_run']\n"
                "rc = subprocess.call(cmd, env=env)\n"
                "sys.exit(rc)\n"
            )
            with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as tf:
                tf.write(runner)
                os.chmod(tf.name, 0o600)
                tpath = tf.name
            try:
                p = subprocess.run(
                    ["colab", "--config", cfg, "exec", "-s", sname, "-f", tpath],
                    capture_output=True, text=True, timeout=7200,
                )
            finally:
                Path(tpath).unlink(missing_ok=True)
            wall_s = time.time() - t0
            bal_after = get_colab_balance()
            cu_delta = max(0.0, bal_before - bal_after)

            rows = load_queue(queue_path)
            rec = next(r for r in rows if r["cycle"] == cyc)
            rec["wall_s"] = round(wall_s, 1)
            rec["cu_delta"] = round(cu_delta, 3)
            if p.returncode == 0:
                if commit_icechunk:
                    # Download slim npz to temp dir, commit to Icechunk, delete immediately!
                    with tempfile.TemporaryDirectory(prefix="sf_ic_") as td:
                        tag = cyc.replace("-", "").replace(":", "")
                        ym = f"{tag[:4]}/{tag[4:6]}"
                        s3p = f"s3://geovibes/aeromancy/forecasts/santa-fe-woof/backfill/runs/{ym}/{tag}"
                        from mint_source_coop_sts import load_env_file
                        aenv = load_env_file(Path("/home/christopherren/.config/source-coop/env"))
                        for fn in ("d01_sfc.npz", "d02_sfc.npz", "d01_static.npz", "d02_static.npz"):
                            subprocess.run(["aws", "s3", "cp", f"{s3p}/{fn}", f"{td}/{fn}"], env=aenv, capture_output=True)
                        ic_cmd = [
                            icechunk_python, str(ROOT / "ops" / "icechunk_store.py"), "append",
                            "--cycle", f"{cyc}:00Z", "--wall-s", str(round(wall_s, 1)),
                        ]
                        for flag, fn in [("--d01-sfc", "d01_sfc.npz"), ("--d02-sfc", "d02_sfc.npz"),
                                         ("--d01-static", "d01_static.npz"), ("--d02-static", "d02_static.npz")]:
                            if Path(td, fn).exists():
                                ic_cmd += [flag, str(Path(td, fn))]
                        pic = subprocess.run(ic_cmd, capture_output=True, text=True, timeout=300)
                        if pic.returncode == 0:
                            rec["snapshot_id"] = pic.stdout.strip().split()[-1]
                        else:
                            rec["last_error"] = f"icechunk commit err: {pic.stderr[-200:]}"
                rec["status"] = "done"
                rec["last_error"] = None
                completed_here += 1
                # Wipe per-run scratch on VM while keeping /content/woof-env and /root/.cache intact!
                subprocess.run(["colab", "--config", cfg, "exec", "-s", sname], input="import shutil; shutil.rmtree('/content/sf_bf_run', ignore_errors=True)\n", text=True, capture_output=True, timeout=60)
            else:
                rec["status"] = "failed" if rec["attempts"] >= max_attempts else "retry"
                rec["last_error"] = (p.stderr or p.stdout)[-300:]
                session_ready = False
            save_queue(queue_path, rows)
            print(f"[w{worker_id}] {cyc} -> {rec['status']} ({wall_s:.0f}s, {cu_delta:.2f} CU, rem={bal_after:.2f} CU)", flush=True)
    finally:
        if session_ready:
            subprocess.run(["colab", "--config", cfg, "stop", "-s", sname], capture_output=True, timeout=60)
            print(f"[w{worker_id}] Stopped Colab session {sname}", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    pi = sub.add_parser("init")
    pi.add_argument("--queue", type=Path, default=DEFAULT_QUEUE)
    pi.add_argument("--start", default="2020-12-02")
    pi.add_argument("--end", default="2026-12-06")
    pi.add_argument("--cycle-hour", type=int, default=12)
    pi.add_argument("--hours", type=int, default=24)
    pi.add_argument("--step-days", type=int, default=1)
    ps = sub.add_parser("status")
    ps.add_argument("--queue", type=Path, default=DEFAULT_QUEUE)
    pr = sub.add_parser("run")
    pr.add_argument("--queue", type=Path, default=DEFAULT_QUEUE)
    pr.add_argument("--gpu", default="L4")
    pr.add_argument("--min-cu-balance", type=float, required=True)
    pr.add_argument("--max-runs", type=int, default=1)
    pr.add_argument("--max-attempts", type=int, default=2)
    pr.add_argument("--profile", default=DEFAULT_PROFILE)
    pr.add_argument("--clock", default="adaptive")
    pr.add_argument("--worker-id", type=int, default=1)
    pr.add_argument("--commit-icechunk", action="store_true")
    pr.add_argument("--icechunk-python", default="/tmp/icechunk-env/bin/python")
    args = ap.parse_args()
    if args.cmd == "init":
        n = init_queue(args.queue, args.start, args.end, args.cycle_hour, args.hours, args.step_days)
        print(f"Initialized {args.queue} with {n} cycles ({args.end} -> {args.start}, newest first)")
    elif args.cmd == "status":
        print(json.dumps(status_summary(args.queue), indent=2))
    elif args.cmd == "run":
        run_worker_loop(
            args.queue, args.gpu, args.min_cu_balance, args.max_runs, args.max_attempts,
            args.profile, args.clock, args.worker_id, args.commit_icechunk, args.icechunk_python,
        )


if __name__ == "__main__":
    main()
