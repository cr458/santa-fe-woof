"""Style constants, Inter font registration (fail-closed), presets, and house/NWS colour scales.

Authoritative conventions mirrored directly from:
- ``/home/christopherren/aeromancy_p1b_figures_20261020/figstyle.py``
- ``/home/christopherren/sw_rain_2026/scripts/animkit.py``
- ``/home/christopherren/santa_fe_woof/web/v2/nws_colors.json``
- ``/home/christopherren/santa_fe_woof/scripts/nest_stills/make_stills.py``
- ``/home/christopherren/santa_fe_woof/scripts/tornado/nws_reflectivity.py``
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Iterable, Sequence
from zoneinfo import ZoneInfo

PKG_DIR = Path(__file__).resolve().parent
ROOT = PKG_DIR.parents[1]  # /home/christopherren/santa_fe_woof

# Ensure matplotlib has a persistent writable cache dir so repeated imports and
# multiprocessing workers do not rebuild font caches in /tmp on every launch.
if "MPLCONFIGDIR" not in os.environ:
    _default_mpl = Path.home() / ".config" / "matplotlib"
    if not (_default_mpl.exists() and os.access(_default_mpl, os.W_OK)):
        _cache_mpl = PKG_DIR / "_cache" / "mplconfig"
        _cache_mpl.mkdir(parents=True, exist_ok=True)
        os.environ["MPLCONFIGDIR"] = str(_cache_mpl)

import matplotlib  # noqa: E402

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib import font_manager, patheffects as pe  # noqa: E402
from matplotlib.colors import (  # noqa: E402
    BoundaryNorm,
    LinearSegmentedColormap,
    ListedColormap,
    TwoSlopeNorm,
    to_hex,
    to_rgb,
)
import numpy as np  # noqa: E402

# --------------------------------------------------------------------------- palette constants
PAPER = "#ffffff"
INK = "#1a1a1a"
INK2 = "#555550"
INK3 = "#8a877f"
FAINT = "#e6e4df"
LAND = "#f2efe9"
LAND_LO = "#b5b0a4"
LAND_HI = "#f2efe9"
COAST = "#b5b0a4"
CONTROL = "#c9c6bf"
RIVER = "#5f97c9"

ALPHA = 0.88           # approved showpiece field opacity over warm pale hillshade
RELIEF_DEFAULT = 0.30  # default relief modulation folded into continuous/stepped hero maps
SUN_AZ = 315.0
SUN_ALT = 42.0
MPH = 2.2369363

DIVERGING_STOPS = (
    "#1d4e89", "#5f97c9", "#c4dcf0", "#f6f3ee", "#f2c29e", "#e08a5a", "#b34a20",
)
PUOR_STOPS = (
    "#542788", "#8073ac", "#c2a5cf", "#f6f3ee", "#fee0b6", "#f1a340", "#b35806",
)
WATER = (
    "#e9f2fa", "#c4dcf0", "#93bde0", "#5f97c9", "#3a6fae", "#1d4e89", "#0d3260",
)
WATER_OVER = "#071c38"
DECREASE, INCREASE = "#1d4e89", "#b34a20"

CMAP = matplotlib.colormaps["viridis"]
CMAP_DIV = LinearSegmentedColormap.from_list("diverging_zero", list(DIVERGING_STOPS), N=256)
CMAP_PUOR = LinearSegmentedColormap.from_list("puor_zero", list(PUOR_STOPS), N=256)
LAND_RAMP = LinearSegmentedColormap.from_list("land", [LAND_LO, LAND_HI], N=256)

# Module defaults matching figstyle.py
FIG_W = 12.0
DPI = 200.0  # 2400 px / 12 in
BASE = 18.0

NWS_JSON = ROOT / "web" / "v2" / "nws_colors.json"
MT_TZ = ZoneInfo("America/Denver")
MST_TZ = timezone(timedelta(hours=-7))
MDT_TZ = timezone(timedelta(hours=-6))


# --------------------------------------------------------------------------- canvas presets
@dataclass(frozen=True)
class Preset:
    """Canvas sizing preset."""

    name: str
    width_in: float
    dpi: float
    base_pt: float
    target_px: int
    k: float
    phone: bool = False


DOC = Preset(name="doc", width_in=12.0, dpi=200.0, base_pt=18.0, target_px=2400, k=1.0, phone=False)
PHONE = Preset(name="phone", width_in=5.0, dpi=216.0, base_pt=11.0, target_px=1080, k=0.56, phone=True)
DRAFT = Preset(name="draft", width_in=12.0, dpi=90.0, base_pt=18.0, target_px=1080, k=1.0, phone=False)
ANIM_HD = Preset(name="anim_hd", width_in=12.0, dpi=160.0, base_pt=18.0, target_px=1920, k=1.0, phone=False)


# --------------------------------------------------------------------------- bundled Inter fonts
_FONT_SEARCH_DIRS = (
    PKG_DIR / "fonts",
    ROOT / "data" / "fonts",
    Path("/home/christopherren/aeromancy_p1b_figures_20261020/fonts"),
    Path("/home/christopherren/sw_rain_2026/figstyle/fonts"),
)
_CONFIGURED_BASE: float | None = None
_INTER_DIR: Path | None = None


def find_inter_dir() -> Path:
    """Locate bundled Inter TTF files; fail closed if absent."""
    global _INTER_DIR
    if _INTER_DIR is not None and (_INTER_DIR / "Inter-Regular.ttf").is_file():
        return _INTER_DIR
    env = os.environ.get("SFPLOT_FONT_DIR")
    candidates = ([Path(env)] if env else []) + list(_FONT_SEARCH_DIRS)
    for d in candidates:
        if (d / "Inter-Regular.ttf").is_file():
            _INTER_DIR = d
            return d
    searched = ", ".join(str(c) for c in candidates)
    raise FileNotFoundError(f"Bundled Inter-Regular.ttf not found (zero fallback allowed). Searched: {searched}")


def configure(base: float = BASE, force: bool = False) -> str:
    """Register bundled Inter fonts and set authoritative house matplotlib rcParams.

    Verifies resolved font filename contains ``Inter-`` with ``fallback_to_default=False``.
    """
    global _CONFIGURED_BASE
    fdir = find_inter_dir()
    reg = fdir / "Inter-Regular.ttf"
    if _CONFIGURED_BASE is None or force:
        for ttf in sorted(fdir.glob("Inter-*.ttf")):
            font_manager.fontManager.addfont(str(ttf))
    family = font_manager.FontProperties(fname=str(reg)).get_name()
    assert "Inter" in family, f"Expected Inter family, got {family!r}"
    plt.rcParams.update({
        "font.family": family,
        "font.size": base,
        "text.color": INK,
        "axes.labelcolor": INK2,
        "axes.labelsize": base,
        "axes.edgecolor": "none",
        "axes.spines.left": False,
        "axes.spines.right": False,
        "axes.spines.top": False,
        "axes.spines.bottom": False,
        "axes.grid": False,
        "xtick.color": INK2,
        "ytick.color": INK2,
        "xtick.labelsize": base * 0.9,
        "ytick.labelsize": base * 0.9,
        "legend.fontsize": base * 0.9,
        "legend.frameon": False,
        "image.cmap": "viridis",
        "figure.facecolor": PAPER,
        "axes.facecolor": PAPER,
        "savefig.facecolor": PAPER,
        "lines.solid_capstyle": "butt",
    })
    resolved = font_manager.findfont(font_manager.FontProperties(family=family), fallback_to_default=False)
    if "Inter-" not in Path(resolved).name:
        raise RuntimeError(f"Font resolved outside bundled Inter: {resolved}")
    _CONFIGURED_BASE = float(base)
    return family


@lru_cache(maxsize=256)
def font(size: float, weight: str = "Regular") -> font_manager.FontProperties:
    """Return cached FontProperties pointing directly at bundled ``Inter-<weight>.ttf``."""
    fdir = find_inter_dir()
    key = {"regular": "Regular", "semibold": "SemiBold", "bold": "SemiBold", "italic": "Italic"}.get(
        weight.lower(), weight
    )
    p = fdir / f"Inter-{key}.ttf"
    if not p.is_file():
        raise FileNotFoundError(f"Bundled Inter weight missing: {p}")
    return font_manager.FontProperties(fname=str(p), size=float(size))


def halo(w: float = 3.0, color: str = "white") -> list:
    """Crisp white stroke halo for map labels."""
    return [pe.withStroke(linewidth=w, foreground=color)]


# --------------------------------------------------------------------------- axes & figure helpers
def cat(k: int, n: int):
    """k-th of n well-separated viridis samples (0.12..0.78, avoiding yellow on white)."""
    return CMAP(np.linspace(0.12, 0.78, n)[k]) if n > 1 else CMAP(0.15)


def div_norm(limit: float) -> TwoSlopeNorm:
    """Diverging normalisation strictly centred at zero."""
    if limit <= 0:
        raise ValueError(f"Diverging limit must be > 0, got {limit}")
    return TwoSlopeNorm(vcenter=0.0, vmin=-float(limit), vmax=float(limit))


def new_fig(height_in: float, preset: Preset = DOC) -> plt.Figure:
    """Create a fresh Agg figure sized to ``preset`` width and DPI."""
    if _CONFIGURED_BASE is None:
        configure(preset.base_pt)
    fig = plt.figure(figsize=(preset.width_in, float(height_in)), dpi=preset.dpi, facecolor=PAPER)
    return fig


def clean(ax: plt.Axes) -> plt.Axes:
    """Strip all spines and tick marks per house rules."""
    for spine in ax.spines.values():
        spine.set_visible(False)
    ax.tick_params(length=0, pad=8)
    ax.set_facecolor(PAPER)
    return ax


def zero_line(ax: plt.Axes, axis: str = "x", color: str = INK3, lw: float = 1.2, zorder: int = 1):
    """Draw a subtle neutral reference line at zero."""
    return (ax.axvline if axis == "x" else ax.axhline)(0, color=color, lw=lw, zorder=zorder)


def inch_axes(fig: plt.Figure, x0: float, y0: float, w: float, h: float) -> plt.Axes:
    """Add a borderless axes placed and scaled in exact inches."""
    W, H = fig.get_size_inches()
    a = fig.add_axes([x0 / W, y0 / H, w / W, h / H])
    a.set_xlim(0.0, w)
    a.set_ylim(0.0, h)
    a.set_xticks([])
    a.set_yticks([])
    a.set_axis_off()
    return a


def ftext(
    fig: plt.Figure,
    x_in: float,
    y_in: float,
    s: str,
    size: float = 17.0,
    weight: str = "SemiBold",
    color: str = INK,
    **kw,
):
    """Place figure-level text in inch coordinates using bundled Inter."""
    W, H = fig.get_size_inches()
    return fig.text(x_in / W, y_in / H, s, color=color, fontproperties=font(size, weight), **kw)


# --------------------------------------------------------------------------- flat-ground & hillshade colour blend
def flat_ground_rgb(sun_alt: float = SUN_ALT) -> np.ndarray:
    """Warm pale hillshade RGB on flat ground (shade = sin(sun_alt))."""
    t = float(np.clip((np.sin(np.radians(sun_alt)) - 0.15) / (0.95 - 0.15), 0.0, 1.0))
    return 0.85 * np.asarray(LAND_RAMP(t)[:3], float) + 0.15


def as_on_map(rgb, alpha: float = ALPHA, base: np.ndarray | None = None) -> np.ndarray:
    """Key colours as a flat cell displays on the map (field at ``alpha`` over flat ground)."""
    b = flat_ground_rgb() if base is None else np.asarray(base, float)
    return alpha * np.asarray(rgb, float) + (1.0 - alpha) * b


# --------------------------------------------------------------------------- scales & NWS colour tables
@lru_cache(maxsize=4)
def load_nws_tables(path: Path | str = NWS_JSON) -> dict:
    """Load official NWS colour tables from ``web/v2/nws_colors.json``."""
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"NWS colour table file missing: {p}")
    return json.loads(p.read_text(encoding="utf-8"))["tables"]


class Scale:
    """Continuous or stepped colour scale with fast vectorised RGB mapping."""

    def __init__(
        self,
        kind: str,
        lo: float,
        hi: float,
        step: float,
        units: str,
        classes: list[dict] | None = None,
        cmap=None,
        under_transparent: bool = False,
        over_color: str | None = None,
        source: str = "",
    ):
        self.kind = kind
        self.lo = float(lo)
        self.hi = float(hi)
        self.step = float(step)
        self.units = units
        self.classes = classes
        self.cmap = cmap
        self.under_transparent = under_transparent
        self.over_color = over_color
        self.source = source
        self._cols: np.ndarray | None = None
        self._edges: np.ndarray | None = None
        if classes:
            self._cols = np.array([to_rgb(c["color"]) for c in classes], dtype=np.float32)
            hi_last = classes[-1]["hi"]
            if hi_last is None:
                hi_last = self.hi
            self._edges = np.array([c["lo"] for c in classes] + [hi_last], dtype=np.float64)

    def rgb(self, v) -> np.ndarray:
        """Map scalar or array ``v`` to float32 RGB in ``[0, 1]``."""
        arr = np.asarray(v, dtype=np.float64)
        if self.classes and self._cols is not None and self._edges is not None:
            k = np.clip(np.searchsorted(self._edges, arr, side="right") - 1, 0, len(self._cols) - 1)
            out = self._cols[k].copy()
            if self.over_color is not None:
                oc = np.asarray(to_rgb(self.over_color), dtype=np.float32)
                out = np.where((arr >= self.hi)[..., None], oc, out)
            return out
        cm = self.cmap if self.cmap is not None else CMAP
        span = max(self.hi - self.lo, 1e-12)
        t = np.clip((arr - self.lo) / span, 0.0, 1.0)
        return np.asarray(cm(t), dtype=np.float32)[..., :3]

    def alpha_mask(self, v) -> np.ndarray | None:
        """Return mask of valid/visible cells (None if everywhere opaque)."""
        arr = np.asarray(v, dtype=np.float64)
        valid = np.isfinite(arr)
        if self.under_transparent:
            valid = valid & (arr >= self.lo)
        if valid.all():
            return None
        return valid

    def ticks(self) -> list[float]:
        """Tick values every ``self.step`` inside ``[lo, hi]``."""
        if self.step <= 0:
            return [self.lo, self.hi]
        start = np.ceil(self.lo / self.step - 1e-9) * self.step
        vals = np.arange(start, self.hi + 1e-9, self.step)
        return [0.0 if abs(x) < 1e-12 else float(round(x, 6)) for x in vals]

    @property
    def is_nws(self) -> bool:
        return self.kind.startswith("nws")


def _minmax(values) -> tuple[float, float]:
    if isinstance(values, (list, tuple)):
        arrs = [np.asarray(v, float) for v in values]
    else:
        arrs = [np.asarray(values, float)]
    vmin = min(float(np.nanmin(a)) for a in arrs)
    vmax = max(float(np.nanmax(a)) for a in arrs)
    return vmin, vmax


def temp_scale(values, mode: str = "nws", table: str = "t2") -> Scale:
    """2 m temperature or wind-chill scale (°F).

    ``mode``: ``"nws"`` (official 5 °F NDFD classes), ``"viridis"`` / ``"house"``
    (continuous viridis fitted to integer °F bounds), or ``"stepped"`` (5 °F viridis bands).
    """
    m = "viridis" if mode == "house" else mode
    vmin, vmax = _minmax(values)
    if m == "viridis":
        return Scale("viridis", np.floor(vmin), np.ceil(vmax), 5.0, "°F", cmap=CMAP)
    lo = float(np.floor(vmin / 5.0) * 5.0)
    hi = float(np.ceil(vmax / 5.0) * 5.0)
    if lo == hi:
        hi = lo + 5.0
    if m == "stepped":
        b = np.arange(lo, hi + 1e-9, 5.0)
        n = len(b) - 1
        cl = [{"lo": float(b[j]), "hi": float(b[j + 1]), "color": to_hex(CMAP((j + 0.5) / n))} for j in range(n)]
        return Scale("stepped", lo, hi, 5.0, "°F", classes=cl)
    if m == "nws":
        t = load_nws_tables()[table]
        cl = [c for c in t["classes"] if c["hi"] > lo and c["lo"] < hi]
        assert cl and cl[0]["lo"] <= lo and cl[-1]["hi"] >= hi, (
            f"NWS {table} classes do not cover [{lo}, {hi}]"
        )
        return Scale("nws", cl[0]["lo"], cl[-1]["hi"], 5.0, "°F", classes=cl, source=t.get("source", ""))
    raise ValueError(f"Unknown temp_scale mode: {mode!r}")


def wind_scale(values, mode: str = "nws", kind: str = "wspd", p_hi: float = 99.5) -> Scale:
    """10 m wind speed or gust scale (mph)."""
    m = "viridis" if mode == "house" else mode
    arrs = values if isinstance(values, (list, tuple)) else [values]
    flat = np.concatenate([np.asarray(a, float).ravel() for a in arrs])
    flat = flat[np.isfinite(flat)]
    hi = float(np.ceil(np.percentile(flat, p_hi) / 5.0) * 5.0)
    hi = max(hi, 15.0)
    step = 5.0 if hi <= 40.0 else 10.0
    if m == "viridis":
        return Scale("viridis", 0.0, hi, step, "mph", cmap=CMAP)
    if m == "nws":
        t = load_nws_tables()[kind]
        cl = []
        for c in t["classes"]:
            if c["lo"] >= hi:
                break
            c_hi = hi if (c["hi"] is None or c["hi"] > hi) else float(c["hi"])
            cl.append({"lo": float(c["lo"]), "hi": c_hi, "color": c["color"]})
        over = t["classes"][min(len(cl), len(t["classes"]) - 1)]["color"]
        return Scale("nws", 0.0, cl[-1]["hi"], step, "mph", classes=cl, over_color=over, source=t.get("source", ""))
    raise ValueError(f"Unknown wind_scale mode: {mode!r}")


def rain_cmap_water(bounds: Sequence[float]) -> tuple[ListedColormap, BoundaryNorm]:
    """Binned blue water ramp for snow/rain amounts; below first bound is transparent."""
    n = len(bounds) - 1
    cols = list(WATER[len(WATER) - n:]) if n < len(WATER) else list(WATER[:n])
    cm = ListedColormap(cols, name="water_blue")
    cm.set_over(WATER_OVER)
    cm.set_under((0, 0, 0, 0))
    cm.set_bad((0, 0, 0, 0))
    return cm, BoundaryNorm(bounds, n)


def _hydro_scale(table_key: str, bounds_house: Sequence[float], mode: str, hi_cap: float | None = None) -> Scale:
    m = "water" if mode == "house" else mode
    if m == "water":
        n = len(bounds_house) - 1
        cols = list(WATER[len(WATER) - n:]) if n < len(WATER) else list(WATER[:n])
        cl = [{"lo": float(bounds_house[i]), "hi": float(bounds_house[i + 1]), "color": cols[i]} for i in range(n)]
        return Scale(
            "water",
            float(bounds_house[0]),
            float(bounds_house[-1]),
            0.0,
            "in",
            classes=cl,
            under_transparent=True,
            over_color=WATER_OVER,
        )
    if m == "nws":
        t = load_nws_tables()[table_key]
        cl = []
        for c in t["classes"]:
            lo = float(c["lo"])
            hi = c["hi"]
            if hi_cap is not None and lo >= hi_cap:
                break
            if hi is None:
                hi = float(hi_cap) if hi_cap is not None else lo * 1.25
            elif hi_cap is not None:
                hi = min(float(hi), float(hi_cap))
            cl.append({"lo": lo, "hi": float(hi), "color": c["color"]})
        return Scale(
            "nws",
            cl[0]["lo"],
            cl[-1]["hi"],
            0.0,
            t.get("units", "in"),
            classes=cl,
            under_transparent=True,
            over_color=t["classes"][min(len(cl), len(t["classes"]) - 1)]["color"],
            source=t.get("source", ""),
        )
    raise ValueError(f"Unknown {table_key} scale mode: {mode!r}")


def snow_scale(mode: str = "nws", hi_cap: float = 24.0, bounds_house: Sequence[float] = (0.1, 1, 2, 4, 6, 10, 16, 24)) -> Scale:
    """Snowfall accumulation scale (in): NOHRSC (``nws``) or water-blue ramp (``house``/``water``)."""
    return _hydro_scale("snow", bounds_house, mode, hi_cap=hi_cap)


def precip_scale(mode: str = "nws", hi_cap: float = 3.0, bounds_house: Sequence[float] = (0.01, 0.1, 0.25, 0.5, 1.0, 1.5, 2.0, 3.0)) -> Scale:
    """Precipitation accumulation scale (in): WPC QPF (``nws``) or water-blue ramp (``house``/``water``)."""
    return _hydro_scale("precip", bounds_house, mode, hi_cap=hi_cap)


def div_scale(limit: float, step: float | None = None, units: str = "°F", puor: bool = False) -> Scale:
    """Symmetric diverging scale centred strictly at zero (no NWS convention)."""
    lim = float(limit)
    st = float(step) if step is not None else lim / 2.0
    return Scale("div_puor" if puor else "div", -lim, lim, st, units, cmap=CMAP_PUOR if puor else CMAP_DIV)


def nws_reflectivity_scale(lo: int = 20, hi: int = 75, mode: str = "nws", verify: bool = False) -> Scale:
    """Radar reflectivity scale (dBZ) from ``scripts/tornado/nws_reflectivity.py`` (NWS RIDGE)."""
    if mode in ("house", "viridis"):
        return Scale("viridis", float(lo), float(hi), 10.0, "dBZ", cmap=CMAP, under_transparent=True)
    import importlib.util

    mod_path = ROOT / "scripts" / "tornado" / "nws_reflectivity.py"
    if not mod_path.is_file():
        raise FileNotFoundError(f"Missing NWS reflectivity module: {mod_path}")
    spec = importlib.util.spec_from_file_location("_sfplot_nws_refl", mod_path)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    if verify:
        mod.verify()
    d_lo = int(mod.D_LO)
    cols = mod.NWS_DBZ_HEX[lo - d_lo : hi - d_lo]
    cl = [{"lo": float(lo + i), "hi": float(lo + i + 1), "color": c} for i, c in enumerate(cols)]
    return Scale(
        "nws_dbz",
        float(lo),
        float(hi),
        10.0,
        "dBZ",
        classes=cl,
        under_transparent=True,
        over_color=mod.NWS_DBZ_HEX[hi - d_lo],
        source=getattr(mod, "SOURCE_URL", ""),
    )


# --------------------------------------------------------------------------- unit & Mountain Time helpers
def k_f(t_k) -> np.ndarray:
    """Kelvin to degrees Fahrenheit."""
    return np.asarray(t_k, dtype=np.float64) * 9.0 / 5.0 - 459.67


def c_f(t_c) -> np.ndarray:
    """Celsius to degrees Fahrenheit."""
    return np.asarray(t_c, dtype=np.float64) * 9.0 / 5.0 + 32.0


def minus(s: str) -> str:
    """Replace ASCII hyphen-minus with typographic minus sign."""
    return s.replace("-", "−")


def signed(v: float) -> str:
    """Format signed tick label with typographic minus and plain '0'."""
    return "0" if abs(v) < 1e-9 else minus(f"{v:+g}")


def parse_wrfout_utc(name: str) -> datetime:
    """Parse ``wrfout_d02_YYYY-MM-DD_HH_MM_SS`` into naive UTC datetime."""
    s = str(name).split("_", 2)[2]
    return datetime.strptime(s, "%Y-%m-%d_%H_%M_%S")


def _fmt_clock(dt: datetime, tz_label: str, day: bool) -> str:
    h = dt.hour % 12 or 12
    hm = f"{h}" if dt.minute == 0 else f"{h}:{dt.minute:02d}"
    s = f"{hm} {'am' if dt.hour < 12 else 'pm'}"
    return f"{s} {tz_label}, {dt:%a} {dt.day} {dt:%b}" if day else s


def fmt_mst(t_utc: datetime, day: bool = True) -> str:
    """Format UTC datetime in Mountain Standard Time (UTC-7)."""
    if t_utc.tzinfo is not None:
        m = t_utc.astimezone(MST_TZ)
    else:
        m = t_utc - timedelta(hours=7)
    return _fmt_clock(m, "MST", day)


def fmt_mdt(t_utc: datetime, day: bool = True) -> str:
    """Format UTC datetime in Mountain Daylight Time (UTC-6)."""
    if t_utc.tzinfo is not None:
        m = t_utc.astimezone(MDT_TZ)
    else:
        m = t_utc - timedelta(hours=6)
    return _fmt_clock(m, "MDT", day)


def fmt_mt(t_utc: datetime, day: bool = True) -> str:
    """Format UTC datetime in Mountain Time (auto MST/MDT via America/Denver)."""
    aware = t_utc.replace(tzinfo=timezone.utc) if t_utc.tzinfo is None else t_utc
    local = aware.astimezone(MT_TZ)
    label = local.tzname() or "MST"
    return _fmt_clock(local, label, day)
