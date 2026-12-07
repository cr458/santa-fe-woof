#!/usr/bin/env python3
"""Stage A: extract HRRR and NBM 2 m temperature and 10 m wind at the Stage A stations (frozen protocol in
docs/STAGE_A_RESULTS.md).

    /home/christopherren/sw_rain_2026/.venv_grib/bin/python -I scripts/stage_a/extract_models.py [--workers 16]

Streams single GRIB messages from the public AWS buckets by .idx byte range, decodes them in memory with eccodes,
interpolates to each station (bilinear in grid-index space, plus the nearest grid point) and appends one row per
station to data/stage_a/model_points_{hrrr,nbm}.csv. No GRIB file touches disk. A rerun skips (model, day, lead)
tasks already present.

HRRR: hrrr.t12z.wrfsfcfFF.grib2  TMP:2 m, UGRD:10 m, VGRD:10 m (speed from interpolated components; the speed of a
grid-relative vector equals its earth-relative speed). HGT:surface once.
NBM rows are stored boustrophedonically and are un-flipped in decode() (see there).
NBM:  blend.t12z.core.fFFF.co.grib2  TMP:2 m and WIND:10 m, the deterministic messages only (the .idx line ends at
"fcst:"; "ens std dev" and any other suffix is skipped).
"""
import argparse, csv, datetime as dt, json, math, os, pathlib, sys, time, urllib.request
from multiprocessing import Pool
import numpy as np
import eccodes

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from stations import stations, ROOT

OUT = ROOT / "data/stage_a"
DAYS = [dt.date(2025, 12, 1) + dt.timedelta(days=i) for i in range(90)]   # 2025-12-01 .. 2026-02-28
LEADS = list(range(1, 25))
UA = {"User-Agent": "Mozilla/5.0 (forecast verification research script)"}

def url(model, day, lead):
    d = day.strftime("%Y%m%d")
    if model == "hrrr":
        return f"https://noaa-hrrr-bdp-pds.s3.amazonaws.com/hrrr.{d}/conus/hrrr.t12z.wrfsfcf{lead:02d}.grib2"
    return f"https://noaa-nbm-grib2-pds.s3.amazonaws.com/blend.{d}/12/core/blend.t12z.core.f{lead:03d}.co.grib2"

WANT = {"hrrr": {"TMP:2 m above ground": "t2", "UGRD:10 m above ground": "u10", "VGRD:10 m above ground": "v10"},
        "nbm": {"TMP:2 m above ground": "t2", "WIND:10 m above ground": "wspd"}}

def get(u, rng=None, tries=6):
    for k in range(tries):
        try:
            h = dict(UA)
            if rng: h["Range"] = f"bytes={rng[0]}-{rng[1]}"
            with urllib.request.urlopen(urllib.request.Request(u, headers=h), timeout=60) as r:
                return r.read()
        except Exception as e:
            if getattr(e, "code", None) == 404:
                raise FileNotFoundError(u)
            time.sleep(min(30, 2 ** k))
    raise RuntimeError(f"failed after {tries}: {u}")

def ranges(model, day, lead, extra=()):
    """Byte ranges of the wanted messages, from the .idx. Deterministic messages only (line ends at 'fcst:')."""
    lines = get(url(model, day, lead) + ".idx").decode().strip().splitlines()
    rows = [l.split(":") for l in lines]
    out = {}
    want = dict(WANT[model]); want.update(dict(extra))
    for i, r in enumerate(rows):
        key = f"{r[3]}:{r[4]}"
        suffix = ":".join(r[6:]).strip(":")
        if key in want and suffix == "" and want[key] not in out:
            start = int(r[1]); end = int(rows[i + 1][1]) - 1 if i + 1 < len(rows) else None
            out[want[key]] = (start, end)
    missing = set(want.values()) - set(out)
    if missing:
        raise KeyError(f"{model} {day} f{lead}: missing {sorted(missing)}")
    return out

def decode(buf):
    h = eccodes.codes_new_from_message(buf)
    try:
        ni, nj = eccodes.codes_get(h, "Ni"), eccodes.codes_get(h, "Nj")
        v = eccodes.codes_get_values(h).reshape(nj, ni).copy()
        # NBM is stored boustrophedonically (alternativeRowScanning = 1): every second row runs the other way.
        # eccodes returns the values in storage order but the latitudes/longitudes in regular order, so the odd
        # rows are flipped here to line up with them (checked: smooth fields, station values match HRRR/obs;
        # found 6 Dec before any result was reported). HRRR has alternativeRowScanning = 0.
        if eccodes.codes_get(h, "alternativeRowScanning") == 1:
            assert eccodes.codes_get(h, "iScansNegatively") == 0 and eccodes.codes_get(h, "jPointsAreConsecutive") == 0
            v[1::2] = v[1::2, ::-1]
        return h, v
    except Exception:
        eccodes.codes_release(h); raise

# ---------------------------------------------------------------- station weights (computed once per model grid)
def weights_for(lat2, lon2, st):
    """Bilinear weights in grid-index space: invert the quad of the 4 surrounding grid points (Newton), plus nearest."""
    res = []
    for s in st:
        d2 = (lat2 - s["lat"]) ** 2 + ((lon2 - s["lon"]) * math.cos(math.radians(s["lat"]))) ** 2
        j, i = np.unravel_index(np.argmin(d2), d2.shape)
        best = None
        for j0 in (j - 1, j):
            for i0 in (i - 1, i):
                P = [(lat2[j0 + a, i0 + b], lon2[j0 + a, i0 + b]) for a, b in ((0, 0), (0, 1), (1, 0), (1, 1))]
                c = math.cos(math.radians(s["lat"]))
                X = np.array([(p[1] - s["lon"]) * c for p in P]); Y = np.array([p[0] - s["lat"] for p in P])
                u = v = 0.5
                for _ in range(30):   # solve bilinear(u along i, v along j) == (0, 0)
                    w = np.array([(1 - u) * (1 - v), u * (1 - v), (1 - u) * v, u * v])
                    fx, fy = w @ X, w @ Y
                    dxu = (1 - v) * (X[1] - X[0]) + v * (X[3] - X[2]); dxv = (1 - u) * (X[2] - X[0]) + u * (X[3] - X[1])
                    dyu = (1 - v) * (Y[1] - Y[0]) + v * (Y[3] - Y[2]); dyv = (1 - u) * (Y[2] - Y[0]) + u * (Y[3] - Y[1])
                    det = dxu * dyv - dxv * dyu
                    du = (fx * dyv - fy * dxv) / det; dv = (fy * dxu - fx * dyu) / det
                    u -= du; v -= dv
                    if abs(du) + abs(dv) < 1e-10: break
                if -1e-6 <= u <= 1 + 1e-6 and -1e-6 <= v <= 1 + 1e-6:
                    best = (j0, i0, u, v)
        assert best, f"no enclosing cell for {s['id']}"
        j0, i0, u, v = best
        w = np.array([(1 - u) * (1 - v), u * (1 - v), (1 - u) * v, u * v])
        idx = [(j0, i0), (j0, i0 + 1), (j0 + 1, i0), (j0 + 1, i0 + 1)]
        res.append(dict(idx=idx, w=w, near=(int(j), int(i))))
    return res

def grid_weights(model):
    cache = OUT / f"weights_{model}.json"
    if cache.exists():
        return json.load(open(cache))
    day, lead = DAYS[0], 1
    rg = ranges(model, day, lead)
    h, v = decode(get(url(model, day, lead), rg["t2"]))
    lat = eccodes.codes_get_array(h, "latitudes").reshape(v.shape)
    lon = eccodes.codes_get_array(h, "longitudes").reshape(v.shape)
    eccodes.codes_release(h)
    lon = np.where(lon > 180, lon - 360, lon)
    st = stations()
    W = weights_for(lat, lon, st)
    out = {"shape": list(v.shape), "stations": [s["id"] for s in st],
           "w": [{"idx": [list(map(int, p)) for p in x["idx"]], "w": [float(a) for a in x["w"]], "near": list(x["near"])} for x in W],
           "grid_latlon_at_near": [[float(lat[tuple(x["near"])]), float(lon[tuple(x["near"])])] for x in W]}
    json.dump(out, open(cache, "w"), indent=1)
    return out

def sample(v, W):
    bil, near = [], []
    for x in W["w"]:
        vals = np.array([v[j, i] for j, i in x["idx"]])
        bil.append(float(vals @ np.array(x["w"])) if np.all(np.isfinite(vals)) and np.all(vals < 9e20) else float("nan"))
        nv = v[x["near"][0], x["near"][1]]
        near.append(float(nv) if np.isfinite(nv) and nv < 9e20 else float("nan"))
    return bil, near

# ---------------------------------------------------------------- one task
W_ALL = {}
def task(args):
    model, day, lead = args
    try:
        rg = ranges(model, day, lead)
        W = W_ALL[model]
        fields = {}
        for name, r in rg.items():
            h, v = decode(get(url(model, day, lead), r))
            eccodes.codes_release(h)
            assert list(v.shape) == W["shape"], (model, day, lead, v.shape)
            fields[name] = sample(v, W)
        rows = []
        valid = dt.datetime(day.year, day.month, day.day, 12) + dt.timedelta(hours=lead)
        for k, sid in enumerate(W["stations"]):
            r = dict(model=model, init=f"{day:%Y-%m-%d}T12", lead=lead, valid=valid.strftime("%Y-%m-%dT%H"), station=sid)
            if model == "hrrr":
                r["t2_K"], r["t2_K_near"] = fields["t2"][0][k], fields["t2"][1][k]
                u, v_ = fields["u10"][0][k], fields["v10"][0][k]
                un, vn = fields["u10"][1][k], fields["v10"][1][k]
                r["wspd_ms"], r["wspd_ms_near"] = math.hypot(u, v_), math.hypot(un, vn)
            else:
                r["t2_K"], r["t2_K_near"] = fields["t2"][0][k], fields["t2"][1][k]
                r["wspd_ms"], r["wspd_ms_near"] = fields["wspd"][0][k], fields["wspd"][1][k]
            rows.append(r)
        return ("ok", args, rows)
    except Exception as e:
        return ("fail", args, repr(e))

def init_worker(wa):
    W_ALL.update(wa)

COLS = ["model", "init", "lead", "valid", "station", "t2_K", "t2_K_near", "wspd_ms", "wspd_ms_near"]

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--workers", type=int, default=16); ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    wa = {m: grid_weights(m) for m in ("hrrr", "nbm")}
    # HRRR surface height at the stations, once (first day, f01)
    hgt_path = OUT / "hrrr_hgt.json"
    if not hgt_path.exists():
        rg = ranges("hrrr", DAYS[0], 1, extra=[("HGT:surface", "hgt")])
        h, v = decode(get(url("hrrr", DAYS[0], 1), rg["hgt"])); eccodes.codes_release(h)
        b, n = sample(v, wa["hrrr"])
        json.dump({"stations": wa["hrrr"]["stations"], "hgt_bilinear_m": b, "hgt_near_m": n}, open(hgt_path, "w"), indent=1)
    done = set()
    for m in ("hrrr", "nbm"):
        p = OUT / f"model_points_{m}.csv"
        if p.exists():
            for r in csv.DictReader(open(p)):
                done.add((m, r["init"][:10], int(r["lead"])))
    tasks = [(m, d, l) for m in ("hrrr", "nbm") for d in DAYS for l in LEADS if (m, f"{d:%Y-%m-%d}", l) not in done]
    if a.limit: tasks = tasks[:a.limit]
    print(f"{len(done)} tasks done, {len(tasks)} to go", flush=True)
    writers = {}
    files = {}
    for m in ("hrrr", "nbm"):
        p = OUT / f"model_points_{m}.csv"; new = not p.exists()
        files[m] = open(p, "a", newline=""); writers[m] = csv.DictWriter(files[m], fieldnames=COLS)
        if new: writers[m].writeheader()
    fail = open(OUT / "extract_failures.log", "a")
    t0 = time.time(); n = 0
    with Pool(a.workers, initializer=init_worker, initargs=(wa,)) as pool:
        for status, args, payload in pool.imap_unordered(task, tasks, chunksize=2):
            n += 1
            if status == "ok":
                for r in payload: writers[args[0]].writerow(r)
                files[args[0]].flush()
            else:
                fail.write(f"{args[0]} {args[1]} f{args[2]:02d} {payload}\n"); fail.flush()
            if n % 200 == 0:
                print(f"{n}/{len(tasks)} {time.time() - t0:.0f}s", flush=True)
    print(f"finished {n} tasks in {time.time() - t0:.0f}s", flush=True)

if __name__ == "__main__":
    main()
