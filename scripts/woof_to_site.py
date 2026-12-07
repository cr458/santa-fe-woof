#!/usr/bin/env python3
"""Turn one WOOF-ArWen 1 km run (surface extract) plus the same cycle's HRRR into the site's data files.

    /home/christopherren/sw_rain_2026/.venv/bin/python -I scripts/woof_to_site.py \
        pilot/sf48h_sfc.npz data/hrrr/hrrr_2026120518_sfc.npz web/v2/live

Contract: web/DATA_CONTRACT.md (v2). Writes manifest.json, f_<field>.png sprites (hourly frames), elev.png (WOOF's
own model ground), points.json, verify.json, and copies the static context files (DEMs, places, rivers, towns)
from web/v2/data/.

Honesty rules:
  - snow level and freezing level need upper-air fields this extract does not keep, so they are left out (listed in
    manifest.not_available) rather than estimated;
  - WOOF has no gust field; the `gust` slot carries WSPD10MAX, the strongest 10 m wind in the past hour, and is
    labelled so (missing at hour 0, when no hour has passed); HRRR's matching field is its hourly-max 10 m WIND;
  - cloud cover is not in the extract, so point `sky` is null;
  - temperatures at named places are moved from the model's 1 km ground to the place's real ground at 6.5 K/km
    (WOOF's scoreboard convention); HRRR gets the same treatment from its own 3 km ground;
  - the WOOF-minus-HRRR temperature map compares the two after moving HRRR to WOOF's ground at 6.5 K/km, so the
    map shows weather differences, not the two models' different terrain.
"""
import json, shutil, sys
from datetime import datetime, timezone
from pathlib import Path
import numpy as np
from PIL import Image
from scipy.spatial import Delaunay

ROOT = Path(__file__).resolve().parents[1]
src, hsrc, out = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
STATIC = ROOT / "web" / "v2" / "data"
out.mkdir(parents=True, exist_ok=True)

NX, NY = 174, 120
LAT0, LAT1, LON0, LON1 = 35.31, 36.39, -107.00, -105.07
DLAT, DLON = (LAT1 - LAT0) / NY, (LON1 - LON0) / NX
CLAT, CLON = (LAT0 + LAT1) / 2, (LON0 + LON1) / 2
FT, MPH, LAPSE_F_PER_M = 3.28084, 2.236936, 6.5e-3 * 1.8
COS = np.cos(np.radians(CLAT))

W = np.load(src)
H = np.load(hsrc)
files = [str(x) for x in W["files"]]
init = datetime.strptime(files[0][11:30], "%Y-%m-%d_%H_%M_%S").replace(tzinfo=timezone.utc)
NT = len(files)
hours = list(range(NT))
assert NT == H["t2"].shape[0], (NT, H["t2"].shape)
hmeta = json.loads(str(H["meta"]))
assert hmeta["cycle"].replace("T", " ")[:13] == init.strftime("%Y-%m-%d %H"), (hmeta["cycle"], init)


# ------------------------------------------------------------------ regridding (linear on a Delaunay triangulation)
def weights(slat, slon, tlat, tlon):
    sp = np.c_[((slon - CLON) * COS).ravel(), (slat - CLAT).ravel()]
    tp = np.c_[((tlon - CLON) * COS).ravel(), (tlat - CLAT).ravel()]
    tri = Delaunay(sp)
    s = tri.find_simplex(tp)
    T = tri.transform[s, :2]
    b = np.einsum("nij,nj->ni", T, tp - tri.transform[s, 2])
    w = np.c_[b, 1 - b.sum(1)]
    v = tri.simplices[s]
    w[s < 0] = np.nan
    return v, w, tlat.shape

def apply(wt, a):
    v, w, shp = wt
    return (a.ravel()[v] * w).sum(1).reshape(shp)

glat = (LAT1 - (np.arange(NY) + 0.5) * DLAT)[:, None] * np.ones((1, NX))
glon = (LON0 + (np.arange(NX) + 0.5) * DLON)[None, :] * np.ones((NY, 1))
WG = weights(W["XLAT"][0], W["XLONG"][0], glat, glon)
HG = weights(H["lat"], H["lon"], glat, glon)
assert np.isfinite(WG[1]).all(), "lattice falls outside the WOOF grid"
assert np.isfinite(HG[1]).all(), "lattice falls outside the cropped HRRR grid"

# ------------------------------------------------------------------ WOOF fields, native grid, US units
T2F = (W["T2"] - 273.15) * 1.8 + 32
ca, sa = W["COSALPHA"], W["SINALPHA"]
UE = W["U10"] * ca - W["V10"] * sa          # earth-relative (WRF convention)
VE = W["V10"] * ca + W["U10"] * sa
WMAX = W["WSPD10MAX"] * MPH
WMAX[0] = np.nan                              # no hour has passed at the start
SNOW = W["SNOWFALLAC"] / 25.4                 # run-total snowfall depth, mm -> in
PREC = (W["RAINNC"] + W["RAINC"]) / 25.4      # run-total water, mm -> in
def es(tk): return 611.2 * np.exp(17.67 * (tk - 273.15) / (tk - 29.65))
E = W["Q2"] * W["PSFC"] / (0.622 + W["Q2"])
RH = np.clip(100 * E / es(W["T2"]), 0, 100)
HGT = W["HGT"][0]

def wind_chill(tf, v):
    wc = 35.74 + 0.6215 * tf - 35.75 * np.power(np.maximum(v, 0), 0.16) + 0.4275 * tf * np.power(np.maximum(v, 0), 0.16)
    return np.where((tf <= 50) & (v >= 3), np.minimum(wc, tf), tf)

# HRRR, its own 3 km grid
HT2F = (H["t2"] - 273.15) * 1.8 + 32
HWMAX = H["wmax"] * MPH
HSNOW = H["asnow"] * 39.3701
HHGT = H["hgt"]

# ------------------------------------------------------------------ onto the site lattice
g = {k: [] for k in ["t2", "wspd", "gust", "wdir", "snow", "precip", "rh", "wchill", "dt2", "dsnow"]}
zw = apply(WG, HGT)                    # WOOF model ground on the lattice (m)
zh = apply(HG, HHGT)                   # HRRR model ground on the lattice (m)
for t in hours:
    t2 = apply(WG, T2F[t]); ue = apply(WG, UE[t]); ve = apply(WG, VE[t])
    sp = np.hypot(ue, ve) * MPH
    g["t2"].append(t2); g["wspd"].append(sp)
    g["gust"].append(apply(WG, WMAX[t]) if t else np.full((NY, NX), np.nan))
    g["wdir"].append(np.degrees(np.arctan2(-ue, -ve)) % 360)
    sn = apply(WG, SNOW[t]); g["snow"].append(sn); g["precip"].append(apply(WG, PREC[t]))
    g["rh"].append(apply(WG, RH[t])); g["wchill"].append(wind_chill(t2, sp))
    ht2_on_woof_ground = apply(HG, HT2F[t]) - LAPSE_F_PER_M * (zw - zh)
    g["dt2"].append(t2 - ht2_on_woof_ground)
    g["dsnow"].append(sn - apply(HG, HSNOW[t]))

ENC = {   # field: (label, short, units, offset, scale, ramp, interp, note)
    "t2": ("Temperature", "temperature", "°F", -40.0, 0.5, "temp32", "linear", None),
    "wspd": ("Wind", "wind", "mph", 0.0, 0.5, "viridis", "linear", None),
    "gust": ("Max wind, past hour", "max wind", "mph", 0.0, 0.5, "viridis", "linear",
             "WOOF WSPD10MAX: the strongest 10 m wind in the past hour (not a gust); none at the start"),
    "wdir": ("Wind direction", "wind direction", "° from", 0.0, 2.0, "none", "nearest", None),
    "snow": ("New snow since run start", "new snow", "in", 0.0, 0.2, "blues", "linear", "WOOF SNOWFALLAC (snowfall depth)"),
    "precip": ("Water since run start", "water", "in", 0.0, 0.01, "blues", "linear", "WOOF RAINNC + RAINC"),
    "rh": ("Relative humidity", "humidity", "%", 0.0, 0.5, "viridis", "linear", "from 2 m mixing ratio, surface pressure and temperature"),
    "wchill": ("Wind chill", "wind chill", "°F", -60.0, 0.5, "temp32", "linear", "NWS 2001 formula, 10 m wind"),
    "dt2": ("Temperature, WOOF minus HRRR", "temperature vs HRRR", "°F", -15.0, 0.12, "div0", "linear",
            "HRRR moved to WOOF's ground at 6.5 K/km before differencing"),
    "dsnow": ("New snow, WOOF minus HRRR", "snow vs HRRR", "in", -15.0, 0.12, "div0", "linear", "HRRR ASNOW"),
}
meta_f = {}
for k, (label, short, units, off, sc, ramp, interp, note) in ENC.items():
    stack = np.concatenate(g[k], axis=0)
    b = np.where(np.isfinite(stack), np.clip(np.round((stack - off) / sc), 0, 254), 255).astype(np.uint8)
    Image.fromarray(b, "L").save(out / f"f_{k}.png", optimize=True)
    fin = stack[np.isfinite(stack)]
    meta_f[k] = dict(label=label, short=short, units=units, file=f"f_{k}.png", offset=off, scale=sc, missing=255, ramp=ramp,
                     interp=interp, min=round(float(fin.min()), 2), max=round(float(fin.max()), 2),
                     frame0_sum=int(b[:NY].astype(np.int64).sum()))
    if note: meta_f[k]["note"] = note
eb = np.clip(np.round((zw * FT - 4000) / 40), 0, 254).astype(np.uint8)
Image.fromarray(eb, "L").save(out / "elev.png", optimize=True)

# ------------------------------------------------------------------ named places: hourly, at their real ground
P0 = json.loads((STATIC / "points.json").read_text())["points"]
plat = np.array([p["lat"] for p in P0]); plon = np.array([p["lon"] for p in P0])
WP = weights(W["XLAT"][0], W["XLONG"][0], plat, plon)
HP = weights(H["lat"], H["lon"], plat, plon)
zmp, zhp = apply(WP, HGT), apply(HP, HHGT)
def tdew_f(e):
    l = np.log(e / 611.2)
    return 243.5 * l / (17.67 - l) * 1.8 + 32
def rh_from(tf, tdf):
    tc, dc = (tf - 32) / 1.8, (tdf - 32) / 1.8
    return 100 * np.exp(17.67 * dc / (dc + 243.5) - 17.67 * tc / (tc + 243.5))
pts = []
r1 = lambda x: None if not np.isfinite(x) else round(float(x), 1)
r2 = lambda x: None if not np.isfinite(x) else round(float(x), 2)
for i, p in enumerate(P0):
    zt = p["elev_ft"] / FT
    S = {k: [] for k in ["t", "td", "rh", "wspd", "gust", "wdir", "sky", "snow_hr", "snow_acc", "precip_acc", "snowlvl",
                         "wchill", "wx", "hrrr_t", "hrrr_gust", "hrrr_snow_acc"]}
    prev_sn = prev_pr = 0.0
    for t in hours:
        pick = lambda a: float(apply(WP, a)[i])
        hpick = lambda a: float(apply(HP, a)[i])
        tt = pick(T2F[t]) - LAPSE_F_PER_M * (zt - zmp[i])
        td = min(float(tdew_f(pick(E[t]))), tt)
        ue, ve = pick(UE[t]), pick(VE[t]); sp = float(np.hypot(ue, ve) * MPH)
        sn, pr = pick(SNOW[t]), pick(PREC[t])
        sh, ph = max(0.0, sn - prev_sn), max(0.0, pr - prev_pr); prev_sn, prev_pr = sn, pr
        S["t"].append(r1(tt)); S["td"].append(r1(td)); S["rh"].append(int(round(float(np.clip(rh_from(tt, td), 0, 100)))))
        S["wspd"].append(r1(sp)); S["gust"].append(r1(pick(WMAX[t])) if t else None)
        S["wdir"].append(int(round(float(np.degrees(np.arctan2(-ue, -ve)) % 360))))
        S["sky"].append(None); S["snowlvl"].append(None)
        S["snow_hr"].append(r2(sh)); S["snow_acc"].append(r1(sn)); S["precip_acc"].append(r2(pr))
        S["wchill"].append(r1(float(wind_chill(np.array(tt), np.array(sp)))))
        S["wx"].append("SN" if sh >= 0.05 else ("RA" if ph >= 0.01 else "--"))
        S["hrrr_t"].append(r1(hpick(HT2F[t]) - LAPSE_F_PER_M * (zt - zhp[i])))
        S["hrrr_gust"].append(r1(hpick(HWMAX[t])) if t else None)
        S["hrrr_snow_acc"].append(r1(hpick(HSNOW[t])))
    q = {k: p[k] for k in ["id", "name", "short", "kind", "lat", "lon", "elev_ft"]}
    q["model_ground_ft"] = int(round(zmp[i] * FT)); q["hrrr_ground_ft"] = int(round(zhp[i] * FT)); q["series"] = S
    pts.append(q)

# ------------------------------------------------------------------ manifest, verify, static copies
for f in ["places.json", "rivers.json", "towns.json", "dem_region.png", "dem_crest.png"]:
    shutil.copy2(STATIC / f, out / f)
m0 = json.loads((STATIC / "manifest.json").read_text())
manifest = {
    "schema": "sfwx.manifest/v1", "sample": False, "note": "Pilot run, not an official forecast",
    "model": "WOOF-ArWen 1 km", "driver": f"HRRR {init:%H}Z", "init": init.strftime("%Y-%m-%dT%H:%M:%SZ"),
    "tz": {"name": "MST", "offset_hours": -7},
    "frame_hours": hours, "series_hours": hours, "default_frame": 0,
    "grid": {"nx": NX, "ny": NY, "lat0": LAT0, "lat1": LAT1, "lon0": LON0, "lon1": LON1, "dlat": DLAT, "dlon": DLON,
             "dx_km": 1.0, "row0": "north", "cell": "centre"},
    "elev": {"file": "elev.png", "units": "ft", "offset": 4000.0, "scale": 40.0, "missing": 255, "note": "WOOF's own 1 km model ground"},
    "fields": meta_f,
    "not_available": {"snowlvl": "Snow level needs upper-air fields this pilot run did not keep.",
                      "sky": "Cloud cover was not kept from this pilot run."},
    "source": {"woof": str(src.name), "woof_frames": [files[0], files[-1]], "hrrr": hmeta["source"],
               "regrid": "linear on a Delaunay triangulation of each model's own grid points"},
    "points": "points.json", "places": "places.json", "dem": m0["dem"], "rivers": "rivers.json", "towns": "towns.json",
    "verify": "verify.json",
}
(out / "manifest.json").write_text(json.dumps(manifest, indent=1, ensure_ascii=False))
(out / "points.json").write_text(json.dumps({"schema": "sfwx.points/v1", "sample": False, "points": pts}, separators=(",", ":")))
(out / "verify.json").write_text(json.dumps({"schema": "sfwx.verify/v1", "sample": False, "rows": [],
    "note": "Scoring against stations starts once the forecast runs daily."}, indent=1))

# ------------------------------------------------------------------ report
print("init", init.isoformat(), "frames", NT)
for k, f in meta_f.items(): print(f"{k:7s} {f['min']:8.2f} {f['max']:8.2f} {f['units']}")
for q in pts:
    s = q["series"]
    print(f"{q['name'][:24]:24s} elev {q['elev_ft']:5d} model {q['model_ground_ft']:5d} hrrr {q['hrrr_ground_ft']:5d} | t {min(s['t']):5.1f}..{max(s['t']):5.1f} hrrr {min(s['hrrr_t']):5.1f}..{max(s['hrrr_t']):5.1f} | snow {s['snow_acc'][-1]:4.1f} hrrr {s['hrrr_snow_acc'][-1]:4.1f} | maxwind {max(x for x in s['gust'] if x is not None):4.1f}")
print("bytes", sum(f.stat().st_size for f in out.iterdir()))
