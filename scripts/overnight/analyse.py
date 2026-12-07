"""Morning analysis of the overnight WOOF-ArWen 1.2.2 physics tests (scripts/overnight/ANALYSIS_BRIEF.md).

    /home/christopherren/sw_rain_2026/.venv/bin/python -I scripts/overnight/analyse.py [--round N] [--only a,b,...]
        [--strict] [--madis-raw DIR]

Case: Santa Fe 1 km + 333 m nest, HRRR 00Z 6 Dec 2026 (5 pm MST Sat 5 Dec), 15 h. Every number is computed here from
the run folders at render time and written to figures/overnight/numbers.json; docs/OVERNIGHT_RESULTS.md quotes them.

  numbers   run health, blockiness, decoupling, named points, city and land, stations, crash -> numbers.json
  a_t2      7 am T2 small multiples, one per finished test (native 333 m cells)
  b_diff    7 am T2 difference against the reference, per finished test
  c_block   blockiness through the night (7 pm to 8 am), one line per finished test
  d_obs     station errors (bias, mean absolute error) per test and HRRR 3 km, 7 pm to 8 am
  e_points  T2 at the named places through the night
  f_land    land-class change and 7 am T2 change for standard (30") and NLCD land
  g_crash   the RUC failure on the 333 m grid: failing cells and their start state

--madis-raw DIR extracts the MADIS public mesonet files (hourly netCDF .gz, downloaded separately into their own
folder) to figures/overnight/obs/madis_d02.csv; only records inside the 333 m box are kept.

Helpers for the maps (grid fit, hillshade, places, keys, scale bar, north arrow, save with text gate) are imported from
scripts/nest_stills/make_stills.py, not copied. Its own data (pilot/nest_b) is bit-identical to t1 (checked here).
"""
from __future__ import annotations

import argparse
import csv
import gzip
import json
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "nest_stills"))
import make_stills as ms  # noqa: E402  (hero-map helpers; imports figstyle, make_maps, plot_domain, common)

fs, mm = ms.fs, ms.mm
import matplotlib  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.colors import LinearSegmentedColormap, to_rgb  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.patches import Rectangle  # noqa: E402
from scipy.ndimage import uniform_filter  # noqa: E402

RUNS = ROOT / "pilot" / "overnight"
OUT = ROOT / "figures" / "overnight"
OBS_DIR = OUT / "obs"
PP_OBS = ROOT / "figures" / "nest_stills" / "postproc" / "obs"     # KSAF, SNOTEL, RAWS (make_postproc --fetch-obs)
NEST_B = ROOT / "pilot" / "nest_b"
HRRR = ROOT / "data" / "hrrr" / "hrrr_2026120600_sfc.npz"
INK, INK2, INK3 = ms.INK, ms.INK2, ms.INK3
DIVMAP = LinearSegmentedColormap.from_list("diverging_zero", list(mm.DIVERGING))
LAPSE = 6.5e-3          # K/m, WOOF's scoreboard height adjustment
CAP_M = 500.0           # m, WOOF's scoreboard drops stations whose model ground is further off than this
MTN_M = 2500.0          # m, "mountain" cells (brief)
FLAT_DZ = 50.0          # m, neighbour pairs closer in height than this count as flat (as make_postproc)
CALM, WINDY = 1.0, 3.0  # m/s, 10 m speed classes for the decoupling diagnostics
RCP = 287.0 / 1004.5    # R/cp as WRF
NIGHT_UTC = list(range(2, 16))      # 02..15 UTC = 7 pm to 8 am MST
SEVEN_AM = datetime(2026, 12, 6, 14)

TESTS = [
    dict(tag="t1-bref", short="Reference", change="none: physics B (Thompson mp8, YSU, MM5 surface layer, Noah, RTE-RRTMGP), 100 m CGLC land"),
    dict(tag="t2-bmynn", short="MYNN", change="MYNN boundary layer + MYNN surface layer"),
    dict(tag="t3-bmyj", short="MYJ", change="MYJ boundary layer + Eta surface layer"),
    dict(tag="t4-hrrrstd", short="HRRR suite, standard land", change="HRRR suite (mp28, MYNN-GSD, RUC, RRTMG) + standard 30\" land cover/soil"),
    dict(tag="t5-crash", short="HRRR suite, 100 m land", change="HRRR suite + 100 m land, 3 h, every checkpoint"),
    dict(tag="t6-bstd", short="Standard land", change="B + standard 30\" land cover and soil"),
    dict(tag="t8-bnlcd", short="NLCD land", change="B + Annual NLCD 30 m land cover"),
]
FINISHED = ["t1-bref", "t2-bmynn", "t3-bmyj", "t6-bstd", "t8-bnlcd"]
CRASHED = ["t4-hrrrstd", "t5-crash"]
SHORT = {t["tag"]: t["short"] for t in TESTS}
SHORT["hrrr"] = "HRRR 3 km"


def colour(tag):
    """Finished tests: well-separated viridis samples, the reference in ink; HRRR 3 km in neutral grey."""
    if tag == "hrrr":
        return "#8a877f"
    if tag == "t1-bref":
        return INK
    others = [t for t in FINISHED if t != "t1-bref"]
    return matplotlib.colors.to_hex(fs.cat(others.index(tag), len(others)))


def k_f(t):
    return np.asarray(t, float) * 9 / 5 - 459.67


def mst(t, day=False):
    return ms.mst(t, day)


# ---------------------------------------------------------------------------------------------- load
def load_runs():
    runs = {}
    for t in TESTS:
        tag = t["tag"]
        r = {}
        for d in ("d01", "d02"):
            s = np.load(RUNS / tag / f"{tag}_{d}_sfc.npz")
            r[d] = dict(sfc={k: s[k] for k in s.files}, low=dict(np.load(RUNS / tag / f"{tag}_{d}_low.npz")),
                        st=dict(np.load(RUNS / tag / f"{tag}_{d}_static.npz")))
            r[d]["t"] = [ms.utc(f) for f in r[d]["sfc"]["files"]]
            assert all(str(f).startswith(f"wrfout_{d}_") for f in r[d]["sfc"]["files"])
        r["extract"] = json.loads((RUNS / tag / f"{tag}_extract.json").read_text())
        runs[tag] = r
    g = runs["t1-bref"]["d02"]["st"]
    for tag, r in runs.items():                                  # one geometry for every test
        assert np.array_equal(r["d02"]["st"]["XLAT"], g["XLAT"]) and np.array_equal(r["d02"]["st"]["XLONG"], g["XLONG"])
    assert np.array_equal(g["XLAT"], ms.D2["XLAT"][0]) and np.array_equal(g["XLONG"], ms.D2["XLONG"][0])
    for tag in FINISHED:
        tt = runs[tag]["d02"]["t"]
        assert len(tt) == 61 and tt[0] == datetime(2026, 12, 6, 0) and tt[-1] == datetime(2026, 12, 6, 15), tag
    return runs


RUNS_DATA = None


def R():
    global RUNS_DATA
    if RUNS_DATA is None:
        RUNS_DATA = load_runs()
    return RUNS_DATA


def frame(tag, when, d="d02"):
    return R()[tag][d]["t"].index(when)


def t2f(tag, when):
    return k_f(R()[tag]["d02"]["sfc"]["T2"][frame(tag, when)])


def speed(tag, when):
    s = R()[tag]["d02"]["sfc"]
    i = frame(tag, when)
    return np.hypot(s["U10"][i].astype(float), s["V10"][i].astype(float))


def hgt(tag="t1-bref"):
    return R()[tag]["d02"]["st"]["HGT"].astype(float)


def night_times():
    return [datetime(2026, 12, 6, h) for h in NIGHT_UTC]


# ---------------------------------------------------------------------------------------------- 1 run health
def _cost_table():
    """Pod cost from the orchestrator log: rate ($/h, at creation) x age at deletion."""
    log = (RUNS / "orchestrator.log").read_text().splitlines()
    rate, tag_of, pods = {}, {}, []
    for ln in log:
        m = re.match(r"(\S+)Z (\S+) created (\S+) (.+?) ([\d.]+) (\S+)$", ln)
        if m:
            rate[m.group(3)] = float(m.group(5))
            tag_of[m.group(3)] = m.group(2)
            pods.append(dict(pod=m.group(3), tag=m.group(2), gpu=m.group(4), rate=float(m.group(5)),
                             created_utc=m.group(1)))
        m = re.match(r"(\S+)Z (\S+) deleted (\S+) age (\d+) s", ln)
        if m:
            for p in pods:
                if p["pod"] == m.group(3):
                    p["age_s"] = int(m.group(4))
                    p["cost"] = round(p["rate"] * int(m.group(4)) / 3600, 3)
    return pods


def _status_pods():
    out = {}
    for f in sorted(RUNS.glob("status*.json")):
        for tag, v in json.loads(f.read_text())["tests"].items():
            out[v["pod"]] = dict(v, tag=tag, file=f.name)
    return out


def health():
    pods = _cost_table()
    status = _status_pods()
    out = {}
    for t in TESTS:
        tag = t["tag"]
        d = RUNS / tag
        run = (d / "run.log").read_text()
        go = (d / "go.log").read_text() if (d / "go.log").exists() else ""
        launch = (d / "launch.log").read_text() if (d / "launch.log").exists() else ""
        gpu = run.splitlines()[1].split(",")[0]
        h = dict(gpu=gpu)
        m = re.search(r"setup done after (\d+) s", run)
        h["setup_s"] = int(m.group(1)) if m else None
        m = re.search(r"go exit (\d+) after (\d+) s; total (\d+) s", run)
        h["go_exit"], h["go_s"], h["total_s"] = (int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else (None,) * 3
        for key, pat in (("start_state_s", r"Build the start state and boundaries: done \(([\d.]+) s\)"),
                         ("child_init_s", r"Initialize child domains: done \(([\d.]+) s\)")):
            m = re.search(pat, go)
            h[key] = float(m.group(1)) if m else None
        m = re.search(r"woof: (SUCCESS COMPLETE|FAIL INCOMPLETE) SIMULATION, (\d+) steps, ([\d.]+) wall seconds", launch)
        h["forecast_status"], h["steps"], h["forecast_wall_s"] = (m.group(1), int(m.group(2)), float(m.group(3))) if m \
            else (None, None, None)
        steps = {1: [], 2: []}
        for mm_ in re.finditer(r"Timing for main: time \S+ on domain\s+(\d):\s+([\d.]+) elapsed seconds\s+step (\d+)", launch):
            if int(mm_.group(3)) > 1:
                steps[int(mm_.group(1))].append(float(mm_.group(2)))
        h["s_per_step"] = {f"d0{k}": round(float(np.median(v)), 4) for k, v in steps.items() if v}
        h["n_step_lines"] = {f"d0{k}": len(v) for k, v in steps.items()}
        ends = re.findall(r"(d0\d) (\S+) woof: domain end, (\d+) steps", launch)
        h["domain_end"] = {e[0]: dict(model_time_utc=e[1], steps=int(e[2])) for e in ends}
        m = re.search(r"prepare: the forecast failed \((.+?)\)", launch)
        h["failure"] = m.group(1) if m else None
        last = [ln for ln in launch.splitlines() if ln.startswith("Timing for main")][-4:]
        h["last_step_lines"] = last
        created = {p["pod"]: p["created_utc"] for p in pods}
        final = max((v for v in status.values() if v["tag"] == tag and v["status"] == "done"),
                    key=lambda v: created[v["pod"]])                   # the latest pod: the run these fields came from
        h["final_pod"] = final["pod"]
        h["pods"] = [dict(pod=p["pod"], gpu=p["gpu"], rate=p["rate"], cost=p.get("cost")) for p in pods if p["tag"] == tag]
        h["final_pod_cost"] = round(sum(p.get("cost", 0) for p in pods if p["pod"] == final["pod"]), 3)
        h["all_attempts_cost"] = round(sum(p.get("cost", 0) for p in pods if p["tag"] == tag), 3)
        out[tag] = h
    out["t7-burban"] = dict(not_run=True, all_attempts_cost=round(sum(p.get("cost", 0) for p in pods
                                                                      if p["tag"] == "t7-burban"), 3),
                            refusals=_t7_refusals())
    out["total_cost"] = round(sum(p.get("cost", 0) for p in pods), 2)
    out["status_json_total"] = round(sum(json.loads(f.read_text())["spend_closed"] for f in RUNS.glob("status*.json")), 3)
    out["n_pods"] = len(pods)
    # t1 must reproduce pilot/nest_b exactly; physics B on L4 (nest_b) vs A40 (t1)
    rep = {}
    for d in ("d01", "d02"):
        nb = np.load(NEST_B / f"nest_b_{d}_sfc.npz")
        s = R()["t1-bref"][d]["sfc"]
        ks = [k for k in nb.files if k in s and k != "files"]
        same = all(np.array_equal(nb[k], s[k]) for k in ks if nb[k].shape == s[k].shape) and \
            all(np.array_equal(nb[k][0], R()["t1-bref"][d]["st"][k]) for k in ("HGT", "LU_INDEX", "ISLTYP")
                if k in nb.files)
        rep[d] = dict(fields_compared=len(ks), bit_identical=bool(same), frames=int(nb["T2"].shape[0]))
    out["t1_vs_nest_b"] = rep
    out["t1_vs_nest_b_gpus"] = ["NVIDIA L4 (Colab, nest_b)", health_gpu("t1-bref")]
    # t5 attempt 1 (A40) vs final (RTX 3090)
    a1 = {}
    for d in ("d01", "d02"):
        for kind in ("sfc", "low", "static"):
            x = np.load(RUNS / "t5-crash" / "attempt1" / f"t5-crash_{d}_{kind}.npz")
            y = np.load(RUNS / "t5-crash" / f"t5-crash_{d}_{kind}.npz")
            a1[f"{d}_{kind}"] = all(np.array_equal(x[k], y[k]) for k in x.files)
    out["t5_A40_vs_3090_bit_identical"] = a1
    a1_launch = (RUNS / "t5-crash" / "attempt1" / "launch.log").read_text()
    m = re.search(r"FAIL INCOMPLETE SIMULATION, (\d+) steps", a1_launch)
    out["t5_attempt1_steps"] = int(m.group(1)) if m else None
    out["t5_replay"] = [ln for ln in (RUNS / "t5-crash" / "resume_health.log").read_text().splitlines() if "health" in ln]
    return out


def health_gpu(tag):
    return (RUNS / tag / "run.log").read_text().splitlines()[1].split(",")[0]


def _t7_refusals():
    out = []
    for a in ("attempt1", "attempt2", "attempt3"):
        txt = ""
        for f in ("run.log", "launch.log"):
            p = RUNS / "t7-burban" / a / f
            if p.exists():
                txt += p.read_text()
        m = re.search(r"(ValueError: native hierarchy namelist is outside the certified raw runtime contract: [^\n]+)", txt) \
            or re.search(r"(WRF stops the model at its first step on any urban cell[^.]+\.)", txt) \
            or re.search(r"(the emitted HRRR namelists do not reproduce the emitted config[^.]+)", txt)
        out.append(dict(attempt=a, message=m.group(1) if m else None))
    return out


# ---------------------------------------------------------------------------------------------- 2 blockiness
MTN = None


def mtn():
    global MTN
    if MTN is None:
        MTN = hgt() > MTN_M
    return MTN


def resid(tag, f):
    h = hgt(tag)
    m = mtn()
    A = np.c_[np.ones(m.sum()), h[m]]
    coef, *_ = np.linalg.lstsq(A, f[m], rcond=None)
    return f - (coef[0] + coef[1] * h), float(coef[1])


def jumps(tag, f):
    h = hgt(tag)
    out = []
    for ax in (0, 1):
        dt = np.abs(np.diff(f, axis=ax))
        dz = np.abs(np.diff(h, axis=ax))
        lo = np.minimum(h[1:, :], h[:-1, :]) if ax == 0 else np.minimum(h[:, 1:], h[:, :-1])
        out.append(dt[(dz < FLAT_DZ) & (lo > MTN_M)])
    return np.concatenate(out)


def block_stats(tag, when):
    f = t2f(tag, when)
    r, lapse = resid(tag, f)
    m = mtn()
    j = jumps(tag, f)
    return dict(sd_f=float(r[m].std()), r_wind=float(np.corrcoef(r[m], speed(tag, when)[m])[0, 1]),
                jump_p95_f=float(np.percentile(j, 95)), jump_max_f=float(j.max()), n_pairs=int(j.size),
                lapse_f_per_km=float(lapse * 1000), n_cells=int(m.sum()))


def blockiness():
    out = {}
    for tag in FINISHED + CRASHED:
        rows = {}
        for w in night_times():
            if w in R()[tag]["d02"]["t"]:
                rows[w.strftime("%H")] = block_stats(tag, w)
        out[tag] = rows
    ref = out["t1-bref"]["14"]
    assert abs(ref["sd_f"] - 3.6) < .06 and abs(ref["r_wind"] - .68) < .01, ref    # the brief's reference numbers
    return out


# ---------------------------------------------------------------------------------------------- 3 decoupling
def t_lowest(tag, when):
    lo = R()[tag]["d02"]["low"]
    i = frame(tag, when)
    return lo["T"][i, 0].astype(float) * (lo["P"][i, 0].astype(float) / 1e5) ** RCP


def decouple_stats(tag, when):
    s = R()[tag]["d02"]["sfc"]
    i = frame(tag, when)
    m = mtn()
    spd = speed(tag, when)
    t2 = s["T2"][i].astype(float)
    d = dict(t2_minus_t1=(t2 - t_lowest(tag, when)) * 1.8, tsk_minus_t2=(s["TSK"][i].astype(float) - t2) * 1.8,
             ust=s["UST"][i].astype(float), hfx=s["HFX"][i].astype(float))
    calm, windy = m & (spd < CALM), m & (spd >= WINDY)
    out = dict(frac_calm=float(calm.sum() / m.sum()), frac_windy=float(windy.sum() / m.sum()),
               n_calm=int(calm.sum()), n_windy=int(windy.sum()))
    for k, v in d.items():
        out[k] = dict(calm=float(v[calm].mean()) if calm.any() else None,
                      windy=float(v[windy].mean()) if windy.any() else None, mountain=float(v[m].mean()))
    lo = R()[tag]["d02"]["low"]
    out["z1_agl_m"] = float(np.median(lo["Z"][i, 0] - hgt(tag)))
    return out


def lowest_block_stats(tag, when):
    """The same three blockiness numbers on the lowest model level's air temperature (about 8 m above ground)."""
    f = k_f(t_lowest(tag, when))
    r, _ = resid(tag, f)
    m = mtn()
    j = jumps(tag, f)
    return dict(sd_f=float(r[m].std()), r_wind=float(np.corrcoef(r[m], speed(tag, when)[m])[0, 1]),
                jump_p95_f=float(np.percentile(j, 95)))


def decoupling():
    out = {}
    for tag in FINISHED:
        per = {w.strftime("%H"): decouple_stats(tag, w) for w in night_times()}
        for h, p in per.items():
            p["lowest_level_blockiness"] = lowest_block_stats(tag, datetime(2026, 12, 6, int(h)))
        night = {}
        for k in ("t2_minus_t1", "tsk_minus_t2", "ust", "hfx"):
            night[k] = {c: float(np.mean([p[k][c] for p in per.values() if p[k][c] is not None]))
                        for c in ("calm", "windy", "mountain")}
        night["frac_calm"] = float(np.mean([p["frac_calm"] for p in per.values()]))
        out[tag] = dict(seven_am=per["14"], night_mean=night, z1_agl_m=per["14"]["z1_agl_m"],
                        per_hour_lowest={h: p["lowest_level_blockiness"] for h, p in per.items()},
                        per_hour={h: {k: p[k] for k in ("t2_minus_t1", "frac_calm")} for h, p in per.items()})
    return out


# ---------------------------------------------------------------------------------------------- 4 named points
POINTS = ["Santa Fe", "Eldorado", "La Cienega", "Tesuque", "Ski Santa Fe", "Lake Peak", "Santa Fe Baldy"]
POINT_NAME = {"Santa Fe": "Santa Fe Plaza", "Ski Santa Fe": "Ski Santa Fe base"}


def sample_pt(field, x, y, grid=None):
    g = grid or ms.G2
    return float(g.sample(field, np.array([x]), np.array([y]), "bilinear")[0])


def points():
    hr = np.load(HRRR)
    out = {}
    for n in POINTS:
        x, y = ms.PLACES[n]["xy"]
        z2 = sample_pt(hgt(), x, y)
        zh = sample_pt(hr["hgt"], x, y, ms.GH)
        d = dict(xy_km=[round(x, 2), round(y, 2)], d02_ground_m=round(z2), hrrr_ground_m=round(zh), series={})
        for tag in FINISHED + CRASHED:
            s = R()[tag]["d02"]
            d["series"][tag] = dict(utc=[t.isoformat() for t in s["t"]],
                                    t_f=[round(sample_pt(k_f(s["sfc"]["T2"][i]), x, y), 2) for i in range(len(s["t"]))])
        d["series"]["hrrr"] = dict(utc=[datetime(2026, 12, 6, h).isoformat() for h in range(16)],
                                   t_f=[round(sample_pt(k_f(hr["t2"][h]), x, y, ms.GH) + LAPSE * 1.8 * (zh - z2), 2)
                                        for h in range(16)])
        seven = {tag: d["series"][tag]["t_f"][d["series"][tag]["utc"].index(SEVEN_AM.isoformat())]
                 for tag in FINISHED + ["hrrr"]}
        d["seven_am_f"] = seven
        out[n] = d
    return out


# ---------------------------------------------------------------------------------------------- 5 city and land
FOREST = {1, 2, 3, 4, 5}
OPEN = {6, 7, 8, 9, 10, 16}
LAND_CATS = ["Became urban", "No longer urban", "Forest ↔ open", "Other class change"]


def land_change(tag):
    a = R()["t1-bref"]["d02"]["st"]["LU_INDEX"].astype(int)
    b = R()[tag]["d02"]["st"]["LU_INDEX"].astype(int)
    cat = np.full(a.shape, -1)
    ch = a != b
    cat[ch] = 3
    fa, fb = np.isin(a, list(FOREST)), np.isin(b, list(FOREST))
    oa, ob = np.isin(a, list(OPEN)), np.isin(b, list(OPEN))
    cat[ch & ((fa & ob) | (oa & fb))] = 2
    cat[ch & (a == 13)] = 1
    cat[ch & (b == 13)] = 0
    return cat


def basin_floor():
    h = hgt()
    tpi = h - uniform_filter(h, 7, mode="nearest")
    gy, gx = np.gradient(h, ms.G2.dx * 1e3)
    slope = np.degrees(np.arctan(np.hypot(gx, gy)))
    return (h < 2300) & (slope < 3) & (tpi < -10)


def city_land():
    out = {}
    a = R()["t1-bref"]["d02"]["st"]
    urb1 = a["LU_INDEX"].astype(int) == 13
    floor = basin_floor()
    t1_7 = t2f("t1-bref", SEVEN_AM)
    t1_n = np.mean([t2f("t1-bref", w) for w in night_times()], axis=0)
    for tag in ("t6-bstd", "t8-bnlcd", "t2-bmynn", "t3-bmyj"):
        b = R()[tag]["d02"]["st"]
        urb = b["LU_INDEX"].astype(int) == 13
        cat = land_change(tag)
        d7 = t2f(tag, SEVEN_AM) - t1_7
        dn = np.mean([t2f(tag, w) for w in night_times()], axis=0) - t1_n
        masks = dict(domain=np.ones_like(urb1), urban_both=urb1 & urb, became_urban=urb & ~urb1,
                     no_longer_urban=urb1 & ~urb, urban_test=urb, urban_ref=urb1, basin_floor=floor,
                     basin_floor_unchanged_class=floor & (cat < 0), mountain=mtn(), class_unchanged=cat < 0,
                     class_changed=cat >= 0)
        out[tag] = dict(
            n_class_changed=int((cat >= 0).sum()), frac_class_changed=float((cat >= 0).mean()),
            n_by_category={c: int((cat == k).sum()) for k, c in enumerate(LAND_CATS)},
            frac_soil_changed=float((b["ISLTYP"] != a["ISLTYP"]).mean()),
            hgt_change_m=dict(mean=float((b["HGT"] - a["HGT"]).mean()), p1=float(np.percentile(b["HGT"] - a["HGT"], 1)),
                              p99=float(np.percentile(b["HGT"] - a["HGT"], 99)),
                              max_abs=float(np.abs(b["HGT"] - a["HGT"]).max())),
            n_urban_ref=int(urb1.sum()), n_urban_test=int(urb.sum()),
            seven_am_change_f={k: dict(mean=float(d7[v].mean()), n=int(v.sum()),
                                       sd=float(d7[v].std())) for k, v in masks.items() if v.any()},
            night_mean_change_f={k: dict(mean=float(dn[v].mean()), n=int(v.sum())) for k, v in masks.items() if v.any()},
            seven_am_abs_p99_f=float(np.percentile(np.abs(d7), 99)))
    d01 = {}
    for tag in ("t6-bstd", "t8-bnlcd"):
        x, y = R()["t1-bref"]["d01"]["st"], R()[tag]["d01"]["st"]
        d01[tag] = dict(frac_class_changed=float((x["LU_INDEX"] != y["LU_INDEX"]).mean()),
                        frac_soil_changed=float((x["ISLTYP"] != y["ISLTYP"]).mean()),
                        hgt_max_abs_change_m=float(np.abs(x["HGT"] - y["HGT"]).max()))
    out["d01_static_vs_t1"] = d01
    out["basin_floor_definition"] = "d02 cells below 2,300 m, slope < 3 deg, TPI (7 x 7 cells, 2.3 km) < -10 m"
    out["n_basin_floor"] = int(floor.sum())
    return out


# ---------------------------------------------------------------------------------------------- 6 observations
STN = [  # named stations; coordinates/elevations as make_postproc.station_meta() uses them
    dict(id="KSAF", name="Santa Fe airport", kind="ASOS"),
    dict(id="922", name="Santa Fe SNOTEL", kind="SNOTEL"),
    dict(id="921", name="Elk Cabin SNOTEL", kind="SNOTEL"),
    dict(id="SFWN5", name="Santa Fe Watershed RAWS", kind="RAWS"),
]
GOOD_DD = {"V", "S", "C", "G"}     # MADIS QC descriptors kept: verified, screened, coarse pass, subjective good


def extract_madis(raw_dir):
    """MADIS public mesonet hourly files -> obs/madis_d02.csv (records inside the 333 m frame, all providers)."""
    import netCDF4
    OBS_DIR.mkdir(parents=True, exist_ok=True)
    files = sorted(Path(raw_dir).glob("2026120*_*00.gz"))
    assert files, raw_dir
    rows = []
    for f in files:
        nc = netCDF4.Dataset("madis", memory=gzip.open(f).read())
        lat, lon = np.asarray(nc["latitude"][:], float), np.asarray(nc["longitude"][:], float)
        near = (lat > 35.4) & (lat < 36.05) & (lon > -106.25) & (lon < -105.55)
        ix = np.nonzero(near)[0]
        x, y = ms.PM(lon[ix], lat[ix])
        x, y = x / 1e3, y / 1e3
        inside = (x > ms.X0) & (x < ms.X1) & (y > ms.Y0) & (y < ms.Y1)
        sid = netCDF4.chartostring(nc["stationId"][:])
        prov = netCDF4.chartostring(nc["dataProvider"][:])
        tmp = nc["temperature"][:]
        dd = nc["temperatureDD"][:]
        qcr = nc["temperatureQCR"][:]
        ot = nc["observationTime"][:]
        el = nc["elevation"][:]
        for k in ix[inside]:
            if np.ma.is_masked(tmp[k]):
                continue
            rows.append(dict(file=f.name, station=str(sid[k]), provider=str(prov[k]), lat=round(float(lat[k]), 5),
                             lon=round(float(lon[k]), 5), elev_m=None if np.ma.is_masked(el[k]) else round(float(el[k]), 1),
                             time_utc=datetime.utcfromtimestamp(float(ot[k])).strftime("%Y-%m-%dT%H:%M:%SZ"),
                             t_k=round(float(tmp[k]), 3), dd=dd[k].tobytes().decode(errors="ignore").strip("\x00"),
                             qcr=None if np.ma.is_masked(qcr[k]) else int(qcr[k])))
        nc.close()
    with open(OBS_DIR / "madis_d02.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    (OBS_DIR / "madis_files.json").write_text(json.dumps(
        dict(source="https://madis-data.ncep.noaa.gov/madisPublic1/data/LDAD/mesonet/netCDF/",
             files=[dict(name=f.name, bytes=f.stat().st_size) for f in files], n_records=len(rows),
             extracted_utc=datetime.utcnow().strftime("%Y-%m-%dT%H:%MZ")), indent=1) + "\n")
    print("madis records inside the frame:", len(rows))


def _csv(path):
    txt = path.read_text() if path.exists() else ""
    if not txt.strip() or txt.lstrip().startswith("Error"):
        return []
    return list(csv.DictReader(txt.splitlines()))


def station_meta():
    snt = {s["stationTriplet"].split(":")[0]: s for s in json.loads((ROOT / "docs" / "nm_sntl.json").read_text())}
    meta = json.loads((PP_OBS / "station_meta.json").read_text())
    out = []
    for s in STN:
        s = dict(s)
        if s["kind"] == "SNOTEL":
            r = snt[s["id"]]
            s.update(lat=float(r["latitude"]), lon=float(r["longitude"]), elev_m=float(r["elevation"]) * .3048,
                     meta_src="NRCS (docs/nm_sntl.json)")
        else:
            r = meta[s["id"]]
            s.update(lat=float(r["latitude"]), lon=float(r["longitude"]), elev_m=float(r["elevation"]), meta_src=r["src"])
        out.append(s)
    return out


def named_obs(s):
    """Hourly observations (UTC hour -> (deg F, obs time, source)) for a named station, 02..15 UTC."""
    obs = {}

    def take(h, v, t, src):
        off = abs((t - h).total_seconds())
        if off <= 1800 and (h not in obs or off < abs((obs[h][1] - h).total_seconds())):
            obs[h] = (float(v), t, src)

    hours = night_times()
    if s["id"] == "KSAF":
        for r in _csv(PP_OBS / "raw_iem_asos" / "KSAF.csv"):
            if r.get("tmpf") in (None, "", "M") or "SPECI" in (r.get("metar") or ""):
                continue
            t = datetime.strptime(r["valid"], "%Y-%m-%d %H:%M")
            for h in hours:
                take(h, r["tmpf"], t, "IEM ASOS METAR")
    elif s["id"] in ("922", "921"):
        for blk in json.loads((PP_OBS / "raw_awdb" / "snotel_tobs.json").read_text()):
            if blk["stationTriplet"].startswith(s["id"] + ":"):
                for v in blk["data"][0]["values"]:
                    if v.get("value") is None:
                        continue
                    t = datetime.strptime(v["date"], "%Y-%m-%d %H:%M") + timedelta(hours=8)   # AWDB hourly is PST
                    for h in hours:
                        take(h, v["value"], t, "NRCS AWDB TOBS")
    else:
        for r in _csv(PP_OBS / "raw_iem_hads" / "SFWN5.csv"):
            if r.get("TAIRGZZ") in (None, "", "M"):
                continue
            t = datetime.strptime(r["utc_valid"][:16], "%Y-%m-%d %H:%M")
            for h in hours:
                take(h, r["TAIRGZZ"], t, "IEM SHEF TAIRGZZ")
    return obs


def citizen_stations():
    """CWOP (APRSWXNET) and other MADIS mesonet stations inside the frame, at least 5 cells (1.7 km) from its edge."""
    rows = _csv(OBS_DIR / "madis_d02.csv")
    by = {}
    for r in rows:
        by.setdefault((r["provider"], r["station"]), []).append(r)
    d = ms.dem30()
    out, dropped = [], []
    edge = 5 * ms.G2.dx
    for (prov, sid), rr in sorted(by.items()):
        if prov in ("RAWS",) or sid in ("SFWN5", "KSAF"):          # already scored as named stations
            continue
        lat, lon = float(rr[0]["lat"]), float(rr[0]["lon"])
        el = rr[0]["elev_m"]
        x, y = ms.xy(lon, lat)
        dem = float(ms.on_dem(d["z"], np.array([x]), np.array([y]))[0])
        info = dict(id=sid, provider=prov, lat=lat, lon=lon, elev_m=float(el) if el not in ("", None) else None,
                    dem30_m=round(dem), x=x, y=y)
        if not (ms.X0 + edge < x < ms.X1 - edge and ms.Y0 + edge < y < ms.Y1 - edge):
            dropped.append(dict(info, why="within 1.7 km of the frame edge (relaxation zone)"))
            continue
        if info["elev_m"] is None or abs(info["elev_m"] - dem) > 100:
            dropped.append(dict(info, why="published elevation more than 100 m from the 30 m DEM"))
            continue
        obs = {}
        for r in rr:
            if r["dd"] not in GOOD_DD:
                continue
            t = datetime.strptime(r["time_utc"], "%Y-%m-%dT%H:%M:%SZ")
            v = k_f(float(r["t_k"]))
            for h in night_times():
                off = abs((t - h).total_seconds())
                if off <= 1800 and (h not in obs or off < abs((obs[h][1] - h).total_seconds())):
                    obs[h] = (float(v), t, f"MADIS {prov} (QC {r['dd']})")
        if len(obs) < 10:
            dropped.append(dict(info, why=f"only {len(obs)} of 14 hours with QC-passed observations"))
            continue
        info["obs"] = obs
        info["kind"] = "CWOP" if prov == "APRSWXNET" else prov
        info["name"] = f"{prov} {sid}"
        out.append(info)
    return out, dropped


def model_at(tag, x, y, z_st, when):
    """Height-adjusted model T2 (F) at a station: bilinear T2 and ground, moved to the station's height at 6.5 K/km."""
    if tag == "hrrr":
        hr = HRR()
        h = int((when - datetime(2026, 12, 6)).total_seconds() // 3600)
        t = sample_pt(k_f(hr["t2"][h]), x, y, ms.GH)
        z = sample_pt(hr["hgt"], x, y, ms.GH)
    else:
        t = sample_pt(t2f(tag, when), x, y)
        z = sample_pt(hgt(tag), x, y)
    return t + LAPSE * 1.8 * (z - z_st), z


_HR = None


def HRR():
    global _HR
    if _HR is None:
        _HR = np.load(HRRR)
        meta = json.loads(str(_HR["meta"]))
        assert meta["cycle"] == "2026-12-06T00" and _HR["t2"].shape[0] == 16, meta
    return _HR


def block_boot(e, n=4000, block=3, seed=0):
    """Moving-block bootstrap (3 h blocks) 95 % interval of the mean of an hourly error series."""
    e = np.asarray(e, float)
    rng = np.random.default_rng(seed)
    nb = int(np.ceil(len(e) / block))
    starts = rng.integers(0, len(e) - block + 1, size=(n, nb))
    idx = (starts[:, :, None] + np.arange(block)[None, None, :]).reshape(n, -1)[:, :len(e)]
    m = e[idx].mean(1)
    return [float(np.percentile(m, 2.5)), float(np.percentile(m, 97.5))]


def stations():
    tags = FINISHED + ["hrrr"]
    named = station_meta()
    cit, dropped = citizen_stations()
    rows = []
    for s in named:
        s["x"], s["y"] = ms.xy(s["lon"], s["lat"])
        s["obs"] = named_obs(s)
        s["dem30_m"] = round(float(ms.on_dem(ms.dem30()["z"], np.array([s["x"]]), np.array([s["y"]]))[0]))
    for s in named + cit:
        r = dict(id=s["id"], name=s["name"], kind=s["kind"], lat=s["lat"], lon=s["lon"], elev_m=round(s["elev_m"]),
                 dem30_m=s["dem30_m"], n_hours=len(s["obs"]), scores={}, series={})
        r["obs_series"] = {h.strftime("%H"): round(v[0], 1) for h, v in sorted(s["obs"].items())}
        r["obs_sources"] = sorted({v[2] for v in s["obs"].values()})
        r["obs_offset_min"] = [round((v[1] - h).total_seconds() / 60) for h, v in sorted(s["obs"].items())]
        for tag in tags:
            e, dz = [], []
            ser = {}
            for h, (ov, _, _) in sorted(s["obs"].items()):
                mv, z = model_at(tag, s["x"], s["y"], s["elev_m"], h)
                dz.append(z - s["elev_m"])
                ser[h.strftime("%H")] = round(mv, 1)
                e.append(mv - ov)
            capped = max(abs(v) for v in dz) > CAP_M
            r["series"][tag] = ser
            r["scores"][tag] = dict(bias=float(np.mean(e)), mae=float(np.mean(np.abs(e))), n=len(e),
                                    bias_ci=block_boot(e), mae_ci=block_boot(np.abs(e)),
                                    ground_minus_station_m=round(float(np.mean(dz))), over_cap=bool(capped),
                                    seven_am_err=float(e[[h for h in sorted(s["obs"])].index(SEVEN_AM)])
                                    if SEVEN_AM in s["obs"] else None)
        rows.append(r)
    # the citizen group: per-station mean errors, then the mean over stations, bootstrap over stations
    cw = [r for r in rows if r["kind"] == "CWOP"]
    group = {}
    rng = np.random.default_rng(1)
    for tag in tags:
        ok = [r for r in cw if not r["scores"][tag]["over_cap"]]
        b = np.array([r["scores"][tag]["bias"] for r in ok])
        a = np.array([r["scores"][tag]["mae"] for r in ok])
        bi = rng.integers(0, len(b), size=(4000, len(b)))
        group[tag] = dict(bias=float(b.mean()), mae=float(a.mean()), n_stations=len(ok),
                          bias_ci=[float(np.percentile(b[bi].mean(1), q)) for q in (2.5, 97.5)],
                          mae_ci=[float(np.percentile(a[bi].mean(1), q)) for q in (2.5, 97.5)])
    # SFWN5 sensitivity to MADIS's own (different) coordinates and elevation
    madis = {(r["provider"], r["station"]): r for r in _csv(OBS_DIR / "madis_d02.csv")}
    sens = None
    if ("RAWS", "SFWN5") in madis:
        mr = madis[("RAWS", "SFWN5")]
        s = [x for x in named if x["id"] == "SFWN5"][0]
        x, y = ms.xy(float(mr["lon"]), float(mr["lat"]))
        sens = dict(madis_lat=float(mr["lat"]), madis_lon=float(mr["lon"]), madis_elev_m=float(mr["elev_m"]),
                    dem30_at_madis_m=round(float(ms.on_dem(ms.dem30()["z"], np.array([x]), np.array([y]))[0])),
                    iem_lat=s["lat"], iem_lon=s["lon"], iem_elev_m=s["elev_m"], bias_with_madis_meta={})
        for tag in tags:
            e = [model_at(tag, x, y, float(mr["elev_m"]), h)[0] - ov for h, (ov, _, _) in sorted(s["obs"].items())]
            sens["bias_with_madis_meta"][tag] = float(np.mean(e))
    return dict(rows=rows, citizen_group=group, dropped=dropped, sfwn5_meta_sensitivity=sens,
                hours_utc=[h.strftime("%H") for h in night_times()])


# ---------------------------------------------------------------------------------------------- 7 crash
def crash():
    out = {}
    for tag in CRASHED:
        r = R()[tag]
        for d in ("d01", "d02"):
            s, st = r[d]["sfc"], r[d]["st"]
            i = -1
            tsk = s["TSK"][i].astype(float)
            land = (st["LANDMASK"] > .5) & (s["SMOIS_top2"][0, 0] < .99)
            T, M, I = s["TSLB_top2"][0, 0], s["SMOIS_top2"][0, 0], s["SMFR3D_top2"][0, 0]
            swe = s["SNOW"][0]
            ice0 = land & (T < 271) & (I < .002) & (M > .03)
            blown = tsk > 290
            cells = [tuple(int(v) for v in c) for c in np.argwhere(blown)]
            k = np.unravel_index(np.argmax(tsk), tsk.shape)
            o = dict(last_frame_utc=r[d]["t"][-1].isoformat(), tsk_max_k=float(tsk.max()), tsk_max_cell=[int(v) for v in k],
                     n_blown=int(blown.sum()), blown_cells=cells,
                     table={"ice-free top soil, SWE >= 10": [int((ice0 & (swe >= 10)).sum()), int((ice0 & (swe >= 10) & blown).sum())],
                            "ice-free top soil, 0 < SWE < 10": [int((ice0 & (swe > 0) & (swe < 10)).sum()),
                                                                int((ice0 & (swe > 0) & (swe < 10) & blown).sum())],
                            "ice-free top soil, no snow": [int((ice0 & (swe == 0)).sum()), int((ice0 & (swe == 0) & blown).sum())],
                            "frozen top soil, SWE >= 10": [int((land & ~ice0 & (swe >= 10)).sum()),
                                                            int((land & ~ice0 & (swe >= 10) & blown).sum())],
                            "frozen top soil, SWE < 10": [int((land & ~ice0 & (swe < 10)).sum()),
                                                          int((land & ~ice0 & (swe < 10) & blown).sum())]})
            if blown.any():
                ii, jj = k
                o["worst"] = dict(
                    cell=[int(ii), int(jj)], lat=round(float(st["XLAT"][ii, jj]), 4), lon=round(float(st["XLONG"][ii, jj]), 4),
                    hgt_m=round(float(st["HGT"][ii, jj])), lu_index=int(st["LU_INDEX"][ii, jj]),
                    isltyp=int(st["ISLTYP"][ii, jj]), vegfra=round(float(st["VEGFRA"][ii, jj]), 1),
                    lai=round(float(st["LAI"][ii, jj]), 2), where=ms.nearest_place(ms.XC2[jj], ms.YC2[ii]),
                    start=dict(swe=float(swe[ii, jj]), snowh_cm=round(float(s["SNOWH"][0][ii, jj]) * 100, 1),
                               tslb1_k=round(float(T[ii, jj]), 2), smois1=round(float(M[ii, jj]), 4),
                               sh2o1=round(float(s["SH2O_top2"][0, 0][ii, jj]), 4), smfr3d1=round(float(I[ii, jj]), 4)),
                    series={k2: [round(float(v), 4) for v in s[k2][:, ii, jj]]
                            for k2 in ("TSK", "T2", "HFX", "LH", "GRDFLX", "SNOW", "SNOWC", "GLW", "UST")},
                    tslb1=[round(float(v), 2) for v in s["TSLB_top2"][:, 0, ii, jj]],
                    tslb2=[round(float(v), 2) for v in s["TSLB_top2"][:, 1, ii, jj]],
                    sh2o1=[round(float(v), 4) for v in s["SH2O_top2"][:, 0, ii, jj]],
                    smfr3d1=[round(float(v), 4) for v in s["SMFR3D_top2"][:, 0, ii, jj]],
                    utc=[t.isoformat() for t in r[d]["t"]])
                o["blown_classes"] = dict(lu=sorted({int(st["LU_INDEX"][c]) for c in cells}),
                                          soil=sorted({int(st["ISLTYP"][c]) for c in cells}),
                                          swe=[float(swe[c]) for c in cells],
                                          same_class_in_t4_t5=bool(all(
                                              R()["t4-hrrrstd"][d]["st"]["LU_INDEX"][c] == R()["t5-crash"][d]["st"]["LU_INDEX"][c]
                                              and R()["t4-hrrrstd"][d]["st"]["ISLTYP"][c] == R()["t5-crash"][d]["st"]["ISLTYP"][c]
                                              for c in cells)))
            out[f"{tag}_{d}"] = o
    # what differs between t4 and t5 at all
    diff = {}
    for d in ("d01", "d02"):
        a, b = R()["t4-hrrrstd"][d]["st"], R()["t5-crash"][d]["st"]
        diff[d] = {k: float((a[k] != b[k]).mean()) for k in ("HGT", "LU_INDEX", "ISLTYP", "ALBBCK")}
        diff[d]["t2_max_abs_diff_k_at_last"] = float(np.abs(R()["t4-hrrrstd"][d]["sfc"]["T2"][-1].astype(float)
                                                            - R()["t5-crash"][d]["sfc"]["T2"][-1]).max())
    out["t4_vs_t5_static_frac_differing"] = diff
    cells = out["t4-hrrrstd_d02"]["blown_cells"]
    st = {}
    for k in ("TSLB_top2", "SMOIS_top2", "SH2O_top2", "SMFR3D_top2", "SNOW", "SNOWH"):
        a = R()["t4-hrrrstd"]["d02"]["sfc"][k][0].astype(float)
        b = R()["t5-crash"]["d02"]["sfc"][k][0].astype(float)
        a, b = (a[0], b[0]) if a.ndim == 3 else (a, b)
        st[k] = float(max(abs(a[c] - b[c]) for c in cells))
    out["t4_vs_t5_start_state_max_abs_diff_at_t4_failing_cells"] = st
    out["t4_t5_lu_at_t4_failing_cells"] = dict(
        t4=[int(R()["t4-hrrrstd"]["d02"]["st"]["LU_INDEX"][c]) for c in cells],
        t5=[int(R()["t5-crash"]["d02"]["st"]["LU_INDEX"][c]) for c in cells])
    # the same cells in the Noah reference
    c = out["t5-crash_d02"]["worst"]["cell"]
    s1 = R()["t1-bref"]["d02"]["sfc"]
    out["t1_same_cell_first_9"] = dict(TSK=[round(float(v), 2) for v in s1["TSK"][:9, c[0], c[1]]],
                                       note="Noah (t1) at the worst RUC cell, 5 to 7 pm MST")
    return out


# ---------------------------------------------------------------------------------------------- numbers
def numbers():
    out = dict(generated=datetime.now().strftime("%Y-%m-%d %H:%M local"),
               tests={t["tag"]: dict(short=t["short"], change=t["change"]) for t in TESTS})
    out["health"] = health()
    out["blockiness"] = blockiness()
    out["decoupling"] = decoupling()
    out["points"] = points()
    out["city_land"] = city_land()
    out["stations"] = stations()
    out["crash"] = crash()
    return out


def jdump(o):
    def conv(v):
        if isinstance(v, (np.integer,)):
            return int(v)
        if isinstance(v, (np.floating,)):
            return float(v)
        if isinstance(v, datetime):
            return v.isoformat()
        if isinstance(v, tuple):
            return list(v)
        return str(v)
    return json.dumps(o, indent=1, ensure_ascii=False, default=conv)


# ---------------------------------------------------------------------------------------------- figure helpers
W = 12.0
LONG = {"t1-bref": "Reference (YSU)", "t2-bmynn": "MYNN boundary layer", "t3-bmyj": "MYJ boundary layer",
        "t6-bstd": "Standard 30″ land", "t8-bnlcd": "NLCD 30 m land", "hrrr": "HRRR 3 km"}
HOURS_TICKS = [2, 4, 6, 8, 10, 12, 14]
CHART = {"t1-bref": "Reference (YSU)", "t2-bmynn": "MYNN", "t3-bmyj": "MYJ", "t6-bstd": "Standard land",
         "t8-bnlcd": "NLCD land", "hrrr": "HRRR 3 km"}


def ftext(fig, x_in, y_in, s, size=17.0, weight="SemiBold", color=INK, **kw):
    Wf, Hf = fig.get_size_inches()
    return fig.text(x_in / Wf, y_in / Hf, s, color=color, fontproperties=mm.font(size, weight), **kw)


def hour_label(h):
    """UTC hour on 6 Dec -> MST clock label."""
    return ms.mst(datetime(2026, 12, 6) + timedelta(hours=h), day=False)


def div_scale(L, step):
    s = ms.Scale("div", -L, L, step, "°F")
    s.cmap = DIVMAP
    return s


def signed(v):
    return "0" if abs(v) < 1e-9 else ms.minus(f"{v:+g}")


def map_panel(fig, x0, y0, w, field, scale, label, names=("Santa Fe", "Santa Fe Baldy", "Ski Santa Fe", "Eldorado"),
              k=.74, lab_h=.42, how="nearest"):
    ax, h = ms.map_axes(fig, x0, y0, w)
    rgb, v, X, Y = ms.field_image(fig, ax, ms.G2, field, scale, how, relief=0.0)
    ms.show(ax, rgb)
    missed = ms.draw_places(ax, list(names), k, city=True)
    if label:
        ftext(fig, x0, y0 + h + lab_h - .06, label, 17.0, va="top", ha="left")
    return ax, h, dict(shown_min=round(float(v.min()), 2), shown_max=round(float(v.max()), 2), missed=missed)


# ---------------------------------------------------------------------------------------------- (a) 7 am T2
def fig_a(nums):
    fields = {tag: t2f(tag, SEVEN_AM) for tag in FINISHED}
    lo = float(np.floor(min(f.min() for f in fields.values())))
    hi = float(np.ceil(max(f.max() for f in fields.values())))
    scale = ms.Scale("viridis", lo, hi, 5, "°F")
    gap, lab_h, rgap = .2, .44, .22
    mw = (W - 2 * gap) / 3
    mh = mw * ms.FH / ms.FW
    H = 2 * (lab_h + mh) + rgap
    fig = plt.figure(figsize=(W, H), dpi=ms.DESK_DPI)
    info = dict(scale=[lo, hi], panels={})
    for n, tag in enumerate(FINISHED):
        r, c = divmod(n, 3)
        y0 = H - (r + 1) * (lab_h + mh) - r * rgap
        _, _, inf = map_panel(fig, c * (mw + gap), y0, mw, fields[tag], scale, LONG[tag], lab_h=lab_h)
        info["panels"][tag] = inf
    # the sixth slot: key, scale bar, north arrow
    x0 = 2 * (mw + gap)
    kax = ms.inch_axes(fig, x0, 0, mw, mh)
    ytop = mh - .1
    kax.text(.35, ytop, "°F at 7 am MST", ha="left", va="top", color=INK, fontproperties=mm.font(17.0, "SemiBold"))
    kax.text(.35, ytop - .36, "Sun 6 Dec", ha="left", va="top", color=INK2, fontproperties=mm.font(15.0))
    kl = mh - 2.45
    ms.key_bar(kax, scale, .45, ytop - .85 - kl, kl, .24, 1.0, True, label_ink=True)
    ms.scale_bar(kax, 1.2, .55, 10, mw, .9)
    ms.north_arrow(kax, 3.3, .4, .42, .9)
    return fig, info


# ---------------------------------------------------------------------------------------------- (b) 7 am difference
DIFF_TAGS = ["t2-bmynn", "t3-bmyj", "t6-bstd", "t8-bnlcd"]


def diff_limit():
    ref = t2f("t1-bref", SEVEN_AM)
    p99 = max(float(np.percentile(np.abs(t2f(t, SEVEN_AM) - ref), 99)) for t in DIFF_TAGS)
    return float(2 * np.ceil(p99 / 2)), p99


def fig_b(nums):
    ref = t2f("t1-bref", SEVEN_AM)
    L, p99 = diff_limit()
    scale = div_scale(L, L / 2)
    gap, lab_h, key_h = .18, .44, 1.15
    mw = (W - 3 * gap) / 4
    mh = mw * ms.FH / ms.FW
    H = lab_h + mh + key_h
    fig = plt.figure(figsize=(W, H), dpi=ms.DESK_DPI)
    info = dict(limit=L, p99_abs=round(p99, 2), panels={})
    for n, tag in enumerate(DIFF_TAGS):
        d = t2f(tag, SEVEN_AM) - ref
        _, _, inf = map_panel(fig, n * (mw + gap), key_h, mw, d, scale, LONG[tag].replace(" boundary layer", ""),
                              names=("Santa Fe", "Santa Fe Baldy"), k=.56, lab_h=lab_h)
        inf.update(mean=round(float(d.mean()), 3), frac_saturated=round(float((np.abs(d) > L).mean()), 4))
        info["panels"][tag] = inf
    kax = ms.inch_axes(fig, 0, 0, W, key_h - .08)
    kax.text(0, key_h - .2, "°F, test minus reference, 7 am MST", ha="left", va="top", color=INK2,
             fontproperties=mm.font(15.0))
    ms.key_bar(kax, scale, .25, key_h - .72, 4.6, .2, .9, False, saturate_lo=True, saturate_hi=True, fmt=signed)
    ms.scale_bar(kax, W - 2.75, key_h - .62, 10, mw, .9)
    ms.north_arrow(kax, W - .25, key_h - .95, .42, .9)
    return fig, info


# ---------------------------------------------------------------------------------------------- (c) blockiness
def legend_row(fig, x0, y, tags, size=15.0, dash=None, spacing=.32, line=True):
    """One row of line (or dot) samples with names, in inches from the left; returns the end x."""
    Wf, Hf = fig.get_size_inches()
    ax = ms.inch_axes(fig, 0, y - .2, Wf, .4)
    x = x0
    for tag in tags:
        col = colour(tag)
        if line:
            ax.plot([x, x + .42], [.2, .2], color=col, lw=2.6, ls=(dash or {}).get(tag, "-"), solid_capstyle="butt")
            x += .52
        else:
            ax.plot([x + .08], [.2], marker="D" if tag == "hrrr" else "o", ms=8 if tag == "hrrr" else 9, color=col,
                    ls="none")
            x += .24
        t = ax.text(x, .2, CHART.get(tag, tag), va="center", ha="left", color=INK, fontproperties=mm.font(size))
        fig.canvas.draw()
        bb = t.get_window_extent(fig.canvas.get_renderer())
        x += bb.width / fig.dpi + spacing
    return x


def fig_c(nums):
    B = nums["blockiness"]
    D = nums["decoupling"]
    hrs = NIGHT_UTC
    panels = [("sd_f", "Scatter about the height fit", "Residual s.d. (°F)"),
              ("r_wind", "Link to 10 m wind", "Correlation, r"),
              ("jump_p95_f", "Cell-to-cell jumps", "95th percentile (°F)")]
    ph, top, gap, bot = 2.25, 1.0, .62, .5
    H = top + 3 * ph + 2 * gap + bot + .1
    fig = plt.figure(figsize=(W, H), dpi=ms.DESK_DPI)
    lx, rw = 1.25, 9.0
    info = {}
    for n, (key, lab, ylab) in enumerate(panels):
        y0 = H - top - (n + 1) * ph - n * gap
        ax = fig.add_axes([lx / W, y0 / H, rw / W, ph / H])
        fs.clean(ax)
        for tag in FINISHED:
            v = [B[tag][f"{h:02d}"][key] for h in hrs]
            ax.plot(hrs, v, color=colour(tag), lw=2.4 if tag != "t1-bref" else 2.8, zorder=3 if tag != "t1-bref" else 4,
                    solid_joinstyle="round")
            info.setdefault(tag, {})[key] = [round(x, 3) for x in v]
        v8 = [D["t1-bref"]["seven_am"]["lowest_level_blockiness"][key]] if False else None
        ref8 = [nums["decoupling"]["t1-bref"]["per_hour_lowest"][f"{h:02d}"][key] for h in hrs] \
            if "per_hour_lowest" in nums["decoupling"]["t1-bref"] else None
        if ref8:
            ax.plot(hrs, ref8, color=INK3, lw=2.0, ls=(0, (4, 3)), zorder=2)
            ax.text(hrs[-1] + .25, ref8[-1], "Reference,\n8 m air", va="center", ha="left", color=INK3,
                    fontproperties=mm.font(14.0), linespacing=1.0)
            info.setdefault("t1-bref", {})[key + "_8m"] = [round(x, 3) for x in ref8]
        ax.set_xlim(hrs[0] - .2, hrs[-1] + .2)
        ax.set_xticks(HOURS_TICKS)
        ax.set_xticklabels([hour_label(h) for h in HOURS_TICKS] if n == 2 else [])
        ax.grid(axis="y", color=fs.FAINT, lw=1.0)
        ax.set_axisbelow(True)
        ax.set_ylabel(ylab, fontproperties=mm.font(15.0), color=INK2)
        ax.tick_params(labelsize=15)
        for t in ax.get_xticklabels() + ax.get_yticklabels():
            t.set_fontproperties(mm.font(15.0))
        ftext(fig, lx - 1.15, y0 + ph + .38, lab, 17.0, va="top", ha="left")
        if key == "r_wind":
            ax.axhline(0, color=INK3, lw=1.0, zorder=1)
        lo_, hi_ = ax.get_ylim()
        ax.set_yticks([t for t in ax.get_yticks() if lo_ - 1e-9 <= t <= hi_ + 1e-9])
        ax.set_ylim(lo_, hi_)
        ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: ms.minus(f"{v:g}")))
        for t in ax.get_yticklabels():
            t.set_fontproperties(mm.font(15.0))
    legend_row(fig, lx - 1.15, H - .25, FINISHED, size=15.0, spacing=.42)
    return fig, info


# ---------------------------------------------------------------------------------------------- (d) stations
OBS_GROUPS = [("KSAF", "Santa Fe airport"), ("922", "Santa Fe SNOTEL"), ("921", "Elk Cabin SNOTEL"),
              ("SFWN5", "Watershed RAWS"), ("CWOP", "Citizen stations")]


def fig_d(nums):
    S = nums["stations"]
    rows = {r["id"]: r for r in S["rows"]}
    tags = FINISHED + ["hrrr"]
    ng = len(OBS_GROUPS)
    step, ggap = .2, .42
    gh = step * (len(tags) - 1)
    top, bot = .62, .75
    H = top + ng * gh + (ng - 1) * ggap + bot
    fig = plt.figure(figsize=(W, H), dpi=ms.DESK_DPI)
    lx, pw, pg = 2.6, 4.25, .45
    axes = []
    info = {}
    for p, (key, lab) in enumerate((("bias", "Mean error (°F)"), ("mae", "Mean absolute error (°F)"))):
        ax = fig.add_axes([(lx + p * (pw + pg)) / W, bot / H, pw / W, (H - top - bot) / H])
        fs.clean(ax)
        ax.set_ylim(-(ng - 1) * (gh + ggap) - gh - .1, .1)
        allv = []
        for g, (gid, gname) in enumerate(OBS_GROUPS):
            yb = -g * (gh + ggap)
            for k, tag in enumerate(tags):
                y = yb - k * step
                if gid == "CWOP":
                    sc = S["citizen_group"][tag]
                    v, ci = sc[key], sc[key + "_ci"]
                else:
                    sc = rows[gid]["scores"][tag]
                    v, ci = sc[key], sc[key + "_ci"]
                ax.plot(ci, [y, y], color=colour(tag), lw=1.6, alpha=.9, solid_capstyle="butt", zorder=2)
                ax.plot([v], [y], marker="o" if tag != "hrrr" else "D", ms=8.5 if tag != "hrrr" else 7.5,
                        color=colour(tag), mec="white", mew=.8, ls="none", zorder=3)
                allv += ci
                info.setdefault(f"{gid}", {}).setdefault(tag, {})[key] = [round(v, 2)] + [round(c, 2) for c in ci]
            if p == 0:
                n = rows[gid]["n_hours"] if gid != "CWOP" else S["citizen_group"]["t1-bref"]["n_stations"]
                ftext(fig, lx - .2, bot + (H - top - bot) * (yb - gh / 2 - ax.get_ylim()[0]) / np.ptp(ax.get_ylim()),
                      gname, 15.5, "Regular", ha="right", va="center")
                if gid == "CWOP":
                    ftext(fig, lx - .2, bot + (H - top - bot) * (yb - gh / 2 - ax.get_ylim()[0]) / np.ptp(ax.get_ylim()) - .3,
                          f"{n} stations", 13.5, "Regular", color=INK2, ha="right", va="center")
        lo = min(0.0, float(min(allv))) if key == "bias" else 0.0
        hi = float(max(allv))
        ax.set_xlim(lo - .4, hi + .4)
        ax.set_xticks(np.arange(2 * np.ceil(lo / 2), hi + .01, 2))
        if key == "bias":
            ax.axvline(0, color=INK3, lw=1.2, zorder=1)
        ax.set_yticks([])
        ax.grid(axis="x", color=fs.FAINT, lw=1.0)
        ax.set_axisbelow(True)
        ax.set_xlabel(lab, fontproperties=mm.font(15.0), color=INK2)
        for t in ax.get_xticklabels():
            t.set_fontproperties(mm.font(15.0))
        ax.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: ms.minus(f"{v:g}")))
        axes.append(ax)
    # legend row (dots), split in two lines
    legend_row(fig, lx - 2.45, H - .25, FINISHED + ["hrrr"], size=15.0, line=False, spacing=.38)
    return fig, info


# ---------------------------------------------------------------------------------------------- (e) named points
def fig_e(nums):
    P = nums["points"]
    tags = FINISHED + ["hrrr"]
    span = max(max(v for t in tags for v in P[n]["series"][t]["t_f"]) - min(v for t in tags for v in P[n]["series"][t]["t_f"])
               for n in POINTS)
    span = float(5 * np.ceil((span + 2) / 5))                  # one span for every panel: equal vertical scale
    cols, pw, ph, gx, gy = 4, 2.35, 2.3, .52, .78
    lx, top, bot = .78, .55, .45
    H = top + 2 * ph + gy + bot
    fig = plt.figure(figsize=(W, H), dpi=ms.DESK_DPI)
    info = dict(span_f=span)
    t0 = datetime(2026, 12, 6)
    for n, name in enumerate(POINTS):
        r, c = divmod(n, cols)
        x0 = lx + c * (pw + gx)
        y0 = H - top - (r + 1) * ph - r * gy
        ax = fig.add_axes([x0 / W, y0 / H, pw / W, ph / H])
        fs.clean(ax)
        for tag in tags:
            s = P[name]["series"][tag]
            x = [(datetime.fromisoformat(u) - t0).total_seconds() / 3600 for u in s["utc"]]
            ax.plot(x, s["t_f"], color=colour(tag), lw=2.6 if tag == "t1-bref" else 1.9,
                    ls=(0, (4, 2.5)) if tag == "hrrr" else "-", zorder=4 if tag == "t1-bref" else 3)
        ax.set_xlim(0, 15)
        vals = [v for t in tags for v in P[name]["series"][t]["t_f"]]
        mid = (max(vals) + min(vals)) / 2
        lo, hi = mid - span / 2, mid + span / 2
        ax.set_ylim(lo, hi)
        ax.set_yticks(np.arange(5 * np.ceil(lo / 5), hi + .01, 5))
        ax.set_xticks([1, 5, 9, 13])
        ax.set_xticklabels([hour_label(h) for h in (1, 5, 9, 13)] if r == 1 or n >= 3 else [])
        ax.grid(axis="y", color=fs.FAINT, lw=1.0)
        ax.set_axisbelow(True)
        if c == 0:
            ax.set_ylabel("°F", fontproperties=mm.font(15.0), color=INK2)
        ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: ms.minus(f"{v:g}")))
        for t in ax.get_xticklabels() + ax.get_yticklabels():
            t.set_fontproperties(mm.font(14.0))
        ftext(fig, x0, y0 + ph + .36, POINT_NAME.get(name, name), 16.0, va="top", ha="left")
        info[name] = {t: P[name]["seven_am_f"][t] for t in tags}
    # the eighth slot: the key
    x0 = lx + 3 * (pw + gx)
    y0 = H - top - 2 * ph - gy
    kax = ms.inch_axes(fig, x0, y0, pw + .5, ph)
    for k, tag in enumerate(tags):
        y = ph - .15 - k * .36
        kax.plot([.05, .45], [y, y], color=colour(tag), lw=2.6 if tag == "t1-bref" else 2.0,
                 ls=(0, (4, 2.5)) if tag == "hrrr" else "-")
        kax.text(.55, y, CHART[tag], va="center", ha="left", color=INK, fontproperties=mm.font(14.5))
    return fig, info


# ---------------------------------------------------------------------------------------------- (f) land and city
LAND_TAGS = ["t6-bstd", "t8-bnlcd"]
CAT_ALPHA = [ms.ALPHA, ms.ALPHA, ms.ALPHA, .38]       # 'other class change' kept faint: the least informative class


def fig_f(nums):
    ref = t2f("t1-bref", SEVEN_AM)
    p99 = max(float(np.percentile(np.abs(t2f(t, SEVEN_AM) - ref), 99)) for t in LAND_TAGS)
    L = float(2 * np.ceil(p99 / 2))
    dscale = div_scale(L, L / 2)
    cat_cols = [np.array(to_rgb(fs.cat(k, 4))) for k in range(4)]
    gap, pgap, lab_h, sub_h, key_h = .12, .3, .44, .36, 1.5
    mw = (W - 2 * gap - pgap) / 4
    mh = mw * ms.FH / ms.FW
    H = lab_h + sub_h + mh + key_h
    fig = plt.figure(figsize=(W, H), dpi=ms.DESK_DPI)
    info = {}
    for p, tag in enumerate(LAND_TAGS):
        xg = p * (2 * mw + gap + pgap)
        ftext(fig, xg, H - .04, LONG[tag].replace(" land", " land cover"), 17.0, va="top", ha="left")
        # land-class change
        cat = land_change(tag)
        ax, h = ms.map_axes(fig, xg, key_h, mw)
        nx, ny = ms.ax_pixels(fig, ax)
        X, Y = ms.pixel_xy(nx, ny)
        c = ms.G2.sample(cat.astype(float), X, Y, "nearest").astype(int)
        base, _ = ms.base_rgb(X, Y)
        rgb = base.copy()
        for k in range(4):
            m = c == k
            a = CAT_ALPHA[k]
            rgb[m] = a * cat_cols[k] + (1 - a) * base[m]
        ms.show(ax, rgb)
        ms.draw_places(ax, ["Santa Fe"], .56, city=True)
        ftext(fig, xg, key_h + mh + sub_h - .04, "Land class vs reference", 14.5, "Regular", color=INK2, va="top")
        # temperature change
        d = t2f(tag, SEVEN_AM) - ref
        ax2, _ = ms.map_axes(fig, xg + mw + gap, key_h, mw)
        rgb2, v, _, _ = ms.field_image(fig, ax2, ms.G2, d, dscale, "nearest", relief=0.0)
        ms.show(ax2, rgb2)
        ms.draw_places(ax2, ["Santa Fe"], .56, city=True)
        ftext(fig, xg + mw + gap, key_h + mh + sub_h - .04, "7 am temperature change", 14.5, "Regular", color=INK2,
              va="top")
        info[tag] = dict(n_by_category=nums["city_land"][tag]["n_by_category"], dT_mean=round(float(d.mean()), 3),
                         limit=L, frac_saturated=round(float((np.abs(d) > L).mean()), 4))
    kax = ms.inch_axes(fig, 0, 0, W, key_h - .1)
    y = key_h - .32
    x = 0.0
    for k, name in enumerate(LAND_CATS):
        kax.add_patch(Rectangle((x, y - .11), .3, .22, facecolor=CAT_ALPHA[k] * cat_cols[k] + (1 - CAT_ALPHA[k]) * ms.flat_ground_rgb(),
                                edgecolor="none"))
        t = kax.text(x + .4, y, name, va="center", ha="left", color=INK, fontproperties=mm.font(14.0))
        fig.canvas.draw()
        x += .4 + t.get_window_extent(fig.canvas.get_renderer()).width / fig.dpi + .32
        if k == 1:
            x, y = 0.0, y - .42
    kx = 6.15
    kax.text(kx, key_h - .2, "°F, test minus reference", ha="left", va="top", color=INK2, fontproperties=mm.font(14.0))
    ms.key_bar(kax, dscale, kx + .15, key_h - .78, 3.4, .18, .85, False, saturate_lo=True, saturate_hi=True, fmt=signed)
    ms.scale_bar(kax, W - 1.95, .32, 10, mw, .8)
    ms.north_arrow(kax, W - .2, .12, .36, .8)
    return fig, info


# ---------------------------------------------------------------------------------------------- (g) crash
def fig_g(nums):
    C = nums["crash"]
    t0 = datetime(2026, 12, 6)
    H = 5.0
    fig = plt.figure(figsize=(W, H), dpi=ms.DESK_DPI)
    top, bot = .62, .78
    FAIL = "#463480"                       # one colour for the failing RUC cells (both HRRR-suite runs)
    ax = fig.add_axes([.95 / W, bot / H, 4.55 / W, (H - top - bot) / H])
    fs.clean(ax)
    info = {}
    for tag, ls, lw in (("t5-crash", "-", 1.8), ("t4-hrrrstd", (0, (3, 2)), 1.3)):
        s = R()[tag]["d02"]
        x = [(t - t0).total_seconds() / 3600 for t in s["t"]]
        cells = [tuple(c) for c in C[f"{tag}_d02"]["blown_cells"]]
        for c in cells:
            ax.plot(x, k_f(s["sfc"]["TSK"][:, c[0], c[1]]), color=FAIL, lw=lw, ls=ls, alpha=.9, zorder=3)
        info[tag] = dict(n_cells=len(cells), tsk_max_f=round(float(max(k_f(s["sfc"]["TSK"][-1][c]) for c in cells)), 1))
    s1 = R()["t1-bref"]["d02"]
    cells = [tuple(c) for c in C["t5-crash_d02"]["blown_cells"]]
    x1 = [(t - t0).total_seconds() / 3600 for t in s1["t"][:9]]
    for c in cells:
        ax.plot(x1, k_f(s1["sfc"]["TSK"][:9, c[0], c[1]]), color=INK3, lw=1.4, alpha=.9, zorder=2)
    s5 = R()["t5-crash"]["d02"]
    swe = s5["sfc"]["SNOW"][0]
    land = (s5["st"]["LANDMASK"] > .5) & (s5["sfc"]["SMOIS_top2"][0, 0] < .99)
    med = [float(np.median(k_f(s5["sfc"]["TSK"][i])[land & (swe >= 10)])) for i in range(9)]
    ax.plot(x1, med, color=fs.CONTROL, lw=2.4, zorder=1)
    ax.set_xlim(0, 2.0)
    ax.set_ylim(-10, 230)
    ax.set_yticks([0, 50, 100, 150, 200])
    ax.set_xticks([0, .5, 1, 1.5, 2])
    ax.set_xticklabels([hour_label(0), "5:30", hour_label(1), "6:30", hour_label(2)])
    ax.grid(axis="y", color=fs.FAINT, lw=1.0)
    ax.set_axisbelow(True)
    ax.set_ylabel("Skin temperature (°F)", fontproperties=mm.font(15.0), color=INK2)
    for t in ax.get_xticklabels() + ax.get_yticklabels():
        t.set_fontproperties(mm.font(14.5))
    key = [(FAIL, "-", 1.8, "Failing cells, HRRR suite, 100 m land"), (FAIL, (0, (3, 2)), 1.3, "Same, standard land"),
           (INK3, "-", 1.4, "Same cells, reference (Noah)"), (fs.CONTROL, "-", 2.4, "Other snow cells, median")]
    for k, (col, ls, lw, lab) in enumerate(key):
        y = 212 - k * 21
        ax.plot([.05, .22], [y, y], color=col, ls=ls, lw=lw + .6)
        ax.text(.27, y, lab, va="center", ha="left", color=INK, fontproperties=mm.font(13.8))
    ftext(fig, 0, H - .05, "Failing cells, 5 to 7 pm", 17.0, va="top")
    # start state: SWE vs liquid share of top-soil water, cells whose top soil starts below freezing
    ax2 = fig.add_axes([6.85 / W, bot / H, 4.95 / W, (H - top - bot) / H])
    fs.clean(ax2)
    T, M, L1 = (s5["sfc"][k][0, 0].astype(float) for k in ("TSLB_top2", "SMOIS_top2", "SH2O_top2"))
    m = land & (T < 271) & (M > .03)
    liq = L1 / np.maximum(M, 1e-6)
    ax2.scatter(swe[m], liq[m], s=5, color=fs.CONTROL, alpha=.55, lw=0, rasterized=True, zorder=2)
    for tag, mk in (("t5-crash", "o"), ("t4-hrrrstd", "s")):
        st = R()[tag]["d02"]["sfc"]
        cc = [tuple(c) for c in C[f"{tag}_d02"]["blown_cells"]]
        xs = np.array([float(st["SNOW"][0][c]) for c in cc])
        ys = np.array([float(st["SH2O_top2"][0, 0][c] / st["SMOIS_top2"][0, 0][c]) for c in cc])
        jit = (np.arange(len(xs)) % 5 - 2) * .35 + (.9 if mk == "s" else -.9)   # deterministic jitter: coincident cells
        ax2.scatter(xs + jit, ys, s=62 if mk == "o" else 70, marker=mk, facecolor=FAIL if mk == "o" else "white",
                    edgecolor=FAIL, lw=1.5, zorder=4 if mk == "o" else 3)
        info[tag].update(swe=xs.tolist(), liquid_share=[round(v, 3) for v in ys])
    ax2.annotate("Failed by 7 pm", xy=(22.5, .995), xytext=(30, .93), color=INK, fontproperties=mm.font(14.0),
                 ha="left", va="center", arrowprops=dict(arrowstyle="-", color=INK2, lw=1.0), path_effects=mm.halo(4), zorder=6)
    ax2.scatter([31.2], [.873], s=62, marker="o", facecolor=FAIL, edgecolor=FAIL, lw=1.5, zorder=5)
    ax2.text(33.4, .873, "100 m land", color=INK2, fontproperties=mm.font(13.5), ha="left", va="center", path_effects=mm.halo(4), zorder=6)
    ax2.scatter([50.2], [.873], s=70, marker="s", facecolor="white", edgecolor=FAIL, lw=1.5, zorder=5)
    ax2.text(52.4, .873, "standard land", color=INK2, fontproperties=mm.font(13.5), ha="left", va="center", path_effects=mm.halo(4), zorder=6)
    ax2.set_xlim(-2, 70)
    ax2.set_xticks([0, 20, 40, 60])
    ax2.set_ylim(.4, 1.04)
    ax2.set_yticks([.4, .6, .8, 1.0])
    ax2.grid(color=fs.FAINT, lw=1.0)
    ax2.set_axisbelow(True)
    ax2.set_xlabel("Snow water at the start (kg m⁻²)", fontproperties=mm.font(15.0), color=INK2)
    ax2.set_ylabel("Liquid share of top-soil water", fontproperties=mm.font(15.0), color=INK2)
    for t in ax2.get_xticklabels() + ax2.get_yticklabels():
        t.set_fontproperties(mm.font(14.5))
    ftext(fig, 5.95, H - .05, "Start state, soil below freezing", 17.0, va="top")
    info["n_frozen_soil_cells"] = int(m.sum())
    info["n_all_liquid_frozen_soil"] = int((m & (liq > .99)).sum())
    info["n_all_liquid_frozen_soil_swe10"] = int((m & (liq > .99) & (swe >= 10)).sum())
    return fig, info


FIGS = [("a_t2", fig_a), ("b_diff", fig_b), ("c_block", fig_c), ("d_obs", fig_d), ("e_points", fig_e),
        ("f_land", fig_f), ("g_crash", fig_g)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--round", type=int, default=1)
    ap.add_argument("--only", default="")
    ap.add_argument("--strict", action="store_true")
    ap.add_argument("--madis-raw", default="")
    a = ap.parse_args()
    fs.configure(18)
    OUT.mkdir(parents=True, exist_ok=True)
    if a.madis_raw:
        extract_madis(a.madis_raw)
    only = [s for s in a.only.split(",") if s]
    want = lambda s: not only or s in only  # noqa: E731
    nf = OUT / "numbers.json"
    if want("numbers") or not nf.exists():
        nums = numbers()
        nf.write_text(jdump(nums) + "\n")
        print("wrote", nf)
    nums = json.loads(nf.read_text())
    figs = FIGS if "FIGS" in globals() else []
    ms.OUT, ms.PREV = OUT, OUT / "previous"                     # make_stills.save writes here (text gate, crop, previous/)
    report = {}
    for stem, fn in figs:
        if not want(stem):
            continue
        fig, info = fn(nums)
        qa = ms.save(fig, stem, a.round, a.strict, ms.DESK_DPI)
        report[stem] = dict(info=info, qa=qa)
    qf = OUT / f"qa_round{a.round}.json"
    old = json.loads(qf.read_text()) if qf.exists() else {}
    old.update(json.loads(jdump(report)))
    qf.write_text(jdump(old) + "\n")


if __name__ == "__main__":
    main()
