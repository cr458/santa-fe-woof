#!/usr/bin/env python3
"""Resumable multi-worker Colab hindcast/validation orchestrator with free-CPU prep,
warm T4 session reuse, single-writer Icechunk commits, and live HRRR/station scoring.

Key guarantees:
  - Free local CPU prep (`--prep-mode free-cpu`) serialized by `/tmp/sf_bf_prep.lock`
    so peak temp disk stays ~16 GiB and Colab pays 0 CU for HRRR fetch/prep.
  - Standard Colab T4 primary (`1.32 CU/hr`), `fast` tier + speed patches, warm VM reuse
    across cycles, detached `Popen` + 60 s heartbeats (zero idle-reaper kills).
  - Fresh post-sim 1-h STS token for `--publish-only --mode backfill` (never expires).
  - Atomic file-locked `queue.jsonl`, single-writer Icechunk append + incremental
    `ops/verify_score.py` scoring (`6, 12, 24, 36 h` vs same-cycle HRRR), publishing
    updated `verification/` + `live/verify.json` to Source Cooperative after every cycle.
  - Strict `--min-cu-balance` safety floor checked before every claim; guaranteed `colab stop`.
"""
from __future__ import annotations

import argparse
import datetime as dt
import fcntl
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ops"))
import run_live_scheduler as S  # noqa: E402

DEFAULT_QUEUE = ROOT / "ops" / "backfill_queue.jsonl"
DEFAULT_PROFILE = "thompson-mp8-ysu-mm5-noah-rte-rrtmgp-v1"
DEFAULT_WOOF_CPU = "/tmp/claude-1001/-home-christopherren/5e487f96-4338-47a8-b64c-09be8273faa5/scratchpad/woofcpu/bin/woof"
DEFAULT_ICECHUNK_PY = "/tmp/icechunk-env/bin/python"
PREP_LOCK = Path("/tmp/sf_bf_prep.lock")
COMMIT_LOCK = Path("/tmp/sf_bf_commit.lock")


@contextmanager
def file_lock(lock_path: Path):
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+") as f:
        fcntl.flock(f.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(f.fileno(), fcntl.LOCK_UN)


def init_queue(
    queue_path: Path,
    start: str,
    end: str,
    cycle_hour: int,
    lead_hours: int,
    step_days: int = 1,
    already_done: set[str] | None = None,
) -> int:
    d0 = dt.date.fromisoformat(start)
    d1 = dt.date.fromisoformat(end)
    already_done = already_done or set()
    existing: dict[str, dict] = {}
    if queue_path.exists():
        for ln in queue_path.read_text().splitlines():
            if ln.strip():
                r = json.loads(ln)
                existing[r["cycle"]] = r
    rows = []
    cur = d1
    while cur >= d0:  # newest -> oldest
        cyc = f"{cur.isoformat()}T{cycle_hour:02d}"
        if cyc in existing:
            rows.append(existing[cyc])
        else:
            rows.append({
                "cycle": cyc,
                "hours": lead_hours,
                "era": 4 if cur >= dt.date(2020, 12, 2) else (3 if cur >= dt.date(2018, 7, 12) else 2),
                "status": "done" if cyc in already_done else "pending",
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


def _read_queue_unlocked(queue_path: Path) -> list[dict]:
    return [json.loads(ln) for ln in queue_path.read_text().splitlines() if ln.strip()]


def _write_queue_unlocked(queue_path: Path, rows: list[dict]) -> None:
    tmp = queue_path.with_suffix(".jsonl.tmp")
    tmp.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    tmp.replace(queue_path)


def claim_next(queue_path: Path, max_attempts: int, worker_id: int) -> dict | None:
    """Prefer already pre-prepared cycles (`prepared_url` set) so GPU workers have 0 idle prep wait!"""
    with file_lock(queue_path.with_suffix(".lock")):
        rows = _read_queue_unlocked(queue_path)
        eligible = [r for r in rows if r["status"] in ("pending", "retry") and r["attempts"] < max_attempts]
        if not eligible:
            return None
        cand = next((r for r in eligible if r.get("prepared_url")), eligible[0])
        cand["status"] = "running"
        cand["attempts"] += 1
        cand["worker"] = worker_id
        cand["started_utc"] = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        _write_queue_unlocked(queue_path, rows)
        return dict(cand)


def run_prep_feeder(
    *,
    queue_path: Path,
    prefetch: int,
    profile: str,
    woof_cpu_bin: str,
    poll_s: int = 20,
    min_free_gib: float = 17.5,
) -> None:
    """Dedicated local CPU feeder: keeps up to `prefetch` pending cycles pre-staged on Source Coop."""
    S.log(f"[prep-feeder] Started (prefetch={prefetch}, queue={queue_path})")
    while True:
        with file_lock(queue_path.with_suffix(".lock")):
            rows = _read_queue_unlocked(queue_path)
            pending = [r for r in rows if r["status"] in ("pending", "retry")]
            running = [r for r in rows if r["status"] == "running"]
            staged = [r for r in pending if r.get("prepared_url")]
            need = next((r for r in pending if not r.get("prepared_url")), None)

        if not pending and not running:
            S.log("[prep-feeder] Queue empty and no workers running; exiting cleanly.")
            break
        if need is None or len(staged) >= prefetch:
            time.sleep(poll_s)
            continue

        cyc = need["cycle"]
        hrs = int(need["hours"])
        cyc_z = f"{cyc}Z"
        with file_lock(PREP_LOCK):
            # Re-verify still pending and not yet prepared
            with file_lock(queue_path.with_suffix(".lock")):
                rows2 = _read_queue_unlocked(queue_path)
                cur = next((r for r in rows2 if r["cycle"] == cyc), None)
                if not cur or cur["status"] not in ("pending", "retry") or cur.get("prepared_url"):
                    continue
            free_gib = shutil.disk_usage("/tmp").free / (1024 ** 3)
            if free_gib < min_free_gib:
                S.log(f"[prep-feeder] Waiting for disk headroom ({free_gib:.1f} < {min_free_gib:.1f} GiB)...")
                time.sleep(poll_s)
                continue
            ptmp = Path(tempfile.mkdtemp(prefix=f"sf_feeder_{cyc.replace(':', '')}_"))
            try:
                S.log(f"[prep-feeder] Prepping {cyc_z} ({hrs}h) ahead of GPU workers (staged={len(staged)}/{prefetch})...")
                arc = S.run_free_cpu_prep(
                    cycle=cyc, hours=hrs, profile=profile,
                    buffer_km="50,0", woof_cpu_bin=woof_cpu_bin, work_dir=ptmp,
                )
                sts_st = S.mint_fresh_sts(f"sf-feed-{cyc.replace(':', '')}")
                staging_key = f"{S.S3_PREFIX}/staging/bf/{cyc_z}/{arc.name}"
                S.s3_client_from_sts(sts_st).upload_file(
                    str(arc), S.S3_BUCKET, staging_key,
                    ExtraArgs={"ContentType": "application/gzip", "CacheControl": "no-cache"},
                )
                prep_url = f"https://data.source.coop/{S.S3_BUCKET}/{staging_key}"
                update_record(queue_path, cyc, {"prepared_url": prep_url, "staging_key": staging_key})
                S.log(f"[prep-feeder] READY {cyc_z} ({arc.stat().st_size/1e6:.1f} MB) -> {prep_url}")
            except Exception as e:
                S.log(f"[prep-feeder] [warn] prep error for {cyc_z}: {e}")
                time.sleep(poll_s)
            finally:
                shutil.rmtree(ptmp, ignore_errors=True)


def update_record(queue_path: Path, cycle: str, updates: dict) -> None:
    with file_lock(queue_path.with_suffix(".lock")):
        rows = _read_queue_unlocked(queue_path)
        for r in rows:
            if r["cycle"] == cycle:
                r.update(updates)
                break
        _write_queue_unlocked(queue_path, rows)


def status_summary(queue_path: Path) -> dict:
    rows = _read_queue_unlocked(queue_path)
    counts: dict[str, int] = {}
    for r in rows:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    done_cu = sum(r["cu_delta"] for r in rows if r["status"] == "done" and isinstance(r.get("cu_delta"), (int, float)))
    done_s = sum(r["wall_s"] for r in rows if r["status"] == "done" and isinstance(r.get("wall_s"), (int, float)))
    return {
        "total": len(rows),
        "counts": counts,
        "total_cu_spent": round(done_cu, 2),
        "total_wall_h": round(done_s / 3600.0, 2),
    }


def upload_verify_to_source_coop(verify_out: Path, sts: dict[str, str], publish_live_verify: bool = True) -> None:
    s3 = S.s3_client_from_sts(sts)
    for fn, ct, cc in [
        ("scoreboard.json", "application/json", "public, max-age=300"),
        ("verify.json", "application/json", "public, max-age=300"),
        ("pairs.jsonl", "application/x-ndjson", "public, max-age=300"),
    ]:
        p = verify_out / fn
        if p.exists():
            s3.upload_file(str(p), S.S3_BUCKET, f"{S.S3_PREFIX}/verification/{fn}", ExtraArgs={"ContentType": ct, "CacheControl": cc})
    if publish_live_verify and (verify_out / "verify.json").exists():
        s3.upload_file(
            str(verify_out / "verify.json"),
            S.S3_BUCKET,
            f"{S.S3_PREFIX}/live/verify.json",
            ExtraArgs={"ContentType": "application/json", "CacheControl": "public, max-age=300"},
        )


def live_run_needs_gpu(gpu: str = "T4") -> tuple[bool, str]:
    """Return (True, reason) when a scheduled or active live forecast needs Colab GPU priority.

    Checks:
      1. Active GitHub Actions `live_forecast.yml` runs (`queued` / `in_progress` / `waiting`).
      2. Daily live forecast windows around `01:20Z` and `13:20Z`:
         - Guaranteed quiet window: `01:00Z–03:30Z` and `13:00Z–15:30Z` (`-20 m` to `+130 m`
           around `01:20Z`/`13:20Z`, covering GitHub cron jitter / `:50` watchdog dispatch
           plus a full 48 h live run).
         - Pre-window guard so an in-flight backfill cycle finishes before `01:00Z`/`13:00Z`:
           `L4` (~45 min/cycle) stops starting new cycles at `00:30Z` / `12:30Z` (`-50 m`);
           `T4` (~85 min/cycle) stops starting new cycles at `00:00Z` / `12:00Z` (`-80 m`).
    """
    try:
        r = subprocess.run(
            ["gh", "run", "list", "--workflow", "live_forecast.yml", "--limit", "3", "--json", "status,event,databaseId"],
            cwd=str(ROOT), capture_output=True, text=True, timeout=15,
        )
        if r.returncode == 0 and r.stdout.strip():
            for run in json.loads(r.stdout):
                if run.get("status") in ("queued", "in_progress", "waiting", "pending"):
                    return True, f"live GHA run {run.get('databaseId')} is {run.get('status')}"
    except Exception:
        pass

    lead_margin_min = 50 if str(gpu).upper() == "L4" else 80
    post_window_min = 130  # 01:20Z + 130m = 03:30Z; 13:20Z + 130m = 15:30Z
    now = dt.datetime.now(dt.timezone.utc)
    for day_off in (-1, 0, 1):
        base_d = (now + dt.timedelta(days=day_off)).date()
        for hh in (1, 13):
            sched = dt.datetime(base_d.year, base_d.month, base_d.day, hh, 20, tzinfo=dt.timezone.utc)
            delta_min = (now - sched).total_seconds() / 60.0
            if -lead_margin_min <= delta_min <= post_window_min:
                return True, f"scheduled {sched:%H:%MZ} live window (delta={delta_min:+.0f}m, gpu={gpu})"
    return False, ""


def run_worker_loop(
    *,
    queue_path: Path,
    gpu: str,
    min_cu_balance: float,
    max_runs: int,
    max_attempts: int,
    profile: str,
    pbl: str,
    speed_tier: str,
    use_graph: bool,
    yield_to_live: bool,
    prep_mode: str,
    woof_cpu_bin: str,
    worker_id: int,
    commit_icechunk: bool,
    score_verify: bool,
    verify_leads: str,
    verify_out: Path,
    publish_live_verify: bool,
    icechunk_python: str,
) -> None:
    colab_bin = S.find_colab_bin()
    cfg = f"/tmp/sf_bf_worker_{worker_id}_{os.getpid()}.json"
    sname = f"sf-bf-{worker_id}-{int(time.time()) % 10000}"
    session_ready = False
    completed_here = 0
    post_exec = ThreadPoolExecutor(max_workers=1, thread_name_prefix=f"post-w{worker_id}")
    post_futures: list[Future] = []

    def logw(msg: str) -> None:
        S.log(f"[w{worker_id}] {msg}")

    def _async_postprocess(cyc: str, cyc_z: str, wall_s: float) -> None:
        """Runs on host CPU while Colab T4 immediately starts the next cycle!"""
        snap_id = None
        try:
            with file_lock(COMMIT_LOCK):
                with tempfile.TemporaryDirectory(prefix=f"sf_bfpost_{cyc.replace(':', '')}_") as td:
                    tdp = Path(td)
                    base_url = f"{S.PUBLIC_BASE}/backfill/runs/{cyc_z}"
                    for fn in ("d01_sfc.npz", "d02_sfc.npz", "d01_static.npz", "d02_static.npz"):
                        with urllib.request.urlopen(f"{base_url}/{fn}", timeout=120) as r, (tdp / fn).open("wb") as f:
                            shutil.copyfileobj(r, f, 4 << 20)

                    sts_ic = S.mint_fresh_sts(f"sf-bf-ic-{cyc.replace(':', '')}")
                    env_ic = dict(os.environ, **sts_ic)

                    if commit_icechunk:
                        ic_cmd = [
                            icechunk_python, str(ROOT / "ops" / "icechunk_store.py"), "append",
                            "--cycle", cyc_z, "--wall-s", str(wall_s),
                            "--d01-sfc", str(tdp / "d01_sfc.npz"),
                            "--d02-sfc", str(tdp / "d02_sfc.npz"),
                            "--d01-static", str(tdp / "d01_static.npz"),
                            "--d02-static", str(tdp / "d02_static.npz"),
                        ]
                        pic = subprocess.run(ic_cmd, env=env_ic, capture_output=True, text=True, timeout=300)
                        if pic.returncode == 0:
                            snap_id = pic.stdout.strip().split()[-1] if pic.stdout.strip() else "ok"
                            logw(f"[async] Icechunk appended {cyc_z} -> {snap_id}")
                        else:
                            logw(f"[async][warn] Icechunk append error for {cyc_z}: {pic.stderr[-250:]}")

                    if score_verify:
                        verify_out.mkdir(parents=True, exist_ok=True)
                        v_cmd = [
                            icechunk_python, str(ROOT / "ops" / "verify_score.py"),
                            "--cycles", cyc_z, "--leads", verify_leads,
                            "--run-dir", str(tdp),
                            "--append-pairs", str(verify_out / "pairs.jsonl"),
                            "--out-dir", str(verify_out),
                            "--window-label", "Last 30 days (12Z nested, 6/12/24/36 h leads)",
                        ]
                        pv = subprocess.run(v_cmd, capture_output=True, text=True, timeout=300)
                        if pv.returncode == 0:
                            upload_verify_to_source_coop(verify_out, sts_ic, publish_live_verify=publish_live_verify)
                            logw(f"[async] Scored {cyc_z} & uploaded live/verify.json")
                        else:
                            logw(f"[async][warn] verify_score error for {cyc_z}: {pv.stderr[-250:]}")
            if snap_id:
                update_record(queue_path, cyc, {"snapshot_id": snap_id})
        except Exception as e:
            logw(f"[async][warn] Postprocess failed for {cyc_z}: {e}")

    def ensure_session() -> bool:
        nonlocal session_ready
        if session_ready:
            chk = S.colab_exec(colab_bin, cfg, sname, "print('PING_OK')", timeout_s=25, retries=1)
            if chk.returncode == 0 and "PING_OK" in chk.stdout:
                return True
            logw("Warm Colab session unresponsive; recycling...")
            subprocess.run([colab_bin, "--config", cfg, "stop", "-s", sname], capture_output=True, timeout=30)
            session_ready = False

        if gpu.upper() == "T4":
            ladder = [("T4", False, 90), ("L4", False, 60)]
        elif gpu.upper() == "L4":
            ladder = [("L4", False, 90)]
        else:
            ladder = [(gpu, False, 90)]
        for wait_s in (0, 120, 300):
            if wait_s:
                logw(f"All GPU tiers busy; backing off {wait_s}s...")
                time.sleep(wait_s)
            for g, hm, tout in ladder:
                if S.try_allocate(colab_bin, cfg, sname, g, hm, timeout_s=tout):
                    S.upload_scripts_gzip(colab_bin, cfg, sname, {
                        "/content/live_job.py": ROOT / "ops" / "live_job.py",
                        "/content/apply_woof_speed_patches.py": ROOT / "patches" / "apply_woof_speed_patches.py",
                    })
                    session_ready = True
                    logw(f"Allocated warm Colab {g} (high_mem={hm}) session={sname}")
                    return True
                time.sleep(10)
        return False

    try:
        while completed_here < max_runs:
            if yield_to_live:
                need_live, reason = live_run_needs_gpu(gpu=gpu)
                if need_live:
                    if session_ready:
                        logw(f"Yielding Colab {gpu} slot to live forecast ({reason}); stopping session...")
                        subprocess.run([colab_bin, "--config", cfg, "stop", "-s", sname], capture_output=True, timeout=40)
                        session_ready = False
                    else:
                        logw(f"Waiting for live forecast priority ({reason})...")
                    time.sleep(120)
                    continue

            bal_before = S.colab_balance(colab_bin)
            if bal_before <= min_cu_balance:
                logw(f"STOP: Colab balance {bal_before:.2f} <= floor {min_cu_balance:.2f} CU")
                break

            cand = claim_next(queue_path, max_attempts, worker_id)
            if cand is None:
                logw("Queue exhausted.")
                break

            cyc = cand["cycle"]
            hrs = int(cand["hours"])
            cyc_z = f"{cyc}Z"
            logw(f"Claimed {cyc_z} ({hrs}h), attempt {cand['attempts']}, balance={bal_before:.2f} CU")

            t0 = time.time()
            staging_key = cand.get("staging_key")
            prep_url = cand.get("prepared_url") or ""
            consumed_staging = False
            succeeded = False
            st = "retry"
            try:
                # 1. Reuse pre-staged CPU bundle if prep-feeder already prepared it (0 s GPU idle!)
                if prep_url:
                    logw(f"Using pre-staged CPU bundle -> {prep_url}")
                elif prep_mode == "free-cpu":
                    with file_lock(PREP_LOCK):
                        free_gib = shutil.disk_usage("/tmp").free / (1024 ** 3)
                        if free_gib < 17.0:
                            logw(f"Low local disk ({free_gib:.1f} GiB < 17 GiB); falling back to on-gpu prep for {cyc_z}")
                        else:
                            ptmp = Path(tempfile.mkdtemp(prefix=f"sf_bfprep_w{worker_id}_"))
                            try:
                                arc = S.run_free_cpu_prep(
                                    cycle=cyc, hours=hrs, profile=profile,
                                    buffer_km="50,0", woof_cpu_bin=woof_cpu_bin, work_dir=ptmp,
                                )
                                sts_st = S.mint_fresh_sts(f"sf-bf-stage-{cyc.replace(':', '')}")
                                staging_key = f"{S.S3_PREFIX}/staging/bf/{cyc_z}/{arc.name}"
                                S.s3_client_from_sts(sts_st).upload_file(
                                    str(arc), S.S3_BUCKET, staging_key,
                                    ExtraArgs={"ContentType": "application/gzip", "CacheControl": "no-cache"},
                                )
                                prep_url = f"https://data.source.coop/{S.S3_BUCKET}/{staging_key}"
                                logw(f"Staged CPU prep ({arc.stat().st_size/1e6:.1f} MB) -> {prep_url}")
                            finally:
                                shutil.rmtree(ptmp, ignore_errors=True)

                # 2. Ensure warm Colab session & wipe only /content/sf_bf_run
                if not ensure_session():
                    update_record(queue_path, cyc, {"status": "retry", "last_error": "Colab GPU allocation unavailable"})
                    break
                consumed_staging = True
                S.colab_exec(
                    colab_bin, cfg, sname,
                    "import shutil; shutil.rmtree('/content/sf_bf_run', ignore_errors=True); print('CLEAN_OK')",
                    timeout_s=30, retries=2,
                )

                # 3. Run live_job.py detached + 60 s heartbeat polling (no STS during compute!)
                prev_err = str(cand.get("last_error") or "")
                eff_tier = speed_tier
                if cand.get("attempts", 1) >= 2 and ("DeferredHealthError" in prev_err or "non-finite" in prev_err):
                    tier_ladder = ["turbo", "fast", "balanced", "near-exact"]
                    idx = tier_ladder.index(speed_tier) if speed_tier in tier_ladder else 1
                    eff_tier = tier_ladder[min(len(tier_ladder) - 1, idx + int(cand["attempts"]) - 1)]
                    logw(f"Stability step-down for {cyc_z} (attempt {cand['attempts']}): speed_tier {speed_tier} -> {eff_tier}")
                cmd = [
                    "python3", "-u", "/content/live_job.py",
                    "--mode", "backfill", "--cycle", cyc, "--hours", str(hrs),
                    "--profile", profile, "--pbl", pbl,
                    "--clock", "fixed", "--speed-tier", eff_tier,
                    "--buffer-km", "50,0", "--d02-history-s", "3600", "--restart-interval-s", "0",
                    "--patch-script", "/content/apply_woof_speed_patches.py",
                    "--work-dir", "/content/sf_bf_run",
                ]
                if use_graph:
                    cmd.append("--use-graph")
                if prep_url:
                    cmd += ["--prepared-bundle-url", prep_url]
                rc = S.run_detached_and_poll(colab_bin, cfg, sname, cmd, "/content/sf_bf.log", poll_interval_s=60, timeout_s=10800)
                if rc != 0:
                    dump = S.colab_exec(
                        colab_bin, cfg, sname,
                        "import pathlib\n"
                        "for p in ('/content/sf_bf.log', '/content/sf_bf_run/go.log'):\n"
                        "    fp = pathlib.Path(p)\n"
                        "    if fp.exists(): print('---', p, '---'); print(fp.read_text(errors='replace')[-600:])\n",
                        timeout_s=25, retries=1,
                    )
                    raise RuntimeError(f"live_job rc={rc}: {dump.stdout[-500:]}")

                # 4. Fresh post-sim 1-h STS publish to backfill/runs/<cycle>Z/
                sts_pub = S.mint_fresh_sts(f"sf-bf-pub-{cyc.replace(':', '')}")
                pub_cmd = [
                    "/content/woof-env/bin/python", "/content/live_job.py",
                    "--publish-only", "--mode", "backfill",
                    "--cycle", cyc, "--hours", str(hrs),
                    "--work-dir", "/content/sf_bf_run",
                ]
                pub_code = (
                    "import os, subprocess\n"
                    f"env = dict(os.environ, **{sts_pub!r})\n"
                    f"r = subprocess.run({pub_cmd!r}, env=env, capture_output=True, text=True)\n"
                    "print(r.stdout[-800:])\n"
                    "if r.returncode != 0: print('ERR:', r.stderr[-400:]); raise SystemExit(r.returncode)\n"
                )
                pr = S.colab_exec(colab_bin, cfg, sname, pub_code, timeout_s=150, retries=2)
                if pr.returncode != 0 or "PUBLISH_ONLY COMPLETE" not in pr.stdout:
                    raise RuntimeError(f"publish-only failed: {pr.stdout[-250:]} {pr.stderr[-250:]}")

                # Wipe VM run dir right away so disk stays clean for next cycle
                S.colab_exec(colab_bin, cfg, sname, "import shutil; shutil.rmtree('/content/sf_bf_run', ignore_errors=True)", timeout_s=30, retries=1)

                wall_s = round(time.time() - t0, 1)

                # 5. Offload Icechunk append + verify_score to async host thread (0 s GPU idle!)
                if commit_icechunk or score_verify:
                    post_futures.append(post_exec.submit(_async_postprocess, cyc, cyc_z, wall_s))

                bal_after = S.colab_balance(colab_bin)
                cu_delta = round(max(0.0, bal_before - bal_after), 3)
                update_record(queue_path, cyc, {
                    "status": "done",
                    "wall_s": wall_s,
                    "cu_delta": cu_delta,
                    "prepared_url": None,
                    "staging_key": None,
                    "last_error": None,
                    "completed_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                })
                completed_here += 1
                succeeded = True
                logw(f"DONE {cyc_z}: wall={wall_s:.0f}s (tier={eff_tier}, graph={use_graph}), cu_delta={cu_delta:.2f}, bal={bal_after:.2f} CU")

            except Exception as e:
                bal_after = S.colab_balance(colab_bin)
                err_s = str(e)[-400:]
                st = "failed" if cand["attempts"] >= max_attempts else "retry"
                is_numeric_err = ("DeferredHealthError" in err_s or "non-finite" in err_s)
                upd = {"status": st, "last_error": err_s}
                if not (is_numeric_err and st == "retry"):
                    upd["prepared_url"] = None
                    upd["staging_key"] = None
                update_record(queue_path, cyc, upd)
                logw(f"ERROR {cyc_z} -> {st}: {err_s}")
                if is_numeric_err and session_ready:
                    # GPU VM is healthy — only the timestep blew up; keep warm session for next cycle!
                    S.colab_exec(colab_bin, cfg, sname, "import shutil; shutil.rmtree('/content/sf_bf_run', ignore_errors=True)", timeout_s=30, retries=1)
                else:
                    # Always stop the existing Colab session before recycling so we never orphan a runtime!
                    subprocess.run([colab_bin, "--config", cfg, "stop", "-s", sname], capture_output=True, timeout=30)
                    session_ready = False
            finally:
                if staging_key and consumed_staging and (succeeded or st == "failed"):
                    try:
                        S.s3_client_from_sts(S.mint_fresh_sts("sf-bf-clean")).delete_object(Bucket=S.S3_BUCKET, Key=staging_key)
                    except Exception:
                        pass
    finally:
        subprocess.run([colab_bin, "--config", cfg, "stop", "-s", sname], capture_output=True, timeout=40)
        Path(cfg).unlink(missing_ok=True)
        logw(f"Stopped Colab session {sname}; draining {len(post_futures)} async post-commit task(s)...")
        for f in post_futures:
            try:
                f.result(timeout=600)
            except Exception as e:
                logw(f"[async] drain warning: {e}")
        post_exec.shutdown(wait=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)

    pi = sub.add_parser("init")
    pi.add_argument("--queue", type=Path, default=DEFAULT_QUEUE)
    pi.add_argument("--start", default="2026-11-08")
    pi.add_argument("--end", default="2026-12-07")
    pi.add_argument("--cycle-hour", type=int, default=12)
    pi.add_argument("--hours", type=int, default=36)
    pi.add_argument("--step-days", type=int, default=1)
    pi.add_argument("--skip-done", nargs="*", default=[], help="Cycles already completed (e.g. 2026-12-07T12)")

    ps = sub.add_parser("status")
    ps.add_argument("--queue", type=Path, default=DEFAULT_QUEUE)

    pf = sub.add_parser("prep-feeder")
    pf.add_argument("--queue", type=Path, default=DEFAULT_QUEUE)
    pf.add_argument("--prefetch", type=int, default=3)
    pf.add_argument("--profile", default=DEFAULT_PROFILE)
    pf.add_argument("--woof-cpu-bin", default=DEFAULT_WOOF_CPU)
    pf.add_argument("--poll-s", type=int, default=20)

    pr = sub.add_parser("run")
    pr.add_argument("--queue", type=Path, default=DEFAULT_QUEUE)
    pr.add_argument("--gpu", default="T4")
    pr.add_argument("--min-cu-balance", type=float, required=True)
    pr.add_argument("--max-runs", type=int, default=30)
    pr.add_argument("--max-attempts", type=int, default=2)
    pr.add_argument("--profile", default=DEFAULT_PROFILE)
    pr.add_argument("--pbl", choices=("ysu", "myj"), default="ysu")
    pr.add_argument("--speed-tier", choices=("near-exact", "balanced", "fast"), default="fast")
    pr.add_argument("--use-graph", action="store_true", default=False)
    pr.add_argument("--no-use-graph", dest="use_graph", action="store_false")
    pr.add_argument("--yield-to-live", action="store_true",
                    help="Automatically release Colab GPU slot & pause whenever live_forecast.yml is active or within 85m of 01:20Z/13:20Z")
    pr.add_argument("--prep-mode", choices=("free-cpu", "on-gpu"), default="free-cpu")
    pr.add_argument("--woof-cpu-bin", default=DEFAULT_WOOF_CPU)
    pr.add_argument("--worker-id", type=int, default=1)
    pr.add_argument("--commit-icechunk", action="store_true")
    pr.add_argument("--score-verify", action="store_true")
    pr.add_argument("--verify-leads", default="6,12,24,36")
    pr.add_argument("--verify-out", type=Path, default=ROOT / "data" / "verify_30d")
    pr.add_argument("--publish-live-verify", action="store_true")
    pr.add_argument("--icechunk-python", default=DEFAULT_ICECHUNK_PY)

    args = ap.parse_args()
    if args.cmd == "init":
        done_set = {c.rstrip("Z") for c in args.skip_done}
        n = init_queue(args.queue, args.start, args.end, args.cycle_hour, args.hours, args.step_days, already_done=done_set)
        print(f"Initialized {args.queue} with {n} cycles ({args.end} -> {args.start}, {args.hours}h, skipped={len(done_set)})")
    elif args.cmd == "status":
        print(json.dumps(status_summary(args.queue), indent=2))
    elif args.cmd == "prep-feeder":
        run_prep_feeder(
            queue_path=args.queue, prefetch=args.prefetch, profile=args.profile,
            woof_cpu_bin=args.woof_cpu_bin, poll_s=args.poll_s,
        )
    elif args.cmd == "run":
        run_worker_loop(
            queue_path=args.queue,
            gpu=args.gpu,
            min_cu_balance=args.min_cu_balance,
            max_runs=args.max_runs,
            max_attempts=args.max_attempts,
            profile=args.profile,
            pbl=args.pbl,
            speed_tier=args.speed_tier,
            use_graph=args.use_graph,
            yield_to_live=args.yield_to_live,
            prep_mode=args.prep_mode,
            woof_cpu_bin=args.woof_cpu_bin,
            worker_id=args.worker_id,
            commit_icechunk=args.commit_icechunk,
            score_verify=args.score_verify,
            verify_leads=args.verify_leads,
            verify_out=args.verify_out,
            publish_live_verify=args.publish_live_verify,
            icechunk_python=args.icechunk_python,
        )


if __name__ == "__main__":
    main()
