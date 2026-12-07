"""3D cross-section explainer templates for WOOF over Santa Fe, drawn from real model data.

    /home/christopherren/sw_rain_2026/.venv/bin/python -I scripts/explainers/xsec.py [--round N] [--only t1,t2,...]
        [--strict] [--woof PATH ...]

Templates (figures/explainers/xsec/, 2400 px PNG; `_nws` = the same figure in the NDFD 5 °F temperature classes):
  t1_curtain   terrain block + a vertical wall W of the Plaza -> Plaza -> Ski Santa Fe -> Lake Peak: temperature,
               potential-temperature lines, wind along the wall, cloud as translucent white
  t2_cutaway   the 333 m block with its southern slab removed; the cut face shows the model's level surfaces
  t3_fence     two crossing walls (W-E and N-S through the Plaza)
  t4_column    one 333 m model column at the Plaza: layers by temperature, soil layers, what acts on it
  t5_nest      exploded view: the 1 km grid and the 333 m grid lifted above its footprint, one-way boundary arrows
  storm_curtain  (WOOF tornado run, if its files exist) vertical velocity through the strongest updraft

Model-agnostic: every template takes a Model3D (heights of level interfaces and mass levels, temperature, potential
temperature, earth-relative wind, vertical velocity, cloud and precipitation mixing ratios on the model's own grid).
Loaders: hrrr_source() (HRRR native hybrid levels, from scripts/explainers/xsec_fetch_hrrr.py), woof_source() (a full
WOOF wrfout netCDF file) and woof_levels() (WOOF t1-bref level geometry rebuilt from the namelist and the run's own
surface pressure, checked against the five saved levels).

Rendering: the terrain block is make_obliques.render() (30 m DEM column scan-converter, same camera, hillshade, walls,
scale bar and north arrow). Walls, columns and the nest blocks are triangles rasterised here in numpy with perspective-
correct depth, z-tested against the terrain's depth buffer; lines are depth-tested the same way and drawn as vectors.
Sections sample the model only along the section line, at the model's own grid spacing, and keep the model's own
levels in the vertical (one flat colour per cell). House rules: Inter, white, no headline, keys inside, viridis for
temperature, diverging ramp centred at 0 for vertical velocity, text_gate, previous renders kept in previous/.
"""
from __future__ import annotations

import argparse
import glob
import json
import re
import sys
import tomllib
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "nest_stills"))
import make_stills as M  # noqa: E402
import make_obliques as O  # noqa: E402
from make_stills import INK, INK2, ALPHA, LAND_HI, LAND_LO, PM, mm, cm, pdm, plt, to_rgb, map_coordinates, \
    gaussian_filter, inch_axes, key_bar, k_f, minus  # noqa: E402
import contourpy  # noqa: E402
import matplotlib.patheffects as pe  # noqa: E402
from matplotlib.collections import LineCollection, PolyCollection  # noqa: E402
from matplotlib.colors import LinearSegmentedColormap  # noqa: E402
from matplotlib.patches import FancyArrowPatch  # noqa: E402

OUT = ROOT / "figures" / "explainers" / "xsec"
M.OUT, M.PREV = OUT, OUT / "previous"        # make_obliques points these at figures/nest_stills/oblique on import
O.OUT = OUT
DATA = ROOT / "data" / "explainers" / "xsec"
T1B = ROOT / "pilot" / "overnight" / "t1-bref"
TOR = ROOT / "pilot" / "tornado"
W_IN, DPI, SS = 12.0, 200, 2
G, RD, CP = 9.81, 287.04, 1004.5
KAPPA = RD / CP
AIR = "#eef1f3"                                # the cut face's air, a neutral pale grey-blue (no data)
GROUND = "#d9d5cc"                             # make_obliques' west wall colour: model ground on walls
WHITE = np.ones(3)
LAND_RGB = np.array(to_rgb("#efe8dc"))                 # warm pale land under the hillshade (no field draped)


# ============================================================================================== namelist facts
def namelist_facts():
    """Facts quoted on the figures, read from the t1-bref namelist and toml, with the expected values asserted."""
    txt = (T1B / "namelist.input").read_text()

    def val(key):
        m = re.search(rf"^\s*{key}\s*=\s*(.+?)\s*$", txt, re.M)
        assert m, key
        return [v.strip() for v in m.group(1).split(",") if v.strip()]

    cfg = tomllib.loads((T1B / "sf_t1-bref.toml").read_text())
    f = dict(dt1=float(val("time_step")[0]), ratio=int(val("parent_time_step_ratio")[1]),
             radt=float(val("radt")[0]), radt2=float(val("radt")[1]), e_vert=int(val("e_vert")[0]),
             mp=int(val("mp_physics")[0]), pbl=int(val("bl_pbl_physics")[0]), sfclay=int(val("sf_sfclay_physics")[0]),
             lsm=int(val("sf_surface_physics")[0]), ra_lw=int(val("ra_lw_physics")[0]),
             ra_sw=int(val("ra_sw_physics")[0]), soil=int(val("num_soil_layers")[0]),
             p_top=float(val("p_top_requested")[0]), feedback=int(val("feedback")[0]),
             bdy_s=int(val("interval_seconds")[0]), cu=int(val("cu_physics")[0]),
             dx1=float(val("dx")[0]), nx1=int(val("e_we")[0]) - 1, ny1=int(val("e_sn")[0]) - 1,
             nx2=int(val("e_we")[1]) - 1, ny2=int(val("e_sn")[1]) - 1,
             hist1=int(val("history_interval_s")[0]), hist2=int(val("history_interval_s")[1]))
    want = dict(dt1=5.0, ratio=3, radt=12.0, radt2=12.0, e_vert=50, mp=8, pbl=1, sfclay=91, lsm=2, ra_lw=4, ra_sw=4,
                soil=4, p_top=5000.0, feedback=0, bdy_s=3600, cu=0, dx1=1000.0, nx1=146, ny1=154, nx2=138, ny2=162,
                hist1=3600, hist2=900)
    assert f == want, {k: (f[k], want[k]) for k in want if f[k] != want[k]}
    sh = cfg["shared"]
    f.update(dt2=f["dt1"] / f["ratio"], dx2=f["dx1"] / 3, eta=np.array(sh["eta_levels"], float), etac=sh["etac"],
             hybrid_opt=sh["hybrid_opt"])
    assert len(f["eta"]) == f["e_vert"] and f["hybrid_opt"] == 2
    return f


NL = namelist_facts()


# ============================================================================================== sources
@dataclass
class Model3D:
    """One model state on its own grid. zw: level interfaces (nz+1), z: mass levels (nz), both m above sea level."""
    name: str
    valid: datetime                     # UTC
    grid: object                        # make_stills.Grid: frac() from model-projection km
    hgt: np.ndarray
    zw: np.ndarray
    z: np.ndarray
    f: dict                             # T, theta (K), p (Pa), ue, ve (earth, m/s), w (m/s), qc, qp (kg/kg)
    meta: dict = field(default_factory=dict)
    soil: dict | None = None            # dz_m (layer thicknesses), tslb (layers, ny, nx) K or None


def north_angle(proj, lon, lat):
    """Clockwise angle (rad) of true north from the projection's +y axis."""
    x0, y0 = proj(lon, lat)
    x1, y1 = proj(lon, lat + .01)
    return np.arctan2(x1 - x0, y1 - y0)


def hrrr_source(fh):
    d = np.load(DATA / f"hrrr_nat_2026120600_f{fh:02d}.npz")
    meta = json.loads(str(d["meta"]))
    valid = datetime.strptime(meta["valid_utc"], "%Y%m%d %H%M")
    assert valid == datetime(2026, 12, 6, 0) + timedelta(hours=fh), valid
    lat, lon = d["lat"], d["lon"]
    grid = M.Grid("HRRR 3 km", lat, lon, M.HRRR_PROJ, 3.0)
    z, p, T = d["HGT"].astype(float), d["PRES"].astype(float), d["TMP"].astype(float)
    nz, n = z.shape[0], d["UGRD"].shape[0]
    hs = d["HGT_sfc"].astype(float)
    assert (np.diff(z, axis=0) > 0).all() and (z[0] > hs).all() and (np.diff(p, axis=0) < 0).all()
    zw = np.empty((nz + 1, *hs.shape))
    zw[0], zw[1:nz], zw[nz] = hs, .5 * (z[1:] + z[:-1]), z[-1] + .5 * (z[-1] - z[-2])

    def pad(a):
        out = np.full((nz, *hs.shape), np.nan)
        out[:n] = a
        return out

    q = d["SPFH"].astype(float)
    rho = p[:n] / (RD * T[:n] * (1 + .608 * q))
    w = -d["VVEL"].astype(float) / (rho * G)                       # omega (Pa/s) -> w (m/s), hydrostatic
    th = north_angle(M.HRRR_PROJ, lon, lat)                          # grid-relative -> earth-relative
    u, v = d["UGRD"].astype(float), d["VGRD"].astype(float)
    ue, ve = u * np.cos(th) - v * np.sin(th), u * np.sin(th) + v * np.cos(th)
    f = dict(T=T, p=p, theta=T * (1e5 / p) ** KAPPA, ue=pad(ue), ve=pad(ve), w=pad(w), qv=pad(q),
             qc=pad(d["CLMR"].astype(float) + d["CIMIXR"].astype(float)),
             qp=pad(d["RWMR"].astype(float) + d["SNMR"].astype(float) + d["GRLE"].astype(float)))
    meta.update(levels_all_fields=n, levels_geometry=nz)
    return Model3D("HRRR 3 km", valid, grid, hs, zw, z, f, meta)


def woof_source(path, t=None, near_utc=None):
    """A full WOOF wrfout (netCDF4): z from (PH + PHB)/g, theta = T + 300, T from theta and P + PB, U/V/W destaggered and
    U/V rotated to earth with COSALPHA/SINALPHA, QCLOUD + QICE as cloud, QRAIN + QSNOW + QGRAUP as precipitation."""
    import netCDF4
    from pyproj import Proj
    with netCDF4.Dataset(path) as nc:
        times = [datetime.strptime("".join(c.astype(str)), "%Y-%m-%d_%H:%M:%S") for c in nc.variables["Times"][:]]
        if t is None:
            t = 0 if near_utc is None else int(np.argmin([abs((x - near_utc).total_seconds()) for x in times]))

        def g(k):
            v = nc.variables[k]
            a = v[t] if v.dimensions[0] == "Time" else v[:]
            return np.asarray(np.ma.filled(a, np.nan), float)

        has = nc.variables.keys()
        zw = (g("PH") + g("PHB")) / G
        theta = g("T") + 300.0
        p = g("P") + g("PB")
        T = theta * (p / 1e5) ** KAPPA
        u, v, w = g("U"), g("V"), g("W")
        u, v, w = .5 * (u[..., :-1] + u[..., 1:]), .5 * (v[:, :-1] + v[:, 1:]), .5 * (w[:-1] + w[1:])
        ca, sa = g("COSALPHA"), g("SINALPHA")
        q = {k: (g(k) if k in has else np.zeros_like(T)) for k in ("QVAPOR", "QCLOUD", "QICE", "QSNOW", "QRAIN",
                                                                  "QGRAUP")}
        lat, lon, hgt = g("XLAT"), g("XLONG"), g("HGT")
        assert int(nc.MAP_PROJ) == 1, "Lambert only"
        proj = Proj(proj="lcc", lat_1=float(nc.TRUELAT1), lat_2=float(nc.TRUELAT2), lat_0=float(nc.MOAD_CEN_LAT),
                    lon_0=float(nc.STAND_LON), R=6370000.0)
        dx = float(nc.DX) / 1e3
        soil = None
        if "DZS" in has and "TSLB" in has:
            soil = dict(dz_m=g("DZS").ravel(), tslb=g("TSLB"))
        dom = int(getattr(nc, "GRID_ID", 0))
    assert np.abs(zw[0] - hgt).max() < 1.0, "PH+PHB at the bottom must be the terrain"
    grid = M.Grid(f"WOOF {dx * 1e3:.0f} m", lat, lon, proj, dx)
    f = dict(T=T, p=p, theta=theta, ue=u * ca - v * sa, ve=v * ca + u * sa, w=w, qv=q["QVAPOR"],
             qc=q["QCLOUD"] + q["QICE"], qp=q["QRAIN"] + q["QSNOW"] + q["QGRAUP"])
    name = f"WOOF {'333 m' if abs(dx - 1 / 3) < .01 else f'{dx:g} km'}"
    return Model3D(name, times[t], grid, hgt, zw, .5 * (zw[1:] + zw[:-1]), f,
                   dict(path=str(path), time_index=t, domain=dom), soil)


def hybrid_b(eta, etac):
    """WRF hybrid_opt = 2 column-mass weighting B(eta) (Park et al. 2019; WRF module_initialize_real)."""
    c1 = 2 * etac ** 2 / (1 - etac) ** 3
    c2 = -etac * (4 + etac + etac ** 2) / (1 - etac) ** 3
    c3 = 2 * (1 + etac + etac ** 2) / (1 - etac) ** 3
    c4 = -(1 + etac) / (1 - etac) ** 3
    b = c1 + c2 * eta + c3 * eta ** 2 + c4 * eta ** 3
    return np.where(eta >= etac, b, 0.0)


def woof_levels(dom, when_utc, hrrr):
    """WOOF t1-bref level geometry for every column of one domain, rebuilt because only the lowest 5 levels were saved:
    interface pressures from the namelist eta levels (hybrid_opt 2, etac, p_top) and the run's own surface pressure,
    heights by hypsometric integration upward from the model terrain. Layer temperatures: WOOF's own for the lowest five
    levels, HRRR (same valid time, interpolated in log pressure) above. Checked against the five saved WOOF levels.
    Temperature shown above level 5 is the HRRR level nearest in log pressure (no finer than HRRR's own levels)."""
    st = np.load(T1B / f"t1-bref_d0{dom}_static.npz")
    sfc = np.load(T1B / f"t1-bref_d0{dom}_sfc.npz")
    low = np.load(T1B / f"t1-bref_d0{dom}_low.npz")
    files = [M.utc(x) for x in sfc["files"]]
    i = files.index(when_utc)
    assert low["Z"].shape[0] == len(files)
    dx = NL["dx1"] / 1e3 if dom == 1 else NL["dx2"] / 1e3
    grid = M.Grid(f"WOOF {'1 km' if dom == 1 else '333 m'}", st["XLAT"], st["XLONG"], PM, dx)
    hgt = st["HGT"].astype(float)
    eta, pt = NL["eta"], NL["p_top"]
    B = hybrid_b(eta, NL["etac"])
    ps = sfc["PSFC"][i].astype(float)
    pw = B[:, None, None] * (ps - pt) + (eta - B)[:, None, None] * (1e5 - pt) + pt
    nz = len(eta) - 1
    pm = np.sqrt(pw[1:] * pw[:-1])
    # HRRR temperature and humidity at the WOOF cell centres (bilinear), then in log pressure per column
    XX, YY = np.meshgrid(grid.x0 + np.arange(hgt.shape[1]) * dx, grid.y0 + np.arange(hgt.shape[0]) * dx)
    hT = np.stack([hrrr.grid.sample(a, XX, YY, "bilinear") for a in hrrr.f["T"]])
    hp = np.stack([hrrr.grid.sample(a, XX, YY, "bilinear") for a in hrrr.f["p"]])
    hq = np.stack([hrrr.grid.sample(np.nan_to_num(a), XX, YY, "bilinear") for a in hrrr.f["qv"]])
    Tl = np.empty((nz, *hgt.shape))
    ql = np.empty_like(Tl)
    Tn = np.empty_like(Tl)                                          # shown: nearest HRRR level in log p
    lp = -np.log(hp)
    for r in range(hgt.shape[0]):
        for c in range(hgt.shape[1]):
            x = -np.log(pm[:, r, c])
            Tl[:, r, c] = np.interp(x, lp[:, r, c], hT[:, r, c])
            ql[:, r, c] = np.interp(x, lp[:, r, c], hq[:, r, c])
            k = np.clip(np.searchsorted(lp[:, r, c], x), 1, lp.shape[0] - 1)
            k = np.where(np.abs(lp[k - 1, r, c] - x) < np.abs(lp[k, r, c] - x), k - 1, k)
            Tn[:, r, c] = hT[k, r, c]
    nlow = low["T"].shape[1]
    Tw = low["T"][i].astype(float) * (low["P"][i].astype(float) / 1e5) ** KAPPA   # saved T is potential temperature
    Tl[:nlow], ql[:nlow], Tn[:nlow] = Tw, low["QVAPOR"][i], Tw
    zw = np.empty((nz + 1, *hgt.shape))
    zw[0] = hgt
    for k in range(nz):
        zw[k + 1] = zw[k] + RD * Tl[k] * (1 + .608 * ql[k]) / G * np.log(pw[k] / pw[k + 1])
    z = .5 * (zw[1:] + zw[:-1])
    err = z[:nlow] - low["Z"][i]
    check = dict(levels_checked=nlow, max_abs_err_m=round(float(np.abs(err).max()), 2),
                 rms_err_m=round(float(np.sqrt((err ** 2).mean())), 3),
                 lowest_level_agl_median_m=round(float(np.median(low["Z"][i][0] - hgt)), 2),
                 top_m_median=round(float(np.median(zw[-1])), 0))
    assert check["max_abs_err_m"] < 3.0, check
    f = dict(T=Tn, p=pm, theta=Tn * (1e5 / pm) ** KAPPA)
    soil = dict(dz_m=None, tslb_top2=sfc["TSLB_top2"][i].astype(float), pblh=sfc["PBLH"][i].astype(float),
                t2=sfc["T2"][i].astype(float))
    return Model3D(grid.name, when_utc, grid, hgt, zw, z, f, dict(check=check, n_woof_levels=nlow), soil)


# ============================================================================================== sections
class Section:
    """Samples of a Model3D along a polyline (model-projection km), one cell per grid spacing along each straight
    segment. Horizontal interpolation only along the line; the model's own levels in the vertical."""

    def __init__(self, src, path):
        path = np.asarray(path, float)
        ds = src.grid.dx
        xy, e0, e1, dirs, s, s0, s1 = [], [], [], [], [], [], []
        acc = 0.0
        for a, b in zip(path[:-1], path[1:]):
            L = float(np.hypot(*(b - a)))
            n = max(1, int(round(L / ds)))
            t = np.arange(n + 1) / n
            E = a + (b - a) * t[:, None]
            xy.append(.5 * (E[1:] + E[:-1]))
            e0.append(E[:-1])
            e1.append(E[1:])
            dirs.append(np.repeat(((b - a) / L)[None], n, 0))
            s.append(acc + L * (t[1:] + t[:-1]) / 2)
            s0.append(acc + L * t[:-1])
            s1.append(acc + L * t[1:])
            acc += L
        self.path, self.length = path, acc
        self.xy, self.e0, self.e1, self.dir = map(np.vstack, (xy, e0, e1, dirs))
        self.s, self.s0, self.s1 = map(np.concatenate, (s, s0, s1))
        X, Y = self.xy.T
        smp = lambda a: src.grid.sample(a, X, Y, "bilinear")  # noqa: E731
        self.src, self.n = src, len(X)
        self.hgt = smp(src.hgt)
        self.zw = np.stack([smp(a) for a in src.zw])
        self.z = np.stack([smp(a) for a in src.z])
        self.f = {k: np.stack([smp(a) for a in v]) for k, v in src.f.items() if v.ndim == 3}
        if "ue" in self.f:
            lon, lat = PM(X * 1e3, Y * 1e3, inverse=True)
            th = north_angle(PM, lon, lat)                               # earth -> model-map components
            um = self.f["ue"] * np.cos(th) + self.f["ve"] * np.sin(th)
            vm = -self.f["ue"] * np.sin(th) + self.f["ve"] * np.cos(th)
            self.f["us"] = um * self.dir[:, 0] + vm * self.dir[:, 1]   # wind along the wall (m/s)

    def at_s(self, s):
        """Map-km points at along-path distances s."""
        cum = np.r_[0, np.cumsum(np.hypot(*np.diff(self.path, axis=0).T))]
        return np.c_[np.interp(s, cum, self.path[:, 0]), np.interp(s, cum, self.path[:, 1])]

    def edge_values(self, a):
        """Values of a centre array (..., n) at each cell's two edges, linear in along-path distance between centres."""
        a = np.asarray(a, float)
        b = np.atleast_2d(a)
        L = np.stack([np.interp(self.s0, self.s, r) for r in b])
        R = np.stack([np.interp(self.s1, self.s, r) for r in b])
        return (L[0], R[0]) if a.ndim == 1 else (L, R)


# ============================================================================================== rasteriser
class Canvas:
    """The terrain image and depth buffer at SS x resolution, grown upward when overlays rise above the frame."""

    def __init__(self, img, dpx, cam):
        self.img, self.dep, self.cam = img.astype(np.float32).copy(), dpx.astype(np.float32).copy(), cam

    def screen(self, x, y, zkm):
        return O.to_screen(self.cam, np.asarray(x, float), np.asarray(y, float), np.asarray(zkm, float))

    def pad(self, top=0, bottom=0):
        H, W = self.dep.shape
        if top > 0:
            self.img = np.vstack([np.ones((top, W, 3), np.float32), self.img])
            self.dep = np.vstack([np.full((top, W), np.inf, np.float32), self.dep])
            self.cam["oy"] += top
        if bottom > 0:
            self.img = np.vstack([self.img, np.ones((bottom, W, 3), np.float32)])
            self.dep = np.vstack([self.dep, np.full((bottom, W), np.inf, np.float32)])
        self.cam["Hp"] = self.dep.shape[0]

    def fit(self, pts, margin=60):
        """Pad so that model points pts (m, 3: x, y, z on the exaggerated km axis) fall inside the image."""
        u, v, _ = self.screen(pts[:, 0], pts[:, 1], pts[:, 2])
        top = int(np.ceil(margin - v.min())) if v.min() < margin else 0
        bot = int(np.ceil(v.max() + margin - self.dep.shape[0])) if v.max() > self.dep.shape[0] - margin else 0
        self.pad(top, bot)
        assert u.min() >= 0 and u.max() < self.dep.shape[1], ("overlay wider than the frame", u.min(), u.max())

    def _frags(self, P):
        """Nearest fragment per pixel of triangles P (n, 3, 3) in model coordinates (x km, y km, z km exaggerated):
        pixel index, depth (perspective-correct: 1/depth interpolated in screen space), triangle index."""
        n = len(P)
        u, v, d = self.screen(P[..., 0].ravel(), P[..., 1].ravel(), P[..., 2].ravel())
        u, v, d = u.reshape(n, 3), v.reshape(n, 3), d.reshape(n, 3)
        H, W = self.dep.shape
        den = (v[:, 1] - v[:, 2]) * (u[:, 0] - u[:, 2]) + (u[:, 2] - u[:, 1]) * (v[:, 0] - v[:, 2])
        x0 = np.clip(np.floor(u.min(1) - .5), 0, W - 1).astype(int)
        x1 = np.clip(np.ceil(u.max(1) - .5), 0, W - 1).astype(int)
        y0 = np.clip(np.floor(v.min(1) - .5), 0, H - 1).astype(int)
        y1 = np.clip(np.ceil(v.max(1) - .5), 0, H - 1).astype(int)
        ok = (np.abs(den) > 1e-9) & (d.min(1) > 0) & (u.max(1) >= 0) & (u.min(1) < W) & (v.max(1) >= 0) & \
            (v.min(1) < H)
        bw, bh = x1 - x0 + 1, y1 - y0 + 1
        idx = np.flatnonzero(ok)
        idx = idx[np.argsort((bw * bh)[idx], kind="stable")]
        pix_l, dep_l, tri_l = [], [], []
        st = 0
        while st < len(idx):
            en = st + 1
            mw, mh = bw[idx[st]], bh[idx[st]]
            while en < len(idx):                                         # grow the chunk under ~3 M candidate px
                mw2, mh2 = max(mw, bw[idx[en]]), max(mh, bh[idx[en]])
                if (en - st + 1) * mw2 * mh2 > 3_000_000:
                    break
                mw, mh, en = mw2, mh2, en + 1
            ch = idx[st:en]
            st = en
            PX = x0[ch, None, None] + np.arange(mw)[None, None, :]
            PY = y0[ch, None, None] + np.arange(mh)[None, :, None]
            px, py = PX + .5, PY + .5
            uu, vv, dd, dn = u[ch][:, :, None, None], v[ch][:, :, None, None], d[ch][:, :, None, None], \
                den[ch][:, None, None]
            w0 = ((vv[:, 1] - vv[:, 2]) * (px - uu[:, 2]) + (uu[:, 2] - uu[:, 1]) * (py - vv[:, 2])) / dn
            w1 = ((vv[:, 2] - vv[:, 0]) * (px - uu[:, 2]) + (uu[:, 0] - uu[:, 2]) * (py - vv[:, 2])) / dn
            w2 = 1 - w0 - w1
            m = (PX <= x1[ch, None, None]) & (PY <= y1[ch, None, None]) & (w0 >= -1e-6) & (w1 >= -1e-6) & \
                (w2 >= -1e-6)
            tt, yy, xx = np.nonzero(m)
            inv = (w0 / dd[:, 0] + w1 / dd[:, 1] + w2 / dd[:, 2])[tt, yy, xx]
            pix_l.append((y0[ch][tt] + yy) * W + x0[ch][tt] + xx)
            dep_l.append(1.0 / inv)
            tri_l.append(ch[tt])
        if not pix_l:
            return np.zeros(0, int), np.zeros(0), np.zeros(0, int)
        pix, dep, tri = np.concatenate(pix_l), np.concatenate(dep_l), np.concatenate(tri_l)
        o = np.lexsort((dep, pix))
        pix, dep, tri = pix[o], dep[o], tri[o]
        first = np.r_[True, pix[1:] != pix[:-1]]
        return pix[first], dep[first], tri[first]

    def tris(self, P, rgb, bias=0.0):
        """Opaque triangles with flat colours rgb (n, 3), z-tested against the buffer; `bias` km lets geometry lying on
        a block wall win the tie."""
        P = np.asarray(P, float)
        if not len(P):
            return 0
        pix, dep, tri = self._frags(P)
        flat_d = self.dep.reshape(-1)
        win = dep - bias < flat_d[pix]
        pix, dep, tri = pix[win], dep[win], tri[win]
        flat_d[pix] = dep
        self.img.reshape(-1, 3)[pix] = np.asarray(rgb, np.float32)[tri]
        return int(len(pix))

    def tris_alpha(self, P, rgb, alpha, bias=0.0):
        """Translucent triangles: blended over whatever is behind them, depth not written."""
        P = np.asarray(P, float)
        if not len(P):
            return 0
        pix, dep, tri = self._frags(P)
        win = dep - bias < self.dep.reshape(-1)[pix]
        pix, tri = pix[win], tri[win]
        im = self.img.reshape(-1, 3)
        im[pix] = im[pix] * (1 - alpha) + np.asarray(rgb, np.float32)[tri] * alpha
        return int(len(pix))

    def quads(self, Q, rgb, bias=0.0, alpha=None):
        Q = np.asarray(Q, float)
        if not len(Q):
            return 0
        T = np.concatenate([Q[:, [0, 1, 2]], Q[:, [0, 2, 3]]])
        rgb = np.concatenate([rgb, rgb])
        return self.tris(T, rgb, bias) if alpha is None else self.tris_alpha(T, rgb, alpha, bias)

    def runs(self, P, rel=.004, absol=.05, min_px=4, sky=False):
        """Visible runs (1x px) of a 3D polyline P (m, 3), depth-tested against the buffer (make_obliques.visible);
        sky=True also keeps points drawn over the empty background."""
        P = np.asarray(P, float)
        u, v, d = self.screen(P[:, 0], P[:, 1], P[:, 2])
        ok = O.visible(self.cam, self.dep, u, v, d, rel=rel, absol=absol)
        if sky:
            H, W = self.dep.shape
            inb = (u >= 0) & (u < W) & (v >= 0) & (v < H)
            r, c = np.clip(v.astype(int), 0, H - 1), np.clip(u.astype(int), 0, W - 1)
            ok = ok | (inb & ~np.isfinite(self.dep[r, c]))
        out, cur = [], []
        for k in range(len(P)):
            if ok[k]:
                cur.append((u[k] / SS, v[k] / SS))
            elif cur:
                out.append(np.array(cur))
                cur = []
        if cur:
            out.append(np.array(cur))
        return [r for r in out if len(r) > 1 and np.hypot(*np.diff(r, axis=0).T).sum() > min_px]


def densify3(P, step):
    P = np.asarray(P, float)
    out = [P[:1]]
    for a, b in zip(P[:-1], P[1:]):
        n = max(1, int(np.ceil(np.hypot(*(b[:2] - a[:2])) / step)))
        out.append(a + (b - a) * (np.arange(1, n + 1) / n)[:, None])
    return np.vstack(out)


# ============================================================================================== walls
def cell_colours(sec, scale, top_m, cloud=True):
    """Flat colours per cell (nz, n, 3): the key's colours (field at ALPHA over the pale land, as key_bar draws them),
    whitened where there is cloud (cloud water + ice >= 0.01 g/kg; opacity grows with the amount)."""
    tf = k_f(sec.f["T"])
    rgb = M.as_on_map(scale.rgb(np.nan_to_num(tf, nan=scale.lo)), np.array(to_rgb(LAND_HI)))
    if cloud and "qc" in sec.f:
        q = np.nan_to_num(sec.f["qc"])
        a = np.where(q >= 1e-5, np.clip(.42 + .14 * np.log10(np.maximum(q, 1e-5) / 1e-5), .42, .7), 0.0)
        rgb = rgb * (1 - a[..., None]) + a[..., None]
    return rgb


def wall_geometry(sec, ve, top_m, floor_m, colours, ground_rgb=GROUND):
    """Quads for the wall: model ground (floor -> model terrain, neutral) and atmosphere cells (model terrain -> top_m),
    trapezoids whose corners follow the level interfaces linearly between cell centres."""
    zwl, zwr = sec.edge_values(sec.zw)
    Q, C = [], []
    e0, e1 = sec.e0, sec.e1
    top = top_m
    nz = sec.zw.shape[0] - 1
    for k in range(nz):
        bl, br, tl, tr = zwl[k], zwr[k], np.minimum(zwl[k + 1], top), np.minimum(zwr[k + 1], top)
        use = (bl < top) & (br < top) & np.isfinite(colours[k]).all(-1)
        for i in np.flatnonzero(use):
            Q.append([[*e0[i], bl[i]], [*e1[i], br[i]], [*e1[i], tr[i]], [*e0[i], tl[i]]])
            C.append(colours[k, i])
    gr = np.array(to_rgb(ground_rgb))
    for i in range(sec.n):
        Q.append([[*e0[i], floor_m], [*e1[i], floor_m], [*e1[i], zwr[0][i]], [*e0[i], zwl[0][i]]])
        C.append(gr)
    Q = np.array(Q, float)
    Q[..., 2] = Q[..., 2] / 1e3 * ve
    return Q, np.array(C)


def wall_pts(sec, s, z_m, ve):
    xy = sec.at_s(np.asarray(s))
    return np.c_[xy, np.asarray(z_m) / 1e3 * ve]


def iso_lines(sec, field, levels, ve, top_m):
    """Contours of a (nz, n) field drawn on the wall: traced on the (cell, level) index grid, mapped to along-path
    distance and the mass-level heights; clipped at top_m."""
    a = np.asarray(field, float)
    nz = a.shape[0]
    zmax = np.nanmax(np.where(sec.z < top_m + 600, np.arange(nz)[:, None], 0)) + 2
    a = a[:zmax]
    gen = contourpy.contour_generator(np.arange(sec.n, dtype=float), np.arange(a.shape[0], dtype=float),
                                      np.ma.masked_invalid(a), line_type="Separate")
    out = []
    zz = sec.z[:zmax]
    for lev in levels:
        for ln in gen.lines(lev):
            i, k = ln[:, 0], ln[:, 1]
            s = np.interp(i, np.arange(sec.n), sec.s)
            z = map_coordinates(zz, [k, i], order=1, mode="nearest")
            keep = z <= top_m
            for seg in np.split(np.c_[s, z], np.flatnonzero(np.diff(keep.astype(int)) != 0) + 1):
                if len(seg) > 1 and (seg[:, 1] <= top_m).all():
                    out.append((lev, wall_pts(sec, seg[:, 0], seg[:, 1], ve)))
    return out


def dem_profile(sec, ve, step=.03):
    terr = O.wide_terrain()
    s = np.arange(0, sec.length + 1e-9, step)
    xy = sec.at_s(s)
    z = terr.sample(terr.z, xy[:, 0], xy[:, 1])
    return np.c_[xy, z / 1e3 * ve]


# ============================================================================================== figure pieces
def plain_rgb(terr):
    return np.broadcast_to(LAND_RGB, (*terr.z.shape, 3)).copy()


def halo_text(ax, x, y, s, size=12.6, weight="Regular", color=INK, ha="center", va="center", hw=3.0, **kw):
    return ax.text(x, y, s, ha=ha, va=va, color=color, fontproperties=mm.font(size, weight),
                   path_effects=mm.halo(hw), zorder=kw.pop("zorder", 30), **kw)


def band_plain(fig, W, top_in, bold, subs, vec):
    """Bold label and one or two plain lines, north arrow at the right (no key)."""
    bh = .62 + .3 * len(subs)
    kax = inch_axes(fig, 0, top_in - bh, W - 1.25, bh)
    kax.text(0, bh - .02, bold, ha="left", va="top", color=INK, fontproperties=mm.font(19.5, "SemiBold"))
    for n, line in enumerate(subs):
        kax.text(0, bh - .42 - .3 * n, line, ha="left", va="top", color=INK2, fontproperties=mm.font(13.8))
    nax = inch_axes(fig, W - 1.15, top_in - bh, 1.15, bh)
    L = .42
    bx0, by0 = .55 - vec[0] * L / 2, bh / 2 + vec[1] * L / 2
    nax.annotate("", xy=(bx0 + vec[0] * L, by0 - vec[1] * L), xytext=(bx0, by0),
                 arrowprops=dict(arrowstyle="-|>", lw=1.4, color=INK2, mutation_scale=16))
    nax.text(bx0 + vec[0] * (L + .12), by0 - vec[1] * (L + .12), "N", ha="center", va="center", color=INK2,
             fontproperties=mm.font(13.8, "SemiBold"))
    return kax, bh


def figure(cv, bold, subs, scale, key_kw, vec):
    img = O.downsample(cv.img, SS)
    bh_est = .62 + .3 * len(subs)
    h_img = W_IN * img.shape[0] / img.shape[1]
    H = bh_est + .1 + h_img
    fig = plt.figure(figsize=(W_IN, H), dpi=DPI)
    if scale is None:
        kax, bh = band_plain(fig, W_IN, H, bold, subs, vec)
    else:
        kax, bh = O.band(fig, W_IN, H, bold, subs, scale, key_kw, vec)
    ax, _ = O.image_axes(fig, img, H - bh - .1 - h_img, W_IN)
    return fig, ax, kax


def temp_scale(values, kind):
    s = M.temp_scale([np.asarray(v)[np.isfinite(v)] for v in values], kind)
    if kind == "viridis":
        s.step = 5 if s.hi - s.lo <= 45 else 10
    else:
        s.step = 10
    base = s.ticks
    s.ticks = lambda: [float(t) + 0.0 for t in base()]          # no "−0" tick
    return s


def key_kw_for(scale):
    return dict(label_ink=True, key_x=7.55, key_len=2.9)


def mst(t):
    """Mountain Time label for a UTC datetime: MDT (UTC-6) from 2 am 8 Mar to 2 am 1 Nov 2026, MST (UTC-7) otherwise
    (same format as make_stills.mst)."""
    dst = datetime(2026, 3, 8, 9) <= t < datetime(2026, 11, 1, 8)
    m = t - timedelta(hours=6 if dst else 7)
    h = m.hour % 12 or 12
    hm = f"{h}" if m.minute == 0 else f"{h}:{m.minute:02d}"
    return f"{hm} {'am' if m.hour < 12 else 'pm'} {'MDT' if dst else 'MST'}, {m:%a} {m.day} {m:%b}"


def ve_text(ve):
    return f"heights ×{ve:g}"


def wind_arrows(ax, cv, sec, ve, top_m, every_km=4.0, heights=(3.0, 4.0, 5.0), tau=150.0):
    """In-plane wind at sparse cells: along-wall component and w, both scaled by tau seconds (w also by the vertical
    exaggeration, so the arrows keep the wall's geometry). Drawn where the anchor is visible."""
    us, w = sec.f["us"], sec.f["w"]
    pick = np.unique(np.clip(np.searchsorted(sec.s, np.arange(every_km / 2, sec.length, every_km)), 0, sec.n - 1))
    n = 0
    for i in pick:
        for hkm in heights:
            zm = hkm * 1e3
            if zm < sec.hgt[i] + 250 or zm > top_m - 150:
                continue
            k = int(np.argmin(np.abs(sec.z[:, i] - zm)))
            if not (np.isfinite(us[k, i]) and np.isfinite(w[k, i])):
                continue
            ds_km = us[k, i] * tau / 1e3
            dz_km = w[k, i] * tau / 1e3 * ve
            if np.hypot(ds_km, dz_km) < .25:
                continue
            c = np.r_[sec.xy[i], sec.z[k, i] / 1e3 * ve]
            d3 = np.r_[sec.dir[i] * ds_km, dz_km]
            a, b = c - d3 / 2, c + d3 / 2
            ua, va, da = cv.screen(*a)
            ub, vb, db = cv.screen(*b)
            uc, vc, dc = cv.screen(*c)
            if not O.visible(cv.cam, cv.dep, uc, vc, dc)[0] or np.hypot(ub[0] - ua[0], vb[0] - va[0]) / SS < 16:
                continue
            ax.add_patch(FancyArrowPatch((ua[0] / SS, va[0] / SS), (ub[0] / SS, vb[0] / SS), arrowstyle="-|>",
                                         mutation_scale=9, lw=1.1, color=INK, zorder=12, shrinkA=0, shrinkB=0,
                                         path_effects=[pe.withStroke(linewidth=2.6, foreground="white", alpha=.8)]))
            n += 1
    return n


def place_ticks(ax, cv, sec, names, ve, top_m, avoid=()):
    """For places on the wall line: a dashed ink line on the wall from the model ground to the top, name above it.
    names: (place key, display name, horizontal alignment)."""
    out = []
    for name, disp, ha in names:
        x, y = M.PLACES[name]["xy"]
        d = np.hypot(sec.xy[:, 0] - x, sec.xy[:, 1] - y)
        cum = np.r_[0, np.cumsum(np.hypot(*np.diff(sec.path, axis=0).T))]
        # along-path distance of the nearest path point
        ss_ = np.linspace(0, sec.length, 4000)
        P = sec.at_s(ss_)
        j = int(np.argmin(np.hypot(P[:, 0] - x, P[:, 1] - y)))
        s0 = ss_[j]
        zg = float(np.interp(s0, sec.s, sec.zw[0]))
        P3 = wall_pts(sec, np.full(40, s0), np.linspace(zg, top_m, 40), ve)
        for r in cv.runs(P3):
            ax.plot(r[:, 0], r[:, 1], color=INK, lw=.9, alpha=.75, ls=(0, (3, 2.5)), zorder=11)
        u, v, _ = cv.screen(*wall_pts(sec, [s0], [top_m], ve)[0])
        dx = {"center": 0, "right": 6, "left": -6}[ha]
        halo_text(ax, u[0] / SS + dx, v[0] / SS - 8, disp, size=13.2, weight="SemiBold", va="bottom", ha=ha)
        out.append(dict(name=disp, s_km=round(float(s0), 2), off_line_km=round(float(np.hypot(*(P[j] - (x, y)))), 3)))
    return out


def surface_marks(ax, cv, pts):
    shown = []
    for n, (x, y, kind) in pts.items():
        u, v, d = cv.screen([x], [y], O.surface_z(cv.cam, x, y))
        if O.visible(cv.cam, cv.dep, u, v, d, rel=.006, absol=.08)[0]:
            m, ms = O.STYLE[kind]
            ax.plot([u[0] / SS], [v[0] / SS], marker=m, ms=ms, color=INK, mec="white", mew=1.0, ls="none", zorder=19)
            shown.append((n, u[0] / SS, v[0] / SS))
    return shown


def finish(fig, stem, rnd, strict, info):
    qa = M.save(fig, stem, rnd, strict, DPI)
    info["qa"] = qa
    return info


# ============================================================================================== T1 curtain
TOP_M = 6000.0


def t1_path():
    P = M.PLACES
    xp, yp = P["Santa Fe"]["xy"]
    return np.array([[M.X0 + .4, yp], [xp, yp], P["Ski Santa Fe"]["xy"], P["Lake Peak"]["xy"]])


def render_block(view, terr=None, layers=None, warm=True):
    """make_obliques.render() of plain land. warm: the shaded relief is mapped onto the approved warm pale hillshade
    ramp (#b5b0a4 in full shadow -> #f2efe9 on lit flats). Terrain pixels are found by rendering a second time with a
    black texture (block walls and the background do not change)."""
    terr = terr or O.wide_terrain()
    layers = O.fabric(terr, False) if layers is None else layers
    img, dpx, cam = O.render(terr, plain_rgb(terr), view, layers=layers, ss=SS)
    if warm:
        img0, _, _ = O.render(terr, np.zeros((*terr.z.shape, 3)), view, layers=layers, ss=SS)
        ter = np.abs(img - img0).max(-1) > 1e-3
        lum = img[ter].mean(-1) / LAND_RGB.mean()
        t = np.clip((lum - .42) / (1.0 - .42), 0, 1)[:, None]
        lo, hi = np.array(to_rgb(LAND_LO)), np.array(to_rgb(LAND_HI))
        img[ter] = lo + t * (hi - lo)
    return Canvas(img, dpx, cam)


def curtain_layers(ax, cv, sec, ve, theta_step=2.0, top_m=TOP_M, dem=True):
    """Isentropes (white), cloud and precipitation outlines, DEM profile (faint ink) on a drawn wall."""
    info = {}
    th = sec.f["theta"]
    sel = sec.z < top_m
    lo, hi = np.floor(np.nanmin(th[sel]) / theta_step) * theta_step, np.ceil(np.nanmax(th[sel]) / theta_step) * \
        theta_step
    segs = []
    for lev, P in iso_lines(sec, th, np.arange(lo, hi + 1e-9, theta_step), ve, top_m):
        segs += cv.runs(densify3(P, .2))
    ax.add_collection(LineCollection(segs, colors=[(1, 1, 1, .9)], linewidths=.9, zorder=9))
    info["isentrope_runs"] = len(segs)
    if "qc" in sec.f:
        cs = []
        for lev, P in iso_lines(sec, np.nan_to_num(sec.f["qc"]), [1e-5], ve, top_m):
            cs += cv.runs(densify3(P, .2))
        ax.add_collection(LineCollection(cs, colors=[(1, 1, 1, 1)], linewidths=1.6, zorder=10))
        ps = []
        for lev, P in iso_lines(sec, np.nan_to_num(sec.f["qp"]), [1e-5], ve, top_m):
            ps += cv.runs(densify3(P, .2))
        ax.add_collection(LineCollection(ps, colors=[(*to_rgb(INK), .8)], linewidths=1.2, linestyles=[(0, (4, 2.5))],
                                         zorder=10))
        info.update(cloud_runs=len(cs), precip_runs=len(ps),
                    cloud_cells=int((np.nan_to_num(sec.f["qc"])[sel] >= 1e-5).sum()),
                    precip_cells=int((np.nan_to_num(sec.f["qp"])[sel] >= 1e-5).sum()))
    if dem:
        dr = cv.runs(dem_profile(sec, ve))
        ax.add_collection(LineCollection(dr, colors=[(*to_rgb(INK), .55)], linewidths=.9, zorder=8))
        info["dem_runs"] = len(dr)
    return info


def t1_curtain(src, kind, rnd, strict, stem="t1_curtain"):
    view = dict(look_az=345.0, dist=80.0, pitch=15.0, ve=2.0, floor_m=1550.0, haze=.15,
                region=(M.X0, M.X1, -14.0, 17.0))
    ve = view["ve"]
    sec = Section(src, t1_path())
    sel = sec.z < TOP_M
    scale = temp_scale([k_f(sec.f["T"][sel])], kind)
    cv = render_block(view)
    Q, C = wall_geometry(sec, ve, TOP_M, view["floor_m"], cell_colours(sec, scale, TOP_M))
    cv.fit(Q.reshape(-1, 3))
    npx = cv.quads(Q, C)
    vec = O.north_vector(cv.cam)
    subs = [f"°F, {src.name}, {mst(src.valid)} · {ve_text(ve)}",
            "white lines: potential temperature, every 2 K · white wash and outline: cloud",
            "arrows: wind along the wall · grey line: real ground (30 m)"]
    fig, ax, kax = figure(cv, "Temperature", subs, scale, key_kw_for(scale), vec)
    info = dict(source=src.name, valid_utc=str(src.valid), cells=int(sec.n), wall_px=npx,
                path_km=round(sec.length, 2), scale_f=[scale.lo, scale.hi], kind=kind)
    info.update(curtain_layers(ax, cv, sec, ve))
    info["arrows"] = wind_arrows(ax, cv, sec, ve, TOP_M)
    info["ticks"] = place_ticks(ax, cv, sec, [("Santa Fe", "Plaza", "center"),
                                              ("Ski Santa Fe", "Ski Santa Fe", "right"),
                                              ("Lake Peak", "Lake Peak", "left")], ve, TOP_M)
    info["scale_bar"] = O.scale_bar_3d(ax, cv.cam, 5.0)
    return finish(fig, stem + ("_nws" if kind == "nws" else ""), rnd, strict, info)



# ============================================================================================== T3 fence
def t3_fence(src, kind, rnd, strict, stem="t3_fence"):
    view = dict(look_az=40.0, dist=105.0, pitch=14.0, ve=2.0, floor_m=1550.0, haze=.15)
    ve = view["ve"]
    xp, yp = M.PLACES["Santa Fe"]["xy"]
    secs = [Section(src, [[M.X0 + .4, yp], [M.X1 - .4, yp]]), Section(src, [[xp, M.Y0 + .4], [xp, M.Y1 - .4]])]
    scale = temp_scale([k_f(sc.f["T"][sc.z < TOP_M]) for sc in secs], kind)
    cv = render_block(view)
    geo = [wall_geometry(sc, ve, TOP_M, view["floor_m"], cell_colours(sc, scale, TOP_M)) for sc in secs]
    Q, C = np.concatenate([g[0] for g in geo]), np.concatenate([g[1] for g in geo])
    cv.fit(Q.reshape(-1, 3))
    npx = cv.quads(Q, C)
    vec = O.north_vector(cv.cam)
    subs = [f"°F, {src.name}, {mst(src.valid)} · {ve_text(ve)}",
            "white lines: potential temperature, every 2 K · grey line: real ground (30 m)"]
    fig, ax, kax = figure(cv, "Temperature", subs, scale, key_kw_for(scale), vec)
    info = dict(source=src.name, valid_utc=str(src.valid), cells=[int(sc.n) for sc in secs], wall_px=npx,
                scale_f=[scale.lo, scale.hi], kind=kind, walls=[])
    for sc in secs:
        info["walls"].append(curtain_layers(ax, cv, sc, ve))
    # the crossing: a dashed line up the intersection, labelled at the top
    zg = float(np.interp(abs(xp - M.X0 - .4), secs[0].s, secs[0].zw[0]))
    P3 = np.c_[np.full(40, xp), np.full(40, yp), np.linspace(zg, TOP_M, 40) / 1e3 * ve]
    for r in cv.runs(P3):
        ax.plot(r[:, 0], r[:, 1], color=INK, lw=.9, alpha=.75, ls=(0, (3, 2.5)), zorder=11)
    u, v, _ = cv.screen(xp, yp, TOP_M / 1e3 * ve)
    halo_text(ax, u[0] / SS, v[0] / SS - 8, "Plaza", size=13.2, weight="SemiBold", va="bottom")
    # wall ends
    for sc, (a, b) in zip(secs, (("W", "E"), ("S", "N"))):
        for lab, s0 in ((a, 0.0), (b, sc.length)):
            xy = sc.at_s([s0])[0]
            u, v, d = cv.screen(xy[0], xy[1], TOP_M / 1e3 * ve)
            if O.visible(cv.cam, cv.dep, u, v, d, rel=.01, absol=.3)[0]:
                halo_text(ax, u[0] / SS, v[0] / SS - 8, lab, size=13.2, weight="SemiBold", va="bottom",
                          color=INK2)
    info["scale_bar"] = O.scale_bar_3d(ax, cv.cam, 5.0)
    return finish(fig, stem + ("_nws" if kind == "nws" else ""), rnd, strict, info)


# ============================================================================================== T2 cut-away
def model_terrain(src, name):
    """A make_obliques Terrain from a model's own terrain on the model-projection (PM) grid, north row first. Grids in
    PM are used cell for cell; any other projection is sampled (bilinear) at the same spacing inside its domain."""
    g = src.grid
    ny, nx = src.hgt.shape
    if g.proj is PM:
        xs = g.x0 + np.arange(nx) * g.dx
        ys = g.y0 + np.arange(ny) * g.dx
        z = src.hgt if g.sy > 0 else src.hgt[::-1]
        return O.Terrain(name, z[::-1].astype(float), xs, ys[::-1], g.dx)
    XX, YY = np.meshgrid(g.x0 + np.arange(nx) * g.dx, g.y0 + g.sy * np.arange(ny) * g.dx)
    lon, lat = g.proj(XX * 1e3, YY * 1e3, inverse=True)
    px, py = (np.asarray(a) / 1e3 for a in PM(lon, lat))
    x0, x1 = px[:, 0].max() + g.dx, px[:, -1].min() - g.dx
    yb, yt = (py[0].max(), py[-1].min()) if g.sy > 0 else (py[-1].max(), py[0].min())
    xs = np.arange(x0, x1, g.dx)
    ys = np.arange(yt - g.dx, yb + g.dx, -g.dx)
    X, Y = np.meshgrid(xs, ys)
    return O.Terrain(name, g.sample(src.hgt, X, Y, "bilinear"), xs, ys, g.dx)


def t2_cutaway(lev, rnd, strict, stem="t2_cutaway"):
    """The 333 m block (the model's own terrain) north of a W-E cut through the Plaza. The cut face is a translucent
    pane of air from the model ground to 6 km with the model's level surfaces drawn on it; the box edges show the
    rest of the air block."""
    ve = 2.0
    terr = model_terrain(lev, "woof d02")
    xp, yp = M.PLACES["Santa Fe"]["xy"]
    x0, x1, y1 = -17.0, 17.0, 19.0
    region = (x0, x1, yp, y1)
    view = dict(look_az=12.0, dist=66.0, pitch=24.0, ve=ve, floor_m=1550.0, haze=.08, region=region)
    cv = render_block(view, terr=terr, layers=[])
    sec = Section(lev, [[x0, yp], [x1, yp]])
    top = TOP_M
    zwl, zwr = sec.edge_values(sec.zw)
    Q, C = [], []
    air = np.array(to_rgb(AIR))
    for i in range(sec.n):                                  # the air on the cut face: model ground -> top
        Q.append([[*sec.e0[i], zwl[0][i]], [*sec.e1[i], zwr[0][i]], [*sec.e1[i], top], [*sec.e0[i], top]])
        C.append(air)
    Q = np.array(Q)
    Q[..., 2] = Q[..., 2] / 1e3 * ve
    zt = top / 1e3 * ve
    box = np.array([[x0, yp, zt], [x1, yp, zt], [x1, y1, zt], [x0, y1, zt]])
    cv.fit(np.vstack([Q.reshape(-1, 3), box]))
    cv.quads(Q, np.array(C), bias=.05, alpha=.78)
    vec = O.north_vector(cv.cam)
    nzw = sec.zw.shape[0]
    below = [k for k in range(nzw) if np.nanmin(sec.zw[k]) < top]
    subs = [f"{lev.name}, {mst(lev.valid)} · {ve_text(ve)} · lines: the model's level surfaces, every 5th bold",
            f"{nzw} surfaces in all, up to {NL['p_top'] / 100:g} hPa (about {np.median(lev.zw[-1]) / 1e3:.0f} km); "
            "shown to 6 km · grey line: real ground (30 m)"]
    fig, ax, kax = figure(cv, "Model levels", subs, None, None, vec)
    segs_thin, segs_5 = [], []
    for k in below:
        z = np.minimum(np.r_[zwl[k][0], sec.zw[k], zwr[k][-1]], top)
        s_ = np.r_[0, sec.s, sec.length]
        P = wall_pts(sec, s_, z, ve)
        r = cv.runs(densify3(P, .1), rel=.002, absol=.08)
        (segs_5 if k % 5 == 0 else segs_thin).extend(r)
    ax.add_collection(LineCollection(segs_thin, colors=[(*to_rgb(INK), .5)], linewidths=.55, zorder=9))
    ax.add_collection(LineCollection(segs_5, colors=[(*to_rgb(INK), .95)], linewidths=1.0, zorder=9))
    dr = cv.runs(dem_profile(sec, ve), rel=.002, absol=.08)
    ax.add_collection(LineCollection(dr, colors=[(*to_rgb("#8a877f"), .95)], linewidths=.8, zorder=8))
    # the air block's edges: the top rectangle and the two back verticals (faint), the front verticals (ink)
    edges = []
    for a3, b3 in ((box[0], box[1]), (box[1], box[2]), (box[2], box[3]), (box[3], box[0])):
        edges += cv.runs(densify3(np.array([a3, b3]), .2), rel=.01, absol=.2, sky=True)
    for xx, yy in ((x0, y1), (x1, y1), (x0, yp), (x1, yp)):
        zg = terr.sample(terr.z, np.array([xx]), np.array([yy]))[0]
        edges += cv.runs(densify3(np.array([[xx, yy, zg / 1e3 * ve], [xx, yy, zt]]), .05), rel=.01, absol=.2,
                         sky=True)
    ax.add_collection(LineCollection(edges, colors=[(*to_rgb(INK2), .6)], linewidths=.8, linestyles=[(0, (4, 3))],
                                     zorder=7))
    # level numbers (every 5th) inside the face's east end
    xl = x1 - .25
    zr = np.array([np.interp(xl - x0, sec.s, sec.zw[k]) for k in range(nzw)])
    last_v = None
    for k in sorted(below, reverse=True):
        if k % 5 or k == 0 or zr[k] >= top - 80:
            continue
        u, v, _ = cv.screen(xl, yp, zr[k] / 1e3 * ve)
        if last_v is not None and v[0] / SS - last_v < 40:
            continue
        last_v = v[0] / SS
        halo_text(ax, u[0] / SS, v[0] / SS - 3, f"level {k}", size=11.8, ha="right",
                  va="bottom", color=INK, hw=2.8)
    # the Plaza on the cut
    zg = float(np.interp(xp - x0, sec.s, sec.zw[0]))
    u, v, _ = cv.screen(xp, yp, zg / 1e3 * ve)
    ax.plot([u[0] / SS], [v[0] / SS], marker="o", ms=6.8, color=INK, mec="white", mew=1.0, ls="none", zorder=19)
    halo_text(ax, u[0] / SS, v[0] / SS + 12, "Plaza", size=13.2, weight="SemiBold", va="top")
    for name in ("Santa Fe Baldy",):
        x, y = M.PLACES[name]["xy"]
        u, v, d = cv.screen([x], [y], terr.sample(terr.z, np.array([x]), np.array([y])) / 1e3 * ve)
        if O.visible(cv.cam, cv.dep, u, v, d, rel=.006, absol=.08)[0]:
            ax.plot([u[0] / SS], [v[0] / SS], marker="^", ms=7.6, color=INK, mec="white", mew=1.0, ls="none",
                    zorder=19)
            halo_text(ax, u[0] / SS + 9, v[0] / SS, name, size=12.6, ha="left")
    info = dict(source=lev.name, valid_utc=str(lev.valid), cells=int(sec.n), check=lev.meta["check"],
                surfaces_below_top=len(below), thin_runs=len(segs_thin), bold_runs=len(segs_5), dem_runs=len(dr),
                lowest_layer_depth_m_median=round(float(np.median(sec.zw[1] - sec.zw[0])), 1),
                layer_near_6km_depth_m=round(float(np.median(np.diff(sec.zw, axis=0)[len(below) - 2])), 0))
    info["scale_bar"] = O.scale_bar_3d(ax, cv.cam, 5.0)
    return finish(fig, stem, rnd, strict, info)


# ============================================================================================== T4 column
SOIL_X = 100.0                                        # soil depths drawn x100 (2 m -> 200 m)
NOAH_DZ = np.array([.1, .3, .6, 1.0])                 # WRF real.exe default Noah layers (no ZS/DZS in t1-bref output)


def prism_quads(x0, x1, y0, y1, zb, zt):
    """Four side faces and the top of an axis-aligned box (model km; z exaggerated km)."""
    return np.array([[[x0, y0, zb], [x1, y0, zb], [x1, y0, zt], [x0, y0, zt]],      # south
                     [[x1, y0, zb], [x1, y1, zb], [x1, y1, zt], [x1, y0, zt]],      # east
                     [[x1, y1, zb], [x0, y1, zb], [x0, y1, zt], [x1, y1, zt]],      # north
                     [[x0, y1, zb], [x0, y0, zb], [x0, y0, zt], [x0, y1, zt]],      # west
                     [[x0, y0, zt], [x1, y0, zt], [x1, y1, zt], [x0, y1, zt]]])     # top


FACE_SHADE = np.array([1.0, .86, .8, .9, 1.06])


def t4_column(lev, kind, rnd, strict, stem="t4_column", top_layers=None):
    g = lev.grid
    xp, yp = M.PLACES["Santa Fe"]["xy"]
    r, c = g.frac(np.array([xp]), np.array([yp]))
    r, c = int(np.rint(r[0])), int(np.rint(c[0]))
    cx, cy = g.x0 + c * g.dx, g.y0 + g.sy * r * g.dx
    h = g.dx / 2
    cx0, cx1, cy0, cy1 = cx - h, cx + h, cy - h, cy + h
    assert cx0 <= xp <= cx1 and cy0 <= yp <= cy1
    zw = lev.zw[:, r, c]
    hg = float(lev.hgt[r, c])
    agl = zw - hg
    ktop = int(np.searchsorted(agl, 650.0)) if top_layers is None else top_layers   # layers shown
    T = k_f(lev.f["T"][:ktop, r, c])
    soil = lev.soil or {}
    if soil.get("dz_m") is not None:
        dz = np.asarray(soil["dz_m"], float)
        ts = k_f(soil["tslb"][:, r, c])
    else:
        dz = NOAH_DZ
        ts = np.r_[k_f(soil["tslb_top2"][:, r, c]), np.nan, np.nan]
    assert len(dz) == NL["soil"]
    scale = temp_scale([T, ts[np.isfinite(ts)]], kind)
    terr = O.city_terrain(14)
    span = 2.6
    region = (cx0, cx0 + span, cy0, cy0 + span)
    floor_m = hg - dz.sum() * SOIL_X - 60.0
    view = dict(look_az=40.0, dist=7.2, pitch=17.0, ve=1.0, floor_m=floor_m, haze=.05, region=region)
    cv = Canvas(*O.render(terr, plain_rgb(terr), view, layers=O.fabric(terr, True), ss=SS))
    ve = 1.0
    Qs, Cs = [], []
    land = np.array(to_rgb(LAND_HI))
    for k in range(ktop):
        col = M.as_on_map(scale.rgb(T[k]), land)
        q = prism_quads(cx0, cx1, cy0, cy1, zw[k] / 1e3, zw[k + 1] / 1e3)
        Qs.append(q if k == ktop - 1 else q[:4])
        Cs.append(np.clip(col[None] * FACE_SHADE[:len(Qs[-1]), None], 0, 1))
    zsoil = hg - np.r_[0, np.cumsum(dz)] * SOIL_X
    for k in range(len(dz)):
        col = M.as_on_map(scale.rgb(ts[k]), land) if np.isfinite(ts[k]) else np.array(to_rgb("#cfc8b8"))
        q = prism_quads(cx0, cx1, cy0, cy1, zsoil[k + 1] / 1e3, zsoil[k] / 1e3)[:4]
        Qs.append(q)
        Cs.append(np.clip(col[None] * FACE_SHADE[:4, None], 0, 1))
    Q, C = np.concatenate(Qs), np.concatenate(Cs)
    cv.fit(Q.reshape(-1, 3), margin=80)
    cv.quads(Q, C, bias=.004)
    vec = O.north_vector(cv.cam)
    subs = [f"°F, {lev.name} column at the Plaza, {mst(lev.valid)}",
            f"true scale, soil depths ×{SOIL_X:g} · lowest {lev.meta['n_woof_levels']} layers WOOF, above HRRR"]
    fig, ax, kax = figure(cv, "One model column", subs, scale, dict(label_ink=True, key_x=7.35, key_len=3.0), vec)
    # layer and soil boundaries as thin white lines on the visible faces
    segs = []
    for z in list(zw[:ktop + 1] / 1e3) + list(zsoil[1:] / 1e3):
        ring = np.array([[cx0, cy1, z], [cx0, cy0, z], [cx1, cy0, z], [cx1, cy1, z]])
        segs += cv.runs(densify3(ring, .01), rel=.002, absol=.01)
    ax.add_collection(LineCollection(segs, colors=[(1, 1, 1, .95)], linewidths=.7, zorder=9))
    # what acts on the column: labels at the right, leaders to the column's east face
    pblh = float(soil.get("pblh")[r, c]) if soil.get("pblh") is not None else None

    def east_face(z_m):                                            # the visible right-hand edge (SE corner)
        u, v, _ = cv.screen(cx1, cy0, z_m / 1e3)
        return u[0] / SS, v[0] / SS

    ue_top, _ = east_face(zw[ktop])
    lx = ue_top + 170
    items = [(zw[int(ktop * .85)], f"Radiation · every {NL['radt']:g} min"),
             (zw[int(ktop * .55)], f"Clouds and precipitation (Thompson) · every step, {NL['dt2']:.1f} s"),
             (hg + (pblh if pblh else 300.0) * .5, f"Boundary layer (YSU) · {pblh:.0f} m deep at 7 am" if pblh
              else "Boundary layer (YSU)"),
             (.5 * (zw[0] + zw[1]), "Surface layer (MM5) · lowest layer"),
             (.5 * (zsoil[0] + zsoil[-1]), f"Land surface (Noah) · {NL['soil']} soil layers")]
    ys_ = []
    for z, lab in items:
        u, v = east_face(z)
        ys_.append(v)
    ys_ = np.array(ys_)
    for k in range(1, len(ys_)):                                   # keep labels >= 46 px apart, in order
        ys_[k] = max(ys_[k], ys_[k - 1] + 46)
    for (z, lab), yl in zip(items, ys_):
        u, v = east_face(z)
        ax.plot([u + 6, lx - 8], [v, yl], color=INK2, lw=.8, zorder=13)
        halo_text(ax, lx, yl, lab, size=12.6, ha="left", color=INK, hw=3.0)
    if pblh:
        u0, v0 = east_face(hg)
        u1, v1 = east_face(hg + pblh)
        ax.plot([u0 + 14, u1 + 14], [v0, v1], color=INK2, lw=1.2, zorder=13)
    # the top: where the column continues
    u, v, _ = cv.screen(np.array([cx0, cx1, cx1, cx0]), np.array([cy0, cy0, cy1, cy1]), np.full(4, zw[ktop] / 1e3))
    u, v = np.array([u.mean()]), np.array([v.min()])
    halo_text(ax, u[0] / SS, v[0] / SS - 16, f"{ktop} of {len(zw) - 1} layers shown · the column continues to "
              f"{NL['p_top'] / 100:g} hPa (about {np.round(lev.zw[-1, r, c] / 1e3):.0f} km)", size=12.2, color=INK2,
              va="bottom")
    info = dict(cell_rc=[r, c], model_ground_m=round(hg, 1), layers_shown=ktop, top_shown_agl_m=round(float(agl[ktop])),
                layer_depths_m=[round(float(x), 1) for x in np.diff(zw[:ktop + 1])], pblh_m=pblh,
                soil_dz_m=dz.tolist(), soil_f=[None if not np.isfinite(x) else round(float(x), 1) for x in ts],
                temp_f=[round(float(x), 1) for x in T], kind=kind, check=lev.meta.get("check"))
    info["scale_bar"] = O.scale_bar_3d(ax, cv.cam, 0.5)
    return finish(fig, stem + ("_nws" if kind == "nws" else ""), rnd, strict, info)

# ============================================================================================== T5 nest, exploded
def make_cam(region, view, zcen_km, pts, terr, width=2400, ss=SS, margin=.025):
    """A camera exactly like make_obliques.render()'s (same position, shifted-lens projection, framing rule), framed on
    the model points pts (m, 3) instead of a single terrain block."""
    rx0, rx1, ry0, ry1 = region
    la = np.radians(view["look_az"])
    fwd, right = np.array([np.sin(la), np.cos(la)]), np.array([np.cos(la), -np.sin(la)])
    cen = np.array([(rx0 + rx1) / 2, (ry0 + ry1) / 2])
    C = cen - view["dist"] * fwd
    zc = zcen_km + view["dist"] * np.tan(np.radians(view["pitch"]))

    def proj(px, py, pz):
        r = np.stack([np.asarray(px) - C[0], np.asarray(py) - C[1]], -1)
        dep = r @ fwd
        return (r @ right) / dep, (zc - np.asarray(pz)) / dep, dep

    sx, sy, _ = proj(pts[:, 0], pts[:, 1], pts[:, 2])
    Wp = width * ss
    f = Wp * (1 - 2 * margin) / (sx.max() - sx.min())
    Hp = int((sy.max() - sy.min()) * f + 2 * margin * Wp)
    ox, oy = Wp * margin - sx.min() * f, Wp * margin - sy.min() * f
    return dict(C=C, zc=zc, fwd=fwd, right=right, f=f, ox=ox, oy=oy, ss=ss, ve=view["ve"],
                zf=view["floor_m"] / 1e3 * view["ve"], K=0, q=0, proj=proj, region=region, terr=terr, Hp=Hp, Wp=Wp)


def cell_block(grid, hgt, rgb_top, ve, floor_m, lift_m=0.0, look_az=40.0):
    """A model grid as a block of flat-topped cells (one quad per cell at its terrain height, risers between cells,
    neutral outer walls from the floor). Heights exaggerated by ve and raised by lift_m. Returns quads and colours.
    hgt and rgb_top are south row first."""
    ny, nx = hgt.shape
    dx = grid.dx
    xe = grid.x0 - dx / 2 + np.arange(nx + 1) * dx
    ye = grid.y0 - dx / 2 + np.arange(ny + 1) * dx
    z = (hgt + lift_m) / 1e3 * ve
    zf = (floor_m + lift_m) / 1e3 * ve
    a, h = np.radians(M.SUN_AZ), np.radians(M.SUN_ALT)
    hs = gaussian_filter(hgt, 1.0) * ve
    gr, gc = np.gradient(hs, dx * 1e3)                   # rows south -> north
    nxv, nyv, nzv = -gc, -gr, np.ones_like(hs)
    lam = np.clip((nxv * np.sin(a) * np.cos(h) + nyv * np.cos(a) * np.cos(h) + nzv * np.sin(h)) /
                  np.sqrt(nxv ** 2 + nyv ** 2 + 1), 0, 1)
    shade = np.clip(.55 + .48 * lam / np.sin(h), .55, 1.04)
    top = np.clip(rgb_top * shade[..., None], 0, 1)
    Q, C = [], []
    J, I = np.meshgrid(np.arange(nx), np.arange(ny))
    X0_, X1_, Y0_, Y1_, Z = xe[J], xe[J + 1], ye[I], ye[I + 1], z[I, J]
    Q.append(np.stack([np.stack([X0_, Y0_, Z], -1), np.stack([X1_, Y0_, Z], -1), np.stack([X1_, Y1_, Z], -1),
                       np.stack([X0_, Y1_, Z], -1)], -2).reshape(-1, 4, 3))
    C.append(top.reshape(-1, 3))
    # risers between neighbours in x (at xe[j+1]) and in y (at ye[i+1]); coloured by the higher cell, darkened
    za, zb = z[:, :-1], z[:, 1:]
    lo_, hi_ = np.minimum(za, zb), np.maximum(za, zb)
    m = (hi_ - lo_) > 1e-6
    ii, jj = np.nonzero(m)
    xr = xe[jj + 1]
    Q.append(np.stack([np.stack([xr, ye[ii], lo_[ii, jj]], -1), np.stack([xr, ye[ii + 1], lo_[ii, jj]], -1),
                       np.stack([xr, ye[ii + 1], hi_[ii, jj]], -1), np.stack([xr, ye[ii], hi_[ii, jj]], -1)], -2))
    hcol = np.where((za > zb)[ii, jj, None], top[ii, jj], top[ii, jj + 1])
    C.append(hcol * .8)
    za, zb = z[:-1], z[1:]
    lo_, hi_ = np.minimum(za, zb), np.maximum(za, zb)
    m = (hi_ - lo_) > 1e-6
    ii, jj = np.nonzero(m)
    yr = ye[ii + 1]
    Q.append(np.stack([np.stack([xe[jj], yr, lo_[ii, jj]], -1), np.stack([xe[jj + 1], yr, lo_[ii, jj]], -1),
                       np.stack([xe[jj + 1], yr, hi_[ii, jj]], -1), np.stack([xe[jj], yr, hi_[ii, jj]], -1)], -2))
    hcol = np.where((za > zb)[ii, jj, None], top[ii, jj], top[ii + 1, jj])
    C.append(hcol * .72)
    # outer walls, one quad per edge cell (so the cells show along the edges)
    wc = {k: np.array(to_rgb(c)) for k, c in (("S", O.WALL_S), ("N", O.WALL_N), ("W", O.WALL_W), ("E", O.WALL_E))}
    for j in range(nx):
        Q.append(np.array([[[xe[j], ye[0], zf], [xe[j + 1], ye[0], zf], [xe[j + 1], ye[0], z[0, j]],
                            [xe[j], ye[0], z[0, j]]],
                           [[xe[j], ye[-1], zf], [xe[j + 1], ye[-1], zf], [xe[j + 1], ye[-1], z[-1, j]],
                            [xe[j], ye[-1], z[-1, j]]]]))
        C.append(np.array([wc["S"], wc["N"]]))
    for i in range(ny):
        Q.append(np.array([[[xe[0], ye[i], zf], [xe[0], ye[i + 1], zf], [xe[0], ye[i + 1], z[i, 0]],
                            [xe[0], ye[i], z[i, 0]]],
                           [[xe[-1], ye[i], zf], [xe[-1], ye[i + 1], zf], [xe[-1], ye[i + 1], z[i, -1]],
                            [xe[-1], ye[i], z[i, -1]]]]))
        C.append(np.array([wc["W"], wc["E"]]))
    return np.concatenate(Q), np.concatenate(C), dict(xe=xe, ye=ye, z=z, zf=zf)


def wall_cell_lines(cv, geo, every=1, ve=1.0):
    """Thin lines at the cell boundaries on the outer walls (the S and W faces, from the floor to the cell tops)."""
    xe, ye, z, zf = geo["xe"], geo["ye"], geo["z"], geo["zf"]
    segs = []
    for j in range(0, len(xe), every):
        zt = z[0, min(j, z.shape[1] - 1)] if j < z.shape[1] else z[0, -1]
        zt = max(zt, z[0, j - 1]) if 0 < j < z.shape[1] else zt
        segs += cv.runs(np.array([[xe[j], ye[0], zf], [xe[j], ye[0], zt]]), rel=.002, absol=.15, min_px=1)
    for i in range(0, len(ye), every):
        zt = z[min(i, z.shape[0] - 1), 0]
        zt = max(zt, z[i - 1, 0]) if 0 < i < z.shape[0] else zt
        segs += cv.runs(np.array([[xe[0], ye[i], zf], [xe[0], ye[i], zt]]), rel=.002, absol=.15, min_px=1)
    return segs


def t5_nest(kind, rnd, strict, stem="t5_nest"):
    ve = 3.0
    when = datetime(2026, 12, 6, 14)
    blocks = {}
    for dom in (1, 2):
        st = np.load(T1B / f"t1-bref_d0{dom}_static.npz")
        sfc = np.load(T1B / f"t1-bref_d0{dom}_sfc.npz")
        i = [M.utc(x) for x in sfc["files"]].index(when)
        dx = NL["dx1"] / 1e3 if dom == 1 else NL["dx2"] / 1e3
        g = M.Grid(f"d0{dom}", st["XLAT"], st["XLONG"], PM, dx)
        assert g.sy > 0
        blocks[dom] = dict(grid=g, hgt=st["HGT"].astype(float), t2=k_f(sfc["T2"][i]))
    g1, g2 = blocks[1]["grid"], blocks[2]["grid"]
    assert blocks[1]["hgt"].shape == (NL["ny1"], NL["nx1"]) and blocks[2]["hgt"].shape == (NL["ny2"], NL["nx2"])
    scale = temp_scale([blocks[1]["t2"], blocks[2]["t2"]], kind)
    land = np.array(to_rgb(LAND_HI))
    # the 333 m footprint on the 1 km grid
    fx0, fx1 = g2.x0 - g2.dx / 2, g2.x0 + (g2.shape[1] - .5) * g2.dx
    fy0, fy1 = g2.y0 - g2.dx / 2, g2.y0 + (g2.shape[0] - .5) * g2.dx
    h1 = blocks[1]["hgt"]
    XC1 = g1.x0 + np.arange(h1.shape[1]) * g1.dx
    YC1 = g1.y0 + np.arange(h1.shape[0]) * g1.dx
    under = h1[(YC1 >= fy0)[:, None] & (YC1 <= fy1)[:, None] & (XC1 >= fx0)[None] & (XC1 <= fx1)[None]]
    floor1 = float(np.floor(h1.min() / 100) * 100 - 200)
    floor2 = float(np.floor(blocks[2]["hgt"].min() / 100) * 100 - 500)
    lift = float(np.ceil((under.max() - floor2 + 5200.0) / 100) * 100)        # inner floor clears the peaks below
    Q1, C1, geo1 = cell_block(g1, h1, M.as_on_map(scale.rgb(blocks[1]["t2"]), land), ve, floor1)
    Q2, C2, geo2 = cell_block(g2, blocks[2]["hgt"], M.as_on_map(scale.rgb(blocks[2]["t2"]), land), ve, floor2,
                              lift_m=lift)
    region = (geo1["xe"][0], geo1["xe"][-1], geo1["ye"][0], geo1["ye"][-1])
    view = dict(look_az=40.0, dist=300.0, pitch=25.0, ve=ve, floor_m=floor1)
    terr = model_terrain(Model3D("d01", when, g1, h1, h1[None], h1[None], {}), "woof d01")
    zcen = float(terr.sample(terr.z, np.array([(region[0] + region[1]) / 2]), np.array([(region[2] + region[3]) / 2]))
                 [0]) / 1e3 * ve
    pts = np.vstack([Q1.reshape(-1, 3), Q2.reshape(-1, 3)])
    cam = make_cam(region, view, zcen, pts[::7], terr)
    cv = Canvas(np.ones((cam["Hp"], cam["Wp"], 3), np.float32), np.full((cam["Hp"], cam["Wp"]), np.inf, np.float32),
                cam)
    cv.fit(pts[::7], margin=40)
    n1 = cv.quads(Q1, C1)
    n2 = cv.quads(Q2, C2)
    vec = O.north_vector(cv.cam)
    subs = [f"°F, 2 m temperature, WOOF, {mst(when)}",
            f"each grid drawn cell by cell at its model height · {ve_text(ve)}"]
    fig, ax, kax = figure(cv, "Outer and inner grid", subs, scale, dict(label_ink=True), vec)
    # cell lines on the outer walls
    l1 = wall_cell_lines(cv, geo1, every=1)
    l2 = wall_cell_lines(cv, geo2, every=1)
    ax.add_collection(LineCollection(l1, colors=[(1, 1, 1, .7)], linewidths=.45, zorder=6))
    ax.add_collection(LineCollection(l2, colors=[(1, 1, 1, .55)], linewidths=.3, zorder=6))
    # footprint on the 1 km surface, and guides from its corners up to the lifted block
    t1s = lambda x, y: float(h1[int(np.clip(round((y - g1.y0) / g1.dx), 0, h1.shape[0] - 1)),  # noqa: E731
                                int(np.clip(round((x - g1.x0) / g1.dx), 0, h1.shape[1] - 1))])
    fp = []
    for (xa, ya), (xb, yb) in (((fx0, fy0), (fx1, fy0)), ((fx1, fy0), (fx1, fy1)), ((fx1, fy1), (fx0, fy1)),
                               ((fx0, fy1), (fx0, fy0))):
        tt = np.linspace(0, 1, 200)
        xs_, ys_ = xa + (xb - xa) * tt, ya + (yb - ya) * tt
        zs_ = np.array([t1s(x, y) for x, y in zip(xs_, ys_)]) / 1e3 * ve + .05
        fp += cv.runs(np.c_[xs_, ys_, zs_], rel=.002, absol=.3)
    ax.add_collection(LineCollection(fp, colors=[(*to_rgb(INK), .9)], linewidths=1.2, linestyles=[(0, (4, 2.5))],
                                     zorder=8))
    guides = []
    for x, y in ((fx0, fy0), (fx1, fy0), (fx1, fy1), (fx0, fy1)):
        za = t1s(x, y) / 1e3 * ve
        zb = (floor2 + lift) / 1e3 * ve
        guides += cv.runs(densify3(np.array([[x, y, za], [x, y, zb]]), .5), rel=.003, absol=.3)
    ax.add_collection(LineCollection(guides, colors=[(*to_rgb(INK2), .7)], linewidths=.8, linestyles=[(0, (2, 3))],
                                     zorder=8))
    acol = "#463480"

    def arrow(p0, p1, lw=1.8, ms=14, col=acol):
        u0, v0, _ = cv.screen(*p0)
        u1, v1, _ = cv.screen(*p1)
        ax.add_patch(FancyArrowPatch((u0[0] / SS, v0[0] / SS), (u1[0] / SS, v1[0] / SS), arrowstyle="-|>",
                                     mutation_scale=ms, lw=lw, color=col, zorder=14, shrinkA=0, shrinkB=0,
                                     path_effects=[pe.withStroke(linewidth=lw + 2.4, foreground="white", alpha=.9)]))
        return (u1[0] / SS, v1[0] / SS), (u0[0] / SS, v0[0] / SS)

    x0b, x1b, y0b, y1b = region
    zmid = (floor1 + 900) / 1e3 * ve
    out = 16.0
    heads = []
    for fr in (.25, .5, .75):                                        # HRRR -> 1 km south and west walls
        ys = y0b + fr * (y1b - y0b)
        heads.append(arrow((x0b - out, ys, zmid), (x0b - .5, ys, zmid)))
        xs = x0b + fr * (x1b - x0b)
        heads.append(arrow((xs, y0b - out, zmid), (xs, y0b - .5, zmid)))
    tip, tail = heads[1]
    halo_text(ax, tail[0] + 10, tail[1] + 22, f"HRRR 3 km → 1 km edges, every {NL['bdy_s'] / 3600:g} h", size=13.2,
              ha="left", va="top", color=acol, weight="SemiBold", hw=3.2)
    zb_in = (floor2 + lift) / 1e3 * ve
    up = []
    for fr in (.3, .7):                                              # 1 km -> 333 m south and west edges
        x = fx0 + fr * (fx1 - fx0)
        up.append(arrow((x, fy0, t1s(x, fy0) / 1e3 * ve + .1), (x, fy0, zb_in - .15), lw=1.6, ms=12, col="#26ad81"))
        y = fy0 + fr * (fy1 - fy0)
        up.append(arrow((fx0, y, t1s(fx0, y) / 1e3 * ve + .1), (fx0, y, zb_in - .15), lw=1.6, ms=12, col="#26ad81"))
    # labels in the white space right of the lifted block, leader to the nearest green arrow's middle
    u, v, _ = cv.screen(fx1, fy0, (floor2 + lift) / 1e3 * ve)
    bx, by = u[0] / SS + 16, v[0] / SS
    halo_text(ax, bx, by - 6, f"333 m grid · {NL['nx2']} × {NL['ny2']} cells · {NL['dt2']:.1f} s steps", size=13.2,
              weight="SemiBold", ha="left", va="bottom")
    halo_text(ax, bx, by + 8, f"its edges come from the 1 km grid every step", size=13.2, ha="left", va="top",
              color="#1f7f5f", weight="SemiBold", hw=3.2)
    halo_text(ax, bx, by + 52, "one-way: nothing flows back to the 1 km grid", size=12.6, ha="left", va="top",
              color=INK2, hw=3.0)
    u, v, _ = cv.screen(x0b, y1b, (h1[-1, 0] + 200) / 1e3 * ve)
    halo_text(ax, u[0] / SS + 4, v[0] / SS - 40, f"1 km grid · {NL['nx1']} × {NL['ny1']} cells · {NL['dt1']:g} s steps",
              size=13.2, weight="SemiBold", ha="left", va="bottom")
    info = dict(kind=kind, scale_f=[scale.lo, scale.hi], lift_m=lift, floors_m=[floor1, floor2], px=[n1, n2],
                quads=[len(Q1), len(Q2)], footprint_km=[round(fx0, 2), round(fx1, 2), round(fy0, 2), round(fy1, 2)],
                max_1km_hgt_under_footprint_m=round(float(under.max()), 1), cell_line_runs=[len(l1), len(l2)])
    info["scale_bar"] = O.scale_bar_3d(ax, cv.cam, 20.0)
    return finish(fig, stem + ("_nws" if kind == "nws" else ""), rnd, strict, info)

# ============================================================================================== storm curtain
W_RAMP = mm.DIVERGING                                  # #1d4e89 ... #f6f3ee ... #b34a20: sinking blue, rising orange


def storm_curtain(src, rnd, strict, stem="storm_curtain", centre_xy=None, radius_km=60.0, top_m=15000.0, ve=1.5,
                  half_len_km=22.0):
    """Vertical velocity on a W-E wall through the strongest updraft within radius_km of the Plaza (or centre_xy):
    diverging ramp centred at 0 with symmetric limits, cloud (water + ice >= 0.01 g/kg) outlined in ink, precipitation
    (rain + snow + graupel >= 0.1 g/kg) dashed. Terrain block: the source model's own terrain."""
    g = src.grid
    ny, nx = src.hgt.shape
    XX, YY = np.meshgrid(g.x0 + np.arange(nx) * g.dx, g.y0 + g.sy * np.arange(ny) * g.dx)
    lon, lat = g.proj(XX * 1e3, YY * 1e3, inverse=True) if g.proj is not PM else (None, None)
    if g.proj is not PM:
        XX, YY = (np.asarray(a) / 1e3 for a in PM(lon, lat))
    cx, cy = centre_xy or M.PLACES["Santa Fe"]["xy"]
    w = np.where(src.z < 12000.0, src.f["w"], -np.inf)
    wmax = w.max(0)
    near = np.hypot(XX - cx, YY - cy) <= radius_km
    r, c = np.unravel_index(np.argmax(np.where(near, wmax, -np.inf)), wmax.shape)
    ux, uy = float(XX[r, c]), float(YY[r, c])
    kmax = int(np.argmax(w[:, r, c]))
    terr = model_terrain(src, "storm")
    path = np.array([[max(ux - half_len_km, terr.xs[0] + g.dx), uy], [min(ux + half_len_km, terr.xs[-1] - g.dx), uy]])
    sec = Section(src, path)
    sel = sec.z < top_m
    lim = max(1.0, float(np.ceil(np.nanpercentile(np.abs(sec.f["w"][sel]), 99))))
    sc = M.Scale("div", -lim, lim, max(1.0, float(np.ceil(lim / 3))), "m/s")
    sc.cmap = LinearSegmentedColormap.from_list("div", W_RAMP)
    rgb = M.as_on_map(sc.rgb(np.nan_to_num(sec.f["w"])), np.array(to_rgb(LAND_HI)))
    region = (max(ux - half_len_km - 1, terr.xs[0]), min(ux + half_len_km + 1, terr.xs[-1]),
              max(uy - 10.0, terr.ys[-1]), min(uy + 14.0, terr.ys[0]))
    view = dict(look_az=15.0, dist=62.0, pitch=14.0, ve=ve, floor_m=float(np.floor(src.hgt.min() / 100) * 100 - 200),
                haze=.1, region=region)
    cv = render_block(view, terr=terr, layers=[])
    Q, C = wall_geometry(sec, ve, top_m, view["floor_m"], rgb)
    cv.fit(Q.reshape(-1, 3))
    cv.quads(Q, C)
    vec = O.north_vector(cv.cam)
    subs = [f"m/s, {src.name}, {mst(src.valid)} · {ve_text(ve)}",
            "ink line: cloud · dashed: precipitation · wall through the strongest updraft"]
    sat_hi, sat_lo = bool(np.nanmax(sec.f["w"][sel]) > lim), bool(np.nanmin(sec.f["w"][sel]) < -lim)
    fig, ax, kax = figure(cv, "Vertical velocity", subs, sc,
                          dict(fmt=lambda x: "0" if x == 0 else M.minus(f"{x:+g}"), saturate_hi=sat_hi,
                               saturate_lo=sat_lo, key_x=7.15, key_len=2.6), vec)
    ky = .62 + .3 * len(subs) - .5
    kax.text(7.15 - .25, ky + .075, "sinking", ha="right", va="center", color=INK2, fontproperties=mm.font(12.8))
    kax.text(7.15 + 2.6 + .25, ky + .075, "rising", ha="left", va="center", color=INK2, fontproperties=mm.font(12.8))
    info = dict(source=src.name, valid_utc=str(src.valid), updraft_xy_km=[round(ux, 2), round(uy, 2)],
                updraft_w_ms=round(float(w[kmax, r, c]), 2), updraft_z_m=round(float(src.z[kmax, r, c])),
                limit_ms=lim, saturates=[sat_lo, sat_hi])
    segs, dash = [], []
    for lev_, P in iso_lines(sec, np.nan_to_num(sec.f["qc"]), [1e-5], ve, top_m):
        segs += cv.runs(densify3(P, .2))
    for lev_, P in iso_lines(sec, np.nan_to_num(sec.f["qp"]), [1e-4], ve, top_m):
        dash += cv.runs(densify3(P, .2))
    ax.add_collection(LineCollection(segs, colors=[(*to_rgb(INK), .9)], linewidths=1.3, zorder=10))
    ax.add_collection(LineCollection(dash, colors=[(*to_rgb(INK), .8)], linewidths=1.1, linestyles=[(0, (4, 2.5))],
                                     zorder=10))
    info.update(cloud_runs=len(segs), precip_runs=len(dash))
    s_u = float(np.clip(ux - path[0, 0], 0, sec.length))  # noqa: F841
    zu = float(np.interp(s_u, sec.s, sec.z[kmax])) if kmax < sec.z.shape[0] else float(src.z[kmax, r, c])
    u, v, _ = cv.screen(ux, uy, zu / 1e3 * ve)
    ax.plot([u[0] / SS], [v[0] / SS], marker="o", ms=7, mfc="none", mec=INK, mew=1.4, ls="none", zorder=15)
    halo_text(ax, u[0] / SS + 12, v[0] / SS, f"strongest updraft, {M.minus(f'{w[kmax, r, c]:+.0f}')} m/s", size=12.6,
              ha="left", hw=3.0)
    info["scale_bar"] = O.scale_bar_3d(ax, cv.cam, 5.0)
    return finish(fig, stem, rnd, strict, info)


def tornado_files():
    st = TOR / "status_tor21.json"
    if not st.exists() or json.loads(st.read_text())["tests"]["tor21"]["status"] != "done":
        return []
    return sorted(glob.glob(str(TOR / "tor21" / "full__*wrfout_d0*")))


# ============================================================================================== main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--round", type=int, default=1)
    ap.add_argument("--only", default="")
    ap.add_argument("--strict", action="store_true")
    ap.add_argument("--hrrr", type=int, default=4, help="HRRR forecast hour for T1 (4 = 9 pm MST)")
    ap.add_argument("--outdir", default="", help="checks only: write here instead of figures/explainers/xsec")
    ap.add_argument("--storm-hrrr", type=int, default=-1, help="checks only: storm curtain from this HRRR hour")
    ap.add_argument("--woof", nargs="*", default=[], help="WOOF wrfout files for the storm curtain (default: the "
                    "tor21 files once status_tor21.json says done)")
    a = ap.parse_args()
    global OUT
    if a.outdir:
        OUT = Path(a.outdir)
        M.OUT, M.PREV = OUT, OUT / "previous"
    M.fs.configure(18)
    OUT.mkdir(parents=True, exist_ok=True)
    only = [s for s in a.only.split(",") if s]
    want = lambda s: not only or s in only  # noqa: E731
    rep_f = OUT / "xsec_numbers.json"
    rep = {}
    if want("t1"):
        src = hrrr_source(a.hrrr)
        for kind in ("viridis", "nws"):
            rep[f"t1_{kind}"] = t1_curtain(src, kind, a.round, a.strict)
            print("t1", kind, json.dumps({k: v for k, v in rep[f"t1_{kind}"].items() if k != "ticks"}), flush=True)
    if want("t3"):
        src = hrrr_source(14)
        for kind in ("viridis", "nws"):
            rep[f"t3_{kind}"] = t3_fence(src, kind, a.round, a.strict)
            print("t3", kind, json.dumps(rep[f"t3_{kind}"]), flush=True)
    if want("t2") or want("t4"):
        h14 = hrrr_source(14)
        lev = woof_levels(2, datetime(2026, 12, 6, 14), h14)
        print("woof levels check", lev.meta["check"], flush=True)
        rep["woof_levels_check"] = lev.meta["check"]
        if want("t2"):
            rep["t2"] = t2_cutaway(lev, a.round, a.strict)
            print("t2", json.dumps(rep["t2"]), flush=True)
        if want("t4"):
            for kind in ("viridis", "nws"):
                rep[f"t4_{kind}"] = t4_column(lev, kind, a.round, a.strict)
                print("t4", kind, json.dumps(rep[f"t4_{kind}"]), flush=True)
    if a.storm_hrrr >= 0:
        rep["storm_test_hrrr"] = storm_curtain(hrrr_source(a.storm_hrrr), a.round, a.strict, stem="storm_test_hrrr")
        print("storm test", json.dumps(rep["storm_test_hrrr"]), flush=True)
    if want("storm"):
        files = [f for f in (a.woof or tornado_files()) if "d02" in Path(f).name] or (a.woof or tornado_files())
        if files:
            # 7 pm MDT on 24 Oct 2026 = 01 UTC 25 Oct; pick the file and time nearest
            target = datetime(2026, 10, 25, 1)
            best = None
            for f in files:
                import netCDF4
                with netCDF4.Dataset(f) as nc:
                    for t, cc in enumerate(nc.variables["Times"][:]):
                        tt = datetime.strptime("".join(cc.astype(str)), "%Y-%m-%d_%H:%M:%S")
                        d = abs((tt - target).total_seconds())
                        if best is None or d < best[0]:
                            best = (d, f, t)
            src = woof_source(best[1], t=best[2])
            rep["storm"] = storm_curtain(src, a.round, a.strict)
            print("storm", json.dumps(rep["storm"]), flush=True)
        else:
            print("storm: no WOOF tornado files yet", flush=True)
    if want("t5"):
        for kind in ("viridis", "nws"):
            rep[f"t5_{kind}"] = t5_nest(kind, a.round, a.strict)
            print("t5", kind, json.dumps(rep[f"t5_{kind}"]), flush=True)
    cur = json.loads(rep_f.read_text()) if rep_f.exists() else {}    # merge: parallel runs write different keys
    cur.update(json.loads(json.dumps(rep, default=str)))
    rep_f.write_text(json.dumps(cur, indent=1, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
