#!/usr/bin/env python3
"""Sample data for the Santa Fe forecast templates.

A made-up 48 h winter storm drawn on real terrain (Terrarium / Mapzen DEM tiles). It is NOT a
forecast: it only exercises the data contract in web/DATA_CONTRACT.md so the page templates
have realistic numbers to draw.

    /home/christopherren/sw_rain_2026/.venv/bin/python -I scripts/make_sample.py

v2 (5 Dec 2026): the decided 1 km domain, 35.31-36.39N x 107.00-105.07W (174 x 120 cells). Writes web/v2/data/:
manifest.json, points.json, places.json, verify.json, f_<field>.png (value-encoded sprite sheets), elev.png,
dem_region.png (drawing + real-ground DEM, 4 px per km), dem_crest.png (real ground near the crest),
rivers.json (Natural Earth 10m centrelines) and towns.json (Census TIGER/Line 2024 places, simplified).
The pages draw terrain themselves (contours, hachures) from dem_region.png, so there are no basemap images.
"""
import io
import json
import math
import sys
import time
import urllib.request
from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "web" / "v2" / "data"
CACHE = ROOT / "cache" / "terrarium"
OUT.mkdir(parents=True, exist_ok=True)
CACHE.mkdir(parents=True, exist_ok=True)

# ----------------------------------------------------------------------------- grid
NX, NY = 174, 120            # the decided 1 km domain
LAT0, LAT1 = 35.31, 36.39
LON0, LON1 = -107.00, -105.07
DLAT = (LAT1 - LAT0) / NY    # 0.009 deg = 1.00 km
DLON = (LON1 - LON0) / NX    # 0.01109 deg = 1.00 km at 35.85N
CLAT, CLON = (LAT0 + LAT1) / 2, (LON0 + LON1) / 2
CREST = dict(clat=35.800, clon=-105.790, km=30)   # fine real-ground DEM around the ski basin
BASE_PX = 840                                       # crest DEM samples across
K = 8                                               # DEM samples per 1 km cell for the model-terrain block mean

INIT = "2026-12-06T12:00:00Z"   # Sat 6 Dec 05:00 MST
HOURS = np.arange(49)
FRAMES = np.arange(0, 49, 3)
TZ_OFFSET = -7
FT = 3.28084
RNG = np.random.default_rng(20261206)


def box(clat, clon, km):
    dlat = km / 2 / 111.195
    dlon = dlat / math.cos(math.radians(clat))
    return clat - dlat, clat + dlat, clon - dlon, clon + dlon


# ----------------------------------------------------------------------------- terrain
def tile(z, x, y):
    f = CACHE / f"{z}_{x}_{y}.png"
    if not f.exists():
        url = f"https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png"
        req = urllib.request.Request(url, headers={"User-Agent": "terrain-sample-script/0.1"})
        for attempt in range(4):
            try:
                f.write_bytes(urllib.request.urlopen(req, timeout=60).read())
                break
            except Exception as e:  # noqa: BLE001
                print("retry", url, e, file=sys.stderr)
                time.sleep(2 + attempt * 3)
    a = np.asarray(Image.open(f).convert("RGB"), dtype=np.float64)
    return a[..., 0] * 256 + a[..., 1] + a[..., 2] / 256 - 32768


def merc(lat, lon, z):
    n = 256 * 2 ** z
    x = (lon + 180) / 360 * n
    phi = np.radians(lat)
    y = (1 - np.log(np.tan(phi) + 1 / np.cos(phi)) / math.pi) / 2 * n
    return x, y


def dem_sampler(lat0, lat1, lon0, lon1, z):
    x0, y1 = merc(lat0, lon0, z)
    x1, y0 = merc(lat1, lon1, z)
    tx0, tx1, ty0, ty1 = int(x0 // 256), int(x1 // 256), int(y0 // 256), int(y1 // 256)
    rows = []
    for ty in range(ty0, ty1 + 1):
        rows.append(np.concatenate([tile(z, tx, ty) for tx in range(tx0, tx1 + 1)], axis=1))
    mosaic = np.concatenate(rows, axis=0)

    def sample(lat, lon):
        x, y = merc(np.atleast_1d(np.asarray(lat, dtype=float)), np.atleast_1d(np.asarray(lon, dtype=float)), z)
        return ndimage.map_coordinates(mosaic, [y - ty0 * 256 - 0.5, x - tx0 * 256 - 0.5], order=1, mode="nearest")

    return sample


def grid_ll(lat0, lat1, lon0, lon1, ny, nx=None):
    """cell-centre lat/lon, row 0 = north"""
    nx = ny if nx is None else nx
    lats = lat1 - (np.arange(ny) + 0.5) * (lat1 - lat0) / ny
    lons = lon0 + (np.arange(nx) + 0.5) * (lon1 - lon0) / nx
    return np.meshgrid(lats, lons, indexing="ij")


def hillshade(z, dx, az=315, alt=42, zf=1.6):
    gy, gx = np.gradient(z * zf, dx)
    dzdx, dzdn = gx, -gy            # east, north
    slope = np.arctan(np.hypot(dzdx, dzdn))
    aspect = np.arctan2(-dzdx, -dzdn)   # direction the slope faces, radians from north (clockwise)
    azr, altr = math.radians(az), math.radians(alt)
    hs = np.sin(altr) * np.cos(slope) + np.cos(altr) * np.sin(slope) * np.cos(azr - aspect)
    # soft second light from the west keeps shadowed slopes readable
    hs2 = np.sin(altr) * np.cos(slope) + np.cos(altr) * np.sin(slope) * np.cos(math.radians(270) - aspect)
    return np.clip(0.75 * hs + 0.25 * hs2, 0, 1)


def contour_png(zft, interval, index, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    n = zft.shape[0]
    fig = plt.figure(figsize=(n / 100, n / 100), dpi=100)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_axis_off()
    zs = ndimage.gaussian_filter(zft, 1.2)
    lo, hi = math.floor(zs.min() / interval) * interval, math.ceil(zs.max() / interval) * interval
    levels = np.arange(lo, hi + interval, interval)
    minor = [v for v in levels if v % index]
    major = [v for v in levels if v % index == 0]
    yy, xx = np.mgrid[0:n, 0:n] + 0.5
    ax.contour(xx, yy, zs, levels=minor, colors="k", linewidths=0.45, antialiased=True)
    ax.contour(xx, yy, zs, levels=major, colors="k", linewidths=1.05, antialiased=True)
    ax.set_xlim(0, n)
    ax.set_ylim(n, 0)
    ax.set_aspect("auto")
    buf = io.BytesIO()
    fig.savefig(buf, format="png", transparent=True, dpi=100)
    plt.close(fig)
    im = Image.open(buf).convert("RGBA")
    a = np.asarray(im)[..., 3]
    Image.fromarray(a, mode="L").save(path, optimize=True)   # alpha only: pages tint it


print("terrain ...", flush=True)
sample_r = dem_sampler(LAT0, LAT1, LON0, LON1, 11)
la, lo = grid_ll(LAT0, LAT1, LON0, LON1, NY * K, NX * K)
z_base = sample_r(la, lo)                                   # ~125 m samples
z1k = z_base.reshape(NY, K, NX, K).mean(axis=(1, 3))        # 1 km model terrain = block mean
z_draw = ndimage.gaussian_filter(z_base.reshape(NY * 4, K // 4, NX * 4, K // 4).mean(axis=(1, 3)), 0.6)   # 250 m
c0, c1, c2, c3 = box(CREST["clat"], CREST["clon"], CREST["km"])
sample_c = dem_sampler(c0, c1, c2, c3, 12)
la_c, lo_c = grid_ll(c0, c1, c2, c3, BASE_PX)
z_c = sample_c(la_c, lo_c)

# ----------------------------------------------------------------------------- points
POINTS = [
    # id, name, short (<=10), kind, lat, lon, snap-to-peak
    ("plaza", "Santa Fe Plaza", "PLAZA", "town", 35.6870, -105.9378, False),
    ("skibase", "Ski Santa Fe base", "SKI BASE", "base", 35.7960, -105.8013, False),
    ("deception", "Deception Peak", "DECEPTION", "peak", 35.79428, -105.7731, True),
    ("lake", "Lake Peak", "LAKE PK", "peak", 35.79641, -105.7711, True),
    ("baldy", "Santa Fe Baldy", "SF BALDY", "peak", 35.83223, -105.7581, True),
    ("tesuque", "Tesuque Peak (Aspen Vista)", "TESUQUE PK", "peak", 35.78502, -105.7816, True),
    ("snotel922", "Santa Fe SNOTEL 922", "SNOTEL 922", "snotel", 35.772, -105.785, False),
    ("truchas", "Truchas Peak", "TRUCHAS", "peak", 35.96248, -105.6450, True),
    ("losalamos", "Los Alamos", "LOS ALAMOS", "town", 35.88137, -106.2989, False),
    ("vallegrande", "Valle Grande (Valles Caldera)", "VALLE GRDE", "valley", 35.8580, -106.4870, False),
    ("pecos", "Pecos", "PECOS", "town", 35.57452, -105.6752, False),
    ("espanola", "Española", "ESPANOLA", "town", 35.99109, -106.0808, False),
]
pts = []
for pid, name, short, kind, plat, plon, snap in POINTS:
    s13 = dem_sampler(plat - 0.004, plat + 0.004, plon - 0.005, plon + 0.005, 13)   # ~15 m DEM around the point
    if snap:   # snap to the highest DEM cell within ~90 m (Deception and Lake Peak are only ~300 m apart)
        g = np.linspace(-0.0008, 0.0008, 17)
        LA, LO = np.meshgrid(plat + g, plon + g / math.cos(math.radians(plat)), indexing="ij")
        zz = s13(LA, LO)
        i = np.unravel_index(np.argmax(zz), zz.shape)
        plat, plon, elev = float(LA[i]), float(LO[i]), float(zz[i])
    else:
        elev = float(s13(plat, plon)[0])
    if pid == "snotel922":
        elev = 11480 / FT   # station metadata elevation
    pts.append(dict(id=pid, name=name, short=short, kind=kind, lat=round(plat, 5), lon=round(plon, 5),
                    elev_ft=int(round(elev * FT / 10) * 10)))

# ----------------------------------------------------------------------------- gazetteer (search list) and real-ground DEMs
SLUG = {"plaza": "santa-fe-plaza", "skibase": "ski-santa-fe", "deception": "deception-peak", "lake": "lake-peak",
        "baldy": "santa-fe-baldy", "tesuque": "tesuque-peak", "snotel922": "santa-fe-snotel", "truchas": "truchas-peak",
        "losalamos": "los-alamos", "vallegrande": "valle-grande", "pecos": "pecos", "espanola": "espanola"}
ALIAS = {"plaza": ["santa fe", "downtown"], "skibase": ["ski basin", "ski santa fe base"], "baldy": ["baldy"],
         "tesuque": ["aspen vista summit"], "snotel922": ["snotel 922"], "vallegrande": ["valles caldera"],
         "espanola": ["espanola"]}
EXTRA = [  # slug, name, kind, lat, lon, aliases (Nominatim/OSM; Winsor = Trail 254 start at the Ski Santa Fe lot)
    ("aspen-vista", "Aspen Vista trailhead", "trailhead", 35.77724, -105.8107, ["aspen vista"]),
    ("hyde-park", "Hyde Memorial State Park", "park", 35.73697, -105.8361, ["hyde park"]),
    ("winsor-trailhead", "Winsor trailhead (Ski Santa Fe lot)", "trailhead", 35.7963, -105.8030, ["winsor", "trail 254"]),
    ("canyon-road", "Canyon Road", "neighbourhood", 35.68159, -105.9281, []),
    ("tesuque", "Tesuque", "village", 35.76242, -105.9323, ["tesuque village"]),
    ("eldorado", "Eldorado", "neighbourhood", 35.5290, -105.9310, ["eldorado at santa fe"]),
    ("taos", "Taos", "town", 36.40724, -105.5731, []),                        # outside the grid (north)
    ("albuquerque", "Albuquerque", "city", 35.08449, -106.6504, ["abq"]),     # outside the grid (south-west)
]
places = [dict(slug=SLUG[q["id"]], name=q["name"], kind=q["kind"], lat=q["lat"], lon=q["lon"], elev_ft=q["elev_ft"],
               point=q["id"], aliases=ALIAS.get(q["id"], [])) for q in pts]
for slug, name, kind, plat, plon, al in EXTRA:
    s13 = dem_sampler(plat - 0.004, plat + 0.004, plon - 0.005, plon + 0.005, 13)
    places.append(dict(slug=slug, name=name, kind=kind, lat=plat, lon=plon, elev_ft=int(round(float(s13(plat, plon)[0]) * FT / 10) * 10),
                       point=None, aliases=al))
(OUT / "places.json").write_text(json.dumps({"schema": "sfwx.places/v1", "places": places}, indent=1))


def dem_png(z, path):
    ft = np.clip(np.round(z * FT), 0, 65535).astype(np.uint32)
    rgb = np.stack([ft >> 8, ft & 255, np.zeros_like(ft)], axis=-1).astype(np.uint8)
    Image.fromarray(rgb, "RGB").save(path, optimize=True)


dem_png(z_draw, OUT / "dem_region.png")              # 696 x 480, 250 m
dem_png(z_c[::2, ::2], OUT / "dem_crest.png")        # 420 px, ~71 m

# ----------------------------------------------------------------------------- scenario
lat1k, lon1k = grid_ll(LAT0, LAT1, LON0, LON1, NY, NX)


def smooth_noise(sigma, amp):
    f = ndimage.gaussian_filter(RNG.standard_normal((NY, NX)), sigma)
    return f / f.std() * amp


def terrain_terms(z):
    zs = ndimage.gaussian_filter(z, 8)
    tpi = zs - z                                   # + in valleys, - on ridges (m)
    valley = np.clip(tpi / 250, 0, 1.3)
    ridge = np.clip(-tpi / 300, 0, 1.3)
    zsm = ndimage.gaussian_filter(z, 1.5)
    gy, gx = np.gradient(zsm, 1000.0)
    return dict(z=z, valley=valley, ridge=ridge, gx=gx, gn=-gy)


def sig(x):
    return 1 / (1 + np.exp(-x))


def bump(t, c, w):
    return np.exp(-0.5 * ((t - c) / w) ** 2)


def clock(t):
    lh = (5 + t) % 24
    return np.cos(2 * math.pi * (lh - 15) / 24)   # +1 at 3 pm, -1 at 3 am


def flow(t, shift=0.0):
    s = sig((t - 17 - shift) / 2.2)
    dir_from = 230 + 85 * s                          # SW -> NW
    v0 = 22 + 24 * bump(t, 24 + shift, 6) - 10 * sig((t - 38) / 3)   # mph at crest level
    return dir_from, max(v0, 8), s


def cloud(t, shift=0.0):
    return float(np.clip(0.25 + 0.75 * bump(t, 23 + shift, 8.5) + 0.15 * bump(t, 6, 3), 0, 1))


def upslope(T, dir_from, sigma):
    th = math.radians(dir_from + 180)                # direction the air moves toward
    u, v = math.sin(th), math.cos(th)
    up = np.clip(u * T["gx"] + v * T["gn"], 0, None)
    up = ndimage.gaussian_filter(up, sigma)
    # hydrometeor drift: shift ~2 cells downwind (row 0 is north)
    return ndimage.shift(up, (-2 * v, 2 * u), order=1, mode="nearest")


def precip_raw(T, t, shift=0.0, sigma=1.5):
    d, v0, s = flow(t, shift)
    ls = bump(t, 21 + shift, 5.5) + 0.25 * bump(t, 29 + shift, 3)
    orog = upslope(T, d, sigma) * (v0 / 30) * (0.25 * bump(t, 20 + shift, 4) + bump(t, 27 + shift, 5))
    elev_f = np.clip((T["z"] - 1700) / 1800, 0, 1.2)
    return ls * (0.4 + elev_f), orog


def temperature(T, t, z=None, shift=0.0, cp_scale=1.0):
    z = T["z"] if z is None else z
    _, v0, s = flow(t, shift)
    t0 = (1 - s) * 41 + s * (25 - 6 * np.clip((t - 26) / 22, 0, 1))
    clr = 1 - cloud(t, shift)
    c = clock(t)
    amp = 9 * (0.35 + 0.65 * clr) * np.clip(1.35 - (z - 1800) / 2600, 0.35, 1.35) * (1 + 0.35 * T["valley"])
    night = np.clip((-c + 0.15) / 1.15, 0, 1)
    calm = 1 - 0.75 * bump(t, 24 + shift, 7)
    cp = -15 * cp_scale * T["valley"] * night * clr * calm
    return t0 - 0.0117 * (z - 2100) + amp * c * 0.5 + cp


def wind(T, t, shift=0.0):
    d, v0, s = flow(t, shift)
    c = clock(t)
    night = np.clip((-c + 0.15) / 1.15, 0, 1)
    clr = 1 - cloud(t, shift)
    elev = np.clip((T["z"] - 1700) / 2000, 0, 1.1)
    spd = v0 * (0.22 + 0.36 * elev + 0.18 * T["ridge"]) * (1 - 0.65 * T["valley"] * night * clr)
    gust = spd * (1.3 + 0.12 * T["ridge"]) + 2
    return np.maximum(spd, 0.5), gust, d


# model (WOOF 1 km) and the 3 km HRRR stand-in (terrain smoothed, coarser upslope, front an hour later)
TW = terrain_terms(z1k)
z3k = ndimage.uniform_filter(z1k, 3, mode="nearest")
TH = terrain_terms(z3k)
TH["valley"] *= 0.6
TH["ridge"] *= 0.6

# calibrate rain to targets: Baldy ~1.45 in, Plaza ~0.35 in of water over 48 h
def idx(p):
    r = (LAT1 - p["lat"]) / DLAT - 0.5
    c = (p["lon"] - LON0) / DLON - 0.5
    return r, c


def at(field, p):
    r, c = idx(p)
    return float(ndimage.map_coordinates(field, [[r], [c]], order=1, mode="nearest")[0])


LS_W = sum(precip_raw(TW, t)[0] for t in HOURS[1:])
OR_W = sum(precip_raw(TW, t)[1] for t in HOURS[1:])
P = {p["id"]: p for p in pts}
A = np.array([[at(LS_W, P["baldy"]), at(OR_W, P["baldy"])], [at(LS_W, P["plaza"]), at(OR_W, P["plaza"])]])
a_ls, a_or = np.linalg.solve(A, [1.10, 0.30])
a_or = max(a_or, 0.0)
noise_p = 1 + smooth_noise(6, 0.12)
noise_t = smooth_noise(10, 0.8)


def fields_at(T, t, shift=0.0, sigma=1.5, cp=1.0):
    ls, orog = precip_raw(T, t, shift, sigma)
    pr = np.clip((a_ls * ls + a_or * orog) * noise_p, 0, None)
    tt = temperature(T, t, shift=shift, cp_scale=cp) + noise_t
    sp, gu, d = wind(T, t, shift)
    sl = 9200 - 2200 * sig((t - 22 - shift) / 4) - 800 * sig((t - 36) / 4)
    sl = sl - 450 * np.clip(pr / 0.08, 0, 1) + 260 * (lat1k - CLAT) / -0.5
    zft = T["z"] * FT
    frac = np.clip((zft - sl + 500) / 1000, 0, 1)
    slr = np.where(tt < 32, np.clip(10 + 0.3 * (32 - tt), 10, 15), 8)
    sn = pr * frac * slr
    return dict(t2=tt, wspd=sp, gust=gu, wdir=np.full((NY, NX), d) + smooth_noise(5, 12), pr=pr, sn=sn, snowlvl=sl)


def rh_field(T, t, pr, shift=0.0):
    cl = cloud(t, shift)
    c = clock(t)
    elev = np.clip((T["z"] - 1700) / 2000, 0, 1)
    base = 30 + 25 * elev + 40 * cl + 18 * T["valley"] * np.clip(-c, 0, 1) - 12 * np.clip(c, 0, 1)
    return np.clip(base + 400 * pr, 8, 100)


def wind_chill(tf, v):
    wc = 35.74 + 0.6215 * tf - 35.75 * v ** 0.16 + 0.4275 * tf * v ** 0.16
    return np.where((tf <= 50) & (v >= 3), np.minimum(wc, tf), tf)


acc_sn_w = np.zeros((NY, NX)); acc_pr_w = np.zeros((NY, NX)); acc_sn_h = np.zeros((NY, NX))
grids = {k: [] for k in ["t2", "wspd", "gust", "wdir", "snow", "precip", "snowlvl", "rh", "wchill", "dt2", "dsnow"]}
for t in HOURS:
    W = fields_at(TW, t)
    H = fields_at(TH, t, shift=1.0, sigma=3.0, cp=0.45)
    if t > 0:
        acc_sn_w += W["sn"]; acc_pr_w += W["pr"]; acc_sn_h += H["sn"]
    if t in FRAMES:
        rh = rh_field(TW, t, W["pr"])
        grids["t2"].append(W["t2"]); grids["wspd"].append(W["wspd"]); grids["gust"].append(W["gust"])
        grids["wdir"].append(W["wdir"] % 360); grids["snow"].append(acc_sn_w.copy()); grids["precip"].append(acc_pr_w.copy())
        grids["snowlvl"].append(W["snowlvl"]); grids["rh"].append(rh); grids["wchill"].append(wind_chill(W["t2"], W["wspd"]))
        grids["dt2"].append(W["t2"] - H["t2"]); grids["dsnow"].append(acc_sn_w - acc_sn_h)

# ----------------------------------------------------------------------------- point series (lapse-adjusted to true elevation)
def point_series(p):
    r, c = idx(p)
    pick = lambda f: float(ndimage.map_coordinates(f, [[r], [c]], order=1, mode="nearest")[0])
    zt = p["elev_ft"] / FT
    out = {k: [] for k in ["t", "td", "rh", "wspd", "gust", "wdir", "sky", "snow_hr", "snow_acc", "precip_acc",
                           "snowlvl", "wchill", "wx", "hrrr_t", "hrrr_gust", "hrrr_snow_acc"]}
    sa = pa = ha = 0.0
    for t in HOURS:
        W = fields_at(TW, t)
        H = fields_at(TH, t, shift=1.0, sigma=3.0, cp=0.45)
        zm, zh = pick(TW["z"]), pick(TH["z"])
        tt = pick(W["t2"]) - 0.0117 * (zt - zm)
        th = pick(H["t2"]) - 0.0117 * (zt - zh)
        ridge_boost = 1 + 0.08 * max(0, (zt - zm) / 300) if p["kind"] == "peak" else 1
        sp = pick(W["wspd"]) * ridge_boost
        gu = pick(W["gust"]) * ridge_boost
        pr = pick(W["pr"]) if t > 0 else 0.0
        sl = pick(W["snowlvl"])
        frac = float(np.clip((p["elev_ft"] - sl + 500) / 1000, 0, 1))
        slr = float(np.clip(10 + 0.3 * (32 - tt), 10, 15)) if tt < 32 else 8
        sn = pr * frac * slr
        prh = pick(H["pr"]) if t > 0 else 0.0
        sh = prh * float(np.clip((p["elev_ft"] - pick(H["snowlvl"]) + 500) / 1000, 0, 1)) * (float(np.clip(10 + 0.3 * (32 - th), 10, 15)) if th < 32 else 8)
        sa += sn; pa += pr; ha += sh
        rh = float(np.clip(pick(rh_field(TW, t, W["pr"])) + (8 if p["kind"] == "peak" else 0), 8, 100))
        tc = (tt - 32) / 1.8
        g = math.log(rh / 100) + 17.62 * tc / (243.12 + tc)
        td = 243.12 * g / (17.62 - g) * 1.8 + 32
        wx = "SN" if sn >= 0.05 else ("RA" if pr >= 0.01 else ("--"))
        out["t"].append(round(tt, 1)); out["td"].append(round(td, 1)); out["rh"].append(round(rh))
        out["wspd"].append(round(sp, 1)); out["gust"].append(round(gu, 1)); out["wdir"].append(int(round(pick(W["wdir"]) % 360)))
        out["sky"].append(round(cloud(t), 2)); out["snow_hr"].append(round(sn, 2)); out["snow_acc"].append(round(sa, 1))
        out["precip_acc"].append(round(pa, 2)); out["snowlvl"].append(int(round(sl / 50) * 50))
        out["wchill"].append(round(float(wind_chill(np.array(tt), np.array(sp))), 1)); out["wx"].append(wx)
        out["hrrr_t"].append(round(th, 1)); out["hrrr_gust"].append(round(pick(H["gust"]), 1)); out["hrrr_snow_acc"].append(round(ha, 1))
    return out


for p in pts:
    p["series"] = point_series(p)

# ----------------------------------------------------------------------------- encode
ENC = {   # field: (label, units, offset, scale, ramp, interp)
    "t2": ("Temperature", "°F", -40.0, 0.5, "temp32", "linear"),
    "wspd": ("Wind", "mph", 0.0, 0.5, "viridis", "linear"),
    "gust": ("Gust", "mph", 0.0, 0.5, "viridis", "linear"),
    "wdir": ("Wind direction", "° from", 0.0, 2.0, "none", "nearest"),
    "snow": ("New snow since run start", "in", 0.0, 0.2, "blues", "linear"),
    "precip": ("Water since run start", "in", 0.0, 0.01, "blues", "linear"),
    "snowlvl": ("Snow level", "ft", 3000.0, 50.0, "viridis", "linear"),
    "rh": ("Relative humidity", "%", 0.0, 0.5, "viridis", "linear"),
    "wchill": ("Wind chill", "°F", -60.0, 0.5, "temp32", "linear"),
    "dt2": ("Temperature, WOOF minus HRRR", "°F", -15.0, 0.12, "div0", "linear"),
    "dsnow": ("New snow, WOOF minus HRRR", "in", -15.0, 0.12, "div0", "linear"),
}
checks = {}
fields_meta = {}
for k, (label, units, off, sc, ramp, interp) in ENC.items():
    stack = np.concatenate(grids[k], axis=0)
    b = np.clip(np.round((stack - off) / sc), 0, 254).astype(np.uint8)
    Image.fromarray(b, "L").save(OUT / f"f_{k}.png", optimize=True)
    checks[k] = int(b[:NY].astype(np.int64).sum())
    vmin, vmax = float(stack.min()), float(stack.max())
    fields_meta[k] = dict(label=label, units=units, file=f"f_{k}.png", offset=off, scale=sc, missing=255,
                          ramp=ramp, interp=interp, min=round(vmin, 2), max=round(vmax, 2), frame0_sum=checks[k])
eb = np.clip(np.round((z1k * FT - 4000) / 40), 0, 254).astype(np.uint8)
Image.fromarray(eb, "L").save(OUT / "elev.png", optimize=True)

manifest = {
    "schema": "sfwx.manifest/v1",
    "sample": True,
    "note": "Sample data, not a forecast",
    "model": "WOOF-ArWen 1 km (sample)",
    "driver": "HRRR 12Z (sample)",
    "init": INIT,
    "tz": {"name": "MST", "offset_hours": TZ_OFFSET},
    "frame_hours": [int(h) for h in FRAMES],
    "series_hours": [int(h) for h in HOURS],
    "default_frame": 8,
    "grid": {"nx": NX, "ny": NY, "lat0": LAT0, "lat1": LAT1, "lon0": LON0, "lon1": LON1,
             "dlat": DLAT, "dlon": DLON, "dx_km": 1.0, "row0": "north", "cell": "centre"},
    "elev": {"file": "elev.png", "units": "ft", "offset": 4000.0, "scale": 40.0, "missing": 255},
    "fields": fields_meta,
    "points": "points.json",
    "places": "places.json",
    "dem": {"region": {"file": "dem_region.png", "bbox": [LON0, LAT0, LON1, LAT1], "w": NX * 4, "h": NY * 4,
                       "note": "250 m, lightly smoothed; pages draw contours and hachures from it"},
            "crest": {"file": "dem_crest.png", "bbox": [c2, c0, c3, c1], "w": BASE_PX // 2, "h": BASE_PX // 2},
            "encoding": "feet = R*256 + G", "lapse_f_per_1000ft": 3.566},
    "rivers": "rivers.json",
    "towns": "towns.json",
    "verify": "verify.json",
}
(OUT / "manifest.json").write_text(json.dumps(manifest, indent=1))
(OUT / "points.json").write_text(json.dumps({"schema": "sfwx.points/v1", "sample": True, "points": pts}, separators=(",", ":")))

verify = {
    "schema": "sfwx.verify/v1", "sample": True,
    "note": "Sample numbers to show the layout; no forecast has been scored yet",
    "window": "last 30 days", "metric": "2 m temperature MAE", "units": "°F",
    "rows": [
        {"id": "KSAF", "name": "Santa Fe airport", "elev_ft": 6345, "woof": 2.6, "hrrr": 2.7, "woof_ci": [2.3, 2.9], "hrrr_ci": [2.4, 3.0]},
        {"id": "KLAM", "name": "Los Alamos", "elev_ft": 7149, "woof": 2.9, "hrrr": 3.4, "woof_ci": [2.6, 3.3], "hrrr_ci": [3.0, 3.8]},
        {"id": "922:NM:SNTL", "name": "Santa Fe SNOTEL", "elev_ft": 11480, "woof": 3.1, "hrrr": 4.6, "woof_ci": [2.7, 3.6], "hrrr_ci": [4.0, 5.2]},
        {"id": "921:NM:SNTL", "name": "Elk Cabin SNOTEL", "elev_ft": 8220, "woof": 3.4, "hrrr": 3.9, "woof_ci": [3.0, 3.9], "hrrr_ci": [3.4, 4.4]},
        {"id": "854:NM:SNTL", "name": "Wesner Springs SNOTEL", "elev_ft": 11110, "woof": 3.0, "hrrr": 4.1, "woof_ci": [2.6, 3.5], "hrrr_ci": [3.6, 4.7]},
        {"id": "708:NM:SNTL", "name": "Quemazon SNOTEL", "elev_ft": 9500, "woof": 3.3, "hrrr": 3.2, "woof_ci": [2.9, 3.8], "hrrr_ci": [2.8, 3.6]},
    ],
}
(OUT / "verify.json").write_text(json.dumps(verify, indent=1))

# ----------------------------------------------------------------------------- rivers and towns (vector context)
import shapefile
from shapely.geometry import LineString, shape, box as sbox
clipbox = sbox(LON0 - 0.05, LAT0 - 0.05, LON1 + 0.05, LAT1 + 0.05)
rv = []
r = shapefile.Reader(str(Path.home() / ".local/share/cartopy/shapefiles/natural_earth/physical/ne_10m_rivers_lake_centerlines.shp"))
fn = [f[0] for f in r.fields[1:]]
for sr in r.iterShapeRecords():
    rec = dict(zip(fn, sr.record))
    if rec.get("name") not in ("Rio Grande", "Pecos"):
        continue
    parts = list(sr.shape.parts) + [len(sr.shape.points)]
    for i in range(len(parts) - 1):
        g = LineString(sr.shape.points[parts[i]:parts[i + 1]]).intersection(clipbox)
        for ln in getattr(g, "geoms", [g]):
            if ln.is_empty or ln.geom_type != "LineString":
                continue
            rv.append({"name": rec["name"], "coords": [[round(x, 4), round(y, 4)] for x, y in ln.coords]})
(OUT / "rivers.json").write_text(json.dumps({"schema": "sfwx.rivers/v1", "source": "Natural Earth 10m rivers_lake_centerlines (public domain)", "rivers": rv}, separators=(",", ":")))
TOWNS = {"Santa Fe": "Santa Fe", "Española": "Española", "Los Alamos": "Los Alamos", "White Rock": "White Rock",
         "Las Vegas": "Las Vegas", "Pecos": "Pecos", "Eldorado at Santa Fe": "Eldorado", "Pojoaque": "Pojoaque",
         "Chimayo": "Chimayó", "Tesuque": "Tesuque", "Agua Fria": "Agua Fria", "Bernalillo": "Bernalillo"}
tw = []
r = shapefile.Reader(str(ROOT / "data" / "raw" / "tiger" / "tl_2024_35_place.shp"))
fn = [f[0] for f in r.fields[1:]]
for sr in r.iterShapeRecords():
    rec = dict(zip(fn, sr.record))
    if rec["NAME"] not in TOWNS:
        continue
    g = shape(sr.shape.__geo_interface__).intersection(clipbox)
    if g.is_empty:
        continue
    g = g.simplify(0.0015, preserve_topology=True)
    polys = [list(p.exterior.coords) for p in getattr(g, "geoms", [g]) if p.geom_type == "Polygon" and p.area > 2e-5]
    if not polys:
        continue
    rp = g.representative_point()
    tw.append({"name": TOWNS[rec["NAME"]], "incorporated": rec.get("LSAD") in ("25", "43", "47"),
               "label": [round(rp.x, 4), round(rp.y, 4)],
               "polys": [[[round(x, 4), round(y, 4)] for x, y in p] for p in polys]})
(OUT / "towns.json").write_text(json.dumps({"schema": "sfwx.towns/v1", "source": "US Census TIGER/Line 2024 places, New Mexico (simplified)", "towns": tw}, separators=(",", ":")))

# ----------------------------------------------------------------------------- report
print(f"grid {NX}x{NY}  lat {LAT0:.3f}-{LAT1:.3f}  lon {LON0:.3f}-{LON1:.3f}  z1k {z1k.min()*FT:.0f}-{z1k.max()*FT:.0f} ft")
print(f"calibration a_ls={a_ls:.4f} a_or={a_or:.4f}")
for p in pts:
    s = p["series"]
    print(f"{p['name'][:26]:26s} {p['elev_ft']:6d} ft  T {min(s['t']):5.1f}..{max(s['t']):5.1f}  "
          f"gust max {max(s['gust']):4.0f}  snow {s['snow_acc'][-1]:5.1f} in (HRRR {s['hrrr_snow_acc'][-1]:4.1f})  "
          f"water {s['precip_acc'][-1]:4.2f}  chill min {min(s['wchill']):5.1f}")
for k, m in fields_meta.items():
    print(f"  {k:8s} {m['min']:8.2f} .. {m['max']:8.2f} {m['units']}")
tot = sum(f.stat().st_size for f in OUT.iterdir())
print(f"data dir {tot/1e6:.2f} MB")
