#!/usr/bin/env python3
"""Verify the WOOF tornado-case runs (24 Oct 2026) against MRMS, the surveyed path and HRRR.

    PY="/home/christopherren/sw_rain_2026/.venv/bin/python -I"
    $PY scripts/tornado/woof_check.py extract <run_dir> <tag> <out_dir>     # e.g. pilot/tornado/tor23 tor23 data/tornado
    $PY scripts/tornado/woof_check.py analyze <out_dir> <tag> [<tag> ...]

extract reads every wrfout_d01 (1 km, 15 min) and wrfout_d02 (333 m, 5 min) file of a run (read only; up to 8
worker processes) and writes <out_dir>/woof_<tag>_d0N.npz with 2D fields per output time:
- uh25_max   UP_HELI_MAX, WRF's 2-5 km AGL updraft helicity, maximum over the time steps since the previous output
- uh03_max   UP_HELI_MAX03 (0-3 km), same interval maximum
- wup_max    W_UP_MAX, maximum updraft over the interval (WRF nwp diagnostics)
- refc       composite reflectivity, column maximum of REFL_10CM (instantaneous), dBZ
- w16        maximum vertical velocity between 1 and 6 km AGL (instantaneous)
- zeta1      vertical vorticity at the lowest model level (instantaneous), s-1, and z1 its height AGL
- zeta01     maximum vertical vorticity between the ground and 1 km AGL (instantaneous)
- uh25_inst  2-5 km updraft helicity from the instantaneous fields at native resolution (this script's own sum,
             to check the method against UP_HELI_MAX)
- uh25_3km   the same sum after block-averaging u, v, w and heights to 3 km (9 x 9 cells at 333 m, 3 x 3 at 1 km):
             a resolution-matched diagnostic to compare with HRRR's 3 km MXUPHL thresholds; it is a snapshot every 5
             or 15 min, where HRRR's is a maximum over every time step in the hour, so it can only under-read HRRR's
UH definition (both grids): sum over model layers of w * zeta * dz between 2000 and 5000 m AGL, counting only layers
with w > 0 and zeta > 0 (as WRF's nwp_diagnostics UH), zeta = dv/dx - du/dy on the mass grid (grid-relative winds;
the curl is rotation-invariant), dz from the layer's w-level heights clipped to the 2-5 km band.
"""
from __future__ import annotations

import concurrent.futures as cf
import glob
import json
import math
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

G = 9.81
UTC = timezone.utc


def _block(a, n):
    """Mean over n x n horizontal blocks (last two axes), trimming the remainder."""
    ny, nx = a.shape[-2] // n * n, a.shape[-1] // n * n
    a = a[..., :ny, :nx]
    sh = a.shape[:-2] + (ny // n, n, nx // n, n)
    return a.reshape(sh).mean(axis=(-3, -1))


def _uh(u, v, w, zw_agl, dx):
    """2-5 km updraft helicity on a (nz, ny, nx) mass grid; zw_agl (nz+1, ny, nx) w-level heights AGL."""
    dvdx = np.gradient(v, dx, axis=2)
    dudy = np.gradient(u, dx, axis=1)
    zeta = dvdx - dudy
    lo = np.clip(zw_agl[:-1], 2000.0, 5000.0)
    hi = np.clip(zw_agl[1:], 2000.0, 5000.0)
    dz = hi - lo
    contrib = np.where((w > 0) & (zeta > 0), w * zeta, 0.0) * dz
    return contrib.sum(axis=0), zeta


def one_file(path):
    import netCDF4
    d = netCDF4.Dataset(path)
    d.set_auto_mask(False)
    g = lambda k: np.asarray(d.variables[k][0], dtype="f8")          # noqa: E731
    t = datetime.strptime("".join(c.decode() for c in d.variables["Times"][0]), "%Y-%m-%d_%H:%M:%S").replace(tzinfo=UTC)
    dx = float(d.DX)
    hgt = g("HGT")
    zw = (g("PH") + g("PHB")) / G                                   # (nz+1, ny, nx) w-level heights ASL
    zw_agl = zw - hgt[None]
    zm_agl = 0.5 * (zw_agl[:-1] + zw_agl[1:])
    U, V, W = g("U"), g("V"), g("W")
    u = 0.5 * (U[:, :, :-1] + U[:, :, 1:])
    v = 0.5 * (V[:, :-1, :] + V[:, 1:, :])
    w = 0.5 * (W[:-1] + W[1:])
    uh_inst, zeta = _uh(u, v, w, zw_agl, dx)
    n = int(round(3000.0 / dx))
    ub, vb, wb, zb = _block(u, n), _block(v, n), _block(w, n), _block(zw_agl, n)
    uh3, _ = _uh(ub, vb, wb, zb, 3000.0)
    refl = g("REFL_10CM")
    in16 = (zm_agl >= 1000) & (zm_agl <= 6000)
    in01 = zm_agl <= 1000
    out = {
        "time": t.timestamp(),
        "uh25_max": g("UP_HELI_MAX"), "uh03_max": g("UP_HELI_MAX03"), "wup_max": g("W_UP_MAX"),
        "refc": refl.max(axis=0), "w16": np.where(in16, w, -99).max(axis=0),
        "zeta1": zeta[0], "z1": zm_agl[0], "zeta01": np.where(in01, zeta, -1).max(axis=0),
        "uh25_inst": uh_inst, "uh25_3km": uh3,
    }
    out = {k: (np.asarray(x, "f4") if k != "time" else x) for k, x in out.items()}
    static = {"lat": g("XLAT"), "lon": g("XLONG"), "hgt": hgt, "dx": dx, "n_block": n,
              "lat3": _block(g("XLAT"), n), "lon3": _block(g("XLONG"), n)}
    d.close()
    return out, static


def extract(run_dir, tag, out_dir):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    for dom in ("d01", "d02"):
        files = sorted(glob.glob(str(Path(run_dir) / f"*wrfout_{dom}_*.nc")))
        assert files, (run_dir, dom)
        with cf.ProcessPoolExecutor(max_workers=8) as ex:
            res = list(ex.map(one_file, files))
        res.sort(key=lambda r: r[0]["time"])
        keys = [k for k in res[0][0] if k != "time"]
        arr = {k: np.stack([r[0][k] for r in res]) for k in keys}
        arr["time"] = np.array([r[0]["time"] for r in res])
        st = res[0][1]
        arr.update(lat=np.asarray(st["lat"], "f4"), lon=np.asarray(st["lon"], "f4"), hgt=np.asarray(st["hgt"], "f4"),
                   lat3=np.asarray(st["lat3"], "f4"), lon3=np.asarray(st["lon3"], "f4"),
                   dx=st["dx"], n_block=st["n_block"])
        dt = np.diff(arr["time"])
        assert np.all(dt > 0), dt
        np.savez_compressed(out_dir / f"woof_{tag}_{dom}.npz", **arr)
        print(f"{tag} {dom}: {len(files)} files, dx {st['dx']:.1f} m, block {st['n_block']}, "
              f"{datetime.fromtimestamp(arr['time'][0], UTC):%H:%M}-{datetime.fromtimestamp(arr['time'][-1], UTC):%H:%M} UTC, "
              f"step {np.median(dt) / 60:.0f} min", flush=True)


# ---------------------------------------------------------------------------------------------- analysis
def _hc():
    import importlib.util
    spec = importlib.util.spec_from_file_location("hrrr_check", Path(__file__).with_name("hrrr_check.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


UH_T = {"d01": 50.0, "d02": 150.0}      # m2/s2, native UP_HELI_MAX object threshold (UH grows with resolution)
GATE = {"d01": 12.0, "d02": 6.0}        # km from the motion-predicted position at each output step
OBS_MOTION = None                       # filled from analysis.json (MRMS cell motion, 5:30-7 pm)


def uh_objects(z, k, dom):
    from scipy import ndimage as ndi
    uh = z["uh25_max"][k]
    lab, n = ndi.label(uh >= UH_T[dom])
    out = []
    for i, sl in enumerate(ndi.find_objects(lab), start=1):
        m = lab[sl] == i
        w = np.where(m, uh[sl], 0.0)
        j = np.unravel_index(np.argmax(w), w.shape)
        out.append({"lat": float((w * z["lat"][sl]).sum() / w.sum()), "lon": float((w * z["lon"][sl]).sum() / w.sum()),
                    "uh_max": float(w[j]), "uh_lat": float(z["lat"][sl][j]), "uh_lon": float(z["lon"][sl][j]),
                    "cells": int(m.sum())})
    return out


def refl_object_at(z, k, lat, lon, hc, dxkm):
    """The 45 dBZ object (smoothed 1 km) containing, or nearest within 5 km of, a point: centroid and max dBZ."""
    from scipy import ndimage as ndi
    a = ndi.gaussian_filter(z["refc"][k], 1.0 / dxkm)
    lab, n = ndi.label(a >= 45)
    if n == 0:
        return None
    d = hc.gc_km(z["lat"], z["lon"], lat, lon)
    near = np.where((lab > 0) & (d <= 5), d, np.inf)
    if not np.isfinite(near).any():
        return None
    i = lab[np.unravel_index(np.argmin(near), near.shape)]
    m = lab == i
    w = np.where(m, a, 0)
    return {"lat": float((w * z["lat"]).sum() / w.sum()), "lon": float((w * z["lon"]).sum() / w.sum()),
            "max_dbz": float(a[m].max()), "area_km2": float(m.sum() * dxkm * dxkm)}


def track_meso(z, dom, hc):
    """Main-mesocyclone track: start from the strongest UH object whose UH-weighted centroid lies within GATE km of
    the path start at the output closest to 7:00 pm; then step through time to the strongest UH object within GATE km
    of the motion-predicted position (motion starts as the observed storm's and becomes the mean of the last two
    steps); stop when there is none. The storm can hold more than one rotating updraft; this follows the strongest."""
    T = z["time"]
    k7 = int(np.argmin(np.abs(T - hc.T_START.timestamp())))
    objs = uh_objects(z, k7, dom)
    cand = [o for o in objs if hc.gc_km(o["lat"], o["lon"], *hc.PATH_START) <= GATE[dom]]
    if not cand:                                    # nothing near the path at 7 pm: the strongest within 25 km,
        for kk in sorted(range(len(T)), key=lambda q: abs(T[q] - T[k7])):     # nearest output time first, 6:30-7:30
            if abs(T[kk] - T[k7]) > 1800:
                break
            cand = [o for o in uh_objects(z, kk, dom) if hc.dist_to_path_km(o["lat"], o["lon"]) <= hc.SEARCH_KM]
            if cand:
                k7 = kk
                break
    if not cand:
        return []
    start = max(cand, key=lambda o: o["uh_max"])
    ve, vn = OBS_MOTION
    track = {k7: start}
    for step in (-1, 1):
        prev, k, vel = start, k7 + step, [(ve, vn)]
        while 0 <= k < len(T):
            dt = (T[k] - T[k - step]) / 3600.0
            me, mn = np.mean([v[0] for v in vel[-2:]]), np.mean([v[1] for v in vel[-2:]])
            plat = prev["lat"] + mn * dt / 111.2
            plon = prev["lon"] + me * dt / (111.32 * math.cos(math.radians(prev["lat"])))
            ob = uh_objects(z, k, dom)
            if not ob:
                break
            cand = [q for q in ob if hc.gc_km(q["lat"], q["lon"], plat, plon) <= GATE[dom]]
            if not cand:
                break
            o = max(cand, key=lambda q: q["uh_max"])
            de = (o["lon"] - prev["lon"]) * 111.32 * math.cos(math.radians(prev["lat"])) / dt
            dn = (o["lat"] - prev["lat"]) * 111.2 / dt
            vel.append((de, dn))
            track[k] = prev = o
            k += step
    return [dict(time=float(T[k]), **track[k]) for k in sorted(track)]


def crossing(track, lat0, key_lat="lat", key_lon="lon"):
    """Time and longitude where a north-moving track crosses latitude lat0 (linear), or None."""
    for a, b in zip(track[:-1], track[1:]):
        if (a[key_lat] - lat0) * (b[key_lat] - lat0) <= 0 and a[key_lat] != b[key_lat]:
            f = (lat0 - a[key_lat]) / (b[key_lat] - a[key_lat])
            return a["time"] + f * (b["time"] - a["time"]), a[key_lon] + f * (b[key_lon] - a[key_lon])
    return None


def analyze(out_dir, tags):
    global OBS_MOTION
    hc = _hc()
    out_dir = Path(out_dir)
    A = json.loads((out_dir / "analysis.json").read_text())
    mo = A["mrms"]["motion_90min"]
    OBS_MOTION = (mo["speed_kmh"] * math.sin(math.radians(mo["toward_deg"])),
                  mo["speed_kmh"] * math.cos(math.radians(mo["toward_deg"])))
    obs = [{"time": datetime.fromisoformat(p["utc"]).timestamp(), "lat": p["lat"], "lon": p["lon"]}
           for p in A["mrms"]["track"]]
    lat0 = hc.PATH_START[0]
    ob_x = crossing(obs, lat0)
    res = {"obs_cross_path_lat": {"time_mdt": datetime.fromtimestamp(ob_x[0], UTC).astimezone(hc.MDT).strftime("%-I:%M %p"),
                                  "time": ob_x[0], "lon": ob_x[1]},
           "uh_thresholds_native": UH_T, "gates_km": GATE, "runs": {}}
    for tag in tags:
        R = {}
        for dom in ("d01", "d02"):
            z = np.load(out_dir / f"woof_{tag}_{dom}.npz")
            dxkm = float(z["dx"]) / 1000.0
            T = z["time"]
            dist = hc.dist_to_path_km(z["lat"], z["lon"])
            d3 = hc.dist_to_path_km(z["lat3"], z["lon3"])
            per = []
            for k in range(len(T)):
                m = dist <= hc.SEARCH_KM
                uh = np.where(m, z["uh25_max"][k], -1.0)
                j = np.unravel_index(np.argmax(uh), uh.shape)
                near5 = hc.gc_km(z["lat"], z["lon"], *hc.PATH_START) <= 5
                per.append({"time": float(T[k]), "mdt": datetime.fromtimestamp(T[k], UTC).astimezone(hc.MDT).strftime("%-I:%M"),
                            "uh_max_25km": float(uh[j]), "uh_lat": float(z["lat"][j]), "uh_lon": float(z["lon"][j]),
                            "uh_dist_start_km": float(hc.gc_km(z["lat"][j], z["lon"][j], *hc.PATH_START)),
                            "uh_bearing": hc.compass(float(hc.bearing_deg(hc.PATH_START[0], hc.PATH_START[1], z["lat"][j], z["lon"][j]))),
                            "uh3km_max_25km": float(np.where(d3 <= hc.SEARCH_KM, z["uh25_3km"][k], -1).max()),
                            "w16_max_25km": float(np.where(m, z["w16"][k], -99).max()),
                            "refc_max_10km": float(np.where(dist <= 10, z["refc"][k], -99).max()),
                            "zeta1_max_5km": float(np.where(near5, z["zeta1"][k], -1).max()),
                            "zeta01_max_5km": float(np.where(near5, z["zeta01"][k], -1).max())})
            tr = track_meso(z, dom, hc)
            if not tr:
                R[dom] = {"per_time": per, "meso_track": [], "note": "no UH object within 25 km of the path, 6:30-7:30 pm"}
                print(tag, dom, R[dom]["note"])
            else:
                for p in tr:
                    k = int(np.argmin(np.abs(T - p["time"])))
                    p["mdt"] = datetime.fromtimestamp(p["time"], UTC).astimezone(hc.MDT).strftime("%-I:%M")
                    p["dist_path_km"] = float(hc.dist_to_path_km(p["lat"], p["lon"]))
                    p["refl"] = refl_object_at(z, k, p["lat"], p["lon"], hc, dxkm)
                    dd = hc.gc_km(z["lat"], z["lon"], p["lat"], p["lon"]) <= 5
                    p["zeta1_max_5km"] = float(np.where(dd, z["zeta1"][k], -1).max())
                    p["w16_max_5km"] = float(np.where(dd, z["w16"][k], -99).max())
                    # observed cell position at the same time, and the along-track lag
                    ts = np.array([o["time"] for o in obs])
                    if ts[0] <= p["time"] <= ts[-1]:
                        olat, olon = np.interp(p["time"], ts, [o["lat"] for o in obs]), np.interp(p["time"], ts, [o["lon"] for o in obs])
                        p["obs_sep_km"] = float(hc.gc_km(p["lat"], p["lon"], olat, olon))
                x = crossing(tr, lat0)
                rc = [dict(time=p["time"], lat=p["refl"]["lat"], lon=p["refl"]["lon"]) for p in tr if p["refl"]]
                xr = crossing(rc, lat0) if len(rc) > 1 else None
                # rotating cells: UH objects (native threshold) inside the 1 km parent box, per output time, 6-8 pm
                pbx = A["parent_box"]
                n_cells = []
                for k in range(len(T)):
                    if not (datetime(2026, 10, 25, 0, tzinfo=UTC).timestamp() < T[k] <= datetime(2026, 10, 25, 2, tzinfo=UTC).timestamp()):
                        continue
                    ob = [o for o in uh_objects(z, k, dom) if o["cells"] * dxkm * dxkm >= 1.0
                          and pbx[0] <= o["lat"] <= pbx[1] and pbx[2] <= o["lon"] <= pbx[3]]
                    n_cells.append(len(ob))
                # closest approach of the meso track to the surveyed path (dense linear interpolation)
                tt = np.linspace(tr[0]["time"], tr[-1]["time"], 400)
                la = np.interp(tt, [p["time"] for p in tr], [p["lat"] for p in tr])
                lo = np.interp(tt, [p["time"] for p in tr], [p["lon"] for p in tr])
                dp = hc.dist_to_path_km(la, lo)
                i = int(np.argmin(dp))
                R[dom] = {"per_time": per, "meso_track": tr,
                          "meso_first": tr[0]["mdt"], "meso_last": tr[-1]["mdt"],
                          "closest_km": float(dp[i]), "closest_mdt": datetime.fromtimestamp(tt[i], UTC).astimezone(hc.MDT).strftime("%-I:%M %p"),
                          "closest_time": float(tt[i]),
                          "cross_path_lat": None if x is None else {
                              "time_mdt": datetime.fromtimestamp(x[0], UTC).astimezone(hc.MDT).strftime("%-I:%M %p"),
                              "timing_error_min": (x[0] - ob_x[0]) / 60.0, "timing_vs_tornado_min": (x[0] - hc.T_START.timestamp()) / 60.0,
                              "offset_east_km": (x[1] - hc.PATH_START[1]) * 111.32 * math.cos(math.radians(lat0))},
                          "cross_path_lat_refl": None if xr is None else {
                              "time_mdt": datetime.fromtimestamp(xr[0], UTC).astimezone(hc.MDT).strftime("%-I:%M %p"),
                              "timing_error_min": (xr[0] - ob_x[0]) / 60.0,
                              "offset_east_km": (xr[1] - hc.PATH_START[1]) * 111.32 * math.cos(math.radians(lat0))},
                          "rotating_cells_parent_box_6_8pm": {"min": int(min(n_cells)), "max": int(max(n_cells)),
                                                              "median": float(np.median(n_cells))}}
            # HRRR-style track match with the 3 km-equivalent UH: hourly max of the snapshots in each window
            hits = n = 0
            for p in obs:
                t = p["time"]
                v_end = math.ceil((t - 1) / 3600.0) * 3600.0
                sel = (T > v_end - 3600) & (T <= v_end)
                if not sel.any() or T[0] > v_end - 3600 + 1:            # window must lie inside the run
                    continue
                a3 = z["uh25_3km"][sel].max(0)
                dd = hc.gc_km(z["lat3"], z["lon3"], p["lat"], p["lon"]) <= 15
                if not dd.any():
                    continue
                n += 1
                hits += bool(a3[dd].max() >= 25)
            R[dom]["track_match_3km"] = {"hits": hits, "n": n, "share": round(hits / n, 2) if n else None}
            # 6-8 pm peaks within 25 km: native and 3 km-equivalent (hourly windows)
            for name, h0 in (("6-7 pm", 0), ("7-8 pm", 1)):
                t0 = datetime(2026, 10, 25, h0, tzinfo=UTC).timestamp()
                sel = (T > t0) & (T <= t0 + 3600)
                a3 = np.where(d3 <= hc.SEARCH_KM, z["uh25_3km"][sel].max(0), -1)
                j3 = np.unravel_index(np.argmax(a3), a3.shape)
                R[dom].setdefault("windows", {})[name] = {
                    "uh_native_max_25km": float(np.where(dist <= hc.SEARCH_KM, z["uh25_max"][sel].max(0), -1).max()),
                    "uh3km_max_25km": float(a3[j3]), "uh3km_dist_km": float(d3[j3]),
                    "uh3km_bearing": hc.compass(float(hc.bearing_deg(hc.PATH_START[0], hc.PATH_START[1], z["lat3"][j3], z["lon3"][j3])))}
        res["runs"][tag] = R
    (out_dir / "woof_analysis.json").write_text(json.dumps(res, indent=1, default=float))
    for tag, R in res["runs"].items():
        for dom, r in R.items():
            if not r["meso_track"]:
                print(tag, dom, r["note"], "| match3km", r["track_match_3km"], "|", r["windows"])
                continue
            print(tag, dom, "meso", r["meso_first"], "-", r["meso_last"], "closest", round(r["closest_km"], 1), "km at",
                  r["closest_mdt"], "| cross", r["cross_path_lat"], "| refl cross", r["cross_path_lat_refl"],
                  "| cells", r["rotating_cells_parent_box_6_8pm"], "| match3km", r["track_match_3km"], "|", r["windows"])
            for p in r["meso_track"]:
                print(f"   {p['mdt']:>5} meso ({p['lat']:.3f},{p['lon']:.3f}) d={p['dist_path_km']:5.1f} UH {p['uh_max']:5.0f} "
                      f"cells {p['cells']:4d} zeta1 {p['zeta1_max_5km']:.4f} w {p['w16_max_5km']:4.1f} "
                      f"obs_sep {p.get('obs_sep_km', float('nan')):5.1f} refl {None if p['refl'] is None else round(p['refl']['max_dbz'])}")
    print("observed cell crosses the path-start latitude at", res["obs_cross_path_lat"]["time_mdt"])


if __name__ == "__main__":
    if sys.argv[1] == "extract":
        extract(sys.argv[2], sys.argv[3], sys.argv[4])
    elif sys.argv[1] == "analyze":
        analyze(sys.argv[2], sys.argv[3:])
    else:
        raise SystemExit(__doc__)
