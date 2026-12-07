"""Figure assembly for the flow3d stills: band with label and keys, ramps, direct labels, saving with the text gate."""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import scene as S  # noqa: E402
from scene import M, OB, mm, plt, INK, INK2  # noqa: E402

import matplotlib  # noqa: E402
from matplotlib.colors import BoundaryNorm, LinearSegmentedColormap, ListedColormap, Normalize, to_rgb  # noqa: E402
from PIL import Image  # noqa: E402

sys.path.insert(0, str(HERE.parents[0] / "tornado"))
import nws_reflectivity as nws  # noqa: E402

fs = M.fs
W_IN, DPI = 12.0, 200
OUT, PREV = S.OUT, S.OUT / "previous"
WATER = ["#c4dcf0", "#93bde0", "#5f97c9", "#3a6fae", "#1d4e89", "#0d3260"]
DBZ_LEVELS = [20, 30, 40, 50, 60]
HEIGHT_CMAP = matplotlib.colormaps["viridis"]
HEIGHT_NORM = Normalize(2.0, 12.0)                         # km above sea level


def dbz_style(colors):
    """(cmap, norm, lo, ticks, stepped). house: the blue water ramp in 10 dBZ classes from 20 dBZ.
    nws: the NWS radar scale in 1 dBZ bins from 20 dBZ (scripts/tornado/nws_reflectivity.py)."""
    if colors == "nws":
        cm, norm = nws.cmap_norm(20, 75)
        return cm, norm, 20.0, [20, 30, 40, 50, 60, 70], False
    cm = ListedColormap(WATER[:len(DBZ_LEVELS) - 1])
    cm.set_over(WATER[len(DBZ_LEVELS) - 1])
    return cm, BoundaryNorm(DBZ_LEVELS, len(DBZ_LEVELS) - 1), 20.0, DBZ_LEVELS, True


def ramp(kax, x0, y0, length, thick, cmap, norm, lo, hi, ticks, title, over=False, size=12.6, fmt="{:g}"):
    """Horizontal colour key in inches with a short title on its left end, ticks below."""
    v = np.linspace(lo, hi, 600)
    v = np.clip(v, lo, hi - 1e-6) if not over else v
    kax.imshow(cmap(norm(v))[None, :, :3], extent=(x0, x0 + length, y0, y0 + thick), aspect="auto",
               interpolation="nearest", zorder=2)
    for t in ticks:
        f = (t - lo) / (hi - lo)
        kax.plot([x0 + f * length] * 2, [y0 - .03, y0], color=INK2, lw=.8)
        kax.text(x0 + f * length, y0 - .06, fmt.format(t), ha="center", va="top", color=INK2,
                 fontproperties=mm.font(size))
    kax.text(x0, y0 + thick + .06, title, ha="left", va="bottom", color=INK, fontproperties=mm.font(size + .6))


def swatch(kax, x0, y0, col, label, w=.34, h=.15, size=13.2, edge=None):
    kax.add_patch(plt.Rectangle((x0, y0), w, h, facecolor=col, edgecolor=edge or "none", lw=.6))
    kax.text(x0 + w + .1, y0 + h / 2, label, ha="left", va="center", color=INK, fontproperties=mm.font(size))


def lab(ax, x, y, s, size=12.8, weight=None, ha="left", va="center", color=None, rot=0, z=30):
    return ax.text(x, y, s, ha=ha, va=va, rotation=rot, color=color or INK, zorder=z,
                   fontproperties=mm.font(size, weight) if weight else mm.font(size), path_effects=mm.halo(3.2))


def leader(ax, p, q, color=None):
    ax.plot([p[0], q[0]], [p[1], q[1]], color="white", lw=2.6, zorder=28, solid_capstyle="round")
    ax.plot([p[0], q[0]], [p[1], q[1]], color=color or INK, lw=.9, zorder=29, solid_capstyle="round")


def px(cam, x, y, z_m):
    """Final-image pixel of a 3D point."""
    u, v, d = OB.to_screen(cam, x, y, np.asarray(z_m) / 1e3 * cam["ve"])
    return u / cam["ss"], v / cam["ss"], d


def height_ruler(ax, cam, corner, z0, zs, label="km above sea level", side=-1):
    """A thin vertical ruler standing on a block corner: heights in km above sea level."""
    x, y = corner
    u0, v0, _ = px(cam, x, y, z0)
    u1, v1, _ = px(cam, x, y, max(zs))
    ax.plot([u0[0], u1[0]], [v0[0], v1[0]], color=INK2, lw=1.0, zorder=26)
    for z in zs:
        u, v, _ = px(cam, x, y, z)
        ax.plot([u[0], u[0] + side * 8], [v[0], v[0]], color=INK2, lw=1.0, zorder=26)
        lab(ax, u[0] + side * 12, v[0], f"{z / 1e3:g}", ha="right" if side < 0 else "left", color=INK2, size=12.2)
    lab(ax, u1[0] + side * 12, v1[0] - 48, label, ha="right" if side < 0 else "left", color=INK2, size=12.2)


def save(fig, stem, rnd, strict=True, out=OUT):
    prev = out / "previous"
    prev.mkdir(parents=True, exist_ok=True)
    try:
        qa = fs.text_gate(fig)
        qa["text_gate"] = "pass"
    except AssertionError as e:
        if strict:
            raise
        qa = {"text_gate": f"FAIL {e}"}
    png = out / f"{stem}.png"
    if png.exists():
        shutil.move(str(png), prev / f"{stem}_r{rnd - 1}.png")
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


def top_crop(img, cam, margin=46):
    """Rows (final px) of empty canvas above the highest drawn thing, less a margin."""
    rows = np.where((img < .985).any(axis=2).any(axis=1))[0]
    return max(0, int(rows[0] / cam["ss"]) - margin)


def figure(img, cam, band_h, crop_top_px=0):
    """A 12 in figure: band of band_h inches on top, the block image under it. Returns fig, band axes, image axes."""
    im = OB.downsample(img, cam["ss"])
    if crop_top_px:
        im = im[crop_top_px:]
    h = W_IN * im.shape[0] / im.shape[1]
    H = band_h + h
    fig = plt.figure(figsize=(W_IN, H), dpi=DPI)
    kax = M.inch_axes(fig, 0, H - band_h, W_IN, band_h)
    ax = M.inch_axes(fig, 0, 0, W_IN, h)
    ax.set_xlim(0, im.shape[1])
    ax.set_ylim(im.shape[0] + crop_top_px, crop_top_px)
    ax.imshow(im, extent=(0, im.shape[1], im.shape[0] + crop_top_px, crop_top_px), interpolation="nearest", zorder=1)
    return fig, kax, ax


def north(kax, cam, cx, cy, L=.42):
    vec = OB.north_vector(cam)
    bx0, by0 = cx - vec[0] * L / 2, cy + vec[1] * L / 2
    kax.annotate("", xy=(bx0 + vec[0] * L, by0 - vec[1] * L), xytext=(bx0, by0),
                 arrowprops=dict(arrowstyle="-|>", lw=1.4, color=INK2, mutation_scale=16))
    kax.text(bx0 + vec[0] * (L + .14), by0 - vec[1] * (L + .14), "N", ha="center", va="center", color=INK2,
             fontproperties=mm.font(13.8, "SemiBold"))
