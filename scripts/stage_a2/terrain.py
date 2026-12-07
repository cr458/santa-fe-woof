#!/usr/bin/env python3
"""Stage A2 terrain predictors (frozen protocol, docs/STAGE_A2_RESULTS.md).

    /home/christopherren/sw_rain_2026/.venv/bin/python -I scripts/stage_a2/terrain.py

DEM: AWS Terrain Tiles (Terrarium) at zoom 10 (about 124 m pixels at 36 N), the tiles scripts/plot_domain.py caches
in data/raw/terrarium_z10. The DEM is resampled onto a 125 m grid in the map's Lambert conformal projection, and
circular means are taken with disk kernels:
  footprint mean  = mean DEM within 1.25 km (the NBM 2.5 km cell footprint)
  TPI-scale mean  = mean DEM within 2.5 km
Station predictors (written to data/stage_a2/station_terrain.json):
  dz_nbm = station reported elevation - footprint mean   (m)
  tpi    = station reported elevation - 2.5 km mean       (m)
The same two fields on the 1 km map frame (point elevation = DEM at the 1 km cell centre) go to
data/stage_a2/grid_terrain.npz for the exploratory map.
"""
import io, json, pathlib, sys, time, urllib.request
from concurrent.futures import ThreadPoolExecutor
import numpy as np
from PIL import Image
from pyproj import Proj
from scipy.ndimage import map_coordinates
from scipy.signal import fftconvolve

ROOT = pathlib.Path(__file__).resolve().parents[2]
RAW = ROOT / "data/raw"
OUT = ROOT / "data/stage_a2"
ZOOM = 10
LAT0, LON0 = 35.85, -105.90
PROJ = Proj(proj="lcc", lat_1=LAT0, lat_2=LAT0, lat_0=LAT0, lon_0=LON0, ellps="WGS84")
DX = 125.0                                      # m, analysis grid
BOX = (-107.15, -104.95, 35.20, 36.60)          # W, E, S, N: frame plus every station plus 5 km
FRAME = (-107.00, -105.07, 35.31, 36.39)        # the decided 1 km domain
R_FOOT, R_TPI = 1250.0, 2500.0

def _tx(lon): return (np.asarray(lon) + 180) / 360 * 2 ** ZOOM * 256
def _ty(lat): return (1 - np.arcsinh(np.tan(np.deg2rad(lat))) / np.pi) / 2 * 2 ** ZOOM * 256

def _tile(xy):
    x, y = xy
    d = RAW / f"terrarium_z{ZOOM}"; d.mkdir(parents=True, exist_ok=True)
    p = d / f"{x}_{y}.png"
    if not p.exists():
        u = f"https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{ZOOM}/{x}/{y}.png"
        for k in range(5):
            try:
                with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0"}), timeout=60) as r:
                    p.write_bytes(r.read()); break
            except Exception:
                time.sleep(2 ** k)
    return p

def _decode(p):
    a = np.asarray(Image.open(p).convert("RGB"), np.float32)
    return a[..., 0] * 256 + a[..., 1] + a[..., 2] / 256 - 32768

def dem_lonlat(lon, lat):
    x0, x1 = int(_tx(BOX[0]) // 256), int(_tx(BOX[1]) // 256)
    y0, y1 = int(_ty(BOX[3]) // 256), int(_ty(BOX[2]) // 256)
    jobs = [(x, y) for x in range(x0, x1 + 1) for y in range(y0, y1 + 1)]
    with ThreadPoolExecutor(8) as ex:
        list(ex.map(_tile, jobs))
    mosaic = np.zeros(((y1 - y0 + 1) * 256, (x1 - x0 + 1) * 256), np.float32)
    for x, y in jobs:
        mosaic[(y - y0) * 256:(y - y0 + 1) * 256, (x - x0) * 256:(x - x0 + 1) * 256] = _decode(RAW / f"terrarium_z{ZOOM}" / f"{x}_{y}.png")
    assert mosaic.max() < 4500 and mosaic.min() > 500, (mosaic.min(), mosaic.max())
    rows, cols = _ty(lat) - y0 * 256 - .5, _tx(lon) - x0 * 256 - .5
    return map_coordinates(mosaic, [rows, cols], order=1)

def disk(r):
    n = int(np.ceil(r / DX))
    yy, xx = np.mgrid[-n:n + 1, -n:n + 1] * DX
    k = (np.hypot(xx, yy) <= r).astype(np.float64)
    return k / k.sum()

def main():
    OUT.mkdir(parents=True, exist_ok=True)
    # analysis grid in the projection
    cx, cy = PROJ([BOX[0], BOX[1], BOX[0], BOX[1]], [BOX[2], BOX[2], BOX[3], BOX[3]])
    xs = np.arange(min(cx), max(cx) + DX, DX); ys = np.arange(min(cy), max(cy) + DX, DX)
    X, Y = np.meshgrid(xs, ys)
    lon, lat = PROJ(X, Y, inverse=True)
    z = dem_lonlat(lon, lat).astype(np.float64)
    m_foot = fftconvolve(z, disk(R_FOOT), mode="same")
    m_tpi = fftconvolve(z, disk(R_TPI), mode="same")
    def at(field, lo, la):
        px, py = PROJ(np.atleast_1d(lo), np.atleast_1d(la))
        px, py = np.asarray(px), np.asarray(py)
        v = map_coordinates(field, [((py - ys[0]) / DX).ravel(), ((px - xs[0]) / DX).ravel()], order=1)
        return v.reshape(px.shape) if px.size > 1 else v[0]
    meta = json.load(open(ROOT / "data/stage_a/stations_meta.json"))
    st = {}
    for s in meta:
        e = s["elev_m"]
        dem_pt = float(at(z, s["lon"], s["lat"]))
        f, t = float(at(m_foot, s["lon"], s["lat"])), float(at(m_tpi, s["lon"], s["lat"]))
        st[s["id"]] = dict(short=s["short"], kind=s["kind"], lat=s["lat"], lon=s["lon"], elev_m=e, dem_point_m=dem_pt,
                           foot_mean_m=f, tpi_mean_m=t, dz_nbm=e - f, tpi=e - t)
        print(f"{s['id']:12s} {s['short']:18s} elev {e:6.0f}  DEM {dem_pt:6.0f}  dz_nbm {e - f:+6.0f}  TPI {e - t:+6.0f} m")
    json.dump(st, open(OUT / "station_terrain.json", "w"), indent=1)
    # the 125 m fields themselves, so the exploratory map can sample any point the same way
    np.savez_compressed(OUT / "dem125.npz", xs=xs, ys=ys, z=z.astype(np.float32), m_foot=m_foot.astype(np.float32),
                        m_tpi=m_tpi.astype(np.float32), lat0=LAT0, lon0=LON0, dx=DX)
    # 1 km map frame: cell centres on a 1 km grid in the projection, covering FRAME
    fx, fy = PROJ([FRAME[0], FRAME[1], FRAME[0], FRAME[1]], [FRAME[2], FRAME[2], FRAME[3], FRAME[3]])
    gx = np.arange(min(fx), max(fx), 1000.0) + 500; gy = np.arange(min(fy), max(fy), 1000.0) + 500
    GX, GY = np.meshgrid(gx, gy)
    glon, glat = PROJ(GX, GY, inverse=True)
    pt = at(z, glon, glat); f = at(m_foot, glon, glat); t = at(m_tpi, glon, glat)
    # hillshade source at 125 m, cropped to the frame, for the map
    sel_x = (xs >= gx[0] - 500) & (xs <= gx[-1] + 500); sel_y = (ys >= gy[0] - 500) & (ys <= gy[-1] + 500)
    np.savez_compressed(OUT / "grid_terrain.npz", gx=gx, gy=gy, lon=glon, lat=glat, elev=pt, dz_nbm=pt - f, tpi=pt - t,
                        hs_x=xs[sel_x], hs_y=ys[sel_y], hs_z=z[np.ix_(sel_y, sel_x)].astype(np.float32))
    print("grid", GX.shape, "tpi range", np.percentile(pt - t, [1, 50, 99]).round(0))

if __name__ == "__main__":
    main()
