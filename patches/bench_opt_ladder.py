#!/usr/bin/env python3
"""Benchmark & fidelity verification harness for WOOF-ArWen optimization ladder (Tiers 0-4).

Executes inside a Colab/GPU VM with WOOF 1.2.2 installed at `/content/woof-env`.
When `--prepared-root` is given (e.g. `sf_o0-go/run-*/prepared`), invokes `woof sim`
directly with ZERO HRRR re-prep overhead (~10-90 s per variant!). Otherwise invokes
`woof go --data-dir`. Every variant is numerically diffed against `--ref-npz` on both
calm-night surface variables and severe-storm diagnostic variables.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import netCDF4
import numpy as np

WOOF_ENV = Path("/content/woof-env")
WOOF_BIN = str(WOOF_ENV / "bin" / "woof")
POLY = Path("/content/sf_nest333_box.geojson")
PROF_B = "thompson-mp8-ysu-mm5-noah-rte-rrtmgp-v1"
DIFF_VARS = (
    "T2", "Q2", "U10", "V10", "PSFC", "TSK", "HFX", "LH",
    "RAINNC", "SNOWFALLAC", "PBLH", "UST",
    "REFD_MAX", "UP_HELI_MAX", "W_UP_MAX", "WSPD10MAX",
)


def parse_launch_log(path: Path) -> dict:
    d1, d2, w1, w2, rst = [], [], [], [], []
    total_wall = None
    total_steps = None
    graph_stats = None
    for ln in path.read_text(errors="replace").splitlines():
        m = re.search(r"Timing for main: time \S+ on domain\s+(\d+):\s+([0-9.]+) elapsed", ln)
        if m:
            (d1 if int(m.group(1)) == 1 else d2).append(float(m.group(2)))
            continue
        m = re.search(r"Timing for Writing (\S+) for domain\s+(\d+):\s+([0-9.]+) elapsed", ln)
        if m:
            fn, dom, s = m.group(1), int(m.group(2)), float(m.group(3))
            if fn == "restart":
                rst.append(s)
            elif dom == 1:
                w1.append(s)
            else:
                w2.append(s)
            continue
        m = re.search(r"SUCCESS COMPLETE SIMULATION,\s*(\d+)\s+steps,\s*([0-9.]+)\s+wall seconds", ln)
        if m:
            total_steps = int(m.group(1))
            total_wall = float(m.group(2))
            continue
        if "[sf-graph-stats]" in ln:
            graph_stats = ln.split("[sf-graph-stats]", 1)[1].strip()

    def stat(xs):
        if not xs:
            return {"n": 0, "sum_s": 0.0, "step1_s": 0.0, "med_ms": 0.0, "mean_ms": 0.0, "p95_ms": 0.0}
        core = xs[4:] if len(xs) > 20 else (xs[2:] if len(xs) > 8 else xs)
        s = sorted(core)
        return {
            "n": len(xs),
            "sum_s": round(sum(xs), 3),
            "step1_s": round(xs[0], 3),
            "med_ms": round(s[len(s) // 2] * 1000.0, 2),
            "mean_ms": round(sum(core) / len(core) * 1000.0, 2),
            "p95_ms": round(s[min(len(s) - 1, int(len(s) * 0.95))] * 1000.0, 2),
        }

    return {
        "total_steps": total_steps,
        "total_wall_s": round(total_wall, 3) if total_wall is not None else None,
        "d01": stat(d1),
        "d02": stat(d2),
        "io_d01_s": round(sum(w1), 3),
        "io_d02_s": round(sum(w2), 3),
        "io_restart_s": round(sum(rst), 3),
        "untimed_s": round(
            (total_wall - sum(d1) - sum(d2) - sum(w1) - sum(w2) - sum(rst)), 3
        ) if total_wall is not None else None,
        "graph_stats": graph_stats,
    }


def extract_last_frame(run_dir: Path) -> dict[str, np.ndarray]:
    out = {}
    for dom in ("d01", "d02"):
        fs = sorted(fp for fp in run_dir.rglob(f"wrfout_{dom}_*") if fp.is_file() and fp.suffix == "" and fp.parent.name != "ready")
        if not fs:
            continue
        with netCDF4.Dataset(fs[-1]) as nc:
            for v in DIFF_VARS:
                if v in nc.variables:
                    arr = np.asarray(nc.variables[v][0], dtype=np.float32)
                    if arr.ndim == 2:
                        out[f"{dom}_{v}"] = arr
            out[f"{dom}_file"] = np.array(fs[-1].name)
    return out


def diff_against_ref(cur: dict[str, np.ndarray], ref_path: Path) -> dict:
    if not ref_path.exists():
        return {"note": "reference missing"}
    ref = np.load(ref_path, allow_pickle=False)
    res = {}
    for dom in ("d01", "d02"):
        dres = {}
        cf = str(cur.get(f"{dom}_file", ""))
        rf = str(ref[f"{dom}_file"]) if f"{dom}_file" in ref else ""
        if cf and rf and cf != rf:
            dres["_file_mismatch"] = [cf, rf]
        for v in DIFF_VARS:
            k = f"{dom}_{v}"
            if k not in cur or k not in ref:
                continue
            a, b = cur[k].astype(np.float64), ref[k].astype(np.float64)
            if a.shape != b.shape:
                dres[v] = {"shape_mismatch": [list(a.shape), list(b.shape)]}
                continue
            diff = a - b
            ad = np.abs(diff)
            dres[v] = {
                "rmse": round(float(np.sqrt(np.mean(diff * diff))), 6),
                "bias": round(float(np.mean(diff)), 6),
                "p99_abs": round(float(np.percentile(ad, 99)), 6),
                "max_abs": round(float(np.max(ad)), 6),
                "bit_exact": bool(np.array_equal(cur[k], ref[k])),
            }
        res[dom] = dres
    return res


def patch_toml(
    txt: str,
    *,
    run_seconds: float | None = None,
    restart_s: float = 0.0,
    d01_hist_s: float = 3600.0,
    d02_hist_s: float = 3600.0,
    bldt_min: float | None = None,
    time_step: int | None = None,
    time_step_sound: int | None = None,
    d02_ratio: int | None = None,
    nwp_diagnostics: int | None = None,
    mp_physics: int | None = None,
    diff_opt: int | None = None,
    sca_adv_order: int | None = None,
    adaptive: bool = False,
    max_time_step: int | None = None,
) -> str:
    if run_seconds is not None:
        txt = re.sub(r"^run_seconds\s*=.*$", f"run_seconds = {float(run_seconds)}", txt, flags=re.M)
    txt = re.sub(r"^restart_interval_s\s*=.*$", f"restart_interval_s = {float(restart_s)}", txt, flags=re.M)
    h_vals = iter([f"{float(d01_hist_s)}", f"{float(d02_hist_s)}"])
    txt = re.sub(r"^history_interval_s\s*=.*$", lambda _: f"history_interval_s = {next(h_vals)}", txt, flags=re.M)
    if bldt_min is not None:
        txt = re.sub(r"^bldt\s*=.*$", f"bldt = {float(bldt_min)}", txt, flags=re.M)
    if time_step is not None:
        txt = re.sub(r"^time_step\s*=.*$", f"time_step = {int(time_step)}", txt, flags=re.M)
    if time_step_sound is not None:
        txt = re.sub(r"^time_step_sound\s*=.*$", f"time_step_sound = {int(time_step_sound)}", txt, flags=re.M)
    if d02_ratio is not None:
        # Only replace the 2nd parent_time_step_ratio (d02)
        seen = [0]
        def _rep_ratio(m):
            seen[0] += 1
            return f"parent_time_step_ratio = {int(d02_ratio)}" if seen[0] == 2 else m.group(0)
        txt = re.sub(r"^parent_time_step_ratio\s*=.*$", _rep_ratio, txt, flags=re.M)
    if nwp_diagnostics is not None:
        txt = re.sub(r"^nwp_diagnostics\s*=.*$", f"nwp_diagnostics = {int(nwp_diagnostics)}", txt, flags=re.M)
        if int(nwp_diagnostics) == 0:
            txt = re.sub(r"^uh_layers\s*=.*$", "uh_layers = 0", txt, flags=re.M)
    if mp_physics is not None:
        txt = re.sub(r"^mp_physics\s*=.*$", f"mp_physics = {int(mp_physics)}", txt, flags=re.M)
    if diff_opt is not None:
        if re.search(r"^diff_opt\s*=", txt, flags=re.M):
            txt = re.sub(r"^diff_opt\s*=.*$", f"diff_opt = {int(diff_opt)}", txt, flags=re.M)
        else:
            txt = txt.replace("[shared]\n", f"[shared]\ndiff_opt = {int(diff_opt)}\n", 1)
    if sca_adv_order is not None:
        txt = re.sub(r"^h_sca_adv_order\s*=.*$", f"h_sca_adv_order = {int(sca_adv_order)}", txt, flags=re.M)
        txt = re.sub(r"^v_sca_adv_order\s*=.*$", f"v_sca_adv_order = {int(sca_adv_order)}", txt, flags=re.M)
    if adaptive and "use_adaptive_time_step" not in txt:
        txt = txt.replace("[shared]\n", "[shared]\nuse_adaptive_time_step = true\nadaptive_nest_lattice = true\n", 1)
    if max_time_step is not None and "use_adaptive_time_step = true" in txt:
        txt = re.sub(r"^max_time_step\s*=.*\n", "", txt, flags=re.M)
        txt = txt.replace("use_adaptive_time_step = true", f"use_adaptive_time_step = true\nmax_time_step = {int(max_time_step)}", 1)
    return txt


def run_variant(
    tag: str,
    *,
    category: str,
    base_toml: Path | None,
    prepared_root: Path | None,
    cycle: str,
    run_seconds: float,
    profile: str,
    extra_env: dict[str, str],
    restart_s: float = 0.0,
    d01_hist_s: float | None = None,
    d02_hist_s: float | None = None,
    bldt_min: float | None = None,
    time_step: int | None = None,
    time_step_sound: int | None = None,
    d02_ratio: int | None = None,
    nwp_diagnostics: int | None = None,
    mp_physics: int | None = None,
    diff_opt: int | None = None,
    sca_adv_order: int | None = None,
    adaptive: bool = False,
    max_time_step: int | None = None,
    progress_format: str = "text",
    data_dir: Path | None = None,
    ref_npz: Path = Path("/content/ref_1h.npz"),
    save_as_ref: bool = False,
    step_timing: int = 0,
    work_root: Path = Path("/content/bench_runs"),
    keep_wrfout: bool = False,
) -> dict:
    wdir = work_root / tag
    if wdir.exists():
        shutil.rmtree(wdir)
    wdir.mkdir(parents=True)
    toml = wdir / f"sf_{tag}.toml"

    d1h = float(run_seconds if d01_hist_s is None else d01_hist_s)
    d2h = float(run_seconds if d02_hist_s is None else d02_hist_s)

    env = os.environ.copy()
    env["PATH"] = f"{WOOF_ENV}/bin:" + env["PATH"]
    ncpu = str(os.cpu_count() or 2)
    for k in ("PYTHON_CPU_COUNT", "OMP_NUM_THREADS", "RAYON_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS"):
        env[k] = ncpu
    env["WOOF_VERIFY_VISUALS"] = "0"
    env["SF_GRAPH_STATS"] = "1"
    env["SF_ALLOW_SIM_OVERRIDE"] = "1"
    if step_timing > 0:
        env["WOOF_STEP_TIMING"] = str(step_timing)
        env["WOOF_STEP_TIMING_TABLE"] = "0"
    else:
        env.pop("WOOF_STEP_TIMING", None)
    # Clear any inherited SF_PATCH_* before applying spec env
    for k in list(env):
        if k.startswith(("SF_PATCH_", "SF_D01_", "SF_D02_")) or k in (
            "GPUWM_FWD_SPEED", "GPUWM_SMAG_W_STRESS_CACHE",
            "WOOF_REGIONAL_DYCORE_FAST", "WOOF_REGIONAL_PHY_PREP_REUSE",
            "WOOF_REGIONAL_YSU_REUSE", "WOOF_REGIONAL_FAST_LIBM",
            "GPUWM_HISTORY_COMPRESSION", "GPUWM_HISTORY_PRESET",
        ):
            env.pop(k, None)
    env.update(extra_env)

    if prepared_root is not None and prepared_root.exists() and base_toml is not None and base_toml.exists():
        txt = base_toml.read_text()
        txt = patch_toml(
            txt, run_seconds=run_seconds, restart_s=restart_s,
            d01_hist_s=d1h, d02_hist_s=d2h, bldt_min=bldt_min,
            time_step=time_step, time_step_sound=time_step_sound,
            d02_ratio=d02_ratio, nwp_diagnostics=nwp_diagnostics,
            mp_physics=mp_physics, diff_opt=diff_opt, sca_adv_order=sca_adv_order,
            adaptive=adaptive, max_time_step=max_time_step,
        )
        toml.write_text(txt)
        out_dir = wdir / "sim"
        gcmd = [
            WOOF_BIN, "sim", str(prepared_root),
            "--experiment-config", str(toml),
            "--outdir", str(out_dir),
            "--run-stamp", "off",
            "--no-verify-visuals",
            "--progress-format", progress_format,
        ]
        # Note: mp_physics override is applied in TOML via SF_ALLOW_SIM_OVERRIDE=1
        # (keeping rte-rrtmgp radiation instead of a restricted shipped profile).
    else:
        hours = max(1, int(round(run_seconds / 3600.0)))
        cmd_dom = [
            WOOF_BIN, "domain", "--polygon", str(POLY), "--buffer-km", "50,0",
            "--root-dx", "1", "--chain", "3", "--source", "hrrr",
            "--cycle", cycle, "--hours", str(hours), "--card", "24gb",
            "--physics-profile", profile,
            "--clock", ("adaptive" if adaptive else "fixed"),
            "--out", str(toml), "--name", f"sf-{tag}",
        ]
        if mp_physics == 6:
            cmd_dom += ["--physics-choices", '{"microphysics":"wsm6"}']
        subprocess.run(cmd_dom, env=env, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
        txt = patch_toml(
            toml.read_text(), run_seconds=run_seconds, restart_s=restart_s,
            d01_hist_s=d1h, d02_hist_s=d2h, bldt_min=bldt_min,
            time_step=time_step, time_step_sound=time_step_sound,
            d02_ratio=d02_ratio, nwp_diagnostics=nwp_diagnostics,
            adaptive=adaptive, max_time_step=max_time_step,
        )
        toml.write_text(txt)
        out_dir = wdir / f"sf_{tag}-go"
        gcmd = [WOOF_BIN, "go", str(toml), "--products", "none", "--transport", "s3"]
        if data_dir and data_dir.exists():
            gcmd += ["--data-dir", str(data_dir)]

    run_log = wdir / "run.log"
    t0 = time.time()
    with run_log.open("w") as lf:
        pg = subprocess.run(gcmd, env=env, stdout=lf, stderr=subprocess.STDOUT)
    wall_cli = time.time() - t0

    if pg.returncode != 0:
        tail = run_log.read_text(errors="replace")[-1400:]
        return {"tag": tag, "category": category, "ok": False, "rc": pg.returncode, "wall_cli_s": round(wall_cli, 2), "tail": tail}

    # Find launch/stdout log & wrfout dir
    rdir = out_dir
    if (wdir / f"sf_{tag}-go").exists():
        runs = sorted((wdir / f"sf_{tag}-go").glob("run-*"))
        if runs:
            rdir = runs[-1]
    lstats = {}
    for cand in (rdir / "launch.log", rdir / "worker-01.stdout.log", run_log):
        if cand.exists() and "Timing for main:" in cand.read_text(errors="replace"):
            lstats = parse_launch_log(cand)
            break
    if not lstats:
        lstats = parse_launch_log(run_log)
    # Grab [sf-graph-stats] from run_log if not in launch.log
    if not lstats.get("graph_stats"):
        for ln in run_log.read_text(errors="replace").splitlines():
            if "[sf-graph-stats]" in ln:
                lstats["graph_stats"] = ln.split("[sf-graph-stats]", 1)[1].strip()
                break

    step_tbl = None
    for rp in rdir.rglob("report.json"):
        try:
            rd = json.loads(rp.read_text())
            if "step_timing" in rd:
                step_tbl = rd["step_timing"]
                break
        except Exception:
            pass

    cur = extract_last_frame(rdir)
    if save_as_ref:
        np.savez_compressed(ref_npz, **cur)
        diffs = {"note": "saved as reference"}
    else:
        diffs = diff_against_ref(cur, ref_npz)

    res = {
        "tag": tag,
        "category": category,
        "ok": True,
        "cycle": cycle,
        "run_seconds": run_seconds,
        "extra_env": extra_env,
        "restart_s": restart_s,
        "d02_hist_s": d2h,
        "bldt_min": bldt_min,
        "time_step": time_step,
        "time_step_sound": time_step_sound,
        "d02_ratio": d02_ratio,
        "nwp_diagnostics": nwp_diagnostics,
        "mp_physics": mp_physics,
        "adaptive": adaptive,
        "wall_cli_s": round(wall_cli, 2),
        "launch": lstats,
        "step_timing": step_tbl,
        "diffs": diffs,
    }
    if not keep_wrfout:
        for wf in rdir.rglob("wrfout_*"):
            wf.unlink(missing_ok=True)
        for rf in rdir.rglob("gpuwmrst_*"):
            rf.unlink(missing_ok=True)
    return res


def build_specs() -> dict[str, dict]:
    io_env = {"GPUWM_HISTORY_COMPRESSION": "none", "GPUWM_HISTORY_PRESET": "minimal"}
    fwd_env = {"GPUWM_FWD_SPEED": "1", **io_env}
    t1_env = {**fwd_env, "SF_PATCH_ALL": "1"}
    t2_smag = {**t1_env, "GPUWM_SMAG_W_STRESS_CACHE": "1", "SF_PATCH_SMAG_FAST": "1", "SF_PATCH_DIFF6_FAST": "1"}
    t2_env = {**t2_smag, "SF_PATCH_THOMPSON_FAST": "1", "SF_PATCH_NWP_HAIL_FP32": "1"}
    w2_env = {**t2_env, "SF_PATCH_FAST_DIV": "1", "SF_PATCH_PD_FAST": "1", "SF_PATCH_ACOUSTIC_JOIN": "1"}
    w2_ac = {**w2_env, "SF_PATCH_ACOUSTIC_FAST_DIV": "1"}
    t2_fma = {**t2_env, "SF_PATCH_FMA_RN": "1"}
    g_d02 = {**w2_env, "SF_PATCH_GRAPH_D02": "1", "SF_PATCH_GRAPH_FORCE": "1"}
    g_both = {**w2_env, "SF_PATCH_GRAPH": "1"}
    g_both_fma = {**w2_ac, "SF_PATCH_FMA_RN": "1", "SF_PATCH_GRAPH": "1"}
    e_fast = {**w2_env, "SF_PATCH_FMA_RN": "1"}

    return {
        "o0_clean": dict(category="baseline", extra_env={}, restart_s=3600, d01_hist_s=3600, d02_hist_s=900, save_as_ref=True),
        "o0_prof": dict(category="baseline", extra_env={}, restart_s=0, step_timing=25),
        "o1": dict(category="exact-builtin", extra_env={
            "WOOF_REGIONAL_DYCORE_FAST": "1", "WOOF_REGIONAL_PHY_PREP_REUSE": "1",
            "WOOF_REGIONAL_YSU_REUSE": "1", **io_env}, restart_s=0),
        "o2_cold": dict(category="near-exact-builtin", extra_env=fwd_env, restart_s=0),
        "o2_warm": dict(category="near-exact-builtin", extra_env=fwd_env, restart_s=0),
        "o2_smagw": dict(category="near-exact-builtin", extra_env={**fwd_env, "GPUWM_SMAG_W_STRESS_CACHE": "1"}, restart_s=0),
        "o2_prof": dict(category="near-exact-builtin", extra_env=fwd_env, restart_s=0, step_timing=25),
        "t1_drain": dict(category="exact-patch", extra_env={**fwd_env, "SF_PATCH_DRAIN": "1"}, restart_s=0),
        "t1_all": dict(category="exact-patch", extra_env=t1_env, restart_s=0),
        "t2_smag": dict(category="near-exact-patch", extra_env=t2_smag, restart_s=0),
        "t2_kernels": dict(category="near-exact-patch", extra_env=t2_env, restart_s=0),
        "t2_kernels_prof": dict(category="near-exact-patch", extra_env=t2_env, restart_s=0, step_timing=25),
        "w2_fastdiv": dict(category="near-exact-wave2", extra_env=w2_env, restart_s=0),
        "w2_fastdiv_warm": dict(category="near-exact-wave2", extra_env=w2_env, restart_s=0),
        "w2_fastdiv_prof": dict(category="near-exact-wave2", extra_env=w2_env, restart_s=0, step_timing=25),
        "w2_ac_fastdiv": dict(category="near-exact-wave2", extra_env=w2_ac, restart_s=0),
        "w2_ac_warm": dict(category="near-exact-wave2", extra_env=w2_ac, restart_s=0),
        "t2_fma": dict(category="near-exact-patch", extra_env=t2_fma, restart_s=0),
        "t3_graph_d02": dict(category="near-exact-graph", extra_env=g_d02, restart_s=0),
        "t3_graph_both": dict(category="near-exact-graph", extra_env=g_both, restart_s=0),
        "t3_graph_fma": dict(category="near-exact-graph", extra_env=g_both_fma, restart_s=0),
        "t3_graph_dt8": dict(category="approx-dt-graph", extra_env=g_both, restart_s=0, bldt_min=0.25, time_step=8, time_step_sound=6),
        "t3_graph_turbo": dict(category="tradeoff-turbo-graph", extra_env={**g_both, "SF_D02_DIFF_EVERY": "3", "SF_D02_MP_EVERY": "3"}, restart_s=0, bldt_min=0.5, time_step=10, time_step_sound=6, sca_adv_order=3, nwp_diagnostics=0),
        "t3_bldt025": dict(category="approx-cadence", extra_env=e_fast, restart_s=0, bldt_min=0.25),
        "t3_bldt05": dict(category="approx-cadence", extra_env=e_fast, restart_s=0, bldt_min=0.5),
        "t3_dt6": dict(category="approx-dt", extra_env=e_fast, restart_s=0, bldt_min=0.25, time_step=6, time_step_sound=4),
        "t3_dt8_b0": dict(category="approx-dt", extra_env=e_fast, restart_s=0, bldt_min=0.0, time_step=8, time_step_sound=6),
        "t3_dt8": dict(category="approx-dt", extra_env=e_fast, restart_s=0, bldt_min=0.25, time_step=8, time_step_sound=6),
        "t3_dt8_b05": dict(category="approx-dt", extra_env=e_fast, restart_s=0, bldt_min=0.5, time_step=8, time_step_sound=6),
        "t3_dt8_b0_diff3": dict(category="approx-dt-diff", extra_env={**e_fast, "SF_D02_DIFF_EVERY": "3"}, restart_s=0, bldt_min=0.0, time_step=8, time_step_sound=6),
        "t3_dt9": dict(category="approx-dt", extra_env=e_fast, restart_s=0, bldt_min=0.5, time_step=9, time_step_sound=6),
        "t3_dt10_b0": dict(category="tradeoff-dt", extra_env=e_fast, restart_s=0, bldt_min=0.0, time_step=10, time_step_sound=6),
        "t3_dt10_b0_diff3": dict(category="tradeoff-dt-diff", extra_env={**e_fast, "SF_D02_DIFF_EVERY": "3"}, restart_s=0, bldt_min=0.0, time_step=10, time_step_sound=6),
        "t3_dt10_b0_both": dict(category="tradeoff-dt-diff", extra_env={**e_fast, "SF_D01_DIFF_EVERY": "3", "SF_D02_DIFF_EVERY": "3"}, restart_s=0, bldt_min=0.0, time_step=10, time_step_sound=6),
        "t4_day1_half": dict(category="tradeoff-day1-nest", extra_env={**e_fast, "SF_D02_DIFF_EVERY": "3", "SF_D02_END_SECONDS": "5400"}, restart_s=0, bldt_min=0.0, time_step=10, time_step_sound=6),
        "t3_dt10": dict(category="tradeoff-dt", extra_env=e_fast, restart_s=0, bldt_min=0.5, time_step=10, time_step_sound=6),
        "t3_dt12": dict(category="tradeoff-dt", extra_env=e_fast, restart_s=0, bldt_min=0.5, time_step=12, time_step_sound=8),
        "t3_dt6_r2": dict(category="tradeoff-dt", extra_env=e_fast, restart_s=0, bldt_min=0.5, time_step=6, time_step_sound=6, d02_ratio=2),
        "t3_adaptive": dict(category="approx-adaptive", extra_env=e_fast, restart_s=0, bldt_min=0.25, adaptive=True),
        "t4_adv3": dict(category="approx-adv3", extra_env=e_fast, restart_s=0, bldt_min=0.25, time_step=8, time_step_sound=6, sca_adv_order=3),
        "t4_mp3": dict(category="tradeoff-mp-cadence", extra_env={**e_fast, "SF_D02_MP_EVERY": "3"}, restart_s=0, bldt_min=0.5, time_step=8, time_step_sound=6),
        "t4_diff3": dict(category="tradeoff-diff-cadence", extra_env={**e_fast, "SF_D02_DIFF_EVERY": "3"}, restart_s=0, bldt_min=0.5, time_step=8, time_step_sound=6),
        "t4_diffopt1": dict(category="tradeoff-diffopt1", extra_env=e_fast, restart_s=0, bldt_min=0.5, time_step=8, time_step_sound=6, diff_opt=1),
        "t4_nwp0": dict(category="tradeoff-nwp0", extra_env=e_fast, restart_s=0, bldt_min=0.5, time_step=8, time_step_sound=6, nwp_diagnostics=0),
        "t4_max": dict(category="tradeoff-max", extra_env={**e_fast, "SF_D02_MP_EVERY": "3"}, restart_s=0, bldt_min=0.5, time_step=10, time_step_sound=6, nwp_diagnostics=0),
        "t4_turbo_20x": dict(category="tradeoff-turbo", extra_env={**e_fast, "SF_D02_DIFF_EVERY": "3", "SF_D02_MP_EVERY": "3"}, restart_s=0, bldt_min=0.5, time_step=10, time_step_sound=6, sca_adv_order=3, nwp_diagnostics=0),
        "t4_turbo_both": dict(category="tradeoff-turbo", extra_env={**e_fast, "SF_D01_DIFF_EVERY": "3", "SF_D02_DIFF_EVERY": "3", "SF_D02_MP_EVERY": "3"}, restart_s=0, bldt_min=0.5, time_step=10, time_step_sound=6, sca_adv_order=3, nwp_diagnostics=0),
        "t4_turbo_diff1": dict(category="tradeoff-turbo", extra_env={**e_fast, "SF_D02_MP_EVERY": "3"}, restart_s=0, bldt_min=0.5, time_step=10, time_step_sound=6, diff_opt=1, sca_adv_order=3, nwp_diagnostics=0),
        "t4_turbo_dt12": dict(category="tradeoff-turbo", extra_env={**e_fast, "SF_D02_DIFF_EVERY": "3", "SF_D02_MP_EVERY": "3"}, restart_s=0, bldt_min=0.5, time_step=12, time_step_sound=8, sca_adv_order=3, nwp_diagnostics=0),
        "t4_wsm6_dt8": dict(category="tradeoff-wsm6", extra_env=e_fast, restart_s=0, bldt_min=0.5, time_step=8, time_step_sound=6, mp_physics=6),
        "t4_wsm6_turbo": dict(category="tradeoff-wsm6", extra_env={**e_fast, "SF_D02_DIFF_EVERY": "3"}, restart_s=0, bldt_min=0.5, time_step=10, time_step_sound=6, sca_adv_order=3, mp_physics=6, nwp_diagnostics=0),
        "t4_wsm6_diff1": dict(category="tradeoff-wsm6", extra_env=e_fast, restart_s=0, bldt_min=0.5, time_step=10, time_step_sound=6, diff_opt=1, sca_adv_order=3, mp_physics=6, nwp_diagnostics=0),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cycle", default="2026-12-06T00")
    ap.add_argument("--run-seconds", type=float, default=1800.0)
    ap.add_argument("--base-toml", type=Path, default=None)
    ap.add_argument("--prepared-root", type=Path, default=None)
    ap.add_argument("--data-dir", type=Path, default=None)
    ap.add_argument("--ref-npz", type=Path, default=Path("/content/ref_bench.npz"))
    ap.add_argument("--suite", default="o0_clean,o1,o2_cold,o2_warm,t1_drain,t1_all,t2_kernels,t3_graph_d02,t3_graph_both,t3_bldt025,t3_dt8,t3_dt10,t4_max")
    ap.add_argument("--out-json", type=Path, default=Path("/content/bench_ladder.json"))
    ap.add_argument("--keep-wrfout", action="store_true")
    args = ap.parse_args()

    if not POLY.exists():
        POLY.write_text(
            '{"type":"Feature","properties":{"name":"santa-fe-333m-nest"},'
            '"geometry":{"type":"Polygon","coordinates":[[[-106.14,35.48],[-105.64,35.48],[-105.64,35.95],[-106.14,35.95],[-106.14,35.48]]]}}\n'
        )

    specs = build_specs()
    results = []
    if args.out_json.exists():
        try:
            results = json.loads(args.out_json.read_text())
        except Exception:
            results = []

    base_wall = None
    for prev in results:
        if prev.get("tag") == "o0_clean" and prev.get("ok"):
            base_wall = prev["launch"].get("total_wall_s") or prev.get("wall_cli_s")

    for name in [x.strip() for x in args.suite.split(",") if x.strip()]:
        if name not in specs:
            print(f"Unknown spec: {name}", file=sys.stderr)
            continue
        print(f"\n=== [{time.strftime('%H:%M:%S', time.gmtime())}] Running {name} ({args.run_seconds:.0f}s, {args.cycle}) ===", flush=True)
        r = run_variant(
            name,
            base_toml=args.base_toml,
            prepared_root=args.prepared_root,
            cycle=args.cycle,
            run_seconds=args.run_seconds,
            profile=PROF_B,
            data_dir=args.data_dir,
            ref_npz=args.ref_npz,
            keep_wrfout=args.keep_wrfout,
            **specs[name],
        )
        # Replace previous entry with same tag if rerunning
        results = [x for x in results if x.get("tag") != name]
        results.append(r)
        args.out_json.write_text(json.dumps(results, indent=2) + "\n")
        if r["ok"]:
            l = r["launch"]
            tw = l.get("total_wall_s") or r["wall_cli_s"]
            if name == "o0_clean" and tw:
                base_wall = tw
            sp = f"{base_wall / tw:.2f}x" if (base_wall and tw) else "?"
            t2 = r["diffs"].get("d02", {}).get("T2", {}) if isinstance(r["diffs"], dict) else {}
            u10 = r["diffs"].get("d02", {}).get("U10", {}) if isinstance(r["diffs"], dict) else {}
            rn = r["diffs"].get("d02", {}).get("RAINNC", {}) if isinstance(r["diffs"], dict) else {}
            print(
                f"  OK {name:16s} | sim={tw:6.2f}s (cli={r['wall_cli_s']:6.2f}s) | {sp:>6s} | "
                f"d01={l['d01']['med_ms']:5.1f}ms d02={l['d02']['med_ms']:5.1f}ms | "
                f"d02 T2 rmse={t2.get('rmse', '-')} max={t2.get('max_abs', '-')} | "
                f"U10 rmse={u10.get('rmse', '-')} | RAIN max={rn.get('max_abs', '-')}",
                flush=True,
            )
            if l.get("graph_stats"):
                print(f"     graph: {l['graph_stats']}", flush=True)
        else:
            print(f"  FAIL {name}: rc={r.get('rc')} tail:\n{r.get('tail', '')[-500:]}", flush=True)


if __name__ == "__main__":
    main()
