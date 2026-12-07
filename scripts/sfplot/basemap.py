"""Pre-cached static basemap layers (d01 & d02), fast field compositing, and cartographic furniture.

Cache lookup order (zero network calls):
1. Explicit ``cache_dir`` argument
2. ``SFPLOT_CACHE_DIR`` environment variable
3. ``santa_fe_woof/data/sfplot_cache`` (if already populated)
4. ``santa_fe_woof/scripts/sfplot/_cache`` (default built location inside owned package dir)

Each domain stores:
- ``{domain}_land_rgba.npy``  uint8 (ny, nx, 4) pre-shaded warm pale hillshade (loads in ~5 ms)
- ``{domain}_shade_u16.npy``  uint16 (ny, nx) exact hillshade * 65535 for relief modulation
- ``{domain}_meta.json``      projection, frame extents, map factor, places, city outline,
                              verified station coords, and offline Natural Earth 10m rivers
Total size for both d01 (1 km) and d02 (333 m) is ~29 MB (< 50 MB target).
"""
from __future__ import annotations

import json
import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Sequence

import numpy as np
from matplotlib.patches import PathPatch, Polygon
from matplotlib.path import Path as MPath
from matplotlib.text import Text
from matplotlib.transforms import Bbox
from pyproj import Geod, Proj
from scipy.ndimage import gaussian_filter, map_coordinates, uniform_filter

from .style import (
    ALPHA,
    INK,
    INK2,
    LAND_HI,
    LAND_LO,
    LAND_RAMP,
    PKG_DIR,
    RIVER,
    ROOT,
    SUN_ALT,
    SUN_AZ,
    Scale,
    as_on_map,
    font,
    halo,
    inch_axes,
    minus,
)

GEOD = Geod(ellps="WGS84")
R_WRF = 6370000.0
RELIEF_EXAG = 1.6
LOW_RELIEF = (12.0, 60.0)
RAW = ROOT / "data" / "raw"

OFFSETS = (
    (9, 0, "left", "center"),
    (-9, 0, "right", "center"),
    (0, 10, "center", "bottom"),
    (0, -10, "center", "top"),
    (8, 8, "left", "bottom"),
    (-8, 8, "right", "bottom"),
    (8, -8, "left", "top"),
    (-8, -8, "right", "top"),
)

LABEL_SETS = {
    "hero": [
        "Santa Fe", "Santa Fe Baldy", "Lake Peak", "Ski Santa Fe", "Tesuque",
        "Eldorado", "La Cienega", "Pojoaque", "Glorieta", "Pecos",
    ],
    "hero_phone": [
        "Santa Fe", "Santa Fe Baldy", "Lake Peak", "Ski Santa Fe",
        "Tesuque", "Eldorado", "La Cienega",
    ],
    "panel": ["Santa Fe", "Santa Fe Baldy", "Ski Santa Fe", "Eldorado"],
    "panel_small": ["Santa Fe", "Santa Fe Baldy"],
    "d01": [
        "Santa Fe", "Santa Fe Baldy", "Truchas Peak", "Redondo Peak",
        "Los Alamos", "Española", "Las Vegas", "Pecos", "Eldorado", "Cuba",
    ],
    "d01_panel": ["Santa Fe", "Santa Fe Baldy", "Los Alamos", "Las Vegas"],
}

D02_TIGER_TOWNS = {
    "Tesuque": "Tesuque",
    "Pojoaque": "Pojoaque",
    "La Cienega": "La Cienega",
    "Eldorado at Santa Fe": "Eldorado",
    "Glorieta": "Glorieta",
    "Pecos": "Pecos",
    "Lamy": "Lamy",
    "Agua Fria": "Agua Fria",
    "Nambe": "Nambe",
}

D01_TIGER_TOWNS = {
    "Santa Fe": "Santa Fe",
    "Española": "Española",
    "Los Alamos": "Los Alamos",
    "Las Vegas": "Las Vegas",
    "Pecos": "Pecos",
    "Cuba": "Cuba",
    "Jemez Springs": "Jemez Springs",
    "Eldorado at Santa Fe": "Eldorado",
    "Chimayo": "Chimayó",
    "Abiquiu": "Abiquiu",
    "Mora": "Mora",
    "Bernalillo": "Bernalillo",
}

_MEM_BASEMAPS: dict[tuple[str, str], "Basemap"] = {}


def default_cache_dir(cache_dir: Path | str | None = None, for_write: bool = False) -> Path:
    """Resolve basemap cache directory."""
    if cache_dir is not None:
        return Path(cache_dir)
    env = os.environ.get("SFPLOT_CACHE_DIR")
    if env:
        return Path(env)
    data_cache = ROOT / "data" / "sfplot_cache"
    pkg_cache = PKG_DIR / "_cache"
    if not for_write and data_cache.is_dir() and any(data_cache.glob("*_meta.json")):
        return data_cache
    if for_write and data_cache.is_dir():
        return data_cache
    return pkg_cache


# --------------------------------------------------------------------------- Grid & hillshade math
class Grid:
    """Regular grid in its own map projection, fitted from cell-centre lat/lon."""

    def __init__(self, name: str, lat: np.ndarray, lon: np.ndarray, proj: Proj, dx_km: float):
        self.name = name
        self.proj = proj
        self.dx = float(dx_km)
        x, y = proj(np.asarray(lon, float), np.asarray(lat, float))
        x, y = x / 1e3, y / 1e3
        ddx, ddy = np.diff(x, axis=1), np.diff(y, axis=0)
        assert abs(ddx.mean() - dx_km) < 2e-3 * dx_km and ddx.std() < 5e-3 * dx_km, (name, ddx.mean(), ddx.std())
        assert abs(abs(ddy.mean()) - dx_km) < 2e-3 * dx_km and ddy.std() < 5e-3 * dx_km, (name, ddy.mean())
        self.sy = float(np.sign(ddy.mean()))
        ii, jj = np.mgrid[0 : x.shape[0], 0 : x.shape[1]]
        self.x0 = float((x - jj * dx_km).mean())
        self.y0 = float((y - self.sy * ii * dx_km).mean())
        self.fit_err_m = float(
            max(
                np.abs(x - self.x0 - jj * dx_km).max(),
                np.abs(y - self.y0 - self.sy * ii * dx_km).max(),
            )
            * 1e3
        )
        assert self.fit_err_m < 5.0, (name, self.fit_err_m)
        self.shape = x.shape

    @classmethod
    def from_meta(cls, name: str, meta: dict, proj: Proj) -> "Grid":
        obj = cls.__new__(cls)
        obj.name = name
        obj.proj = proj
        obj.dx = float(meta["dx"])
        obj.sy = float(meta["sy"])
        obj.x0 = float(meta["x0"])
        obj.y0 = float(meta["y0"])
        obj.fit_err_m = float(meta.get("fit_err_m", 0.0))
        obj.shape = (int(meta["ny"]), int(meta["nx"]))
        return obj

    def frac(self, X: np.ndarray, Y: np.ndarray, target_proj: Proj | None = None):
        if target_proj is None or target_proj.srs == self.proj.srs:
            gx, gy = X, Y
        else:
            lon, lat = target_proj(X * 1e3, Y * 1e3, inverse=True)
            gx, gy = self.proj(lon, lat)
            gx, gy = gx / 1e3, gy / 1e3
        return (gy - self.y0) / (self.sy * self.dx), (gx - self.x0) / self.dx

    def sample(
        self,
        field_arr: np.ndarray,
        X: np.ndarray,
        Y: np.ndarray,
        how: str = "bilinear",
        target_proj: Proj | None = None,
    ) -> np.ndarray:
        fi, fj = self.frac(X, Y, target_proj=target_proj)
        ny, nx = self.shape
        assert (
            fi.min() > -0.5 - 1e-6
            and fj.min() > -0.5 - 1e-6
            and fi.max() < ny - 0.5 + 1e-6
            and fj.max() < nx - 0.5 + 1e-6
        ), (self.name, "grid must cover the frame")
        arr = np.asarray(field_arr, dtype=np.float64)
        if how == "nearest":
            ri = np.clip(np.rint(fi).astype(np.intp), 0, ny - 1)
            rj = np.clip(np.rint(fj).astype(np.intp), 0, nx - 1)
            return arr[ri, rj]
        return map_coordinates(arr, [fi, fj], order=1, mode="nearest")


def compute_hillshade(z: np.ndarray, dx_m: float, az: float = SUN_AZ, alt: float = SUN_ALT, zf: float = RELIEF_EXAG) -> np.ndarray:
    """Exact Lambertian hillshade matching ``scripts/plot_domain.hillshade``."""
    gy, gx = np.gradient(z * zf, dx_m)
    slope = np.arctan(np.hypot(gx, gy))
    aspect = np.arctan2(-gx, gy)
    a, h = np.deg2rad(az), np.deg2rad(alt)
    s = np.sin(h) * np.cos(slope) + np.cos(h) * np.sin(slope) * np.cos(a - aspect)
    return np.clip(s, 0.0, 1.0)


def _shade_to_land_rgba(shade: np.ndarray) -> np.ndarray:
    t = np.clip((shade - 0.15) / (0.95 - 0.15), 0.0, 1.0)
    rgb = 0.85 * LAND_RAMP(t)[..., :3] + 0.15
    rgba = np.empty((*shade.shape, 4), dtype=np.uint8)
    rgba[..., :3] = np.clip(np.rint(rgb * 255.0), 0, 255).astype(np.uint8)
    rgba[..., 3] = 255
    return rgba


# --------------------------------------------------------------------------- Basemap container
@dataclass
class Basemap:
    """Loaded static basemap with precomputed warm pale hillshade and vector metadata."""

    domain: str
    proj: Proj
    x0: float
    x1: float
    y0: float
    y1: float
    dem_xs0: float
    dem_ys0: float
    dem_dx: float
    sun_alt: float
    map_factor: float
    map_factor_range: tuple[float, float]
    north_angle_deg: float
    land_rgba: np.ndarray        # uint8 (ny, nx, 4), top row first
    shade_u16: np.ndarray        # uint16 (ny, nx), top row first
    places: dict                 # name -> {xy: [x, y], kind, src, ...}
    stations: dict               # id -> {name, kind, xy: [x, y], lon, lat, elev_m}
    rivers: dict                 # name -> list[list[[x, y], ...]]
    city_path: MPath | None = None
    grid: Grid | None = None
    _panel_cache: dict = field(default_factory=dict, repr=False)

    @property
    def fw(self) -> float:
        return self.x1 - self.x0

    @property
    def fh(self) -> float:
        return self.y1 - self.y0

    @property
    def extent(self) -> tuple[float, float, float, float]:
        return (self.x0, self.x1, self.y0, self.y1)

    @property
    def dem_extent(self) -> tuple[float, float, float, float]:
        ny, nx = self.shade_u16.shape
        h = self.dem_dx * 0.5
        return (
            self.dem_xs0 - h,
            self.dem_xs0 + (nx - 1) * self.dem_dx + h,
            self.dem_ys0 - (ny - 1) * self.dem_dx - h,
            self.dem_ys0 + h,
        )

    def xy(self, lon, lat):
        x, y = self.proj(lon, lat)
        if np.ndim(lon) == 0:
            return float(x) / 1e3, float(y) / 1e3
        return np.asarray(x, float) / 1e3, np.asarray(y, float) / 1e3

    def pixel_xy(self, nx: int, ny: int) -> tuple[np.ndarray, np.ndarray]:
        xs = self.x0 + (np.arange(nx) + 0.5) / nx * self.fw
        ys = self.y1 - (np.arange(ny) + 0.5) / ny * self.fh
        return np.meshgrid(xs, ys)

    def panel_base(self, nx: int, ny: int) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        """Return cached ``(X, Y, base_rgb_f32, shade_f32)`` at panel pixel resolution."""
        key = (int(nx), int(ny))
        hit = self._panel_cache.get(key)
        if hit is not None:
            return hit
        X, Y = self.pixel_xy(nx, ny)
        ri = (self.dem_ys0 - Y) / self.dem_dx
        rj = (X - self.dem_xs0) / self.dem_dx
        # Exact shade bilinear sampling matches make_stills.base_rgb() within <1e-4
        s_raw = map_coordinates(self.shade_u16.astype(np.float32), [ri, rj], order=1, mode="nearest")
        shade = s_raw * np.float32(1.0 / 65535.0)
        t = np.clip((shade - np.float32(0.15)) / np.float32(0.80), np.float32(0.0), np.float32(1.0))
        lo_rgb = np.array(LAND_RAMP(0.0)[:3], dtype=np.float32)
        hi_rgb = np.array(LAND_RAMP(1.0)[:3], dtype=np.float32)
        # LAND_RAMP is a 2-stop linear ramp between LAND_LO and LAND_HI: direct lerp is 10x faster than Colormap.__call__!
        base = np.float32(0.85) * (lo_rgb + t[..., None] * (hi_rgb - lo_rgb)) + np.float32(0.15)
        res = (X, Y, base, shade)
        if len(self._panel_cache) > 12:
            self._panel_cache.clear()
        self._panel_cache[key] = res
        return res

    def compose(
        self,
        field_rgb: np.ndarray,
        nx: int,
        ny: int,
        alpha: float = ALPHA,
        relief: float = 0.0,
        valid_mask: np.ndarray | None = None,
    ) -> np.ndarray:
        """Composite ``field_rgb`` over warm pale hillshade at ``alpha``, with optional ``relief`` shading."""
        _, _, base, shade = self.panel_base(nx, ny)
        frgb = np.asarray(field_rgb, dtype=np.float32)
        a = np.float32(alpha)
        if valid_mask is None:
            out = a * frgb + (np.float32(1.0) - a) * base
        else:
            am = np.where(valid_mask, a, np.float32(0.0))[..., None]
            out = am * frgb + (np.float32(1.0) - am) * base
        if relief:
            inv_sin = np.float32(1.0 / np.sin(np.radians(self.sun_alt)))
            f = np.clip(shade * inv_sin, np.float32(0.0), np.float32(1.3))
            r = np.float32(relief)
            out = out * ((np.float32(1.0) - r) + r * f[..., None])
        return np.clip(out, np.float32(0.0), np.float32(1.0))

    def fine_field(self, field_arr: np.ndarray, grid: Grid | None = None, dx: float = 0.1):
        """Sample ``field_arr`` bilinearly on a ``dx`` km grid (top row first) for smooth isolines."""
        g = grid or self.grid
        assert g is not None, "grid must be provided"
        xs = np.arange(self.x0 + dx / 2.0, self.x1, dx)
        ys = np.arange(self.y1 - dx / 2.0, self.y0, -dx)
        X, Y = np.meshgrid(xs, ys)
        return g.sample(field_arr, X, Y, "bilinear", target_proj=self.proj), xs, ys


# --------------------------------------------------------------------------- offline layer extractors
def _nom(fname: str, kind: str, filter_substr: str | None = None) -> tuple[float, float, str]:
    p = RAW / "nominatim" / f"{fname}.json"
    hits = [h for h in json.loads(p.read_text(encoding="utf-8")) if h.get("type") == kind]
    if filter_substr:
        hits = [h for h in hits if filter_substr in h.get("display_name", "")]
    assert hits, (fname, kind)
    return float(hits[0]["lon"]), float(hits[0]["lat"]), hits[0]["display_name"]


def _snap_peak(z: np.ndarray, xs: np.ndarray, ys: np.ndarray, x: float, y: float, r_km: float) -> tuple[float, float, float]:
    near = (np.abs(xs[None, :] - x) < r_km) & (np.abs(ys[:, None] - y) < r_km)
    i, j = np.unravel_index(np.argmax(np.where(near, z, -1.0)), z.shape)
    return float(xs[j]), float(ys[i]), float(z[i, j])


def _extract_rivers_offline(proj: Proj, x0: float, x1: float, y0: float, y1: float) -> dict:
    """Read Natural Earth 10m rivers strictly from local cartopy cache (never downloads)."""
    shp_path = Path.home() / ".local/share/cartopy/shapefiles/natural_earth/physical/ne_10m_rivers_lake_centerlines.shp"
    if not shp_path.is_file():
        return {}
    import shapefile

    pad_km = 25.0
    out: dict[str, list] = {}
    reader = shapefile.Reader(str(shp_path))
    field_names = [f[0] for f in reader.fields[1:]]
    name_idx = field_names.index("name") if "name" in field_names else 0
    for sr in reader.iterShapeRecords():
        name = sr.record[name_idx]
        if not name:
            continue
        pts = np.asarray(sr.shape.points, dtype=np.float64)
        if pts.size == 0:
            continue
        # Quick lon/lat bounding box reject around NM
        if pts[:, 0].max() < -108.5 or pts[:, 0].min() > -103.5 or pts[:, 1].max() < 34.0 or pts[:, 1].min() > 37.8:
            continue
        parts = list(sr.shape.parts) + [len(pts)]
        for a, b in zip(parts[:-1], parts[1:]):
            seg = pts[a:b]
            rx, ry = proj(seg[:, 0], seg[:, 1])
            rx, ry = rx / 1e3, ry / 1e3
            if rx.max() < x0 - pad_km or rx.min() > x1 + pad_km or ry.max() < y0 - pad_km or ry.min() > y1 + pad_km:
                continue
            out.setdefault(str(name), []).append(np.round(np.c_[rx, ry], 3).tolist())
    return out


def _extract_stations_offline(proj: Proj, x0: float, x1: float, y0: float, y1: float) -> dict:
    """Load verified station coords from repo JSON files inside frame."""
    out = {}
    smeta = ROOT / "figures" / "nest_stills" / "postproc" / "obs" / "station_meta.json"
    if smeta.is_file():
        for sid, d in json.loads(smeta.read_text(encoding="utf-8")).items():
            lon, lat = float(d["longitude"]), float(d["latitude"])
            x, y = proj(lon, lat)
            x, y = float(x) / 1e3, float(y) / 1e3
            if x0 <= x <= x1 and y0 <= y <= y1:
                out[sid] = {
                    "name": d.get("name", sid),
                    "kind": "ASOS" if "ASOS" in d.get("src", "") else "RAWS",
                    "xy": [round(x, 4), round(y, 4)],
                    "lon": lon,
                    "lat": lat,
                    "elev_m": float(d.get("elevation", np.nan)),
                    "src": d.get("src", ""),
                }
    sntl = ROOT / "docs" / "nm_sntl.json"
    if sntl.is_file():
        for s in json.loads(sntl.read_text(encoding="utf-8")):
            if not str(s.get("endDate", "")).startswith("2100"):
                continue
            sid = s["stationTriplet"].split(":")[0]
            lon, lat = float(s["longitude"]), float(s["latitude"])
            x, y = proj(lon, lat)
            x, y = float(x) / 1e3, float(y) / 1e3
            if x0 <= x <= x1 and y0 <= y <= y1:
                elev_ft = s.get("elevation")
                out[sid] = {
                    "name": s.get("name", sid),
                    "kind": "SNOTEL",
                    "xy": [round(x, 4), round(y, 4)],
                    "lon": lon,
                    "lat": lat,
                    "elev_m": round(float(elev_ft) * 0.3048, 1) if elev_ft is not None else None,
                    "src": "NRCS AWDB nm_sntl.json",
                }
    asos = ROOT / "docs" / "nm_asos.json"
    if asos.is_file():
        raw = json.loads(asos.read_text(encoding="utf-8"))
        feats = raw.get("features", []) if isinstance(raw, dict) else raw
        for item in feats:
            if isinstance(item, dict) and "properties" in item and "geometry" in item:
                props = item["properties"]
                coords = item["geometry"]["coordinates"]
                sid = str(props.get("sid") or props.get("id") or "")
                lon, lat = float(coords[0]), float(coords[1])
                elev = props.get("elevation")
                name = props.get("sname", sid)
            elif isinstance(item, dict) and "lon" in item and "lat" in item:
                sid = str(item.get("id") or item.get("stid") or "")
                lon, lat = float(item["lon"]), float(item["lat"])
                elev = item.get("elevation")
                name = item.get("name", sid)
            else:
                continue
            if not sid or sid in out:
                continue
            x, y = proj(lon, lat)
            x, y = float(x) / 1e3, float(y) / 1e3
            if x0 <= x <= x1 and y0 <= y <= y1:
                out[sid] = {
                    "name": name,
                    "kind": "ASOS",
                    "xy": [round(x, 4), round(y, 4)],
                    "lon": lon,
                    "lat": lat,
                    "elev_m": float(elev) if elev is not None else None,
                    "src": "IEM nm_asos.json",
                }
    return out


def _map_factor_and_north(proj: Proj, x0: float, x1: float, y0: float, y1: float):
    xc, yc = (x0 + x1) / 2.0, (y0 + y1) / 2.0
    mfs = []
    for x, y in ((0.0, 0.0), (x0, y0), (x1, y0), (x0, y1), (x1, y1), (xc, yc)):
        a = proj((x - 0.5) * 1e3, y * 1e3, inverse=True)
        b = proj((x + 0.5) * 1e3, y * 1e3, inverse=True)
        mfs.append(1.0 / (GEOD.inv(a[0], a[1], b[0], b[1])[2] / 1e3))
    lon, lat = proj(xc * 1e3, yc * 1e3, inverse=True)
    nx, ny = np.array(proj(lon, lat + 0.05)) / 1e3
    north_deg = float(np.degrees(np.arctan2(nx - xc, ny - yc)))
    return float(mfs[-1]), [float(min(mfs)), float(max(mfs))], north_deg


# --------------------------------------------------------------------------- cache builders
def build_d02_cache(cache_dir: Path | str | None = None, overwrite: bool = False) -> Path:
    """Precompute and save static basemap cache for the 333 m Santa Fe nest (``d02``)."""
    import shapefile

    cdir = default_cache_dir(cache_dir, for_write=True)
    cdir.mkdir(parents=True, exist_ok=True)
    meta_f = cdir / "d02_meta.json"
    rgba_f = cdir / "d02_land_rgba.npy"
    sh_f = cdir / "d02_shade_u16.npy"
    if not overwrite and meta_f.is_file() and rgba_f.is_file() and sh_f.is_file():
        return cdir

    cfg = tomllib.loads((ROOT / "pilot" / "nest_b" / "sf_nest_b.toml").read_text(encoding="utf-8"))
    p = cfg["projection"]
    srs = (
        f"+proj=lcc +lat_1={p['truelat1']} +lat_2={p['truelat2']} "
        f"+lat_0={p['ref_lat']} +lon_0={p['stand_lon']} +R={R_WRF} +units=m +no_defs"
    )
    proj = Proj(srs)
    doms = {d["grid_id"]: d for d in cfg["domain"]}
    dx_km = (doms[2]["dx"] if "dx" in doms[2] else doms[1]["dx"] / doms[2]["parent_grid_ratio"]) / 1e3

    d2 = np.load(ROOT / "pilot" / "nest_b" / "nest_b_d02_sfc.npz")
    g2 = Grid("WOOF 333 m", d2["XLAT"][0], d2["XLONG"][0], proj, dx_km)
    x0, x1 = g2.x0 - g2.dx / 2.0, g2.x0 + (g2.shape[1] - 0.5) * g2.dx
    y0, y1 = g2.y0 - g2.dx / 2.0, g2.y0 + (g2.shape[0] - 0.5) * g2.dx

    dem_dx = 0.03
    xs = np.arange(x0 - 0.3 + dem_dx / 2.0, x1 + 0.3, dem_dx)
    ys = np.arange(y1 + 0.3 - dem_dx / 2.0, y0 - 0.3, -dem_dx)
    z = np.load(ROOT / "data" / "nest_stills" / "dem30_model_proj.npz")["z"].astype(np.float64)
    assert z.shape == (len(ys), len(xs)), (z.shape, (len(ys), len(xs)))

    # Exact adaptive hillshade from scripts/nest_stills/make_stills.py
    crisp = compute_hillshade(z, dem_dx * 1e3, az=SUN_AZ, alt=SUN_ALT, zf=RELIEF_EXAG)
    soft = compute_hillshade(gaussian_filter(z, 3.0), dem_dx * 1e3, az=SUN_AZ, alt=SUN_ALT, zf=RELIEF_EXAG)
    rel = np.sqrt(np.clip(uniform_filter(z ** 2, 33) - uniform_filter(z, 33) ** 2, 0.0, None))
    w = np.clip((rel - LOW_RELIEF[0]) / (LOW_RELIEF[1] - LOW_RELIEF[0]), 0.0, 1.0)
    w = gaussian_filter(w, 8.0)
    shade = np.clip(soft + w * (crisp - soft), 0.0, 1.0)

    shade_u16 = np.rint(shade * 65535.0).astype(np.uint16)
    land_rgba = _shade_to_land_rgba(shade)

    # Places + Santa Fe city boundary (TIGER 2024 + OSM Nominatim)
    places = {}
    lo, la, dn = _nom("Santa_Fe_Plaza", "park")
    px, py = proj(lo, la)
    places["Santa Fe"] = {"xy": [float(px) / 1e3, float(py) / 1e3], "kind": "city", "src": "OSM The Santa Fe Plaza"}
    city_poly = None
    r = shapefile.Reader(str(RAW / "tiger" / "tl_2024_35_place.shp"))
    for sr in r.iterShapeRecords():
        rec = sr.record.as_dict()
        if rec["NAME"] in D02_TIGER_TOWNS and D02_TIGER_TOWNS[rec["NAME"]] not in places:
            tx, ty = proj(float(rec["INTPTLON"]), float(rec["INTPTLAT"]))
            places[D02_TIGER_TOWNS[rec["NAME"]]] = {
                "xy": [float(tx) / 1e3, float(ty) / 1e3],
                "kind": "town",
                "src": f"TIGER 2024 {rec['NAME']} interior point",
            }
        if rec["NAME"] == "Santa Fe" and rec["CLASSFP"].startswith("C"):
            pts = np.asarray(sr.shape.points, float)
            cx, cy = proj(pts[:, 0], pts[:, 1])
            cx, cy = cx / 1e3, cy / 1e3
            parts = list(sr.shape.parts) + [len(pts)]
            verts, codes = [], []
            for a, b in zip(parts[:-1], parts[1:]):
                verts.extend(np.round(np.c_[cx[a:b], cy[a:b]], 4).tolist())
                codes.extend([int(MPath.MOVETO)] + [int(MPath.LINETO)] * (b - a - 2) + [int(MPath.CLOSEPOLY)])
            city_poly = {"verts": verts, "codes": codes}
    lo, la, _ = _nom("Ski_Santa_Fe", "sports_centre")
    sx, sy = proj(lo, la)
    places["Ski Santa Fe"] = {
        "xy": [float(sx) / 1e3, float(sy) / 1e3],
        "kind": "ski",
        "src": "OSM Ski Santa Fe (sports centre, base area)",
    }
    for name, fname in (("Santa Fe Baldy", "Santa_Fe_Baldy"), ("Lake Peak", "Lake_Peak__New_Mexico")):
        lo, la, _ = _nom(fname, "peak")
        bx, by = proj(lo, la)
        px, py, pz = _snap_peak(z, xs, ys, float(bx) / 1e3, float(by) / 1e3, 0.15)
        places[name] = {
            "xy": [px, py],
            "kind": "peak",
            "elev_m": round(pz, 1),
            "src": f"OSM {name}, snapped to 30 m DEM high point",
        }

    mf, mf_range, north_deg = _map_factor_and_north(proj, x0, x1, y0, y1)
    stations = _extract_stations_offline(proj, x0, x1, y0, y1)
    rivers = _extract_rivers_offline(proj, x0, x1, y0, y1)

    meta = {
        "domain": "d02",
        "description": "WOOF 333 m Santa Fe nest (pilot/nest_b)",
        "srs": srs,
        "frame": {"x0": x0, "x1": x1, "y0": y0, "y1": y1},
        "grid": {
            "x0": g2.x0, "y0": g2.y0, "dx": g2.dx, "sy": g2.sy,
            "ny": g2.shape[0], "nx": g2.shape[1], "fit_err_m": g2.fit_err_m,
        },
        "dem": {"xs0": float(xs[0]), "ys0": float(ys[0]), "dx": dem_dx, "shape": list(z.shape)},
        "sun_az": SUN_AZ,
        "sun_alt": SUN_ALT,
        "relief_exag": RELIEF_EXAG,
        "map_factor": mf,
        "map_factor_range": mf_range,
        "north_angle_deg": north_deg,
        "places": places,
        "city_poly": city_poly,
        "stations": stations,
        "rivers": rivers,
    }
    np.save(sh_f, shade_u16)
    np.save(rgba_f, land_rgba)
    meta_f.write_text(json.dumps(meta, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return cdir


def build_d01_cache(cache_dir: Path | str | None = None, overwrite: bool = False) -> Path:
    """Precompute and save static basemap cache for the 1 km Santa Fe domain (``d01``)."""
    import shapefile

    cdir = default_cache_dir(cache_dir, for_write=True)
    cdir.mkdir(parents=True, exist_ok=True)
    meta_f = cdir / "d01_meta.json"
    rgba_f = cdir / "d01_land_rgba.npy"
    sh_f = cdir / "d01_shade_u16.npy"
    if not overwrite and meta_f.is_file() and rgba_f.is_file() and sh_f.is_file():
        return cdir

    lat0, lon0 = 35.85, -105.90
    srs = f"+proj=lcc +lat_1={lat0} +lat_2={lat0} +lat_0={lat0} +lon_0={lon0} +ellps=WGS84 +units=m +no_defs"
    proj = Proj(srs)
    x0 = float(proj(-107.00, lat0)[0] / 1e3)
    x1, y0, y1 = 75.0, -60.0, 60.0

    dem_dx = 0.1
    xs = np.arange(x0 + dem_dx / 2.0, x1, dem_dx)
    ys = np.arange(y1 - dem_dx / 2.0, y0, -dem_dx)
    dem_path = ROOT / "data" / "map_styles" / "dem_100m.npz"
    if dem_path.is_file():
        z = np.load(dem_path)["z"].astype(np.float64)
        assert z.shape == (len(ys), len(xs)), (z.shape, (len(ys), len(xs)))
    else:
        # Fallback to model HGT if dem_100m.npz missing
        d1 = np.load(ROOT / "pilot" / "nest_b" / "nest_b_d01_sfc.npz")
        z = d1["HGT"][0].astype(np.float64)[::-1]
        dem_dx = 1.0
        xs = np.linspace(x0, x1, z.shape[1])
        ys = np.linspace(y1, y0, z.shape[0])

    shade = compute_hillshade(z, dem_dx * 1e3, az=SUN_AZ, alt=SUN_ALT, zf=RELIEF_EXAG)
    shade_u16 = np.rint(shade * 65535.0).astype(np.uint16)
    land_rgba = _shade_to_land_rgba(shade)

    places = {}
    city_poly = None
    r = shapefile.Reader(str(RAW / "tiger" / "tl_2024_35_place.shp"))
    for sr in r.iterShapeRecords():
        rec = sr.record.as_dict()
        nm = rec["NAME"]
        if nm in D01_TIGER_TOWNS and D01_TIGER_TOWNS[nm] not in places:
            tx, ty = proj(float(rec["INTPTLON"]), float(rec["INTPTLAT"]))
            tx, ty = float(tx) / 1e3, float(ty) / 1e3
            if x0 < tx < x1 and y0 < ty < y1:
                places[D01_TIGER_TOWNS[nm]] = {
                    "xy": [tx, ty],
                    "kind": "city" if nm == "Santa Fe" else "town",
                    "src": f"TIGER 2024 {nm} interior point",
                }
        if nm == "Santa Fe" and rec["CLASSFP"].startswith("C"):
            pts = np.asarray(sr.shape.points, float)
            cx, cy = proj(pts[:, 0], pts[:, 1])
            cx, cy = cx / 1e3, cy / 1e3
            parts = list(sr.shape.parts) + [len(pts)]
            verts, codes = [], []
            for a, b in zip(parts[:-1], parts[1:]):
                verts.extend(np.round(np.c_[cx[a:b], cy[a:b]], 3).tolist())
                codes.extend([int(MPath.MOVETO)] + [int(MPath.LINETO)] * (b - a - 2) + [int(MPath.CLOSEPOLY)])
            city_poly = {"verts": verts, "codes": codes}

    for name, fname, filt in (
        ("Santa Fe Baldy", "Santa_Fe_Baldy", None),
        ("Truchas Peak", "Truchas_Peak", None),
        ("Redondo Peak", "Redondo_Peak__New_Mexico", "Sandoval"),
        ("Deception Peak", "Deception_Peak__New_Mexico", None),
    ):
        lo, la, _ = _nom(fname, "peak", filter_substr=filt)
        bx, by = proj(lo, la)
        px, py, pz = _snap_peak(z, xs, ys, float(bx) / 1e3, float(by) / 1e3, 0.4)
        places[name] = {
            "xy": [px, py],
            "kind": "peak",
            "elev_m": round(pz, 1),
            "src": f"OSM {name}, snapped to 100 m DEM high point",
        }

    # Optional model d01 grid fit from nest_b
    grid_meta = None
    d1_npz = ROOT / "pilot" / "nest_b" / "nest_b_d01_sfc.npz"
    if d1_npz.is_file():
        cfg = tomllib.loads((ROOT / "pilot" / "nest_b" / "sf_nest_b.toml").read_text(encoding="utf-8"))
        pp = cfg["projection"]
        pm_wrf = Proj(
            f"+proj=lcc +lat_1={pp['truelat1']} +lat_2={pp['truelat2']} "
            f"+lat_0={pp['ref_lat']} +lon_0={pp['stand_lon']} +R={R_WRF} +units=m +no_defs"
        )
        d1 = np.load(d1_npz)
        g1 = Grid("WOOF 1 km", d1["XLAT"][0], d1["XLONG"][0], pm_wrf, 1.0)
        grid_meta = {
            "srs": pm_wrf.srs,
            "x0": g1.x0, "y0": g1.y0, "dx": g1.dx, "sy": g1.sy,
            "ny": g1.shape[0], "nx": g1.shape[1], "fit_err_m": g1.fit_err_m,
        }

    mf, mf_range, north_deg = _map_factor_and_north(proj, x0, x1, y0, y1)
    stations = _extract_stations_offline(proj, x0, x1, y0, y1)
    rivers = _extract_rivers_offline(proj, x0, x1, y0, y1)

    meta = {
        "domain": "d01",
        "description": "WOOF 1 km Santa Fe regional domain",
        "srs": srs,
        "frame": {"x0": x0, "x1": x1, "y0": y0, "y1": y1},
        "grid": grid_meta,
        "dem": {"xs0": float(xs[0]), "ys0": float(ys[0]), "dx": dem_dx, "shape": list(z.shape)},
        "sun_az": SUN_AZ,
        "sun_alt": SUN_ALT,
        "relief_exag": RELIEF_EXAG,
        "map_factor": mf,
        "map_factor_range": mf_range,
        "north_angle_deg": north_deg,
        "places": places,
        "city_poly": city_poly,
        "stations": stations,
        "rivers": rivers,
    }
    np.save(sh_f, shade_u16)
    np.save(rgba_f, land_rgba)
    meta_f.write_text(json.dumps(meta, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return cdir


def build_all_caches(cache_dir: Path | str | None = None, overwrite: bool = False) -> dict:
    """Build both ``d01`` and ``d02`` caches and report total disk size (MB)."""
    c1 = build_d01_cache(cache_dir, overwrite=overwrite)
    c2 = build_d02_cache(cache_dir, overwrite=overwrite)
    files = sorted(c2.glob("d0*_*.*"))
    total_mb = sum(f.stat().st_size for f in files) / 1e6
    return {
        "cache_dir": str(c2),
        "files": {f.name: round(f.stat().st_size / 1e6, 2) for f in files},
        "total_mb": round(total_mb, 2),
    }


def load_basemap(
    domain: str = "d02",
    cache_dir: Path | str | None = None,
    auto_build: bool = True,
    use_mem_cache: bool = True,
    mmap: bool = False,
) -> Basemap:
    """Load precomputed static basemap for ``d01`` or ``d02`` (typically <15 ms from disk)."""
    cdir = default_cache_dir(cache_dir, for_write=False)
    key = (domain, str(cdir))
    if use_mem_cache and key in _MEM_BASEMAPS:
        return _MEM_BASEMAPS[key]
    meta_f = cdir / f"{domain}_meta.json"
    rgba_f = cdir / f"{domain}_land_rgba.npy"
    sh_f = cdir / f"{domain}_shade_u16.npy"
    if not (meta_f.is_file() and rgba_f.is_file() and sh_f.is_file()):
        if not auto_build:
            raise FileNotFoundError(f"Basemap cache missing for {domain} in {cdir}")
        if domain == "d02":
            cdir = build_d02_cache(cache_dir)
        elif domain == "d01":
            cdir = build_d01_cache(cache_dir)
        else:
            raise ValueError(f"Unknown domain {domain!r}; expected 'd01' or 'd02'")
        meta_f = cdir / f"{domain}_meta.json"
        rgba_f = cdir / f"{domain}_land_rgba.npy"
        sh_f = cdir / f"{domain}_shade_u16.npy"

    meta = json.loads(meta_f.read_text(encoding="utf-8"))
    proj = Proj(meta["srs"])
    mmode = "r" if mmap else None
    land_rgba = np.load(rgba_f, mmap_mode=mmode)
    shade_u16 = np.load(sh_f, mmap_mode=mmode)

    cp = meta.get("city_poly")
    city_path = MPath(np.asarray(cp["verts"], float), np.asarray(cp["codes"], np.uint8)) if cp else None
    gm = meta.get("grid")
    grid = None
    if gm:
        gproj = Proj(gm["srs"]) if "srs" in gm else proj
        grid = Grid.from_meta(f"WOOF {domain}", gm, gproj)

    fr = meta["frame"]
    dm = meta["dem"]
    bm = Basemap(
        domain=domain,
        proj=proj,
        x0=float(fr["x0"]),
        x1=float(fr["x1"]),
        y0=float(fr["y0"]),
        y1=float(fr["y1"]),
        dem_xs0=float(dm["xs0"]),
        dem_ys0=float(dm["ys0"]),
        dem_dx=float(dm["dx"]),
        sun_alt=float(meta.get("sun_alt", SUN_ALT)),
        map_factor=float(meta["map_factor"]),
        map_factor_range=(float(meta["map_factor_range"][0]), float(meta["map_factor_range"][1])),
        north_angle_deg=float(meta["north_angle_deg"]),
        land_rgba=land_rgba,
        shade_u16=shade_u16,
        places=meta["places"],
        stations=meta.get("stations", {}),
        rivers=meta.get("rivers", {}),
        city_path=city_path,
        grid=grid,
    )
    if use_mem_cache:
        _MEM_BASEMAPS[key] = bm
    return bm


# --------------------------------------------------------------------------- map axes & layers
def map_axes(fig, bm: Basemap, x0: float, y0: float, w: float):
    """Create equal-aspect map axes at ``(x0, y0, w)`` in inches matching ``bm`` aspect."""
    h = w * bm.fh / bm.fw
    ax = inch_axes(fig, x0, y0, w, h)
    ax.set_xlim(bm.x0, bm.x1)
    ax.set_ylim(bm.y0, bm.y1)
    ax.set_aspect("equal")
    return ax, h


def ax_pixels(fig, ax) -> tuple[int, int]:
    bb = ax.get_position()
    W, H = fig.get_size_inches() * fig.dpi
    return int(round(bb.width * W)), int(round(bb.height * H))


def show_rgb(ax, bm: Basemap, rgb: np.ndarray, zorder: int = 1, interpolation: str = "nearest"):
    """Draw pre-composited RGB/RGBA array onto ``ax`` without resetting equal aspect."""
    im = ax.imshow(
        rgb,
        extent=bm.extent,
        origin="upper",
        interpolation=interpolation,
        zorder=zorder,
        aspect=ax.get_aspect(),
    )
    ax.set_xlim(bm.x0, bm.x1)
    ax.set_ylim(bm.y0, bm.y1)
    return im


def draw_rivers(ax, bm: Basemap, color: str = RIVER, lw: float = 0.9, alpha: float = 0.72, zorder: int = 5):
    """Overlay cached Natural Earth 10m river centrelines."""
    for segs in bm.rivers.values():
        for seg in segs:
            arr = np.asarray(seg, float)
            ax.plot(arr[:, 0], arr[:, 1], color=color, lw=lw, alpha=alpha, zorder=zorder, solid_capstyle="round")


def draw_stations(
    ax,
    bm: Basemap,
    kinds: Sequence[str] | None = None,
    ids: Sequence[str] | None = None,
    label: bool = False,
    k: float = 1.0,
    color: str = INK,
):
    """Plot verified stations inside the domain."""
    keep_kinds = set(kinds) if kinds else None
    keep_ids = set(ids) if ids else None
    marker_map = {"ASOS": "s", "SNOTEL": "^", "RAWS": "D"}
    drawn = []
    for sid, st in bm.stations.items():
        if keep_kinds and st["kind"] not in keep_kinds:
            continue
        if keep_ids and sid not in keep_ids:
            continue
        x, y = st["xy"]
        mk = marker_map.get(st["kind"], "o")
        ax.plot([x], [y], marker=mk, ms=4.8 * k + 1.2, color=color, mec="white", mew=0.8 * k + 0.2, ls="none", zorder=18)
        drawn.append((sid, st))
    if label and drawn:
        fig = ax.figure
        r = fig.canvas.get_renderer()
        others = _existing_text_boxes(fig, r)
        axb = ax.get_window_extent(r)
        fp = font(11.0 * k + 1.0)
        offs = [(o[0] * (k * 0.85 + 0.15), o[1] * (k * 0.85 + 0.15), o[2], o[3]) for o in OFFSETS]
        for sid, st in drawn:
            x, y = st["xy"]
            t, b = _place_label_fast(ax, sid, x, y, fp, color, halo(2.5 * k + 0.4), offs, others, axb, r, zorder=21)
            if t is not None and b is not None:
                others.append(b)
    return drawn


def _existing_text_boxes(fig, renderer) -> list[Bbox]:
    out = []
    for t in fig.findobj(match=Text):
        if t.get_visible() and t.get_text().strip():
            b = t.get_window_extent(renderer)
            if b.width > 0 and b.height > 0:
                out.append(b)
    return out


def _place_label_fast(ax, text, x, y, fp, color, halo_fx, offsets, others, axb, renderer, pad=1.15, zorder=20):
    """Fast collision-checked label placement using cached renderer (zero extra ``canvas.draw()``)."""
    for dx, dy, ha, va in offsets:
        t = ax.annotate(
            text,
            (x, y),
            xytext=(dx, dy),
            textcoords="offset points",
            ha=ha,
            va=va,
            color=color,
            fontproperties=fp,
            path_effects=halo_fx,
            zorder=zorder,
        )
        t._sfplot_movable = True
        b = t.get_window_extent(renderer)
        inside = b.x0 >= axb.x0 + 2 and b.x1 <= axb.x1 - 2 and b.y0 >= axb.y0 + 2 and b.y1 <= axb.y1 - 2
        if inside and not any(b.expanded(pad, pad).overlaps(o) for o in others):
            return t, b
        t.remove()
    return None, None


def place_label(ax, text: str, x: float, y: float, fp, color: str = INK, halo_fx=None, offsets=OFFSETS, pad=1.15, avoid=(), zorder=20):
    """Public single-label placement helper (matches ``map_styles/common.place_label``)."""
    fig = ax.figure
    r = fig.canvas.get_renderer()
    others = _existing_text_boxes(fig, r) + list(avoid)
    axb = ax.get_window_extent(r)
    t, _ = _place_label_fast(ax, text, x, y, fp, color, halo_fx, offsets, others, axb, r, pad=pad, zorder=zorder)
    return t


def draw_places(
    ax,
    bm: Basemap,
    names: str | Sequence[str] = "hero",
    k: float = 1.0,
    city: bool = True,
    marks_only: Sequence[str] = (),
    avoid_extra: Sequence[Bbox] = (),
) -> list[str]:
    """Draw city boundary, place markers, and collision-free white-haloed Inter labels.

    Calls the Agg renderer without triggering a full raster ``canvas.draw()`` per label
    (preserving identical offset order and padding as ``make_stills.draw_places``).
    """
    if isinstance(names, str):
        name_list = [n for n in LABEL_SETS[names] if n in bm.places]
    else:
        name_list = [n for n in names if n in bm.places]

    style = {"city": ("o", 6.2), "town": ("o", 4.4), "peak": ("^", 7.2), "ski": ("D", 4.8)}
    if city and bm.city_path is not None:
        ax.add_patch(PathPatch(bm.city_path, facecolor="none", edgecolor=INK, lw=0.7 * k + 0.2, alpha=0.4, zorder=8))

    pts = []
    for n in name_list:
        p = bm.places[n]
        m, ms0 = style[p["kind"]]
        ms = ms0 * k + 1.4
        ax.plot(
            [p["xy"][0]],
            [p["xy"][1]],
            marker=m,
            ms=ms,
            color=INK,
            mec="white",
            mew=0.9 * k + 0.2,
            ls="none",
            zorder=19,
        )
        pts.append((n, p["xy"][0], p["xy"][1], p["kind"], ms))

    fig = ax.figure
    r = fig.canvas.get_renderer()
    axb = ax.get_window_extent(r)
    existing = _existing_text_boxes(fig, r) + list(avoid_extra)
    marker_boxes = {}
    for n, x, y, kind, ms in pts:
        cx, cy = ax.transData.transform((x, y))
        rad = ms / 2.0 * fig.dpi / 72.0 + 2.0
        marker_boxes[n] = Bbox.from_extents(cx - rad, cy - rad, cx + rad, cy + rad)

    offs = [(o[0] * (k * 0.85 + 0.15), o[1] * (k * 0.85 + 0.15), o[2], o[3]) for o in OFFSETS]
    hfx = halo(3.0 * k + 0.5)
    missed = []
    for n, x, y, kind, ms in pts:
        if n in marks_only:
            continue
        fp = font(16.0 * k + 1.2, "SemiBold") if kind == "city" else font(13.4 * k + 1.1)
        avoid = existing + [b for o, b in marker_boxes.items() if o != n]
        t, b = _place_label_fast(ax, n, x, y, fp, INK, hfx, offs, avoid, axb, r, pad=1.15, zorder=20)
        if t is None:
            missed.append(n)
        elif b is not None:
            existing.append(b)
    return missed


def isolines(
    ax,
    field_fine: np.ndarray,
    xs: np.ndarray,
    ys: np.ndarray,
    levels: Sequence[tuple],
    k: float = 1.0,
    labels: bool = True,
    min_len: float = 3.0,
    sigma_km: float = 0.25,
    max_labels_per_level: int = 2,
) -> dict:
    """Trace and optionally label smoothed isolines (display generalisation only)."""
    import contourpy

    sm = gaussian_filter(field_fine, sigma=sigma_km / abs(xs[1] - xs[0]))
    gen = contourpy.contour_generator(xs, ys[::-1], sm[::-1], line_type="Separate")
    fig = ax.figure
    r = fig.canvas.get_renderer()
    axb = ax.get_window_extent(r)
    existing = _existing_text_boxes(fig, r) if labels else []
    fracs = (0.5, 0.35, 0.65, 0.25, 0.75, 0.15, 0.85, 0.45, 0.55)

    drawn = {}
    for lev, col, lw, lab in levels:
        segs = [s for s in gen.lines(float(lev)) if np.hypot(*np.diff(s, axis=0).T).sum() >= min_len]
        for s in segs:
            ax.plot(
                s[:, 0], s[:, 1], color=col, lw=lw * k + 0.25, zorder=7,
                solid_capstyle="round", solid_joinstyle="round",
            )
        drawn[lev] = segs
        if labels and segs:
            fp = font(11.5 * k + 1.0, "SemiBold")
            hfx = halo(2.6 * k + 0.5)
            placed = 0
            for s in sorted(segs, key=lambda q: -np.hypot(*np.diff(q, axis=0).T).sum()):
                if placed >= max_labels_per_level:
                    break
                d = np.hypot(*np.diff(s, axis=0).T)
                cum = np.concatenate([[0.0], np.cumsum(d)])
                for f in fracs:
                    idx = int(np.clip(np.searchsorted(cum, f * cum[-1]), 1, len(s) - 1))
                    a, b = s[max(idx - 3, 0)], s[min(idx + 3, len(s) - 1)]
                    pa, pb = ax.transData.transform([a, b])
                    ang = np.degrees(np.arctan2(pb[1] - pa[1], pb[0] - pa[0]))
                    ang = ang - 180.0 if ang > 90.0 else ang + 180.0 if ang < -90.0 else ang
                    t = ax.text(
                        s[idx, 0], s[idx, 1], lab, rotation=ang, rotation_mode="anchor",
                        ha="center", va="center", color=col, fontproperties=fp, zorder=24, path_effects=hfx,
                    )
                    tb = t.get_window_extent(r)
                    inside = tb.x0 >= axb.x0 + 2 and tb.x1 <= axb.x1 - 2 and tb.y0 >= axb.y0 + 2 and tb.y1 <= axb.y1 - 2
                    if inside and not any(tb.expanded(1.1, 1.25).overlaps(o) for o in existing):
                        existing.append(tb)
                        placed += 1
                        break
                    t.remove()
    return drawn


# --------------------------------------------------------------------------- cartographic furniture
_NICE_KM = (0.5, 1, 2, 5, 10, 15, 20, 25, 40, 50, 75, 100, 150, 200, 250, 500)


def auto_scale_km(panel_ground_km: float, min_frac: float = 0.10, max_frac: float = 0.28) -> float:
    """Pick a round scale-bar length guaranteed to span at least ``min_frac`` of panel width."""
    lo = panel_ground_km * min_frac
    hi = panel_ground_km * max_frac
    cands = [v for v in _NICE_KM if lo <= v <= hi]
    if cands:
        target = panel_ground_km * 0.16
        return float(min(cands, key=lambda v: abs(v - target)))
    above = [v for v in _NICE_KM if v >= lo]
    return float(above[0] if above else round(lo, 1))


def scale_bar(
    kax,
    bm: Basemap,
    x0_in: float,
    y_in: float,
    map_w_in: float,
    km: float | None = None,
    k: float = 1.0,
    color: str = INK2,
    min_frac: float = 0.10,
) -> tuple[float, float, float]:
    """Geodesically verified scale bar drawn in inch units (auto-sized >= 10% panel width if ``km=None``)."""
    ground_width_km = bm.fw / bm.map_factor
    if km is None:
        km = auto_scale_km(ground_width_km, min_frac=min_frac)
    proj_km = km * bm.map_factor
    xc, yc = (bm.x0 + bm.x1) / 2.0, (bm.y0 + bm.y1) / 2.0
    a = bm.proj((xc - proj_km / 2.0) * 1e3, yc * 1e3, inverse=True)
    b = bm.proj((xc + proj_km / 2.0) * 1e3, yc * 1e3, inverse=True)
    ground = GEOD.inv(a[0], a[1], b[0], b[1])[2] / 1e3
    assert abs(ground - km) / km < 0.002, f"Scale bar geodesic error: got {ground:.4f} km vs {km} km"
    L = proj_km / bm.fw * map_w_in
    lw = 1.6 * k + 0.4
    kax.plot([x0_in, x0_in + L], [y_in, y_in], color=color, lw=lw, solid_capstyle="butt", zorder=5)
    for xx in (x0_in, x0_in + L / 2.0, x0_in + L):
        kax.plot([xx, xx], [y_in, y_in + 0.07 * k + 0.02], color=color, lw=lw * 0.65, zorder=5)
    kax.text(
        x0_in + L / 2.0, y_in - 0.06 * k - 0.02, f"{km:g} km",
        ha="center", va="top", color=color, fontproperties=font(12.8 * k + 1.0),
    )
    return L, ground, float(km)


def scale_bar_lonlat(ax, length_km: float | None = None, x_frac: float = 0.06, y_frac: float = 0.08, k: float = 1.0):
    """Geodesic scale bar (>=10% width by default) and subtle north arrow for plain lon/lat axes."""
    x0, x1 = ax.get_xlim()
    y0, y1 = ax.get_ylim()
    lat_c = 0.5 * (y0 + y1)
    width_km = GEOD.inv(x0, lat_c, x1, lat_c)[2] / 1e3
    if length_km is None:
        length_km = auto_scale_km(width_km, min_frac=0.10)
    lon, lat = x0 + x_frac * (x1 - x0), y0 + y_frac * (y1 - y0)
    lon_end, _, _ = GEOD.fwd(lon, lat, 90.0, length_km * 1000.0)
    lon_end = lon + (lon_end - lon + 180.0) % 360.0 - 180.0
    measured = GEOD.inv(lon, lat, lon_end, lat)[2]
    assert abs(measured - length_km * 1000.0) < 5.0
    ax.plot([lon, lon_end], [lat, lat], color=INK2, lw=2.0 * k, zorder=8, solid_capstyle="butt")
    ax.text(
        0.5 * (lon + lon_end), lat + 0.025 * (y1 - y0), f"{length_km:g} km",
        ha="center", va="bottom", fontproperties=font(13.5 * k), color=INK2, zorder=9,
    )
    xn, yn = x0 + 0.94 * (x1 - x0), y0 + 0.78 * (y1 - y0)
    ax.annotate(
        "", xy=(xn, yn + 0.1 * (y1 - y0)), xytext=(xn, yn),
        arrowprops={"arrowstyle": "-|>", "lw": 1.2 * k, "color": INK2}, zorder=9,
    )
    ax.text(xn, yn + 0.12 * (y1 - y0), "N", ha="center", va="bottom", fontproperties=font(13.5 * k, "SemiBold"), color=INK2, zorder=9)
    return length_km


def north_arrow(
    kax,
    bm: Basemap,
    x_in: float,
    y_in: float,
    length_in: float = 0.42,
    k: float = 1.0,
    color: str = INK2,
) -> float:
    """Subtle true-north arrow in inch units using the domain's cached convergence angle."""
    ang = bm.north_angle_deg
    assert abs(ang) < 5.0, f"Unexpected north convergence angle: {ang}"
    a = np.radians(ang)
    kax.annotate(
        "",
        xy=(x_in + length_in * np.sin(a), y_in + length_in * np.cos(a)),
        xytext=(x_in, y_in),
        arrowprops=dict(arrowstyle="-|>", lw=1.2 * k + 0.2, color=color, mutation_scale=12 * k + 4),
    )
    kax.text(
        x_in + (length_in + 0.04) * np.sin(a),
        y_in + length_in + 0.04,
        "N",
        ha="center",
        va="bottom",
        color=color,
        fontproperties=font(12.8 * k + 1.0, "SemiBold"),
    )
    return ang


def key_bar(
    kax,
    scale: Scale,
    x0: float,
    y0: float,
    length: float,
    thick: float,
    k: float = 1.0,
    vertical: bool = False,
    label_ink: bool = False,
    saturate_lo: bool = False,
    saturate_hi: bool = False,
    base: np.ndarray | None = None,
    alpha: float = ALPHA,
    fmt=None,
    ticks: Sequence[float] | None = None,
):
    """Continuous or stepped colour key in inch units matching flat-ground map colours."""
    fp = font(12.8 * k + 1.0)
    span = max(scale.hi - scale.lo, 1e-12)
    t = np.linspace(0.0, 1.0, 600)
    vals = scale.lo + t * span
    rgb = as_on_map(scale.rgb(vals), alpha=alpha, base=base)
    if vertical:
        kax.imshow(rgb[::-1, None, :], extent=(x0, x0 + thick, y0, y0 + length), aspect="auto", interpolation="nearest", zorder=2)
    else:
        kax.imshow(rgb[None, :, :], extent=(x0, x0 + length, y0, y0 + thick), aspect="auto", interpolation="nearest", zorder=2)

    if scale.classes and len(scale.classes) <= 24:
        for c in scale.classes[1:]:
            f = (c["lo"] - scale.lo) / span
            if vertical:
                kax.plot([x0, x0 + thick], [y0 + f * length] * 2, color="white", lw=1.0 * k + 0.2, zorder=3)
            else:
                kax.plot([x0 + f * length] * 2, [y0, y0 + thick], color="white", lw=1.0 * k + 0.2, zorder=3)

    tvals = list(ticks) if ticks is not None else scale.ticks()
    for v in tvals:
        f = (v - scale.lo) / span
        lab = fmt(v) if fmt else minus(f"{v:g}")
        if vertical:
            kax.text(x0 + thick + 0.07 * k + 0.02, y0 + f * length, lab, ha="left", va="center", color=INK2, fontproperties=fp)
        else:
            kax.text(x0 + f * length, y0 - 0.05 * k - 0.02, lab, ha="center", va="top", color=INK2, fontproperties=fp)

    if label_ink and scale.lo < 32.0 < scale.hi:
        f = (32.0 - scale.lo) / span
        e = 0.05 * k + 0.015
        fpi = font(12.8 * k + 1.0, "SemiBold")
        if vertical:
            yy = y0 + f * length
            kax.plot([x0 - e, x0 + thick + e], [yy, yy], color=INK, lw=1.5 * k + 0.3, zorder=5, solid_capstyle="butt")
            kax.text(x0 - e - 0.05, yy, "32°F", ha="right", va="center", color=INK, fontproperties=fpi)
        else:
            xx = x0 + f * length
            kax.plot([xx, xx], [y0 - e, y0 + thick + e], color=INK, lw=1.5 * k + 0.3, zorder=5, solid_capstyle="butt")
            kax.text(xx, y0 + thick + e + 0.03, "32°F", ha="center", va="bottom", color=INK, fontproperties=fpi)

    tri = thick * 0.9
    if saturate_lo:
        col_lo = as_on_map(scale.rgb(scale.lo), alpha=alpha, base=base)
        if vertical:
            kax.add_patch(Polygon([(x0, y0), (x0 + thick / 2.0, y0 - tri), (x0 + thick, y0)], closed=True, facecolor=col_lo, edgecolor="none"))
        else:
            kax.add_patch(Polygon([(x0, y0), (x0 - tri, y0 + thick / 2.0), (x0, y0 + thick)], closed=True, facecolor=col_lo, edgecolor="none"))
    if saturate_hi:
        col_hi = as_on_map(scale.rgb(scale.hi), alpha=alpha, base=base)
        if vertical:
            kax.add_patch(Polygon([(x0, y0 + length), (x0 + thick / 2.0, y0 + length + tri), (x0 + thick, y0 + length)], closed=True, facecolor=col_hi, edgecolor="none"))
        else:
            kax.add_patch(Polygon([(x0 + length, y0), (x0 + length + tri, y0 + thick / 2.0), (x0 + length, y0 + thick)], closed=True, facecolor=col_hi, edgecolor="none"))
