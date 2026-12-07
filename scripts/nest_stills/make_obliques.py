"""Oblique 3D stills of the WOOF 333 m nest over Santa Fe: viewpoints, a height-relative field, a night sequence,
3D wind, two close views of the city, exaggeration tests and a contact sheet.

    /home/christopherren/sw_rain_2026/.venv/bin/python -I scripts/nest_stills/make_obliques.py [--round N]
        [--only a_sw,b_west,...] [--strict]

Same house rules as make_stills.py (Inter, white canvas, no headline beyond the short key label, viridis for levels,
the diverging ramp centred at 0 for the height-relative field, text_gate, previous/ kept). The renderer scan-converts
the terrain heightfield front to back by screen column with a shifted-lens perspective camera (vertical lines stay
vertical), at 2x, downsampled with Lanczos. The domain (or a sub-region) is cut as a block with flat neutral walls.

City context (OpenStreetMap via scripts/nest_stills/osm_city.py, cached in data/nest_stills/osm/): building footprints
and the street network are rasterised into the draped texture as low-opacity ink (so they follow the terrain and are
hidden by it); Santa Fe city limits (TIGER 2024) and the main roads are drawn as thin depth-tested lines. Buildings are
never extruded: only ~7 % of the OSM footprints carry a height or level tag.
Every number is computed here from the files at render time; obliques_numbers.json records them.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import make_stills as M  # noqa: E402
import osm_city as O  # noqa: E402

from make_stills import (INK, INK2, ALPHA, LAND_HI, MPH, X0, X1, Y0, Y1, G2, D2, T2UTC, FR, PM, PLACES,  # noqa: E402
                         SUN_AZ, SUN_ALT, mm, cm, pdm, plt, Image, Bbox, map_coordinates, gaussian_filter,
                         uniform_filter, to_rgb, LinearSegmentedColormap, inch_axes, key_bar, mst, k_f, xy)
from matplotlib.collections import LineCollection, PolyCollection  # noqa: E402
from PIL import ImageDraw  # noqa: E402

ROOT = M.ROOT
OUT = ROOT / "figures" / "nest_stills" / "oblique"
M.OUT, M.PREV = OUT, OUT / "previous"                    # make_stills.save writes here
CACHE = ROOT / "data" / "nest_stills"
WALL_W, WALL_S, WALL_E, WALL_N = "#d9d5cc", "#b9b4a9", "#c9c5bb", "#cfcac0"
WATER = "#3a6fae"
DESK_W, DPI = 12.0, 200
CITY_REGION = (-10.5, 2.5, -9.0, 3.0)                     # km, model projection: ~13 x 12 km around the Plaza
CITY_DX = .0075                                          # km: the close-view grid (Terrarium z14, ~7.6 m pixels)


# ---------------------------------------------------------------------------------------------- terrain
class Terrain:
    def __init__(self, name, z, xs, ys, dx):
        self.name, self.z, self.xs, self.ys, self.dx = name, z.astype(float), xs, ys, dx
        win = int(round(1.0 / dx)) | 1                    # 1 km window: local relief s.d.
        rel = np.sqrt(np.clip(uniform_filter(self.z ** 2, win) - uniform_filter(self.z, win) ** 2, 0, None))
        self.w = gaussian_filter(np.clip((rel - 12.0) / 48.0, 0, 1), .24 / dx)
        self.zsoft = gaussian_filter(self.z, .09 / dx)     # 90 m: the flats' softened surface

    def grid(self):
        return np.meshgrid(self.xs, self.ys)

    def sample(self, arr, X, Y, order=1):
        return map_coordinates(arr, [(self.ys[0] - Y) / self.dx, (X - self.xs[0]) / self.dx], order=order,
                               mode="nearest")


_TERR = {}


def wide_terrain():
    if "wide" not in _TERR:
        d = M.dem30()
        _TERR["wide"] = Terrain("wide 30 m", d["z"], d["xs"], d["ys"], M.DEM_DX)
    return _TERR["wide"]


def city_terrain(zoom=14):
    key = f"city{zoom}"
    if key not in _TERR:
        x0, x1, y0, y1 = CITY_REGION
        xs = np.arange(x0 - .3 + CITY_DX / 2, x1 + .3, CITY_DX)
        ys = np.arange(y1 + .3 - CITY_DX / 2, y0 - .3, -CITY_DX)
        f = CACHE / f"dem_city_z{zoom}.npz"
        if f.exists():
            z = np.load(f)["z"]
            assert z.shape == (len(ys), len(xs))
        else:
            XX, YY = np.meshgrid(xs, ys)
            lon, lat = PM(XX * 1e3, YY * 1e3, inverse=True)
            z, _ = pdm.dem(lon, lat, zoom=zoom)            # Terrarium tiles, cached under data/raw/terrarium_z{zoom}
            z = z.astype(np.float32)
            np.savez_compressed(f, z=z)
        _TERR[key] = Terrain(f"city z{zoom}", z, xs, ys, CITY_DX)
    return _TERR[key]


# ---------------------------------------------------------------------------------------------- OSM fabric
def _proj_lonlat(lon, lat):
    x, y = PM(np.asarray(lon, float), np.asarray(lat, float))
    return x / 1e3, y / 1e3


_OSM = {}


def osm_layers():
    """Projected OSM layers: buildings (rings), streets / major roads / waterways (polylines with tags)."""
    if not _OSM:
        for name in ("buildings", "streets", "roads_major", "waterways"):
            items = O.ways(name)
            lens = [len(lo) for _, lo, _ in items]
            lon = np.concatenate([lo for _, lo, _ in items])
            lat = np.concatenate([la for _, _, la in items])
            x, y = _proj_lonlat(lon, lat)
            cut = np.cumsum([0] + lens)
            _OSM[name] = [(items[k][0], np.c_[x[cut[k]:cut[k + 1]], y[cut[k]:cut[k + 1]]]) for k in range(len(items))]
        _OSM["peaks"] = [(t, *_proj_lonlat(lo, la)) for t, lo, la in O.nodes("peaks")]
        b = O.ways("buildings")
        _OSM["stats"] = dict(buildings=len(b), with_levels=sum("building:levels" in t for t, *_ in b),
                             with_height=sum("height" in t for t, *_ in b),
                             streets=len(_OSM["streets"]), major_roads=len(_OSM["roads_major"]),
                             waterways=len(_OSM["waterways"]))
    return _OSM


MAIN = {  # display name -> test on OSM tags (the roads the user named)
    "I-25": lambda t: "I 25" in (t.get("ref") or ""),
    "US 84/285": lambda t: "US 84" in (t.get("ref") or "") or "US 285" in (t.get("ref") or ""),
    "Cerrillos Rd": lambda t: t.get("name") == "Cerrillos Road",
    "St Michael's Dr": lambda t: t.get("name") == "Saint Michaels Drive",
    "St Francis Dr": lambda t: (t.get("name") or "").endswith("Saint Francis Drive"),
    "Paseo de Peralta": lambda t: t.get("name") == "Paseo de Peralta",
}


def main_road(t):
    for n, f in MAIN.items():
        if f(t) and not (t.get("highway") or "").endswith("_link"):
            return n
    return None


def raster(terr, polys=(), lines=(), width_m=0.0, ss=3):
    """Coverage (0..1) on the terrain grid: polygons filled, or polylines `width_m` wide, drawn with PIL at ss x the
    grid resolution and block-averaged (anti-aliased)."""
    ny, nx = terr.z.shape
    im = Image.new("L", (nx * ss, ny * ss), 0)
    dr = ImageDraw.Draw(im)
    ex0, ey0 = terr.xs[0] - terr.dx / 2, terr.ys[0] + terr.dx / 2
    sc = ss / terr.dx
    wpx = max(1, int(round(width_m / 1e3 * sc)))
    x_lo, x_hi, y_lo, y_hi = terr.xs[0], terr.xs[-1], terr.ys[-1], terr.ys[0]
    for g in polys:
        if g[:, 0].max() < x_lo or g[:, 0].min() > x_hi or g[:, 1].max() < y_lo or g[:, 1].min() > y_hi:
            continue
        pts = list(zip(((g[:, 0] - ex0) * sc).tolist(), ((ey0 - g[:, 1]) * sc).tolist()))
        if len(pts) >= 3:
            dr.polygon(pts, fill=255)
    for g in lines:
        if g[:, 0].max() < x_lo or g[:, 0].min() > x_hi or g[:, 1].max() < y_lo or g[:, 1].min() > y_hi:
            continue
        pts = list(zip(((g[:, 0] - ex0) * sc).tolist(), ((ey0 - g[:, 1]) * sc).tolist()))
        if len(pts) >= 2:
            dr.line(pts, fill=255, width=wpx, joint="curve")
    a = np.asarray(im, np.float32) / 255.0
    return a.reshape(ny, ss, nx, ss).mean(axis=(1, 3))


_FAB = {}


def fabric(terr, close):
    """Low-opacity ink layers for the draped texture: (coverage, colour, opacity) tuples."""
    key = terr.name
    if key not in _FAB:
        L = osm_layers()
        f = CACHE / f"fabric_{key.replace(' ', '_')}.npz"
        if f.exists():
            d = np.load(f)
            cov = {k: d[k] for k in d.files}
        else:
            cov = dict(buildings=raster(terr, polys=[g for _, g in L["buildings"]], ss=4 if not close else 3),
                       streets=raster(terr, lines=[g for _, g in L["streets"]], width_m=9 if close else 7,
                                      ss=4 if not close else 3))
            if close:
                cov["major"] = raster(terr, lines=[g for _, g in L["roads_major"]], width_m=16, ss=3)
                cov["water"] = raster(terr, lines=[g for t, g in L["waterways"]], width_m=7, ss=3)
            np.savez_compressed(f, **cov)
        _FAB[key] = cov
    cov = _FAB[key]
    if close:
        return [(cov["water"], WATER, .55), (cov["streets"], INK, .26), (cov["major"], INK, .42),
                (cov["buildings"], INK, .38)]
    return [(cov["streets"], INK, .26), (cov["buildings"], INK, .45)]


# ---------------------------------------------------------------------------------------------- fields
def field_on(terr, field):
    XX, YY = terr.grid()
    return G2.sample(field, np.clip(XX, X0 + 1e-6, X1 - 1e-6), np.clip(YY, Y0 + 1e-6, Y1 - 1e-6), "bilinear")


def temp_scale(fields):
    return M.temp_scale(list(fields))


def height_fit(t, h):
    """The temperature height alone predicts: the median 2 m temperature of all 333 m cells in each 100 m band of model
    height (bands with >= 30 cells), linearly interpolated between band centres and held flat beyond the ends."""
    edges = np.arange(np.floor(h.min() / 100) * 100, h.max() + 100, 100)
    cen, med, n = [], [], []
    for a, b in zip(edges[:-1], edges[1:]):
        m = (h >= a) & (h < b)
        if m.sum() >= 30:
            cen.append((a + b) / 2)
            med.append(float(np.median(t[m])))
            n.append(int(m.sum()))
    cen, med = np.array(cen), np.array(med)
    return (lambda hh: np.interp(hh, cen, med)), dict(band_m=100, centres_m=cen.tolist(),
                                                      median_f=[round(v, 2) for v in med], cells=n)


def div_scale(res):
    lim = float(np.ceil(np.percentile(np.abs(res), 98)))
    s = M.Scale("div", -lim, lim, 2 if lim <= 6 else 3, "°F")
    s.cmap = LinearSegmentedColormap.from_list("div", mm.DIVERGING)
    return s, bool((res > lim).any()), bool((res < -lim).any())


# ---------------------------------------------------------------------------------------------- renderer
def render(terr, rgb, view, layers=(), ss=2, width=2400):
    """Front-to-back column scan-conversion of the heightfield inside view['region'] (the block).
    rgb: field colours on the terrain grid. Returns image (ss px), per-pixel depth (km), camera."""
    ve = view["ve"]
    region = view.get("region", (X0, X1, Y0, Y1))
    rx0, rx1, ry0, ry1 = region
    a, h = np.radians(SUN_AZ), np.radians(SUN_ALT)

    def lambert(zz):
        gr, gc = np.gradient(zz * ve, terr.dx * 1e3)
        nx, ny, nz = -gc, gr, np.ones_like(zz)
        nn = np.sqrt(nx ** 2 + ny ** 2 + nz ** 2)
        return np.clip((nx * np.sin(a) * np.cos(h) + ny * np.cos(a) * np.cos(h) + nz * np.sin(h)) / nn, 0, 1)

    lam = lambert(terr.zsoft) + terr.w * (lambert(terr.z) - lambert(terr.zsoft))
    shade = np.clip(.42 + .6 * lam / np.sin(h), .32, 1.04)
    tex = ALPHA * rgb + (1 - ALPHA) * np.array(to_rgb(LAND_HI))
    for cov, col, op in layers:
        al = np.clip(cov * op, 0, 1)[..., None]
        tex = tex * (1 - al) + np.array(to_rgb(col)) * al
    tex = np.clip(tex * shade[..., None], 0, 1)
    ze = terr.z / 1e3 * ve
    zf = view.get("floor_m", 1300.0) / 1e3 * ve
    la = np.radians(view["look_az"])
    fwd, right = np.array([np.sin(la), np.cos(la)]), np.array([np.cos(la), -np.sin(la)])
    cen = np.array([(rx0 + rx1) / 2, (ry0 + ry1) / 2])
    zcen = float(terr.sample(ze, np.array([cen[0]]), np.array([cen[1]]))[0])
    C = cen - view["dist"] * fwd
    zc = zcen + view["dist"] * np.tan(np.radians(view["pitch"]))

    def proj(px, py, pz):
        r = np.stack([np.asarray(px) - C[0], np.asarray(py) - C[1]], -1)
        dep = r @ fwd
        return (r @ right) / dep, (zc - np.asarray(pz)) / dep, dep

    XX, YY = terr.grid()
    inside = (XX >= rx0) & (XX <= rx1) & (YY >= ry0) & (YY <= ry1)
    step = max(1, int(inside.sum() // 300000))
    sx, sy, dep = proj(XX[inside][::step], YY[inside][::step], ze[inside][::step])
    ex = np.r_[np.linspace(rx0, rx1, 300), np.full(300, rx1), np.linspace(rx1, rx0, 300), np.full(300, rx0)]
    ey = np.r_[np.full(300, ry0), np.linspace(ry0, ry1, 300), np.full(300, ry1), np.linspace(ry1, ry0, 300)]
    bx, by, bd = proj(ex, ey, np.full(1200, zf))
    sx_lo, sx_hi = min(sx.min(), bx.min()), max(sx.max(), bx.max())
    sy_lo, sy_hi = sy.min(), max(sy.max(), by.max())
    Wp = width * ss
    margin = .025
    f = Wp * (1 - 2 * margin) / (sx_hi - sx_lo)
    Hp = int((sy_hi - sy_lo) * f + 2 * margin * Wp)
    ox, oy = Wp * margin - sx_lo * f, Wp * margin - sy_lo * f
    d_near, d_far = min(dep.min(), bd.min()) * .98, max(dep.max(), bd.max()) * 1.01
    q = .45 / (f * (zc - zf) / d_near)
    K = int(np.ceil(np.log(d_far / d_near) / np.log1p(q)))
    depths = d_near * (1 + q) ** np.arange(K)
    cols = (np.arange(Wp) + .5 - ox) / f
    ytop = np.empty((K, Wp), np.float32)
    rgbk = np.empty((K, Wp, 3), np.float32)
    walls = {"W": np.array(to_rgb(WALL_W)), "S": np.array(to_rgb(WALL_S)), "E": np.array(to_rgb(WALL_E)),
             "N": np.array(to_rgb(WALL_N))}
    prev_in = np.zeros(Wp, bool)
    prev_x = prev_y = None
    haze = view.get("haze", .2)
    for k0 in range(0, K, 256):
        kk = np.arange(k0, min(K, k0 + 256))
        dd = depths[kk][:, None]
        px = C[0] + dd * (fwd[0] + cols[None, :] * right[0])
        py = C[1] + dd * (fwd[1] + cols[None, :] * right[1])
        fi, fj = (terr.ys[0] - py) / terr.dx, (px - terr.xs[0]) / terr.dx
        zz = map_coordinates(ze, [fi, fj], order=1, mode="nearest")
        cc = np.stack([map_coordinates(tex[..., c], [fi, fj], order=1, mode="nearest") for c in range(3)], -1)
        ins = (px >= rx0) & (px <= rx1) & (py >= ry0) & (py <= ry1)
        hz = haze * (dd - d_near) / (d_far - d_near)
        cc = cc * (1 - hz[..., None]) + hz[..., None]
        yt = np.where(ins, (zc - zz) / dd * f + oy, (zc - zf) / dd * f + oy)
        cc = np.where(ins[..., None], cc, 1.0)
        for r in range(len(kk)):                         # the first sample inside the block is its wall
            first = ins[r] & ~prev_in
            if first.any() and prev_x is not None:
                hr = float(hz[r, 0])
                for face, m in (("W", prev_x < rx0), ("E", prev_x > rx1), ("S", prev_y < ry0), ("N", prev_y > ry1)):
                    sel = first & m
                    cc[r][sel] = walls[face] * (1 - hr) + hr
                    first = first & ~m
            prev_in, prev_x, prev_y = ins[r], px[r], py[r]
        ytop[kk] = yt
        rgbk[kk] = cc
    ymin = np.minimum.accumulate(ytop, axis=0)
    img = np.ones((Hp, Wp, 3), np.float32)
    dpx = np.full((Hp, Wp), np.inf, np.float32)
    rows = np.arange(Hp) + .5
    for c in range(Wp):
        kstar = np.searchsorted(-ymin[:, c], -rows, side="left")
        hit = kstar < K
        img[hit, c] = rgbk[kstar[hit], c]
        dpx[hit, c] = depths[kstar[hit]]
    cam = dict(C=C, zc=zc, fwd=fwd, right=right, f=f, ox=ox, oy=oy, ss=ss, ve=ve, zf=zf, K=K, q=q, proj=proj,
               region=region, terr=terr, Hp=Hp, Wp=Wp)
    return img, dpx, cam


def to_screen(cam, x, y, zkm):
    sx, sy, dep = cam["proj"](np.atleast_1d(x), np.atleast_1d(y), np.atleast_1d(zkm))
    return sx * cam["f"] + cam["ox"], sy * cam["f"] + cam["oy"], dep


def surface_z(cam, x, y, lift_m=0.0):
    t = cam["terr"]
    return (t.sample(t.z, np.atleast_1d(x), np.atleast_1d(y)) + lift_m) / 1e3 * cam["ve"]


def visible(cam, dpx, u, v, dep, rel=.004, absol=.05):
    H, W = dpx.shape
    r, c = np.clip(v.astype(int), 0, H - 1), np.clip(u.astype(int), 0, W - 1)
    ok = (u >= 0) & (u < W) & (v >= 0) & (v < H)
    best = dpx[r, c]
    for dr, dc in ((-1, 0), (1, 0), (0, -1), (0, 1)):      # tolerate the 1 px rim of a ridge line
        best = np.minimum(best, dpx[np.clip(r + dr, 0, H - 1), np.clip(c + dc, 0, W - 1)])
    return ok & np.isfinite(best) & (dep <= dpx[r, c] + rel * dep + absol)


def densify(g, step):
    out = [g[:1]]
    for p, q in zip(g[:-1], g[1:]):
        n = max(1, int(np.ceil(np.hypot(*(q - p)) / step)))
        out.append(p + (q - p) * (np.arange(1, n + 1) / n)[:, None])
    return np.vstack(out)


def draped_runs(cam, dpx, g, step, lift_m=6.0):
    """Visible runs (1x screen px) of a polyline laid on the terrain, clipped to the block region."""
    rx0, rx1, ry0, ry1 = cam["region"]
    g = densify(np.asarray(g, float), step)
    ins = (g[:, 0] >= rx0) & (g[:, 0] <= rx1) & (g[:, 1] >= ry0) & (g[:, 1] <= ry1)
    if not ins.any():
        return []
    u, v, dep = to_screen(cam, g[:, 0], g[:, 1], surface_z(cam, g[:, 0], g[:, 1], lift_m))
    ok = ins & visible(cam, dpx, u, v, dep)
    runs, cur = [], []
    for k in range(len(g)):
        if ok[k]:
            cur.append((u[k] / cam["ss"], v[k] / cam["ss"]))
        elif cur:
            if len(cur) > 1:
                runs.append(np.array(cur))
            cur = []
    if len(cur) > 1:
        runs.append(np.array(cur))
    return [r for r in runs if np.hypot(*np.diff(r, axis=0).T).sum() > 6]   # drop sub-6 px stubs


# ---------------------------------------------------------------------------------------------- wind streaks
def streaks(i, region, spacing, seconds=300.0, seed=7):
    """Short flow traces: seeds on a jittered grid, RK2 through the 333 m 10 m wind (earth-relative, rotated to the
    map frame, smoothed sigma 1.5 cells for the lines only) for `seconds` of travel; none where the air is < 1 m/s."""
    ue, ve_ = M.earth_wind(i)
    um, vm = M.map_wind(ue, ve_)
    us, vs = gaussian_filter(um, 1.5), gaussian_filter(vm, 1.5)
    rx0, rx1, ry0, ry1 = region
    rng = np.random.default_rng(seed)
    gx = np.arange(rx0 + spacing / 2, rx1, spacing)
    gy = np.arange(ry0 + spacing / 2, ry1, spacing)
    SX, SY = np.meshgrid(gx, gy)
    SX = SX + rng.uniform(-.35, .35, SX.shape) * spacing
    SY = SY + rng.uniform(-.35, .35, SY.shape) * spacing

    def wind(x, y):
        fi, fj = (y - G2.y0) / G2.dx, (x - G2.x0) / G2.dx
        return (map_coordinates(us, [fi, fj], order=1, mode="nearest"),
                map_coordinates(vs, [fi, fj], order=1, mode="nearest"))

    x, y = SX.ravel(), SY.ravel()
    u0, v0 = wind(x, y)
    keep = np.hypot(u0, v0) >= M.CALM_MS
    x, y = x[keep], y[keep]
    dt = 10.0
    path = [np.c_[x, y]]
    alive = np.ones(len(x), bool)
    for _ in range(int(seconds / dt)):
        u1, v1 = wind(x, y)
        xm, ym = x + u1 * dt / 2e3, y + v1 * dt / 2e3
        u2, v2 = wind(xm, ym)
        alive &= np.hypot(u2, v2) >= M.CALM_MS
        x = np.where(alive, x + u2 * dt / 1e3, x)
        y = np.where(alive, y + v2 * dt / 1e3, y)
        alive &= (x > rx0) & (x < rx1) & (y > ry0) & (y < ry1)
        path.append(np.c_[x, y])
    P = np.stack(path, 1)                                  # (n, steps, 2)
    out = []
    for p in P:
        d = np.r_[True, np.hypot(*np.diff(p, axis=0).T) > 1e-9]
        q = p[d]
        if len(q) >= 4 and np.hypot(*np.diff(q, axis=0).T).sum() > .25 * spacing:
            out.append(q)
    return out


# ---------------------------------------------------------------------------------------------- figure pieces
STYLE = {"city": ("o", 6.2), "town": ("o", 4.4), "peak": ("^", 7.2), "ski": ("D", 4.8), "hill": ("^", 6.0)}


def place_points(names):
    pts = []
    for n in names:
        if n in PLACES:
            p = PLACES[n]
            pts.append((n if n != "Santa Fe" or not PLACE_AS_PLAZA else "Plaza", *p["xy"], p["kind"]))
    return pts


PLACE_AS_PLAZA = False


def osm_hill(name):
    for t, x, y in osm_layers()["peaks"]:
        if t.get("name") == name:
            return float(x), float(y)
    raise KeyError(name)


def draw_places(ax, cam, dpx, pts, k=1.0, extra_labels=()):
    """Markers and labels for places whose own surface point is the visible surface (no nearer ridge)."""
    shown, hidden, marks = [], [], []
    for n, x, y, kind in pts:
        rx0, rx1, ry0, ry1 = cam["region"]
        if not (rx0 < x < rx1 and ry0 < y < ry1):
            continue
        u, v, dep = to_screen(cam, x, y, surface_z(cam, x, y))
        if visible(cam, dpx, u, v, dep, rel=.006, absol=.08)[0]:
            m, ms = STYLE[kind]
            ms = ms * .9 * k + 1.2
            ax.plot([u[0] / cam["ss"]], [v[0] / cam["ss"]], marker=m, ms=ms, color=INK, mec="white", mew=1.0,
                    ls="none", zorder=19)
            marks.append((n, float(u[0] / cam["ss"]), float(v[0] / cam["ss"]), kind, ms))
            shown.append(n)
        else:
            hidden.append(n)
    fig = ax.figure
    fig.canvas.draw()
    boxes = {}
    for n, u, v, kind, ms in marks:
        cx, cy = ax.transData.transform((u, v))
        r = ms / 2 * fig.dpi / 72 + 2
        boxes[n] = Bbox.from_extents(cx - r, cy - r, cx + r, cy + r)
    missed = []
    for n, u, v, kind, ms in marks:
        fp = mm.font(15.0 * k + 1.0, "SemiBold") if kind == "city" else mm.font(12.6 * k + 1.0)
        t = cm.place_label(ax, n, u, v, fp, INK, halo_fx=mm.halo(3.2 * k), offsets=cm.OFFSETS,
                           avoid=[b for o, b in boxes.items() if o != n] + list(extra_labels))
        if t is None:
            missed.append(n)
    return shown, hidden, missed


def scale_bar_3d(ax, cam, km):
    """A bar of `km` ground km along the block's nearest bottom edge (true there), just under the wall."""
    rx0, rx1, ry0, ry1 = cam["region"]
    corners = [(rx0, ry0), (rx1, ry0), (rx1, ry1), (rx0, ry1)]
    deps = [cam["proj"](np.array([x]), np.array([y]), np.array([cam["zf"]]))[2][0] for x, y in corners]
    c = int(np.argmin(deps))
    p0 = np.array(corners[c])
    best = None
    for nb in (corners[(c + 1) % 4], corners[(c - 1) % 4]):
        e = np.array(nb) - p0
        L = np.hypot(*e)
        a = to_screen(cam, *(p0 + e * .08), cam["zf"])
        b = to_screen(cam, *(p0 + e * .08 + e / L), cam["zf"])
        ang = abs(np.degrees(np.arctan2(b[1][0] - a[1][0], b[0][0] - a[0][0])))
        ang = min(ang, 180 - ang)
        if best is None or ang < best[0]:
            best = (ang, e / L, L)
    _, ed, L = best
    s0 = p0 + ed * .06 * L
    # ground km per projection km along this edge, here (the sphere-based Lambert grid is not isotropic on WGS84)
    la0, ph0 = PM(s0[0] * 1e3, s0[1] * 1e3, inverse=True)
    la1, ph1 = PM((s0[0] + ed[0]) * 1e3, (s0[1] + ed[1]) * 1e3, inverse=True)
    per = pdm.GEOD.inv(la0, ph0, la1, ph1)[2] / 1e3
    proj_km = km / per
    s1 = s0 + ed * proj_km
    lon0, lat0 = PM(s0[0] * 1e3, s0[1] * 1e3, inverse=True)
    lon1, lat1 = PM(s1[0] * 1e3, s1[1] * 1e3, inverse=True)
    ground = pdm.GEOD.inv(lon0, lat0, lon1, lat1)[2] / 1e3
    assert abs(ground - km) / km < .002, (ground, km)
    u0, v0, _ = to_screen(cam, *s0, cam["zf"])
    u1, v1, _ = to_screen(cam, *s1, cam["zf"])
    ss = cam["ss"]
    P0, P1 = np.array([u0[0], v0[0]]) / ss, np.array([u1[0], v1[0]]) / ss
    d = P1 - P0
    nrm = np.array([-d[1], d[0]]) / np.hypot(*d)
    if nrm[1] < 0:
        nrm = -nrm                                          # point down the screen (image y grows downward)
    off = nrm * 16
    A, B = P0 + off, P1 + off
    ax.plot([A[0], B[0]], [A[1], B[1]], color=INK2, lw=1.8, solid_capstyle="butt", zorder=25)
    for P in (A, B):
        ax.plot([P[0], P[0] - nrm[0] * 6], [P[1], P[1] - nrm[1] * 6], color=INK2, lw=1.2, zorder=25)
    mid = (A + B) / 2 + nrm * 22
    rot = -np.degrees(np.arctan2(d[1], d[0]))
    rot = rot - 180 if rot > 90 else rot + 180 if rot < -90 else rot
    ax.text(mid[0], mid[1], f"{km:g} km", ha="center", va="center", rotation=rot, rotation_mode="anchor",
            color=INK2, fontproperties=mm.font(12.8), zorder=25)
    return dict(km=km, ground_km=round(ground, 4), proj_km=round(float(proj_km), 4),
                edge_screen_angle_deg=round(float(best[0]), 1))


def north_vector(cam):
    rx0, rx1, ry0, ry1 = cam["region"]
    xc, yc = (rx0 + rx1) / 2, (ry0 + ry1) / 2
    zc = surface_z(cam, xc, yc)[0]
    lon, lat = PM(xc * 1e3, yc * 1e3, inverse=True)
    nx, ny = np.array(PM(lon, lat + .01)) / 1e3
    u0, v0, _ = to_screen(cam, xc, yc, zc)
    u1, v1, _ = to_screen(cam, nx, ny, zc)
    vec = np.array([u1[0] - u0[0], v1[0] - v0[0]])
    return vec / np.hypot(*vec)


def band(fig, W, top_in, bold, sub_lines, scale, key_kw, vec, key_x=6.9, key_len=3.4):
    key_kw = dict(key_kw)
    key_x, key_len = key_kw.pop("key_x", key_x), key_kw.pop("key_len", key_len)
    """The only text block: short bold label, one or two plain lines, the key, a north arrow."""
    bh = .62 + .3 * len(sub_lines)
    kax = inch_axes(fig, 0, top_in - bh, W - 1.25, bh)
    kax.text(0, bh - .02, bold, ha="left", va="top", color=INK, fontproperties=mm.font(19.5, "SemiBold"))
    for n, line in enumerate(sub_lines):
        kax.text(0, bh - .42 - .3 * n, line, ha="left", va="top", color=INK2, fontproperties=mm.font(13.8))
    ky = bh - .5
    key_bar(kax, scale, key_x, ky, key_len, .15, 1.0, False, base=np.array(to_rgb(LAND_HI)), **key_kw)
    if key_kw.get("words"):
        pass
    nax = inch_axes(fig, W - 1.15, top_in - bh, 1.15, bh)
    L = .42
    bx0, by0 = .55 - vec[0] * L / 2, bh / 2 + vec[1] * L / 2
    nax.annotate("", xy=(bx0 + vec[0] * L, by0 - vec[1] * L), xytext=(bx0, by0),
                 arrowprops=dict(arrowstyle="-|>", lw=1.4, color=INK2, mutation_scale=16))
    nax.text(bx0 + vec[0] * (L + .12), by0 - vec[1] * (L + .12), "N", ha="center", va="center", color=INK2,
             fontproperties=mm.font(13.8, "SemiBold"))
    return kax, bh


def downsample(img, ss):
    H2, W2 = img.shape[:2]
    im = Image.fromarray((np.clip(img, 0, 1) * 255).astype(np.uint8)).resize((W2 // ss, H2 // ss), Image.LANCZOS)
    return np.asarray(im)


def image_axes(fig, rgb, y_in, W):
    Hp, Wp = rgb.shape[:2]
    h = W * Hp / Wp
    ax = inch_axes(fig, 0, y_in, W, h)
    ax.set_xlim(0, Wp)
    ax.set_ylim(Hp, 0)
    ax.imshow(rgb, extent=(0, Wp, Hp, 0), interpolation="nearest", zorder=1)
    return ax, h


def draw_vectors(ax, cam, dpx, close):
    """City limits and main roads, draped and depth-tested; in the wide views other major roads are fainter."""
    L = osm_layers()
    step = .012 if close else .03
    segs_main, segs_other, segs_city = [], [], []
    for t, g in L["roads_major"]:
        runs = draped_runs(cam, dpx, g, step)
        (segs_main if main_road(t) else segs_other).extend(runs)
    city = M.CITY.vertices
    codes = M.CITY.codes
    starts = np.flatnonzero(codes == 1).tolist() + [len(city)]
    for a, b in zip(starts[:-1], starts[1:]):
        ring = city[a:b]
        segs_city.extend(draped_runs(cam, dpx, np.vstack([ring, ring[:1]]), step))
    if not close:
        ax.add_collection(LineCollection(segs_other, colors=[(*to_rgb(INK), .16)], linewidths=.5, zorder=6))
        ax.add_collection(LineCollection(segs_main, colors=[(*to_rgb(INK), .34)], linewidths=.7, zorder=7))
        ax.add_collection(LineCollection(segs_city, colors=[(*to_rgb(INK), .5)], linewidths=.8,
                                         linestyles=[(0, (3, 2))], zorder=8))
    else:
        ax.add_collection(LineCollection(segs_city, colors=[(*to_rgb(INK), .55)], linewidths=1.1,
                                         linestyles=[(0, (5, 3))], zorder=8))
    return dict(main_runs=len(segs_main), other_runs=len(segs_other), city_runs=len(segs_city))


def road_labels(ax, cam, dpx, names, avoid):
    """Main-road names from OSM tags, at the visible vertex nearest the middle of each road's visible part."""
    L = osm_layers()
    placed = []
    for disp in names:
        pts = []
        for t, g in L["roads_major"]:
            if main_road(t) == disp:
                for r in draped_runs(cam, dpx, g, .02):
                    pts.append(r)
        if not pts:
            continue
        P = np.vstack(pts)
        Wp, Hp = cam["Wp"] / cam["ss"], cam["Hp"] / cam["ss"]
        P = P[(P[:, 0] > .08 * Wp) & (P[:, 0] < .92 * Wp) & (P[:, 1] > .05 * Hp) & (P[:, 1] < .95 * Hp)]
        if not len(P):
            continue
        med = np.median(P, axis=0)
        order = np.argsort(np.hypot(*(P - med).T))
        for k in order[::max(1, len(order) // 40)]:
            u, v = P[k]
            t = cm.place_label(ax, disp, u, v, mm.font(11.8), INK2, halo_fx=mm.halo(2.8),
                               offsets=[(0, 0, "center", "center")], avoid=avoid)
            if t is not None:
                placed.append(disp)
                break
    return placed


def water_label(ax, cam, dpx, name, avoid):
    L = osm_layers()
    pts = []
    for t, g in L["waterways"]:
        if t.get("name") == name:
            pts += draped_runs(cam, dpx, g, .02)
    if not pts:
        return False
    P = np.vstack(pts)
    med = np.median(P, axis=0)
    for k in np.argsort(np.hypot(*(P - med).T))[::5]:
        t = cm.place_label(ax, name, *P[k], mm.font(11.8, "Italic"), WATER, halo_fx=mm.halo(2.8),
                           offsets=[(0, 9, "center", "bottom"), (0, -9, "center", "top")], avoid=avoid)
        if t is not None:
            return True
    return False


def draw_streaks(ax, cam, dpx, lines):
    segs, cols, heads = [], [], []
    for q in lines:
        for r in draped_runs(cam, dpx, q, 10.0, lift_m=10.0):    # step 10 km: no extra densifying
            n = len(r)
            for k in range(n - 1):
                segs.append(r[k:k + 2])
                cols.append((1, 1, 1, .1 + .72 * (k + 1) / (n - 1)))
            d = r[-1] - r[-2]
            if np.hypot(*d) > .3:
                d = d / np.hypot(*d)
                p = r[-1]
                nrm = np.array([-d[1], d[0]])
                heads.append([p + d * 6.0, p + nrm * 3.0, p - nrm * 3.0])
    ax.add_collection(LineCollection(segs, colors=cols, linewidths=.75, zorder=9, capstyle="round"))
    ax.add_collection(PolyCollection(heads, facecolors=[(1, 1, 1, .95)], edgecolors="none", zorder=10))
    return len(lines)


# ---------------------------------------------------------------------------------------------- views
WIDE_LABELS = ["Santa Fe", "Santa Fe Baldy", "Lake Peak", "Ski Santa Fe", "Tesuque", "Eldorado", "La Cienega",
               "Pojoaque"]
VIEWS = {
    "a_sw": dict(look_az=40.0, dist=110.0, pitch=13.3, ve=2.0, floor_m=1550.0),
    "b_west": dict(look_az=90.0, dist=110.0, pitch=13.0, ve=2.5, floor_m=1550.0),
    "b_west_ve15": dict(look_az=90.0, dist=110.0, pitch=13.0, ve=1.5, floor_m=1550.0),
    "b_west_ve20": dict(look_az=90.0, dist=110.0, pitch=13.0, ve=2.0, floor_m=1550.0),
    "c_south": dict(look_az=0.0, dist=115.0, pitch=13.0, ve=2.0, floor_m=1550.0),
    "d_nw": dict(look_az=135.0, dist=110.0, pitch=13.0, ve=2.0, floor_m=1550.0),
    "e_basin": dict(look_az=35.0, dist=30.0, pitch=30.0, ve=1.6, region=(4.0, 16.5, 1.5, 15.0), floor_m=2560.0,
                    haze=.08, local_scale=True, iso=5.0),
    "h_wind": dict(look_az=60.0, dist=62.0, pitch=20.0, ve=2.0, region=(-9.0, 14.0, -8.0, 14.0), floor_m=1800.0,
                   haze=.12),
}


def key_for_temp(scale):
    return dict(label_ink=True)


def temp_figure(stem, view, frame_list, labels, rnd, strict, field="temp", panel_titles=None, wind=False,
                close=False):
    """One figure: a key band and one or more rendered panels from the same camera."""
    terr = city_terrain() if close else wide_terrain()
    layers = fabric(terr, close)
    region = view.get("region", CITY_REGION if close else (X0, X1, Y0, Y1))
    v = dict(view, region=region)
    info = dict(view={k: v[k] for k in v if k not in ("title",)}, frames=[mst(T2UTC[i]) for i in frame_list])
    h = D2["HGT"][0].astype(float)
    if field == "temp":
        ts = [k_f(D2["T2"][i]) for i in frame_list]
        if view.get("local_scale"):                        # key fitted to the cells inside this block only
            rx0, rx1, ry0, ry1 = region
            XC, YC = np.meshgrid(M.XC2, M.YC2)
            m = (XC >= rx0 - G2.dx) & (XC <= rx1 + G2.dx) & (YC >= ry0 - G2.dx) & (YC <= ry1 + G2.dx)
            scale = temp_scale([t[m] for t in ts])
            scale.step = 2 if scale.hi - scale.lo <= 16 else 5
            info["local_scale_f"] = [scale.lo, scale.hi]
        else:
            scale = temp_scale(ts)
        rgbs = [scale.rgb(field_on(terr, t)) for t in ts]
        bold = "Temperature"
        unit = "°F"
        key_kw = dict(label_ink=True)
    elif field == "resid":
        t = k_f(D2["T2"][frame_list[0]])
        fit, fit_info = height_fit(t, h)
        res = t - fit(h)
        scale, hi, lo = div_scale(res)
        rgbs = [scale.rgb(field_on(terr, res))]
        bold = "Temperature relative to height"
        key_kw = dict(fmt=lambda x: "0" if x == 0 else M.minus(f"{x:+g}"), saturate_hi=hi, saturate_lo=lo,
                      key_x=6.35, key_len=3.0)
        info.update(fit=fit_info, limit_f=scale.hi, residual_range_f=[round(float(res.min()), 1),
                                                                       round(float(res.max()), 1)],
                    residual_sd_f=round(float(res.std()), 2))
    else:  # wind speed
        i = frame_list[0]
        ue, ve_ = M.earth_wind(i)
        spd = np.hypot(ue, ve_) * MPH
        hi = float(np.ceil(np.percentile(spd, 99.5) / 5) * 5)
        scale = M.Scale("viridis", 0.0, hi, 5, "mph")
        rgbs = [scale.rgb(field_on(terr, spd))]
        bold = "10 m wind"
        key_kw = dict(saturate_hi=bool(spd.max() > hi))
        info.update(max_mph=round(float(spd.max()), 1), scale_mph=[0, hi])
    renders = [render(terr, rgb, v, layers=layers) for rgb in rgbs]
    cam0 = renders[0][2]
    vec = north_vector(cam0)
    when = mst(T2UTC[frame_list[0]])
    ve_txt = f"heights ×{v['ve']:g}"
    if field == "temp" and len(frame_list) == 1:
        subs = [f"°F at {when} · {ve_txt}"]
        if v.get("iso") is not None:
            subs = [f"°F at {when} · ink line {v['iso']:g} °F · {ve_txt}"]
    elif field == "temp":
        subs = [f"°F, one scale for all three panels · {ve_txt}"]
    elif field == "resid":
        subs = ["°F colder (−) or warmer (+) than height alone predicts", f"{when} · {ve_txt}"]
    else:
        subs = [f"mph at {when} · lines follow the flow · {ve_txt}"]
    W = DESK_W
    imgs = [downsample(r[0], r[2]["ss"]) for r in renders]
    lab_h = .42 if panel_titles else 0.0
    hs = [W * im.shape[0] / im.shape[1] for im in imgs]
    bh_est = .62 + .3 * len(subs)
    H = bh_est + .1 + sum(hh + lab_h for hh in hs)
    fig = plt.figure(figsize=(W, H), dpi=DPI)
    kax, bh = band(fig, W, H, bold, subs, scale, key_kw, vec)
    if field == "resid":
        ky = bh - .5
        kax.text(6.35 - .3, ky + .075, "colder", ha="right", va="center", color=INK2, fontproperties=mm.font(12.8))
        kax.text(6.35 + 3.0 + .3, ky + .075, "warmer", ha="left", va="center", color=INK2,
                 fontproperties=mm.font(12.8))
    y = H - bh - .1
    out = []
    for n, ((img2, dpx, cam), im) in enumerate(zip(renders, imgs)):
        if panel_titles:
            fig.text(0, (y - .04) / H, panel_titles[n], ha="left", va="top", color=INK,
                     fontproperties=mm.font(16.5, "SemiBold"))
            y -= lab_h
        ax, hh = image_axes(fig, im, y - hs[n], W)
        y -= hs[n]
        vinfo = draw_vectors(ax, cam, dpx, close)
        if v.get("iso") is not None and field == "temp":
            lev = v["iso"]
            fine, fxs, fys = M.fine_field(G2, ts[n])
            segs = []
            for sg in cm.contour_lines(fxs, fys, gaussian_filter(fine, 1.0), lev, min_len=.6):
                segs += draped_runs(cam, dpx, sg, .02, lift_m=4.0)
            ax.add_collection(LineCollection(segs, colors=[(*to_rgb(INK), .8)], linewidths=1.1, zorder=9))
            vinfo["iso_runs"] = len(segs)
        pinfo = {}
        if wind:
            pinfo["streaks"] = draw_streaks(ax, cam, dpx, streaks(frame_list[0], cam["region"], .75, seconds=200.0))
        pts = place_points(labels)
        hills = []
        if close:
            for hn in ("Sun Mountain", "Atalaya Mountain"):
                hx, hy = osm_hill(hn)
                hills.append((hn, hx, hy, "hill"))
        shown, hidden, missed = draw_places(ax, cam, dpx, pts + hills)
        if close:
            fig.canvas.draw()
            r = fig.canvas.get_renderer()
            avoid = [t.get_window_extent(r) for t in ax.texts]
            pinfo["roads"] = road_labels(ax, cam, dpx, ["I-25", "St Francis Dr", "Cerrillos Rd", "St Michael's Dr",
                                                         "Paseo de Peralta"], avoid)
            fig.canvas.draw()
            avoid = [t.get_window_extent(r) for t in ax.texts]
            pinfo["river_label"] = water_label(ax, cam, dpx, "Santa Fe River", avoid)
        sb = scale_bar_3d(ax, cam, 1.0 if close else (2.0 if "region" in view else 5.0)) \
            if n == len(renders) - 1 else None
        out.append(dict(shown=shown, hidden=hidden, missed=missed, vectors=vinfo, scale_bar=sb, **pinfo,
                        depth_steps=cam["K"]))
    info["panels"] = out
    info["north_screen_vector"] = [round(float(c), 3) for c in vec]
    qa = M.save(fig, stem, rnd, strict, DPI)
    info["qa"] = qa
    return info


def overview(stems, titles, rnd, strict):
    ims = [np.asarray(Image.open(OUT / f"{s}.png").convert("RGB")) for s in stems]
    ncol = 3
    gap, lab = .18, .36
    cw = (DESK_W - (ncol - 1) * gap) / ncol
    rows = [list(range(r, min(r + ncol, len(ims)))) for r in range(0, len(ims), ncol)]
    rh = [max(cw * ims[k].shape[0] / ims[k].shape[1] for k in row) for row in rows]
    H = sum(lab + h + gap for h in rh)
    fig = plt.figure(figsize=(DESK_W, H), dpi=DPI)
    y = H
    for row, h in zip(rows, rh):
        for c, k in enumerate(row):
            x = c * (cw + gap)
            fig.text(x / DESK_W, (y - .03) / H, titles[k], ha="left", va="top", color=INK,
                     fontproperties=mm.font(13.5, "SemiBold"))
            hk = cw * ims[k].shape[0] / ims[k].shape[1]
            a = fig.add_axes([x / DESK_W, (y - lab - hk) / H, cw / DESK_W, hk / H])
            a.imshow(ims[k], interpolation="lanczos")
            a.set_axis_off()
        y -= lab + h + gap
    return M.save(fig, "overview", rnd, strict, DPI)


def dem_detail():
    """Does z14 add real relief detail over z13 in the city box? RMS of the difference after removing the shared
    smooth part, against the RMS of z13's own fine-scale relief."""
    t14, t13 = city_terrain(14), city_terrain(13)
    d = t14.z - t13.z
    hp13 = t13.z - gaussian_filter(t13.z, 4)
    return dict(rms_z14_minus_z13_m=round(float(np.sqrt(np.mean(d ** 2))), 2),
                p99_abs_diff_m=round(float(np.percentile(np.abs(d), 99)), 2),
                rms_fine_relief_z13_m=round(float(np.sqrt(np.mean(hp13 ** 2))), 2))


def notes(night):
    """Numbers quoted in the README: where the height-relative anomaly is warm or cold, and the night frames."""
    import shapely
    from matplotlib.path import Path as MPath
    t = k_f(D2["T2"][FR["cold"]])
    h = D2["HGT"][0].astype(float)
    fit, _ = height_fit(t, h)
    res = t - fit(h)
    XC, YC = np.meshgrid(M.XC2, M.YC2)
    in_city = M.CITY.contains_points(np.c_[XC.ravel(), YC.ravel()]).reshape(XC.shape)
    lu = D2["LU_INDEX"][0]
    sp = np.hypot(*M.earth_wind(FR["cold"])) * MPH
    mtn = h > 2300
    out = dict(resid_mean_in_city_limits_f=round(float(res[in_city].mean()), 2), n_city=int(in_city.sum()),
               resid_mean_urban_lu13_f=round(float(res[lu == 13].mean()), 2), n_urban=int((lu == 13).sum()),
               resid_mean_rest_below_2300m_f=round(float(res[(h < 2300) & ~in_city].mean()), 2),
               resid_vs_wind_corr_above_2300m=round(float(np.corrcoef(res[mtn], sp[mtn])[0, 1]), 2))
    for name in ("Eldorado", "La Cienega", "Ski Santa Fe", "Santa Fe"):
        x, y = PLACES[name]["xy"]
        j, r = int(round((x - G2.x0) / G2.dx)), int(round((y - G2.y0) / G2.dx))
        out[f"resid_at_{name}"] = round(float(res[r, j]), 1)
    out["night"] = {}
    for k in night:
        tt = k_f(D2["T2"][k])
        out["night"][mst(T2UTC[k])] = dict(mean=round(float(tt.mean()), 2), min=round(float(tt.min()), 1),
                                           max=round(float(tt.max()), 1),
                                           plains_below_2300m_mean=round(float(tt[h < 2300].mean()), 2),
                                           above_3000m_mean=round(float(tt[h > 3000].mean()), 2),
                                           city_mean=round(float(tt[in_city].mean()), 2))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--round", type=int, default=1)
    ap.add_argument("--only", default="")
    ap.add_argument("--strict", action="store_true")
    ap.add_argument("--outdir", default="", help="checks only: write here instead of figures/nest_stills/oblique")
    a = ap.parse_args()
    global OUT
    if a.outdir:
        OUT = Path(a.outdir)
        M.OUT, M.PREV = OUT, OUT / "previous"
    M.fs.configure(18)
    OUT.mkdir(parents=True, exist_ok=True)
    only = [s for s in a.only.split(",") if s]
    want = lambda s: not only or s in only  # noqa: E731
    cold, rnd, st = FR["cold"], a.round, a.strict
    night = [next(k for k, t in enumerate(T2UTC) if (t.hour, t.minute) == hm) for hm in ((3, 0), (8, 0), (14, 0))]
    jobs = []
    for key in ("a_sw", "b_west", "b_west_ve15", "b_west_ve20", "c_south", "d_nw"):
        jobs.append((key, lambda key=key: temp_figure(key, VIEWS[key], [cold], WIDE_LABELS, rnd, st)))
    jobs += [
        ("e_basin", lambda: temp_figure("e_basin", VIEWS["e_basin"], [cold],
                                        ["Ski Santa Fe", "Lake Peak", "Santa Fe Baldy"], rnd, st)),
        ("f_height", lambda: temp_figure("f_height", VIEWS["a_sw"], [cold], WIDE_LABELS, rnd, st, field="resid")),
        ("g_night", lambda: temp_figure("g_night", VIEWS["a_sw"], night, ["Santa Fe", "Santa Fe Baldy", "Eldorado"],
                                        rnd, st, panel_titles=[mst(T2UTC[k]).replace(" MST,", "")
                                                               for k in night])),
        ("h_wind", lambda: temp_figure("h_wind", VIEWS["h_wind"], [cold], ["Santa Fe", "Santa Fe Baldy", "Lake Peak",
                                                                            "Ski Santa Fe", "Tesuque"], rnd, st,
                                       field="wind", wind=True)),
        ("city_w", lambda: temp_figure("city_w", dict(look_az=80.0, dist=34.0, pitch=17.0, ve=2.0, haze=.08,
                                                      floor_m=1880.0, local_scale=True), [cold], ["Santa Fe"], rnd, st,
                                       close=True)),
        ("city_nw", lambda: temp_figure("city_nw", dict(look_az=135.0, dist=34.0, pitch=17.0, ve=2.0, haze=.08,
                                                        floor_m=1880.0, local_scale=True), [cold], ["Santa Fe"],
                                        rnd, st, close=True)),
    ]
    global PLACE_AS_PLAZA
    report_f = OUT / "obliques_numbers.json"
    report = json.loads(report_f.read_text()) if report_f.exists() else {}
    for key, fn in jobs:
        if not want(key):
            continue
        PLACE_AS_PLAZA = key.startswith("city")
        info = fn()
        report[key] = info
        print(key, json.dumps(info["qa"]), flush=True)
    if want("notes"):
        report["notes"] = notes(night)
        print(json.dumps(report["notes"], indent=1))
    if want("dem"):
        report["dem_z14_vs_z13"] = dem_detail()
        print(report["dem_z14_vs_z13"])
    if want("overview"):
        stems = ["a_sw", "b_west", "c_south", "d_nw", "e_basin", "city_w", "city_nw", "f_height", "h_wind",
                 "b_west_ve15", "b_west_ve20", "g_night"]
        titles = ["a  From the southwest", "b  From the west (×2.5)", "c  From the south", "d  From the northwest",
                  "e  Ski basin", "City from the west", "City from the northwest", "f  Relative to height",
                  "h  Wind at 7 am", "b  Test: heights ×1.5", "b  Test: heights ×2", "g  Night: 8 pm, 1 am, 7 am"]
        have = [(s, t) for s, t in zip(stems, titles) if (OUT / f"{s}.png").exists()]
        report["overview"] = overview([s for s, _ in have], [t for _, t in have], rnd, st)
    report["osm"] = osm_layers()["stats"]
    report_f.write_text(json.dumps(report, indent=1, default=str, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
