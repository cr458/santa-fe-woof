"""3D cross-section explainer templates for the "How it works" page: how WOOF forecasts Santa Fe.

    /home/christopherren/sw_rain_2026/.venv/bin/python -I scripts/explainers/xsec_fable.py --round 3 [--only t1,t2] [--strict]

Templates (2400 px PNGs in figures/explainers/xsec_fable/, earlier rounds in previous/):
  t1_curtain   terrain block + one vertical wall (temperature, isentropes, in-plane wind, cloud), Plaza -> Lake Peak
  t2_cutaway   block with the front slab removed; the face shows the model's terrain-following levels
  t3_fence     two crossing walls (W-E and N-S through the Plaza)
  t4_column    one model column at the Plaza: 50 levels, 4 soil layers, what acts on it
  t5_nest      exploded stack: HRRR 3 km -> WOOF 1 km -> WOOF 333 m, each on its own terrain, one-way arrows
  t6_updraft   flat curtain of vertical velocity (diverging at 0) with cloud and precipitation outlines

Rendering: the terrain block is make_obliques.render() (imported, unchanged). Walls are textures drawn flat in
(distance, height) with matplotlib, then ray-cast per screen pixel onto their vertical plane through the same camera
and depth-tested against the terrain depth buffer (numpy only).

Model-agnostic: every template takes a Volume. load_hrrr_native() and load_woof_wrfout() both return one.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "nest_stills"))
import make_stills as M  # noqa: E402
import make_obliques as OB  # noqa: E402

import matplotlib  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.collections import LineCollection  # noqa: E402
from matplotlib.colors import LinearSegmentedColormap, to_rgb  # noqa: E402
from matplotlib.patches import FancyArrowPatch, Polygon, Rectangle  # noqa: E402
from PIL import Image  # noqa: E402
from scipy.ndimage import map_coordinates  # noqa: E402

mm, fs, PM, INK, INK2 = M.mm, M.fs, M.PM, M.INK, M.INK2
OUT = ROOT / "figures" / "explainers" / "xsec_fable"
PREV = OUT / "previous"
NAT = ROOT / "data" / "raw" / "hrrr_nat_fable"
RUN = ROOT / "pilot" / "overnight" / "t1-bref"
NWS = ROOT / "web" / "v2" / "nws_colors.json"
W_IN, DPI = 12.0, 200
RD, G, KAPPA = 287.04, 9.81, 0.2854
GROUND = "#a39c8e"                                        # the model's own ground on a wall
SKY = "#e8eef3"
DIV = LinearSegmentedColormap.from_list("div", ["#1d4e89", "#5f97c9", "#c4dcf0", "#f6f3ee", "#f2c29e", "#e08a5a",
                                                "#b34a20"])
ETA = np.array(M.CFG["shared"]["eta_levels"]) if "eta_levels" in M.CFG.get("shared", {}) else None


def k_f(t):
    return (np.asarray(t, float) - 273.15) * 1.8 + 32


def local_time(t_utc, tz="MST"):
    m = t_utc - timedelta(hours=7 if tz == "MST" else 6)
    h = m.hour % 12 or 12
    hm = f"{h}" if m.minute == 0 else f"{h}:{m.minute:02d}"
    return f"{hm} {'am' if m.hour < 12 else 'pm'} {tz}, {m:%a} {m.day} {m:%b}"


# ---------------------------------------------------------------------------------------------- volumes
class Volume:
    """A model's 3D state on its own grid. Arrays are (level, row, col), level 0 lowest, rows as the grid stores them.
    z: mass-level height (m above sea level); hgt: the model's terrain; t: K; theta: K; um, vm: wind along the map's
    x and y (m/s); ue, ve: earth-relative; w: m/s; qc: cloud water + ice; qp: rain + snow + graupel (kg/kg)."""

    def __init__(self, name, grid, valid, tz, hgt, z, t, theta, p, u_grid, v_grid, w, qc, qp, zi=None, ue=None,
                 ve=None):
        self.name, self.grid, self.valid, self.tz = name, grid, valid, tz
        self.hgt, self.z, self.t, self.theta, self.p, self.w, self.qc, self.qp, self.zi = hgt, z, t, theta, p, w, qc, qp, zi
        self.um, self.vm = to_map_frame(grid, u_grid, v_grid)
        self.ue, self.ve = ue, ve
        assert z.shape == t.shape == w.shape and hgt.shape == z.shape[1:] == grid.shape
        assert np.all(np.diff(z, axis=0) > 0), "levels must rise"

    def when(self):
        return local_time(self.valid, self.tz)


def to_map_frame(grid, u, v):
    """Grid-relative wind (along the grid's own +x, +y) -> components along the figure projection's x and y."""
    ny, nx = grid.shape
    jj, ii = np.mgrid[0:ny, 0:nx]
    gx, gy = grid.x0 + ii * grid.dx, grid.y0 + grid.sy * jj * grid.dx

    def topm(a, b):
        lon, lat = grid.proj(a * 1e3, b * 1e3, inverse=True)
        x, y = PM(lon, lat)
        return x / 1e3, y / 1e3

    x0, y0 = topm(gx, gy)
    x1, y1 = topm(gx + 1.0, gy)
    ex, ey = x1 - x0, y1 - y0
    n = np.hypot(ex, ey)
    ex, ey = ex / n, ey / n                                # the grid's +x in the map; +y is that turned 90 deg left
    return u * ex - v * ey, u * ey + v * ex


def load_hrrr_native(fhour=14):
    """HRRR native hybrid levels (data/raw/hrrr_nat_fable, written by xsec_fable_fetch.py)."""
    d = np.load(NAT / f"hrrr_nat_2026120600_f{fhour:02d}.npz")
    s = np.load(NAT / f"hrrr_nat_2026120600_f{fhour:02d}_sfc.npz")
    meta = json.loads(str(d["meta"]))
    assert meta["cycle"] == "2026-12-06T00" and meta["fhour"] == fhour
    grid = M.Grid("HRRR 3 km", d["lat"], d["lon"], M.HRRR_PROJ, 3.0)
    t, p, q = d["TMP"].astype(float), d["PRES"].astype(float), d["SPFH"].astype(float)
    tv = t * (1 + .608 * q)
    w = -d["VVEL"].astype(float) / (p / (RD * tv) * G)       # omega (Pa/s) -> w (m/s), hydrostatic
    z = d["HGT"].astype(float)
    hgt = s["HGT_surface"].astype(float)
    assert (z[0] - hgt).min() > 0 and (z[0] - hgt).max() < 30, ((z[0] - hgt).min(), (z[0] - hgt).max())
    v = Volume("HRRR 3 km", grid, datetime(2026, 12, 6, 0) + timedelta(hours=fhour), "MST", hgt, z, t,
               t * (1e5 / p) ** KAPPA, p, d["UGRD"].astype(float), d["VGRD"].astype(float), w,
               d["CLMR"].astype(float) + d["CIMIXR"].astype(float),
               d["RWMR"].astype(float) + d["SNMR"].astype(float) + d["GRLE"].astype(float))
    v.psfc = s["PRES_surface"].astype(float)
    return v


def load_woof_wrfout(path, tindex=0, tz="MDT", name=None):
    """A full WOOF / WRF wrfout file (netCDF4) -> Volume.
    z = (PH + PHB) / 9.81 destaggered; theta = T + 300; temperature from theta and P + PB; U, V, W destaggered;
    U, V also rotated to earth-relative with COSALPHA / SINALPHA (ue, ve)."""
    import netCDF4
    from pyproj import Proj
    ds = netCDF4.Dataset(str(path))
    try:
        def g(n):
            return np.asarray(ds.variables[n][tindex], float)

        zi = (g("PH") + g("PHB")) / G
        z = .5 * (zi[:-1] + zi[1:])
        theta = g("T") + 300.0
        p = g("P") + g("PB")
        t = theta * (p / 1e5) ** KAPPA
        u, v, w = g("U"), g("V"), g("W")
        u, v, w = .5 * (u[:, :, :-1] + u[:, :, 1:]), .5 * (v[:, :-1] + v[:, 1:]), .5 * (w[:-1] + w[1:])
        ca, sa = g("COSALPHA"), g("SINALPHA")
        ue, ve = u * ca - v * sa, v * ca + u * sa

        def q(n):
            return g(n) if n in ds.variables else np.zeros_like(t)

        a = {k: ds.getncattr(k) for k in ("TRUELAT1", "TRUELAT2", "MOAD_CEN_LAT", "STAND_LON", "DX", "MAP_PROJ")}
        assert int(a["MAP_PROJ"]) == 1, "Lambert only"
        proj = Proj(proj="lcc", lat_1=float(a["TRUELAT1"]), lat_2=float(a["TRUELAT2"]), lat_0=float(a["MOAD_CEN_LAT"]),
                    lon_0=float(a["STAND_LON"]), R=M.R_WRF)
        dx = float(a["DX"]) / 1e3
        nm = name or (f"WOOF {dx:g} km" if dx >= 1 else f"WOOF {dx * 1e3:.0f} m")
        grid = M.Grid(nm, g("XLAT"), g("XLONG"), proj, dx)
        ts = b"".join(ds.variables["Times"][tindex].tolist()).decode()
        valid = datetime.strptime(ts, "%Y-%m-%d_%H:%M:%S")
        vol = Volume(nm, grid, valid, tz, g("HGT"), z, t, theta, p, u, v, w, q("QCLOUD") + q("QICE"),
                     q("QRAIN") + q("QSNOW") + q("QGRAUP"), zi=zi, ue=ue, ve=ve)
        vol.psfc = g("PSFC") if "PSFC" in ds.variables else None
        return vol
    finally:
        ds.close()


class Section:
    """Fields sampled along a straight line: bilinear between model columns on each model level, nothing vertical."""

    def __init__(self, vol, p0, p1, step=None):
        p0, p1 = np.asarray(p0, float), np.asarray(p1, float)
        self.vol, self.p0, self.p1 = vol, p0, p1
        self.L = float(np.hypot(*(p1 - p0)))
        step = step or vol.grid.dx / 3
        n = int(np.ceil(self.L / step)) + 1
        self.s = np.linspace(0, self.L, n)
        self.d = (p1 - p0) / self.L
        self.x, self.y = p0[0] + self.s * self.d[0], p0[1] + self.s * self.d[1]
        fi, fj = vol.grid.frac(self.x, self.y)
        ny, nx = vol.grid.shape
        assert fi.min() >= 0 and fj.min() >= 0 and fi.max() <= ny - 1 and fj.max() <= nx - 1, "line leaves the grid"

        def samp(a):
            if a.ndim == 2:
                return map_coordinates(a, [fi, fj], order=1)
            return np.stack([map_coordinates(a[k], [fi, fj], order=1) for k in range(a.shape[0])])

        self.samp = samp
        self.hgt, self.z, self.t, self.theta, self.w = samp(vol.hgt), samp(vol.z), samp(vol.t), samp(vol.theta), samp(vol.w)
        self.p = samp(vol.p)
        self.ut = samp(vol.um) * self.d[0] + samp(vol.vm) * self.d[1]       # wind along the line
        self.qc, self.qp = samp(vol.qc), samp(vol.qp)
        self.zl = samp(vol.zi) if vol.zi is not None else self.z            # the level lines to draw
        self.col_step = vol.grid.dx                                         # one arrow per model column


# ---------------------------------------------------------------------------------------------- WOOF levels
def hybrid_b(eta, etac=0.2):
    """WRF hybrid_opt = 2 (Klemp): the terrain-following weight of each eta level; 0 above etac."""
    b = 1 - etac
    c1, c2 = 2 * etac ** 2 / b ** 3, -etac * (4 + etac + etac ** 2) / b ** 3
    c3, c4 = 2 * (1 + etac + etac ** 2) / b ** 3, -(1 + etac) / b ** 3
    return np.where(eta >= etac, c1 + c2 * eta + c3 * eta ** 2 + c4 * eta ** 3, 0.0)


def woof_eta():
    import tomllib
    cfg = tomllib.loads((RUN / "sf_t1-bref.toml").read_text())
    return np.array(cfg["shared"]["eta_levels"]), float(cfg["shared"]["p_top"]), float(cfg["shared"]["etac"])


class WoofLevels:
    """WOOF's 50 level surfaces along a line, rebuilt because the overnight run saved only its lowest 5 levels.
    Pressure of each level: the namelist eta levels through WRF's hybrid coordinate with WOOF's own surface pressure.
    Height: hypsometric, on WOOF's own terrain, with the temperature of the driving HRRR column at that pressure
    (WOOF's own temperature in its 5 saved levels). Checked against the 5 saved level heights."""

    def __init__(self, p0, p1, hr, frame=56, domain=2):
        eta, ptop, etac = woof_eta()
        st = np.load(RUN / f"t1-bref_d0{domain}_static.npz")
        sf = np.load(RUN / f"t1-bref_d0{domain}_sfc.npz")
        lo = np.load(RUN / f"t1-bref_d0{domain}_low.npz")
        grid = M.G2 if domain == 2 else M.G1
        assert st["HGT"].shape == grid.shape
        assert M.utc(sf["files"][frame]) == hr.valid, (sf["files"][frame], hr.valid)
        p0, p1 = np.asarray(p0, float), np.asarray(p1, float)
        self.L = float(np.hypot(*(p1 - p0))) or 1e-6
        n = max(2, int(np.ceil(self.L / (grid.dx / 2))) + 1)
        self.s = np.linspace(0, self.L, n)
        self.d = (p1 - p0) / self.L
        self.x, self.y = p0[0] + self.s * self.d[0], p0[1] + self.s * self.d[1]
        fi, fj = grid.frac(self.x, self.y)

        def samp(a):
            return map_coordinates(np.asarray(a, float), [fi, fj], order=1, mode="nearest")

        self.hgt, psfc = samp(st["HGT"]), samp(sf["PSFC"][frame])
        b = hybrid_b(eta, etac)
        pi = b[:, None] * (psfc[None, :] - ptop) + (eta - b)[:, None] * (1e5 - ptop) + ptop     # (50, n) interfaces
        pm = .5 * (pi[:-1] + pi[1:])
        hs = Section(hr, p0, p1 if self.L > 1e-3 else p0 + np.array([.01, 0]), step=None)
        hfi = np.interp(self.s, hs.s, np.arange(len(hs.s))) if self.L > 1e-3 else np.zeros(n)
        tcol = np.empty_like(pm)
        for j in range(n):                                # HRRR temperature at WOOF's level pressures (log p)
            a = hfi[j]
            j0 = int(np.floor(a))
            j1 = min(j0 + 1, len(hs.s) - 1)
            wgt = a - j0
            hp = hs.p[:, j0] * (1 - wgt) + hs.p[:, j1] * wgt
            ht = hs.t[:, j0] * (1 - wgt) + hs.t[:, j1] * wgt
            tcol[:, j] = np.interp(-np.log(pm[:, j]), -np.log(hp), ht)
        th5 = np.stack([samp(lo["T"][frame, k]) for k in range(5)])
        p5 = np.stack([samp(lo["P"][frame, k]) for k in range(5)])
        z5 = np.stack([samp(lo["Z"][frame, k]) for k in range(5)])
        t5 = th5 * (p5 / 1e5) ** KAPPA
        self.t_src = np.array(["WOOF"] * 5 + ["HRRR"] * (len(pm) - 5))
        tcol[:5] = t5
        dz = RD * tcol / G * np.log(pi[:-1] / pi[1:])
        self.zl = self.hgt[None, :] + np.vstack([np.zeros((1, n)), np.cumsum(dz, axis=0)])
        self.z = .5 * (self.zl[:-1] + self.zl[1:])
        self.t, self.p = tcol, pm
        self.check = dict(saved_level_height_m=np.round((z5 - self.hgt).mean(1), 1).tolist(),
                          rebuilt_level_height_m=np.round((self.z[:5] - self.hgt).mean(1), 1).tolist(),
                          max_abs_error_m=round(float(np.abs(self.z[:5] - z5).max()), 2),
                          pressure_max_abs_error_pa=round(float(np.abs(pm[:5] - p5).max()), 1),
                          top_m=round(float(self.zl[-1].mean())))
        assert self.check["max_abs_error_m"] < 6, self.check
        self.soil_t = [float(samp(sf["TSLB_top2"][frame, k])[0]) for k in range(2)]
        self.name = "WOOF 333 m" if domain == 2 else "WOOF 1 km"


# ---------------------------------------------------------------------------------------------- colour
class TempStyle:
    """house: viridis, 1 F steps between limits rounded out to 5 F. nws: the NDFD 5 F classes (web/v2/nws_colors.json)."""

    def __init__(self, kind, vmin, vmax):
        self.kind = kind
        if kind == "house":
            lo, hi = np.floor(vmin / 5) * 5, np.ceil(vmax / 5) * 5
            self.edges = np.arange(lo, hi + .5, 1.0)
            mid = .5 * (self.edges[:-1] + self.edges[1:])
            self.colors = M.VIRIDIS((mid - lo) / (hi - lo))[:, :3]
            self.sat_lo = False
        else:
            cl = json.loads(NWS.read_text())["tables"]["t2"]["classes"]
            lo = max(cl[0]["lo"], np.floor(vmin / 5) * 5)
            hi = np.ceil(vmax / 5) * 5
            cl = [c for c in cl if c["hi"] > lo and c["lo"] < hi]
            assert cl[-1]["hi"] >= hi, "NWS classes must cover the warm end"
            self.edges = np.array([c["lo"] for c in cl] + [cl[-1]["hi"]], float)
            self.colors = np.array([to_rgb(c["color"]) for c in cl])
            self.sat_lo = bool(vmin < self.edges[0])     # colder than the coldest NWS class: drawn as that class
        self.lo, self.hi = float(self.edges[0]), float(self.edges[-1])
        span = self.hi - self.lo
        self.tick = 5 if span <= 30 else 10 if span <= 70 else 20

    def rgb(self, v):
        k = np.clip(np.searchsorted(self.edges, np.asarray(v, float), side="right") - 1, 0, len(self.colors) - 1)
        return self.colors[k]

    def fill(self, ax, S, Z, F):
        e = 1e-3
        ax.contourf(S, Z, np.clip(F, self.lo + e, self.hi - e), levels=self.edges, colors=self.colors, antialiased=False)

    def key(self, kax, x0, y0, length, thick=.15):
        n = len(self.colors)
        kax.imshow(self.colors[None, :, :], extent=(x0, x0 + length, y0, y0 + thick), aspect="auto",
                   interpolation="nearest", zorder=2)
        if self.kind == "nws":
            for e in self.edges[1:-1]:
                xx = x0 + (e - self.lo) / (self.hi - self.lo) * length
                kax.plot([xx, xx], [y0, y0 + thick], color="white", lw=.8, zorder=3)
        if self.sat_lo:
            tri = thick * .9
            kax.add_patch(Polygon([(x0, y0), (x0 - tri, y0 + thick / 2), (x0, y0 + thick)], closed=True,
                                  facecolor=self.colors[0], edgecolor="none"))
        for v in np.arange(np.ceil(self.lo / self.tick) * self.tick, self.hi + 1e-6, self.tick):
            kax.text(x0 + (v - self.lo) / (self.hi - self.lo) * length, y0 - .07, M.minus(f"{v:g}"), ha="center",
                     va="top", color=INK2, fontproperties=mm.font(13.8))
        if self.lo < 32 < self.hi:
            xx = x0 + (32 - self.lo) / (self.hi - self.lo) * length
            kax.plot([xx, xx], [y0 - .05, y0 + thick + .05], color=INK, lw=1.6, zorder=5, solid_capstyle="butt")
            kax.text(xx, y0 + thick + .08, "32°F", ha="center", va="bottom", color=INK,
                     fontproperties=mm.font(13.8, "SemiBold"))
        _ = n


def div_key(kax, x0, y0, length, lim, unit, thick=.15, step=None):
    t = np.linspace(0, 1, 400)
    kax.imshow(DIV(t)[None, :, :3], extent=(x0, x0 + length, y0, y0 + thick), aspect="auto", zorder=2)
    step = step or lim / 2
    for v in np.arange(-lim, lim + 1e-6, step):
        kax.text(x0 + (v + lim) / (2 * lim) * length, y0 - .07, "0" if v == 0 else M.minus(f"{v:+g}"), ha="center",
                 va="top", color=INK2, fontproperties=mm.font(13.8))
    for sgn, x in ((0, x0), (1, x0 + length)):
        tri = thick * .9
        kax.add_patch(Polygon([(x, y0), (x + (tri if sgn else -tri), y0 + thick / 2), (x, y0 + thick)], closed=True,
                              facecolor=DIV(float(sgn))[:3], edgecolor="none"))


# ---------------------------------------------------------------------------------------------- wall textures
ARROW_K = 0.16                                            # km of arrow per m/s of wind


def texture(sec, zbot, ztop, ve, px_km, kind, style=None, dem=None, arrows=True, w_lim=None, cloud=True):
    """The wall drawn flat: x = km along the line, y = m above sea level, at `ve` vertical exaggeration.
    Returns straight-alpha RGBA (rows top first)."""
    wt = int(min(7000, max(600, sec.L * px_km)))
    ht = int(round(wt * (ztop - zbot) / 1e3 * ve / sec.L))
    dpi = 400
    fig = plt.figure(figsize=(wt / dpi, ht / dpi), dpi=dpi)
    fig.patch.set_alpha(0)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, sec.L)
    ax.set_ylim(zbot, ztop)
    ax.set_axis_off()
    ax.patch.set_alpha(0)
    n = len(sec.s)
    S = np.broadcast_to(sec.s, (sec.z.shape[0] + 1, n))
    Z = np.vstack([sec.hgt[None, :], sec.z])              # the lowest level's value fills down to the model ground

    def ext(a):
        return np.vstack([a[:1], a])

    if kind == "temp":
        style.fill(ax, S, Z, ext(k_f(sec.t)))
        ax.contour(S, Z, ext(sec.theta), levels=np.arange(200, 500, 2.0), colors=[INK], linewidths=.75, alpha=.62)
    elif kind == "w":
        ax.contourf(S, Z, np.clip(ext(sec.w), -w_lim * .999, w_lim * .999), levels=np.linspace(-w_lim, w_lim, 41),
                    cmap=DIV, antialiased=False)
        ax.contour(S, Z, ext(sec.theta), levels=np.arange(200, 500, 2.0), colors=[INK], linewidths=.6, alpha=.4)
        if sec.qp.max() > 1e-5:
            ax.contour(S, Z, ext(sec.qp), levels=[1e-4], colors=[INK], linewidths=1.3, linestyles="--")
    elif kind == "levels":
        ax.fill_between(sec.s, sec.hgt, ztop, color=SKY, lw=0)
        nl = sec.zl.shape[0]
        for k in range(nl):
            major = (k + 1) % 10 == 0
            ax.plot(sec.s, sec.zl[k], color=INK, lw=1.25 if major else .55, alpha=.9 if major else .6,
                    solid_capstyle="butt")
    if cloud and kind in ("temp", "w") and sec.qc.max() > 1e-6:
        q = ext(sec.qc)
        if kind == "temp":
            ax.contourf(S, Z, q, levels=[1e-6, 1e-5, 1e-4, 1], colors=["white"] * 3, alpha=.5)
            ax.contourf(S, Z, q, levels=[1e-5, 1], colors=["white"], alpha=.35)
        ax.contour(S, Z, q, levels=[1e-6], colors=["white" if kind == "temp" else INK], linewidths=1.2)
    if arrows and kind == "temp":
        cols = np.arange(sec.col_step / 2, sec.L, sec.col_step)
        ci = np.interp(cols, sec.s, np.arange(n)).round().astype(int)
        ks = np.arange(1, sec.z.shape[0], 2)
        zz, uu, ww = sec.z[np.ix_(ks, ci)], sec.ut[np.ix_(ks, ci)], sec.w[np.ix_(ks, ci)]
        ss = np.broadcast_to(sec.s[ci], zz.shape)
        dx, dz = uu * ARROW_K, ww * ARROW_K * 1e3
        keep = (zz - sec.hgt[ci][None, :] > 60) & (zz + np.maximum(dz, 0) < ztop - 100)
        thin = np.zeros_like(keep)                         # at most one arrow per ~500 m of height per column
        for c in range(zz.shape[1]):
            last = -1e9
            for r in range(zz.shape[0]):
                if keep[r, c] and zz[r, c] - last >= 480:
                    thin[r, c], last = True, zz[r, c]
        ax.quiver(ss[thin] - dx[thin] / 2, zz[thin] - dz[thin] / 2, dx[thin], dz[thin], angles="xy", scale_units="xy",
                  scale=1, width=.0016, headwidth=4.2, headlength=5, headaxislength=4.4, color=INK, edgecolor="white", linewidth=.35,
                  zorder=6)
    ax.fill_between(sec.s, zbot, sec.hgt, color=GROUND, lw=0, zorder=8)
    ax.plot(sec.s, sec.hgt, color=INK, lw=1.3, zorder=9)
    if dem is not None:
        ax.plot(sec.s, dem, color="white", lw=.9, alpha=.9, zorder=10)
    ax.plot([0, sec.L], [ztop, ztop], color=INK, lw=1.6, alpha=.7, zorder=11)
    for xx in (0, sec.L):
        ax.plot([xx, xx], [zbot, ztop], color=INK, lw=1.6, alpha=.7, zorder=11)
    fig.canvas.draw()
    buf = np.asarray(fig.canvas.buffer_rgba()).astype(np.float32) / 255
    plt.close(fig)
    return buf


def wall_layer(cam, shape, p0, p1, tex, zbot, ztop):
    """Ray-cast the wall plane: every screen column meets the vertical plane at one distance along the line."""
    Hp, Wp = shape
    p0, p1 = np.asarray(p0, float), np.asarray(p1, float)
    L = float(np.hypot(*(p1 - p0)))
    d = (p1 - p0) / L
    sxn = (np.arange(Wp) + .5 - cam["ox"]) / cam["f"]
    ax_, ay_ = cam["fwd"][0] + sxn * cam["right"][0], cam["fwd"][1] + sxn * cam["right"][1]
    bx, by = p0 - cam["C"]
    det = ax_ * (-d[1]) + d[0] * ay_
    det = np.where(np.abs(det) < 1e-12, 1e-12, det)
    dep = (bx * (-d[1]) + d[0] * by) / det
    s = (ax_ * by - ay_ * bx) / det
    okc = (dep > 0) & (s >= 0) & (s <= L)
    syn = (np.arange(Hp) + .5 - cam["oy"]) / cam["f"]
    c0, c1 = (np.flatnonzero(okc)[[0, -1]] + [0, 1]) if okc.any() else (0, 0)
    rgba = np.zeros((Hp, Wp, 4), np.float32)
    ht, wt = tex.shape[:2]
    zm = (cam["zc"] - syn[:, None] * dep[None, c0:c1]) / cam["ve"] * 1e3
    rows = (ztop - zm) / (ztop - zbot) * ht - .5
    cols = np.broadcast_to(s[None, c0:c1] / L * wt - .5, rows.shape)
    ok = okc[None, c0:c1] & (zm >= zbot) & (zm <= ztop)
    for c in range(4):
        rgba[:, c0:c1, c] = np.where(ok, map_coordinates(tex[..., c], [rows, cols], order=1, mode="nearest"), 0)
    return rgba, np.where(okc, dep, np.inf).astype(np.float32)


def composite(img, dpx, layers, cam):
    """Walls over the terrain image, far wall first in every screen column, each depth-tested against the terrain."""
    img, dpx = img.copy(), dpx.copy()
    terr = dpx.copy()
    deps = np.stack([l[1] for l in layers])
    order = np.argsort(-deps, axis=0)
    for rank in range(len(layers)):
        for li, (rgba, dep) in enumerate(layers):
            sel = order[rank] == li
            tol = .03 + 2.5 * cam["q"] * dep
            a = rgba[..., 3] * sel[None, :] * (dep[None, :] <= terr + tol[None, :])
            img = img * (1 - a[..., None]) + rgba[..., :3] * a[..., None]
            dpx = np.where(a > .5, np.minimum(dpx, dep[None, :]), dpx)
    return img, dpx


def pad_top(img, dpx, cam, pts):
    """Grow the canvas upward so points above the terrain (wall tops) fit. pts: (x, y, z_m) list."""
    v = min(OB.to_screen(cam, x, y, z / 1e3 * cam["ve"])[1][0] for x, y, z in pts)
    pad = int(max(0, -v + .012 * cam["Wp"]))
    if pad:
        img = np.vstack([np.ones((pad, img.shape[1], 3), np.float32), img])
        dpx = np.vstack([np.full((pad, dpx.shape[1]), np.inf, np.float32), dpx])
        cam = dict(cam, oy=cam["oy"] + pad, Hp=cam["Hp"] + pad)
    return img, dpx, cam


# ---------------------------------------------------------------------------------------------- figure
def save(fig, stem, rnd, strict):
    OUT.mkdir(parents=True, exist_ok=True)
    PREV.mkdir(parents=True, exist_ok=True)
    try:
        qa = fs.text_gate(fig)
        qa["text_gate"] = "pass"
    except AssertionError as e:
        if strict:
            raise
        qa = {"text_gate": f"FAIL {e}"}
    png = OUT / f"{stem}.png"
    if png.exists():
        shutil.move(str(png), PREV / f"{stem}_r{rnd - 1}.png")
    fig.savefig(png, dpi=DPI, facecolor="white")
    plt.close(fig)
    with Image.open(png) as im:
        rgb = np.asarray(im.convert("RGB"))
    rows = np.where((rgb < 250).any(axis=2).any(axis=1))[0]
    pad = int(.08 * DPI)
    rgb = rgb[max(rows[0] - pad, 0):min(rows[-1] + pad + 1, rgb.shape[0])]
    Image.fromarray(rgb).save(png)
    assert rgb.shape[1] == 2400, rgb.shape
    qa["saved_px"] = [int(rgb.shape[1]), int(rgb.shape[0])]
    print(stem, json.dumps(qa, default=str), flush=True)
    return qa


KEY_ROW = .78


def band_height(subs, key):
    return .62 + .3 * len(subs) + (KEY_ROW if key else 0)


def band(fig, H, bold, subs, vec=None, key=None):
    """The only text block: a short bold label, one or two plain lines, the key, a north arrow."""
    bh = band_height(subs, key)
    kax = M.inch_axes(fig, 0, H - bh, W_IN, bh)
    kax.text(0, bh - .02, bold, ha="left", va="top", color=INK, fontproperties=mm.font(19.5, "SemiBold"))
    for n, line in enumerate(subs):
        kax.text(0, bh - .42 - .3 * n, line, ha="left", va="top", color=INK2, fontproperties=mm.font(13.8))
    if key:
        key(kax, .36)
    if vec is not None:
        L = .42
        cx, cy = W_IN - .5, bh - .6
        bx0, by0 = cx - vec[0] * L / 2, cy + vec[1] * L / 2
        kax.annotate("", xy=(bx0 + vec[0] * L, by0 - vec[1] * L), xytext=(bx0, by0),
                     arrowprops=dict(arrowstyle="-|>", lw=1.4, color=INK2, mutation_scale=16))
        kax.text(bx0 + vec[0] * (L + .13), by0 - vec[1] * (L + .13), "N", ha="center", va="center", color=INK2,
                 fontproperties=mm.font(13.8, "SemiBold"))
    return bh


def lab(ax, x, y, s, size=12.6, weight=None, ha="left", va="center", color=None, rot=0):
    return ax.text(x, y, s, ha=ha, va=va, rotation=rot, color=color or INK, zorder=30,
                   fontproperties=mm.font(size, weight) if weight else mm.font(size), path_effects=mm.halo(3.0))


def height_ticks(ax, cam, p, zs, side=1, fmt=lambda z: f"{z / 1e3:g} km"):
    """Height marks up one vertical edge of a wall (screen space, at that edge's own depth)."""
    ss = cam["ss"]
    for z in zs:
        u, v, _ = OB.to_screen(cam, p[0], p[1], z / 1e3 * cam["ve"])
        u, v = u[0] / ss, v[0] / ss
        ax.plot([u, u + side * 9], [v, v], color=INK, lw=1.1, zorder=28)
        lab(ax, u + side * 14, v, fmt(z), ha="left" if side > 0 else "right")


def block_figure(stem, rnd, strict, img, dpx, cam, bold, subs, key, places, extra=None, bar_km=5.0, roads=True):
    vec = OB.north_vector(cam)
    im = OB.downsample(img, cam["ss"])
    h = W_IN * im.shape[0] / im.shape[1]
    bh = band_height(subs, key)
    H = bh + .1 + h
    fig = plt.figure(figsize=(W_IN, H), dpi=DPI)
    band(fig, H, bold, subs, vec, key)
    ax, _ = OB.image_axes(fig, im, 0, W_IN)
    if roads:
        OB.draw_vectors(ax, cam, dpx, False)
    if extra:
        extra(ax)
    avoid = []
    if extra:
        fig.canvas.draw()
        r = fig.canvas.get_renderer()
        avoid = [t.get_window_extent(r) for t in ax.texts]
    shown, hidden, missed = OB.draw_places(ax, cam, dpx, OB.place_points(places), extra_labels=avoid)
    sb = OB.scale_bar_3d(ax, cam, bar_km)
    qa = save(fig, stem, rnd, strict)
    return dict(shown=shown, hidden=hidden, missed=missed, scale_bar=sb, qa=qa)


def clip_line(p, d, region, inset=.4):
    """The chord of the line through p along d inside the region (km)."""
    rx0, rx1, ry0, ry1 = region
    ts = []
    for lo, hi, pp, dd in ((rx0 + inset, rx1 - inset, p[0], d[0]), (ry0 + inset, ry1 - inset, p[1], d[1])):
        if abs(dd) > 1e-9:
            ts.append(sorted([(lo - pp) / dd, (hi - pp) / dd]))
    t0, t1 = max(t[0] for t in ts), min(t[1] for t in ts)
    return np.asarray(p) + t0 * np.asarray(d), np.asarray(p) + t1 * np.asarray(d)


def land_render(terr, view):
    rgb = np.broadcast_to(np.array(to_rgb(M.LAND_HI)), (*terr.z.shape, 3))
    return OB.render(terr, rgb, view, layers=OB.fabric(terr, False))


def dem_along(terr, sec):
    return terr.sample(terr.z, sec.x, sec.y)


def temp_key(style):
    def key(kax, y):
        style.key(kax, .2, y, 4.4)
        kax.text(4.6 + .2, y + .075, "°F", ha="left", va="center", color=INK2, fontproperties=mm.font(13.8))
    return key


REGION = (M.X0, M.X1, M.Y0, M.Y1)
PLAZA = np.array(M.PLACES["Santa Fe"]["xy"])
LAKE = np.array(M.PLACES["Lake Peak"]["xy"])
SKI = np.array(M.PLACES["Ski Santa Fe"]["xy"])
ZTOP = 6000.0
WIDE = ["Santa Fe", "Lake Peak", "Santa Fe Baldy", "Ski Santa Fe", "Tesuque", "Eldorado", "Pojoaque", "Glorieta"]


def wall_temp_range(secs, ztop):
    v = np.concatenate([k_f(s.t)[s.z <= ztop + 300] for s in secs])
    return float(v.min()), float(v.max())


# ---------------------------------------------------------------------------------------------- T1
def t1(vol, rnd, strict, kind="house", stem="t1_curtain", view=None):
    view = view or dict(look_az=342.0, dist=115.0, pitch=17.0, ve=2.0, floor_m=1550.0)
    terr = OB.wide_terrain()
    d = (LAKE - PLAZA) / np.hypot(*(LAKE - PLAZA))
    p0, p1 = clip_line(PLAZA, d, REGION)
    sec = Section(vol, p0, p1)
    style = TempStyle(kind, *wall_temp_range([sec], ZTOP))
    img, dpx, cam = land_render(terr, view)
    zbot = view["floor_m"]
    img, dpx, cam = pad_top(img, dpx, cam, [(*p0, ZTOP), (*p1, ZTOP)])
    px_km = cam["f"] / min(OB.to_screen(cam, *p0, 0)[2][0], OB.to_screen(cam, *p1, 0)[2][0])
    tex = texture(sec, zbot, ZTOP, view["ve"], px_km, "temp", style, dem=dem_along(terr, sec))
    img, dpx = composite(img, dpx, [wall_layer(cam, dpx.shape, p0, p1, tex, zbot, ZTOP)], cam)

    def extra(ax):
        height_ticks(ax, cam, p0, [2000, 3000, 4000, 5000, 6000], side=-1)

    bearing = np.degrees(np.arctan2(d[0], d[1]))
    off = abs((SKI - PLAZA)[0] * d[1] - (SKI - PLAZA)[1] * d[0])
    info = block_figure(
        f"{stem}{'_nws' if kind == 'nws' else ''}", rnd, strict, img, dpx, cam, f"Air temperature above the Plaza–Lake Peak line",
        [f"{vol.name}, {vol.when()} · lines: potential temperature every 2 K",
         f"arrows: wind along the wall · wall top 6 km above sea level · heights ×{view['ve']:g}"],
        temp_key(style), WIDE, extra)
    info.update(line_bearing_deg=round(float(bearing), 1), line_km=round(sec.L, 1), ski_base_off_line_km=round(float(off), 2),
                temp_f=[round(v, 1) for v in wall_temp_range([sec], ZTOP)], key_f=[style.lo, style.hi],
                cloud_max_gkg=round(float(sec.qc[sec.z <= ZTOP].max() * 1e3), 4),
                model_minus_dem_m=[round(float((sec.hgt - dem_along(terr, sec)).min())),
                                   round(float((sec.hgt - dem_along(terr, sec)).max()))])
    return info


# ---------------------------------------------------------------------------------------------- T3
def t3(vol, rnd, strict, kind="house"):
    view = dict(look_az=38.0, dist=115.0, pitch=19.0, ve=2.0, floor_m=1550.0)
    terr = OB.wide_terrain()
    a0, a1 = clip_line(PLAZA, np.array([1.0, 0.0]), REGION)
    b0, b1 = clip_line(PLAZA, np.array([0.0, 1.0]), REGION)
    sa, sb = Section(vol, a0, a1), Section(vol, b0, b1)
    style = TempStyle(kind, *wall_temp_range([sa, sb], ZTOP))
    img, dpx, cam = land_render(terr, view)
    zbot = view["floor_m"]
    img, dpx, cam = pad_top(img, dpx, cam, [(*p, ZTOP) for p in (a0, a1, b0, b1)])
    layers = []
    for sec, (q0, q1) in ((sa, (a0, a1)), (sb, (b0, b1))):
        px_km = cam["f"] / min(OB.to_screen(cam, *q0, 0)[2][0], OB.to_screen(cam, *q1, 0)[2][0])
        tex = texture(sec, zbot, ZTOP, view["ve"], px_km, "temp", style, dem=dem_along(terr, sec))
        layers.append(wall_layer(cam, dpx.shape, q0, q1, tex, zbot, ZTOP))
    img, dpx = composite(img, dpx, layers, cam)

    def extra(ax):
        height_ticks(ax, cam, a1, [3000, 4000, 5000, 6000], side=1)

    info = block_figure(
        f"t3_fence{'_nws' if kind == 'nws' else ''}", rnd, strict, img, dpx, cam, "Air temperature on two walls through the Plaza",
        [f"{vol.name}, {vol.when()} · west–east and south–north · lines: potential temperature every 2 K",
         f"arrows: wind along each wall · wall tops 6 km above sea level · heights ×{view['ve']:g}"],
        temp_key(style), WIDE, extra)
    info.update(key_f=[style.lo, style.hi], we_km=round(sa.L, 1), sn_km=round(sb.L, 1))
    return info


# ---------------------------------------------------------------------------------------------- T2
def t2(hr, rnd, strict, source="woof"):
    view = dict(look_az=8.0, dist=125.0, pitch=17.0, ve=1.5, floor_m=1550.0)
    terr = OB.wide_terrain()
    ycut = float(LAKE[1])
    region = (M.X0, M.X1, M.Y0, ycut)
    p0, p1 = np.array([M.X0 + .05, ycut]), np.array([M.X1 - .05, ycut])
    sec = WoofLevels(p0, p1, hr) if source == "woof" else Section(hr, p0, p1)
    name = sec.name if source == "woof" else hr.name
    ztop = float(np.ceil(sec.zl[-1].max() / 500) * 500) if source == "woof" else 20500.0
    img, dpx, cam = land_render(terr, dict(view, region=region))
    zbot = view["floor_m"]
    img, dpx, cam = pad_top(img, dpx, cam, [(*p0, ztop), (*p1, ztop)])
    px_km = cam["f"] / OB.to_screen(cam, *p0, 0)[2][0]
    sec.L = float(sec.L)
    tex = texture(sec, zbot, ztop, view["ve"], px_km, "levels", dem=dem_along(terr, sec))
    img, dpx = composite(img, dpx, [wall_layer(cam, dpx.shape, p0, p1, tex, zbot, ztop)], cam)
    nl = sec.zl.shape[0]

    def extra(ax):
        height_ticks(ax, cam, p0, [5000, 10000, 15000, 20000], side=1)
        ss = cam["ss"]
        for k in range(9, nl, 10):
            if sec.zl[k, -1] > ztop:
                continue
            u, v, _ = OB.to_screen(cam, p1[0], p1[1], sec.zl[k, -1] / 1e3 * cam["ve"])
            lab(ax, u[0] / ss - 10, v[0] / ss - 13, f"level {k + 1}", ha="right")

    lo_h = (sec.zl[1] - sec.hgt).mean() if source == "woof" else (sec.zl[0] - sec.hgt).mean()
    subs = [f"{name}: {nl} level surfaces from the ground to {'50 hPa' if source == 'woof' else 'about 20 km shown'}"
            f" · every level drawn, every 10th heavy",
            f"block cut west–east through Lake Peak · {hr.when()} · heights ×{view['ve']:g}"]
    info = block_figure(f"t2_cutaway{'' if source == 'woof' else '_hrrr'}", rnd, strict, img, dpx, cam,
                        "How the model divides the air into layers", subs, None,
                        ["Santa Fe", "Lake Peak", "Ski Santa Fe", "Eldorado", "Glorieta"], extra)
    info.update(levels=int(nl), top_m=round(float(sec.zl[-1].mean())), lowest_surface_m_agl=round(float(lo_h), 1))
    if source == "woof":
        info["rebuild_check"] = sec.check
    return info


# ---------------------------------------------------------------------------------------------- T4
def prism(ax, x, w, ys, cols, dx=.22, dy=.11, sep=True):
    """A stack of slabs seen slightly from the right and above. ys: slab edges bottom to top (inches)."""
    for k in range(len(cols)):
        c = np.asarray(cols[k][:3], float)
        y0, y1 = ys[k], ys[k + 1]
        ax.add_patch(Rectangle((x, y0), w, y1 - y0, facecolor=c, edgecolor="none", zorder=3))
        ax.add_patch(Polygon([(x + w, y0), (x + w + dx, y0 + dy), (x + w + dx, y1 + dy), (x + w, y1)], closed=True,
                             facecolor=c * .8, edgecolor="none", zorder=3))
        if sep and y1 - y0 > .012:
            ax.plot([x, x + w, x + w + dx], [y1, y1, y1 + dy], color="white", lw=.5, alpha=.8, zorder=4)
    top = np.asarray(cols[-1][:3], float)
    ax.add_patch(Polygon([(x, ys[-1]), (x + w, ys[-1]), (x + w + dx, ys[-1] + dy), (x + dx, ys[-1] + dy)], closed=True,
                         facecolor=np.clip(top * 1.12, 0, 1), edgecolor="none", zorder=3))
    ax.plot([x, x, x + w, x + w + dx, x + w + dx, x + dx, x], [ys[-1], ys[0], ys[0], ys[0] + dy, ys[-1] + dy,
                                                              ys[-1] + dy, ys[-1]], color=INK, lw=.9, zorder=5)
    ax.plot([x, x + w, x + w], [ys[-1], ys[-1], ys[0]], color=INK, lw=.6, zorder=5)
    ax.plot([x + w, x + w + dx], [ys[-1], ys[-1] + dy], color=INK, lw=.6, zorder=5)


def t4(hr, rnd, strict, kind="house"):
    col = WoofLevels(PLAZA, PLAZA, hr)
    zi = col.zl[:, 0] - col.hgt[0]                        # 50 interfaces, m above ground
    tf = k_f(col.t[:, 0])
    soil_edges = np.array([0, 10, 40, 100, 200.0])        # cm, Noah's four layers
    soil_f = [float(k_f(v)) for v in col.soil_t]
    style = TempStyle(kind, float(min(tf.min(), min(soil_f))), float(max(tf.max(), max(soil_f))))
    H = 10.5
    fig = plt.figure(figsize=(W_IN, H), dpi=DPI)

    key = temp_key(style)

    bh = band(fig, H, "One model column at the Plaza",
              [f"WOOF 333 m: 50 levels of air, 4 of soil · temperature at {hr.when()}"], None, key)
    ax = M.inch_axes(fig, 0, 0, W_IN, H - bh - .05)
    # A: the whole column
    ya0, ya1 = 3.45, H - bh - .55
    top = zi[-1]
    xa, wa = 1.25, .95
    prism(ax, xa, wa, ya0 + zi / top * (ya1 - ya0), style.rgb(tf))
    for z in (0, 5000, 10000, 15000, 20000):
        if z <= top:
            y = ya0 + z / top * (ya1 - ya0)
            ax.plot([xa - .07, xa], [y, y], color=INK2, lw=1)
            ax.text(xa - .12, y, "ground" if z == 0 else f"{z / 1e3:g} km", ha="right", va="center", color=INK2,
                    fontproperties=mm.font(13.8))
    # B: the lowest kilometre, magnified; C: the soil under it
    zb = 1000.0
    nb = int(np.searchsorted(zi, zb, side="right"))       # interfaces below 1 km
    yb0, yb1 = 4.9, H - bh - .55
    xb, wb = 4.55, 1.5
    edges = np.r_[zi[:nb], zb]
    prism(ax, xb, wb, yb0 + edges / zb * (yb1 - yb0), style.rgb(tf[:nb]))
    for z in (0, 250, 500, 750, 1000):
        y = yb0 + z / zb * (yb1 - yb0)
        ax.plot([xb - .07, xb], [y, y], color=INK2, lw=1)
        ax.text(xb - .12, y, "ground" if z == 0 else f"{z:g} m", ha="right", va="center", color=INK2,
                fontproperties=mm.font(13.8))
    yc1, yc0 = yb0 - .28, 2.9
    sy = yc1 - soil_edges / 200 * (yc1 - yc0)
    cols = [style.rgb(soil_f[0]), style.rgb(soil_f[1]), np.array(to_rgb("#cfc9bc")), np.array(to_rgb("#cfc9bc"))]
    prism(ax, xb, wb, sy[::-1], cols[::-1], sep=True)
    for k in (2, 3):
        ax.add_patch(Rectangle((xb, sy[k + 1]), wb, sy[k] - sy[k + 1], facecolor="none", edgecolor="#8f897c", hatch="///",
                               lw=0, zorder=4))
    for dcm in soil_edges[1:]:
        y = yc1 - dcm / 200 * (yc1 - yc0)
        ax.plot([xb - .07, xb], [y, y], color=INK2, lw=1)
        ax.text(xb - .12, y, f"{dcm:g} cm" if dcm < 100 else f"{dcm / 100:g} m", ha="right", va="center", color=INK2,
                fontproperties=mm.font(13.8))
    # zoom guides from the lowest km of A to B
    ya_1k = ya0 + zb / top * (ya1 - ya0)
    for (xs, ys_), (xe, ye) in (((xa + wa + .22, ya_1k + .11), (xb - .95, yb1)), ((xa + wa + .22, ya0 + .11), (xb - .95, yb0))):
        ax.plot([xs, xe], [ys_, ye], color=INK2, lw=.8, ls=(0, (4, 3)))
    # what acts on it (all from the namelist)
    xl = xb + wb + .22 + .38

    def note(y, head, sub, y_to=None, x_to=None):
        ax.text(xl, y + .13, head, ha="left", va="center", color=INK, fontproperties=mm.font(15.0, "SemiBold"))
        ax.text(xl, y - .15, sub, ha="left", va="center", color=INK2, fontproperties=mm.font(13.8))
        ax.plot([xl - .1, (x_to or xb + wb + .22) + .06], [y, y if y_to is None else y_to], color=INK2, lw=.8)

    first = .5 * (zi[0] + zi[1])
    pbl_y = yb0 + 500 / zb * (yb1 - yb0)
    note(yb1 - .25, "Radiation", "whole column, every 12 minutes")
    note(yb1 - 1.1, "Clouds and precipitation", "water, ice, snow, rain, graupel; every step")
    note(pbl_y - .55, "Boundary layer", "turbulent mixing near the ground; every step")
    note(yb0 + .28, "Surface layer", f"lowest level, {first:.1f} m above ground", y_to=yb0 + first / zb * (yb1 - yb0) + .02)
    note(.5 * (yc0 + yc1), "Land surface", "4 soil layers, snow and plants; every step")
    ax.text(xl, 1.75, "Time step", ha="left", va="center", color=INK, fontproperties=mm.font(15.0, "SemiBold"))
    ax.text(xl, 1.47, "5 s on the 1 km grid, 1.7 s on the 333 m grid", ha="left", va="center", color=INK2,
            fontproperties=mm.font(13.8))
    # where the column stands: the terrain block with the column's true footprint
    terr = OB.wide_terrain()
    timg, tdpx, tcam = land_render(terr, dict(look_az=40.0, dist=110.0, pitch=13.3, ve=2.0, floor_m=1550.0))
    tim = OB.downsample(timg, tcam["ss"])
    tw = 4.6
    th = tw * tim.shape[0] / tim.shape[1]
    tx0, ty0 = .1, .12
    ax.imshow(tim, extent=(tx0, tx0 + tw, ty0, ty0 + th), interpolation="lanczos", zorder=1, aspect="auto")
    kpx = tw / tim.shape[1] / tcam["ss"]

    def tscr(zm):
        u, v, _ = OB.to_screen(tcam, PLAZA[0], PLAZA[1], zm / 1e3 * tcam["ve"])
        return tx0 + u[0] * kpx, ty0 + th - v[0] * kpx

    g0, g1 = tscr(col.hgt[0]), tscr(col.hgt[0] + 3000.0)
    ax.plot([g0[0], g1[0]], [g0[1], g1[1]], color=INK, lw=1.6, zorder=6, solid_capstyle="butt")
    ax.plot([g0[0]], [g0[1]], marker="o", ms=4.5, color=INK, mec="white", mew=.8, zorder=7)
    ax.plot([g1[0], xa + wa / 2], [g1[1], ya0 - .08], color=INK2, lw=.8, ls=(0, (4, 3)), zorder=6)
    ax.text(g0[0] + .12, g0[1] - .02, "Plaza", ha="left", va="center", color=INK, zorder=8,
            fontproperties=mm.font(13.8, "SemiBold"), path_effects=mm.halo(3.0))
    ax.text(xa + wa / 2, ya1 + .2, "top: 50 hPa", ha="center", va="bottom", color=INK2, fontproperties=mm.font(13.8))
    ax.text(xb + wb / 2, yb1 + .2, "lowest 1 km", ha="center", va="bottom", color=INK2, fontproperties=mm.font(13.8))
    ax.text(xb + wb + .3, sy[4] + .12, "hatched: temperature not saved", ha="left", va="center", color=INK2, fontproperties=mm.font(12.6))
    qa = save(fig, f"t4_column{'_nws' if kind == 'nws' else ''}", rnd, strict)
    return dict(qa=qa, levels_below_1km=nb - 1, top_m_agl=round(float(top)), first_level_m=round(float(first), 2),
                temp_f=[round(float(tf.min()), 1), round(float(tf.max()), 1)], soil_f=[round(v, 1) for v in soil_f],
                rebuild_check=col.check, plaza_terrain_m=round(float(col.hgt[0])))


# ---------------------------------------------------------------------------------------------- T5
def cell_terrain(name, grid, hgt, region, dx):
    """A model's own terrain as flat-topped cells on a fine grid (nearest cell, no smoothing)."""
    rx0, rx1, ry0, ry1 = region
    xs = np.arange(rx0 - 2 * dx + dx / 2, rx1 + 2 * dx, dx)
    ys = np.arange(ry1 + 2 * dx - dx / 2, ry0 - 2 * dx, -dx)
    XX, YY = np.meshgrid(xs, ys)
    fi, fj = grid.frac(XX, YY)
    ny, nx = grid.shape
    assert fi.min() > -.5 - 3 * dx / grid.dx and fi.max() < ny - .5 + 3 * dx / grid.dx, (name, fi.min(), fi.max(), ny)
    assert fj.min() > -.5 - 3 * dx / grid.dx and fj.max() < nx - .5 + 3 * dx / grid.dx, (name, fj.min(), fj.max(), nx)
    ii, jj = np.clip(np.rint(fi).astype(int), 0, ny - 1), np.clip(np.rint(fj).astype(int), 0, nx - 1)
    z = np.asarray(hgt, float)[ii, jj]
    terr = OB.Terrain(name, z, xs, ys, dx)
    terr.w = np.ones_like(terr.w)                         # crisp cell faces everywhere
    edge = (np.abs(np.diff(ii, axis=0, prepend=ii[:1])) + np.abs(np.diff(jj, axis=1, prepend=jj[:, :1]))) > 0
    gy, gx = np.gradient(np.asarray(hgt, float), grid.dx * 1e3)
    gy = gy * grid.sy
    a, h = np.radians(M.SUN_AZ), np.radians(M.SUN_ALT)
    zf = 2.0
    nn = np.sqrt((gx * zf) ** 2 + (gy * zf) ** 2 + 1)
    lam = np.clip((gx * zf * np.sin(a) * np.cos(h) * -1 + gy * zf * np.cos(a) * np.cos(h) * -1 + np.sin(h)) / nn, 0, 1)
    shade = np.clip(.5 + .5 * lam / np.sin(h), .45, 1.05)[ii, jj]
    rgb = np.clip(np.array(to_rgb(M.LAND_HI))[None, None, :] * shade[..., None], 0, 1)
    return terr, rgb, edge.astype(float)


def grid_region(grid):
    ny, nx = grid.shape
    return (grid.x0 - grid.dx / 2, grid.x0 + (nx - .5) * grid.dx, grid.y0 - grid.dx / 2, grid.y0 + (ny - .5) * grid.dx)


def t5(hr, rnd, strict):
    st1 = np.load(RUN / "t1-bref_d01_static.npz")
    st2 = np.load(RUN / "t1-bref_d02_static.npz")
    r1, r2 = grid_region(M.G1), grid_region(M.G2)
    pad = 4.0
    r0 = (r1[0] - pad, r1[1] + pad, r1[2] - pad, r1[3] + pad)
    view = dict(look_az=28.0, dist=600.0, pitch=24.0, ve=2.0, floor_m=1000.0, haze=.0)
    specs = [("HRRR 3 km", hr.grid, hr.hgt, r0, .25, .34), ("WOOF 1 km", M.G1, st1["HGT"], r1, .1, .22),
             ("WOOF 333 m", M.G2, st2["HGT"], r2, 1 / 30, .0)]
    blocks = []
    for name, grid, hgt, region, dx, line_op in specs:
        terr, rgb, edge = cell_terrain(name, grid, hgt, region, dx)
        img, dpx, cam = OB.render(terr, rgb, dict(view, region=region),
                                  layers=[(edge, INK, line_op)] if line_op else (), width=2400 if grid is not M.G2 else 1400)
        blocks.append(dict(name=name, img=img, dpx=dpx, cam=cam, region=region, grid=grid))
    # one scale: every block is resampled to the base block's pixels per km
    base = blocks[0]
    px_km = base["cam"]["f"] / view["dist"] / base["cam"]["ss"]
    lifts_km = [0.0, 78.0, 142.0]                          # screen lift of each block, in km of screen at the base scale
    mags = [1.0, 1.0, 1.0]
    placed = []
    for b, lift, mag in zip(blocks, lifts_km, mags):
        cam = b["cam"]
        k = px_km * mag / (cam["f"] / view["dist"])       # output px per source px
        rgba = np.dstack([np.clip(b["img"], 0, 1), (b["img"].min(axis=2) < .995).astype(np.float32)])
        im = Image.fromarray((rgba * 255).astype(np.uint8)).resize(
            (max(1, int(round(rgba.shape[1] * k))), max(1, int(round(rgba.shape[0] * k)))), Image.LANCZOS)
        rx0, rx1, ry0, ry1 = b["region"]
        xc, yc = (rx0 + rx1) / 2, (ry0 + ry1) / 2
        u, v, _ = OB.to_screen(cam, xc, yc, cam["zf"])
        ub, vb, _ = OB.to_screen(base["cam"], xc, yc, base["cam"]["zf"])
        ox = ub[0] / base["cam"]["ss"] - u[0] * k
        oy = vb[0] / base["cam"]["ss"] - v[0] * k - lift * px_km
        placed.append(dict(b, im=np.asarray(im), k=k, ox=ox, oy=oy))

    def scr(p, x, y, zkm):
        u, v, _ = OB.to_screen(p["cam"], x, y, zkm)
        return u[0] * p["k"] + p["ox"], v[0] * p["k"] + p["oy"]

    top = min(p["oy"] for p in placed)
    bot = max(p["oy"] + p["im"].shape[0] for p in placed)
    Wp = 2400
    shift = -top + 20
    Hp = int(bot - top + 40)
    bh = .62 + .3
    H = bh + .1 + Hp / DPI
    fig = plt.figure(figsize=(W_IN, H), dpi=DPI)
    band(fig, H, "Three grids, each feeding the next", ["each model's own terrain, as its grid cells see it · one-way: "
                                                        "nothing is passed back down · heights ×2"], None, None)
    ax = M.inch_axes(fig, 0, 0, W_IN, Hp / DPI)
    ax.set_xlim(0, Wp)
    ax.set_ylim(Hp, 0)
    blue = "#1d4e89"
    for n, p in enumerate(placed):
        h_, w_ = p["im"].shape[:2]
        p["oy"] += shift
        ax.imshow(p["im"], extent=(p["ox"], p["ox"] + w_, p["oy"] + h_, p["oy"]), interpolation="lanczos", zorder=3 + 4 * n)
    for n in (1, 2):                                      # footprint on the block below, and guides up to the lifted block
        lo, hi = placed[n - 1], placed[n]
        rx0, rx1, ry0, ry1 = hi["region"]
        ring = [(rx0, ry0), (rx1, ry0), (rx1, ry1), (rx0, ry1), (rx0, ry0)]
        pts = []
        for (xa, ya), (xb, yb) in zip(ring[:-1], ring[1:]):
            for t in np.linspace(0, 1, 60):
                x, y = xa + (xb - xa) * t, ya + (yb - ya) * t
                pts.append(scr(lo, x, y, OB.surface_z(lo["cam"], x, y)[0]))
        pts = np.array(pts)
        ax.plot(pts[:, 0], pts[:, 1], color=INK, lw=1.3, ls=(0, (5, 3)), zorder=4 + 4 * (n - 1))
        for x, y in ring[:-1]:
            a = scr(lo, x, y, OB.surface_z(lo["cam"], x, y)[0])
            b = scr(hi, x, y, hi["cam"]["zf"])
            ax.plot([a[0], b[0]], [a[1], b[1]], color=INK2, lw=.9, ls=(0, (2, 3)), zorder=5 + 4 * (n - 1))
    # one-way arrows: up from the coarser block to the finer block's edges
    for n, txt in ((1, "to the 1 km edges, every hour"), (2, "to the 333 m edges, every 5 s step")):
        lo, hi = placed[n - 1], placed[n]
        rx0, rx1, ry0, ry1 = hi["region"]
        for fx, fy in ((.25, 0.0), (.75, 0.0), (0.0, .3), (0.0, .75)):
            x, y = rx0 + fx * (rx1 - rx0), ry0 + fy * (ry1 - ry0)
            a = scr(lo, x, y, OB.surface_z(lo["cam"], x, y)[0])
            b = scr(hi, x, y, hi["cam"]["zf"])
            ax.add_patch(FancyArrowPatch((a[0], a[1] - 6), (b[0], b[1] + 8), arrowstyle="-|>", mutation_scale=22, lw=2.6,
                                         color=blue, zorder=40, shrinkA=0, shrinkB=0))
        x, y = rx0 + .75 * (rx1 - rx0), ry0
        a, b = scr(lo, x, y, OB.surface_z(lo["cam"], x, y)[0]), scr(hi, x, y, hi["cam"]["zf"])
        lab(ax, a[0] + (22 if n == 2 else -22), (a[1] + b[1]) / 2 + (4 if n == 2 else 150), txt, size=15.0, color=blue,
            weight="SemiBold", ha="left" if n == 2 else "right")
    names = [("HRRR 3 km", "the national model"),
             ("WOOF 1 km", f"{M.G1.shape[1]} × {M.G1.shape[0]} cells"),
             ("WOOF 333 m", f"{M.G2.shape[1]} × {M.G2.shape[0]} cells")]
    for p, (nm, sub) in zip(placed, names):
        rx0, rx1, ry0, ry1 = p["region"]
        u, v = scr(p, rx0, ry0, p["cam"]["zf"])
        x = max(12, min(u for u, _ in [scr(p, rx0, ry0, p["cam"]["zf"]), scr(p, rx0, ry1, p["cam"]["zf"])]) - 0)
        ytxt = scr(p, rx0, ry1, OB.surface_z(p["cam"], rx0, ry1)[0])[1] - 96
        if p is placed[0]:
            ytxt = scr(p, rx0, ry0, p["cam"]["zf"])[1] - 330
        lab(ax, 14, ytxt, nm, size=17.0, weight="SemiBold")
        lab(ax, 14, ytxt + 54, sub, size=13.8, color=INK2)
        _ = (u, v, x)
    # scale bar: along the base block's near west-east edge
    cam = base["cam"]
    rx0, rx1, ry0, ry1 = base["region"]
    la0, ph0 = PM(rx0 * 1e3, ry0 * 1e3, inverse=True)
    la1, ph1 = PM((rx0 + 1) * 1e3, ry0 * 1e3, inverse=True)
    per = M.pdm.GEOD.inv(la0, ph0, la1, ph1)[2] / 1e3
    a = np.array(scr(placed[0], rx0 + 8, ry0, cam["zf"]))
    b = np.array(scr(placed[0], rx0 + 8 + 25 / per, ry0, cam["zf"]))
    nrm = np.array([-(b - a)[1], (b - a)[0]]) / np.hypot(*(b - a))
    nrm = nrm if nrm[1] > 0 else -nrm
    A, B = a + nrm * 16, b + nrm * 16
    ax.plot([A[0], B[0]], [A[1], B[1]], color=INK2, lw=1.8, solid_capstyle="butt", zorder=25)
    for P in (A, B):
        ax.plot([P[0], P[0] - nrm[0] * 6], [P[1], P[1] - nrm[1] * 6], color=INK2, lw=1.2, zorder=25)
    rot = -np.degrees(np.arctan2((b - a)[1], (b - a)[0]))
    mid = (A + B) / 2 + nrm * 22
    ax.text(mid[0], mid[1], "25 km", ha="center", va="center", rotation=rot, rotation_mode="anchor", color=INK2,
            fontproperties=mm.font(12.8), zorder=25)
    qa = save(fig, "t5_nest", rnd, strict)
    return dict(qa=qa, regions_km={b["name"]: [round(v, 2) for v in b["region"]] for b in blocks},
                px_per_km=round(float(px_km), 2), lifts_km=lifts_km, scale_bar_km_per_proj_km=round(per, 5))


# ---------------------------------------------------------------------------------------------- T6
def t6(vol, rnd, strict, p0, p1, stem, ztop=8000.0, ve=None, w_lim=None, marks=()):
    """Flat curtain of vertical velocity (diverging, centred at 0) with cloud (solid) and precipitation (dashed)."""
    sec = Section(vol, p0, p1)
    zbot = float(np.floor(sec.hgt.min() / 500) * 500)
    ve = ve or float(max(1, np.round(.42 * sec.L / ((ztop - zbot) / 1e3))))
    wmax = float(np.abs(sec.w[sec.z <= ztop]).max())
    w_lim = w_lim or float(max(.5, np.ceil(np.percentile(np.abs(sec.w[sec.z <= ztop]), 99.5) * 2) / 2))
    tex = texture(sec, zbot, ztop, ve, 2400 * .86 * 2 / sec.L, "w", w_lim=w_lim)
    wimg = W_IN * .86
    himg = wimg * tex.shape[0] / tex.shape[1]
    subs = [f"{vol.name}, {vol.when()} · thin lines: potential temperature every 2 K · heights ×{ve:g}",
            "solid outline: cloud · dashed outline: rain, snow or graupel above 0.1 g/kg"]
    bh = band_height(subs, True)
    H = bh + .25 + himg + .75
    fig = plt.figure(figsize=(W_IN, H), dpi=DPI)

    def key(kax, y):
        kax.text(0, y + .075, "sinking", ha="left", va="center", color=INK2, fontproperties=mm.font(13.8))
        div_key(kax, 1.15, y, 3.6, w_lim, "m/s")
        kax.text(1.15 + 3.6 + .3, y + .075, "rising, m/s", ha="left", va="center", color=INK2, fontproperties=mm.font(13.8))

    band(fig, H, "Rising and sinking air", subs, None, key)
    ax = fig.add_axes([.9 / W_IN, .75 / H, wimg / W_IN, himg / H])
    ax.imshow(tex, extent=(0, sec.L, zbot, ztop), aspect="auto", interpolation="lanczos")
    ax.set_xlim(0, sec.L)
    ax.set_ylim(zbot, ztop)
    ax.set_facecolor("none")
    for sp in ax.spines.values():
        sp.set_visible(False)
    ax.set_yticks(np.arange(np.ceil(zbot / 2000) * 2000, ztop + 1, 2000))
    ax.set_yticklabels([f"{z / 1e3:g} km" for z in ax.get_yticks()], fontproperties=mm.font(13.8), color=INK2)
    step = 10 if sec.L <= 80 else 25
    ax.set_xticks(np.arange(0, sec.L + 1e-6, step))
    ax.set_xticklabels([f"{x:g}" if x < ax.get_xticks()[-1] else f"{x:g} km" for x in ax.get_xticks()],
                       fontproperties=mm.font(13.8), color=INK2)
    ax.tick_params(length=4, color=INK2)
    for name, pt in marks:
        s = float(np.dot(np.asarray(pt) - sec.p0, sec.d))
        if 0 < s < sec.L:
            z = float(np.interp(s, sec.s, sec.hgt))
            ax.plot([s], [z], marker="o", ms=6, color=INK, mec="white", mew=1, zorder=20, clip_on=False)
            lab(ax, s, z + (ztop - zbot) * .04, name, ha="center", va="bottom")
    qa = save(fig, stem, rnd, strict)
    return dict(qa=qa, w_limit_ms=w_lim, w_max_abs_ms=round(wmax, 2), line_km=round(sec.L, 1),
                cloud_max_gkg=round(float(sec.qc.max() * 1e3), 3), precip_max_gkg=round(float(sec.qp.max() * 1e3), 3))


def strongest_updraft(vol, near_xy_km, radius_km, zmax=10000.0):
    """Column of the strongest updraft within radius of a point; all x, y in the figure projection (km)."""
    ny, nx = vol.grid.shape
    jj, ii = np.mgrid[0:ny, 0:nx]
    gx, gy = vol.grid.x0 + ii * vol.grid.dx, vol.grid.y0 + vol.grid.sy * jj * vol.grid.dx
    lon, lat = vol.grid.proj(gx * 1e3, gy * 1e3, inverse=True)
    gx, gy = (c / 1e3 for c in PM(lon, lat))
    m = np.hypot(gx - near_xy_km[0], gy - near_xy_km[1]) <= radius_km
    wcol = np.where(vol.z <= zmax, vol.w, -np.inf).max(0)
    wcol = np.where(m, wcol, -np.inf)
    j, i = np.unravel_index(int(np.argmax(wcol)), wcol.shape)
    return (float(gx[j, i]), float(gy[j, i])), float(wcol[j, i])


# ---------------------------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--round", type=int, default=1)
    ap.add_argument("--only", default="")
    ap.add_argument("--strict", action="store_true")
    ap.add_argument("--fhour", type=int, default=14)
    ap.add_argument("--woof", default="", help="a full wrfout file: render the storm curtain (t6) from it and stop")
    ap.add_argument("--tz", default="MDT")
    a = ap.parse_args()
    if a.woof:
        vol = load_woof_wrfout(a.woof, tz=a.tz)
        (cx, cy), wmax = strongest_updraft(vol, PLAZA, 30.0)
        half = 20.0
        gr = grid_region(vol.grid) if vol.grid.proj is PM else None
        p0, p1 = np.array([cx - half, cy]), np.array([cx + half, cy])
        info = t6(vol, a.round, a.strict, p0, p1, f"t6_updraft_woof_{vol.valid:%Y%m%d_%H%M}", ztop=14000.0,
                  marks=[("Plaza", PLAZA)])
        print(json.dumps(dict(info, updraft_xy_km=[cx, cy], updraft_ms=wmax, grid_region=gr), default=str))
        return
    only = set(a.only.split(",")) if a.only else None
    hr = load_hrrr_native(a.fhour)
    f = OUT / "xsec_numbers.json"
    notes = json.loads(f.read_text()) if f.exists() else {}
    jobs = {
        "t1": lambda: dict(house=t1(hr, a.round, a.strict), nws=t1(hr, a.round, a.strict, "nws")),
        "t1pm": lambda: dict(house=t1(load_hrrr_native(4), a.round, a.strict, stem="t1_curtain_9pm"),
                             nws=t1(load_hrrr_native(4), a.round, a.strict, "nws", stem="t1_curtain_9pm")),
        "t2": lambda: dict(woof=t2(hr, a.round, a.strict), hrrr=t2(hr, a.round, a.strict, "hrrr")),
        "t3": lambda: dict(house=t3(hr, a.round, a.strict), nws=t3(hr, a.round, a.strict, "nws")),
        "t4": lambda: dict(house=t4(hr, a.round, a.strict), nws=t4(hr, a.round, a.strict, "nws")),
        "t5": lambda: t5(hr, a.round, a.strict),
        "t6": lambda: t6(load_hrrr_native(4), a.round, a.strict, *clip_line(PLAZA, (LAKE - PLAZA) / np.hypot(*(LAKE - PLAZA)),
                         (PLAZA[0] - 32, PLAZA[0] + 48, PLAZA[1] - 30, PLAZA[1] + 40), inset=0.0), "t6_updraft_hrrr",
                         marks=[("Plaza", PLAZA), ("Lake Peak", LAKE)]),
    }
    for k, fn in jobs.items():
        if only is None or k in only:
            notes[k] = fn()
            notes[k + "_round"] = a.round
    f.write_text(json.dumps(notes, indent=1, default=str))


if __name__ == "__main__":
    main()
