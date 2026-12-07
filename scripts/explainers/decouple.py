"""Why calm cells go cold: the air above stays smooth, the 2 m value drops. Temperature at the lowest five model levels
against height above ground, with the 2 m temperature (T2) and the skin temperature (TSK) marked, through the night,
for the reference boundary layer (YSU, MM5 surface layer, run t1) and MYJ (Eta surface layer, run t3), side by side.

    /home/christopherren/sw_rain_2026/.venv/bin/python -I scripts/explainers/decouple.py [--round N] [--keys-only]
        [--workers 8]

Writes figures/explainers/decouple.mp4 (1920 x 1080, 30 fps) and key frames decouple_k1_*.png (2400 px wide),
plus figures/explainers/decouple_numbers.json. Earlier renders move to figures/explainers/previous/.

Cells, chosen by rule on the 333 m grid (both stated in decouple_numbers.json):
  calm cell   above 2,500 m and at least 10 cells (3.3 km) from the grid edge; 10 m wind below 1 m/s at 7 am MST in
              both runs; in t1 the 2 m temperature stays within 2 F of the 8 m air from 5 pm to 3 am, then a block
              (T2 at least 4 F below the 8 m air) switches on after 3 am and holds without a break for 2 h or more up
              to 7 am; among those, the most negative 7 am T2 residual (T2 minus a linear fit on height over the cells
              above 2,500 m, as scripts/overnight/analyse.py).
  windy ridge above 2,500 m, 10 cells from the edge; 10 m wind of 3 m/s or more in every frame from 3 to 7 am in
              both runs; higher than its 7 x 7-cell (2.3 km) neighbourhood mean by 20 m or more; within 150 m of the
              calm cell's height and 5 km of it; of those, the windiest (mean 10 m speed 3-7 am, both runs).
              (The nearest such cell, one row south, sits inside the same cold patch in YSU; the share of the
              candidates with a block at 7 am is written to decouple_numbers.json.)
Temperatures: theta at the model levels -> T = theta (P / 1000 hPa)^(R/cp), R/cp = 287/1004.5 as WRF. Heights above
ground: level height Z minus the cell's HGT. 10 m wind: |(U10, V10)|, in mph. Times between the 15-min output frames
are filled with a monotone cubic (PCHIP) through the frames; no value is invented beyond the frames' range.
Class means (calm = mountain cells with 10 m wind < 1 m/s at 7 am, each run's own wind) are recomputed here and checked
against figures/overnight/numbers.json.
"""
from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import shutil
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "nest_stills"))
import make_stills as ms  # noqa: E402  (projection, grid, hillshade, places, scale bar; not edited)

fs, mm = ms.fs, ms.mm
import matplotlib  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
from scipy.interpolate import PchipInterpolator  # noqa: E402
from scipy.ndimage import uniform_filter  # noqa: E402

RUNS = ROOT / "pilot" / "overnight"
OUT = ROOT / "figures" / "explainers"
PREV = OUT / "previous"
NUMS = ROOT / "figures" / "overnight" / "numbers.json"
FFMPEG_PY = Path("/home/christopherren/sw_rain_2026/.venv_video/bin/python")
RCP = 287.0 / 1004.5
MPH = 2.2369363
MTN_M, CALM, WINDY = 2500.0, 1.0, 3.0
EDGE = 10
TAGS = {"t1-bref": "YSU (reference)", "t3-bmyj": "MYJ"}
C_CALM, C_RIDGE = "#463480", "#26ad81"           # well-separated viridis samples
INK, INK2, INK3 = ms.INK, ms.INK2, ms.INK3
FIG_W, FIG_H, VID_DPI = 12.8, 7.2, 150           # 1920 x 1080
FPS = 30
T0 = datetime(2026, 12, 6, 0)                    # 00 UTC = 5 pm MST Sat 5 Dec
I7 = 56                                          # frame index of 14 UTC = 7 am MST
I3 = 40                                          # 10 UTC = 3 am MST


def kf(t):
    return np.asarray(t, float) * 9 / 5 - 459.67


# ---------------------------------------------------------------------------------------------- data
def load(tag):
    s = np.load(RUNS / tag / f"{tag}_d02_sfc.npz")
    lo = np.load(RUNS / tag / f"{tag}_d02_low.npz")
    st = np.load(RUNS / tag / f"{tag}_d02_static.npz")
    t = [ms.utc(f) for f in s["files"]]
    assert len(t) == 61 and t[0] == T0 and t[-1] == T0 + timedelta(hours=15), tag
    assert np.array_equal(st["XLAT"], ms.D2["XLAT"][0]), tag
    d = {k: s[k].astype(float) for k in ("T2", "TSK", "U10", "V10")}
    d.update({k: lo[k].astype(float) for k in ("T", "P", "Z")})
    d["HGT"] = st["HGT"].astype(float)
    d["air"] = d["T"] * (d["P"] / 1e5) ** RCP                      # K, lowest five levels
    d["spd"] = np.hypot(d["U10"], d["V10"])
    d["gap_f"] = (d["T2"] - d["air"][:, 0]) * 1.8                  # T2 minus the lowest-level air, F
    return d


D = {tag: load(tag) for tag in TAGS}
H = D["t1-bref"]["HGT"]
assert np.array_equal(H, D["t3-bmyj"]["HGT"])
MTN = H > MTN_M
NY, NX = H.shape
INNER = np.zeros_like(MTN)
INNER[EDGE:NY - EDGE, EDGE:NX - EDGE] = True


def resid(tag, i):
    f = kf(D[tag]["T2"][i])
    A = np.c_[np.ones(MTN.sum()), H[MTN]]
    c, *_ = np.linalg.lstsq(A, f[MTN], rcond=None)
    return f - (c[0] + c[1] * H)


def class_means():
    nums = json.loads(NUMS.read_text())
    out = {}
    for tag in TAGS:
        d = D[tag]
        calm = MTN & (d["spd"][I7] < CALM)
        windy = MTN & (d["spd"][I7] >= WINDY)
        r = resid(tag, I7)
        out[tag] = dict(n_calm=int(calm.sum()), calm_gap_f=float(d["gap_f"][I7][calm].mean()),
                        windy_gap_f=float(d["gap_f"][I7][windy].mean()),
                        resid_sd_f=float(r[MTN].std()),
                        r_wind=float(np.corrcoef(r[MTN], d["spd"][I7][MTN])[0, 1]))
        ref = nums["decoupling"][tag]["seven_am"]
        assert out[tag]["n_calm"] == ref["n_calm"], (tag, out[tag]["n_calm"], ref["n_calm"])
        assert abs(out[tag]["calm_gap_f"] - ref["t2_minus_t1"]["calm"]) < 1e-3, tag
        assert abs(out[tag]["windy_gap_f"] - ref["t2_minus_t1"]["windy"]) < 1e-3, tag
        b = nums["blockiness"][tag]["14"]
        assert abs(out[tag]["resid_sd_f"] - b["sd_f"]) < 1e-3 and abs(out[tag]["r_wind"] - b["r_wind"]) < 1e-3, tag
    return out


def choose_cells():
    a, b = D["t1-bref"], D["t3-bmyj"]
    r7 = resid("t1-bref", I7)
    gap = a["gap_f"]
    calm_both = MTN & INNER & (a["spd"][I7] < CALM) & (b["spd"][I7] < CALM)
    quiet_before = np.abs(gap[:I3 + 1]).max(0) < 2.0                # 5 pm .. 3 am: no block
    blk = gap < -4.0
    run = np.zeros_like(H, dtype=int)                               # frames of block, unbroken, ending at 7 am
    for i in range(I7, I3, -1):
        alive = blk[i] & (run == (I7 - i))
        run = np.where(alive, run + 1, run)
    long_block = run >= 9                                           # 9 frames = 7 am back to 5 am: 2 h or more
    ok = calm_both & quiet_before & long_block
    assert ok.any()
    cand = np.argwhere(ok)
    k = int(np.argmin(r7[ok]))
    ci, cj = map(int, cand[k])
    onset = int(I7 - run[ci, cj] + 1)
    tpi = H - uniform_filter(H, 7, mode="nearest")
    windy_all = np.ones_like(MTN)
    for d in (a, b):
        windy_all &= (d["spd"][I3:I7 + 1] >= WINDY).all(0)
    ii, jj = np.mgrid[0:NY, 0:NX]
    dist_km = np.hypot(ii - ci, jj - cj) * ms.G2.dx
    ridge = MTN & INNER & windy_all & (tpi >= 20.0) & (np.abs(H - H[ci, cj]) <= 150.0) & (dist_km <= 5.0)
    assert ridge.any()
    mean_wind = (a["spd"][I3:I7 + 1].mean(0) + b["spd"][I3:I7 + 1].mean(0)) / 2
    rr = np.argwhere(ridge)
    ri, rj = map(int, rr[int(np.argmax(mean_wind[ridge]))])
    blocked_share = float((gap[I7][ridge] < -4.0).mean())          # how often a windy ridge here blocks (YSU, 7 am)
    xy = lambda i, j: (float(ms.XC2[j]), float(ms.YC2[i]))  # noqa: E731
    near = lambda i, j: ms.nearest_place(*xy(i, j))  # noqa: E731
    info = dict(
        calm=dict(cell=[ci, cj], xy_km=xy(ci, cj), hgt_m=round(float(H[ci, cj])), where=near(ci, cj),
                  resid_7am_f=round(float(r7[ci, cj]), 2), n_candidates=int(ok.sum()),
                  n_calm_both=int(calm_both.sum()), block_onset_mst=ms.mst(T0 + timedelta(minutes=15 * onset), False)),
        ridge=dict(cell=[ri, rj], xy_km=xy(ri, rj), hgt_m=round(float(H[ri, rj])), where=near(ri, rj),
                   tpi_m=round(float(tpi[ri, rj]), 1), dist_km=round(float(dist_km[ri, rj]), 2),
                   mean_wind_3to7_ms=round(float(mean_wind[ri, rj]), 2), n_candidates=int(ridge.sum()),
                   candidates_blocked_7am_ysu=round(blocked_share, 3), resid_7am_f=round(float(r7[ri, rj]), 2)))
    return (ci, cj), (ri, rj), info


CM = class_means()
CALM_CELL, RIDGE_CELL, CELLS = choose_cells()


def series(tag, cell):
    d = D[tag]
    i, j = cell
    return dict(air=kf(d["air"][:, :, i, j]), z=d["Z"][:, :, i, j] - d["HGT"][i, j], t2=kf(d["T2"][:, i, j]),
                tsk=kf(d["TSK"][:, i, j]), mph=d["spd"][:, i, j] * MPH, gap=d["gap_f"][:, i, j])


S = {(tag, c): series(tag, cell) for tag in TAGS for c, cell in (("calm", CALM_CELL), ("ridge", RIDGE_CELL))}
TT = np.arange(61, dtype=float)                                     # frame index = quarter hours since 5 pm
SPL = {k: {f: PchipInterpolator(TT, v, axis=0) for f, v in s.items()} for k, s in S.items()}


def cell_numbers():
    out = {}
    for (tag, c), s in S.items():
        out[f"{tag} {c}"] = {
            "7am": dict(t2_f=round(float(s["t2"][I7]), 1), air8m_f=round(float(s["air"][I7, 0]), 1),
                        gap_f=round(float(s["gap"][I7]), 1), tsk_f=round(float(s["tsk"][I7]), 1),
                        wind_mph=round(float(s["mph"][I7]), 1), z1_agl_m=round(float(s["z"][I7, 0]), 1)),
            "3am": dict(t2_f=round(float(s["t2"][I3]), 1), air8m_f=round(float(s["air"][I3, 0]), 1),
                        gap_f=round(float(s["gap"][I3]), 1), wind_mph=round(float(s["mph"][I3]), 1)),
            "air8m_range_3to7_f": [round(float(s["air"][I3:I7 + 1, 0].min()), 1),
                                   round(float(s["air"][I3:I7 + 1, 0].max()), 1)],
            "t2_min_3to7_f": round(float(s["t2"][I3:I7 + 1].min()), 1)}
    return out


# ---------------------------------------------------------------------------------------------- timeline
HOLD0, HOLD1, PER_Q = 1.0, 2.5, 0.29             # s at the start and end; s per 15-min frame
NFRAMES = int(round((HOLD0 + 60 * PER_Q + HOLD1) * FPS))
KEYS = [("k1_2am", 36.0), ("k2_415am", 45.0), ("k3_7am", 56.0)]


def model_time(n):
    t = n / FPS
    return float(np.clip((t - HOLD0) / PER_Q, 0, 60))


def clock(q):
    m = 15 * round(q)                    # the nearest output time: the clock steps in the model's 15-min frames
    t = T0 + timedelta(minutes=m)
    return ms.mst(t, False), f"{(t - timedelta(hours=7)):%a} {(t - timedelta(hours=7)).day} {(t - timedelta(hours=7)):%b}"


# ---------------------------------------------------------------------------------------------- axes limits (fixed)
_all_t = np.concatenate([np.r_[s["air"].ravel(), s["t2"], s["tsk"]] for s in S.values()])
TLO, THI = float(np.floor(_all_t.min() / 5) * 5), float(np.ceil(_all_t.max() / 5) * 5)
ZTOP = 115.0
assert max(float(s["z"].max()) for s in S.values()) < ZTOP
_g = np.concatenate([s["gap"] for s in S.values()])
GLO, GHI = float(np.floor(_g.min() / 2) * 2 - 1), 2.0


def fmt_f(v):
    return ms.minus(f"{v:+.1f}") if abs(v) >= .05 else "0.0"


def draw(q, dpi=VID_DPI, gate=False):
    fig = plt.figure(figsize=(FIG_W, FIG_H), dpi=dpi)
    pw, gapw, x0 = 3.55, .55, .78
    for n, tag in enumerate(TAGS):
        xl = x0 + n * (pw + gapw)
        ax = ms.inch_axes(fig, xl, 2.98, pw, 3.55)
        ax.set_axis_on()
        ax.set_xlim(TLO, THI)
        ax.set_ylim(-3, ZTOP)
        for sp in ax.spines.values():
            sp.set_visible(False)
        ax.tick_params(length=0, labelsize=12.5, colors=INK2, pad=4)
        for lab in ax.get_xticklabels() + ax.get_yticklabels():
            lab.set_fontproperties(mm.font(12.5))
        ax.set_xticks(np.arange(TLO, THI + .1, 10))
        ax.set_xticklabels([ms.minus(f"{v:g}") for v in np.arange(TLO, THI + .1, 10)], fontproperties=mm.font(12.5))
        ax.set_yticks([0, 25, 50, 75, 100])
        ax.set_yticklabels(["0", "25", "50", "75", "100"] if n == 0 else [], fontproperties=mm.font(12.5))
        ax.grid(axis="both", color="#e6e4df", lw=.8, zorder=0)
        ax.axhline(0, color=INK3, lw=1.0, zorder=1)
        if n == 0:
            ax.set_ylabel("Height above ground (m)", fontproperties=mm.font(13.5), color=INK2, labelpad=8)
        ax.set_xlabel("Temperature (°F)", fontproperties=mm.font(13.5), color=INK2, labelpad=6)
        fig.text(xl / FIG_W, (2.98 + 3.55 + .6) / FIG_H, TAGS[tag], ha="left", va="top", color=INK,
                 fontproperties=mm.font(17, "SemiBold"))
        rows = []
        for c, col in (("calm", C_CALM), ("ridge", C_RIDGE)):
            sp = SPL[(tag, c)]
            air, z = sp["air"](q), sp["z"](q)
            t2, tsk = float(sp["t2"](q)), float(sp["tsk"](q))
            ax.plot(air, z, color=col, lw=2.6, zorder=4, solid_capstyle="round")
            ax.plot(air, z, ls="none", marker="o", ms=5.5, color=col, mec="white", mew=.8, zorder=5)
            ax.plot([air[0], t2], [z[0], 2.0], color=col, lw=1.3, ls=(0, (2, 2)), zorder=3)
            ax.plot([t2], [2.0], ls="none", marker="o", ms=11.5, color=col, mec="white", mew=1.4, zorder=7)
            ax.plot([tsk], [0.0], ls="none", marker="D", ms=8.5, mfc="white", mec=col, mew=2.0, zorder=6)
            rows.append((c, col, t2 - air[0]))
        # 2 m minus 8 m air, per cell, in fixed places
        ax.text(.03, .985, "2 m minus 8 m air", transform=ax.transAxes, ha="left", va="top", color=INK2,
                fontproperties=mm.font(12.5), path_effects=mm.halo(3.0))
        for k, (c, col, g) in enumerate(rows):
            ax.text(.03, .905 - k * .08, f"{'Calm cell' if c == 'calm' else 'Windy ridge'}  {fmt_f(g * 1.0)} °F",
                    transform=ax.transAxes, ha="left", va="top", color=col, fontproperties=mm.font(13, "SemiBold"),
                    path_effects=mm.halo(3.0))
        # the night so far: 2 m minus 8 m air
        sx = ms.inch_axes(fig, xl, .62, pw, 1.32)
        sx.set_axis_on()
        for spn in sx.spines.values():
            spn.set_visible(False)
        sx.set_xlim(0, 60)
        sx.set_ylim(GLO, GHI)
        sx.axhline(0, color=INK3, lw=1.0, zorder=1)
        sx.set_yticks([v for v in (-10, -5, 0) if GLO <= v <= GHI])
        sx.set_yticklabels([ms.minus(f"{v:g}") for v in sx.get_yticks()] if n == 0 else [],
                           fontproperties=mm.font(12.5))
        sx.set_xticks([8, 24, 40, 56])
        sx.set_xticklabels(["7 pm", "11 pm", "3 am", "7 am"], fontproperties=mm.font(12.5))
        sx.tick_params(length=0, colors=INK2, pad=4)
        sx.grid(axis="y", color="#e6e4df", lw=.8, zorder=0)
        if n == 0:
            sx.set_ylabel("°F", fontproperties=mm.font(13.5), color=INK2, labelpad=8)
            fig.text(xl / FIG_W, (.62 + 1.32 + .36) / FIG_H, "2 m minus 8 m air, through the night", ha="left",
                     va="top", color=INK, fontproperties=mm.font(14, "SemiBold"))
        qq = np.linspace(0, q, max(2, int(q * 6) + 2))
        for c, col in (("calm", C_CALM), ("ridge", C_RIDGE)):
            g = S[(tag, c)]["gap"]
            sx.plot(TT, g, color=col, lw=1.0, alpha=.22, zorder=2)
            sx.plot(qq, SPL[(tag, c)]["gap"](qq), color=col, lw=2.2, zorder=3)
            sx.plot([q], [float(SPL[(tag, c)]["gap"](q))], ls="none", marker="o", ms=6.5, color=col, mec="white",
                    mew=1.0, zorder=4)
        sx.axvline(q, color=INK3, lw=.9, zorder=1)
    # right column: clock, key, wind, map
    rx = 9.15
    tm, day = clock(q)
    fig.text(rx / FIG_W, 1 - .2 / FIG_H, f"{tm} MST", ha="left", va="top", color=INK, fontproperties=mm.font(26, "SemiBold"))
    fig.text(rx / FIG_W, 1 - .78 / FIG_H, day, ha="left", va="top", color=INK2, fontproperties=mm.font(14))
    kx = ms.inch_axes(fig, rx, 4.3, FIG_W - rx - .05, 1.78)
    y = 1.62
    for c, col, lab, mk, msz in (("calm", C_CALM, "Calm cell", "o", 8.5), ("ridge", C_RIDGE, "Windy ridge", "^", 9.5)):
        kx.plot([0, .42], [y, y], color=col, lw=2.6)
        kx.plot([.21], [y], ls="none", marker=mk, ms=msz, color=col, mec="white", mew=1.2)
        kx.text(.55, y, lab, ha="left", va="center", color=INK, fontproperties=mm.font(13.5))
        y -= .32
    y -= .06
    kx.plot([.21], [y], ls="none", marker="o", ms=11.5, color=INK2, mec="white", mew=1.4)
    kx.text(.55, y, "2 m air (T2)", ha="left", va="center", color=INK, fontproperties=mm.font(13.5))
    y -= .32
    kx.plot([.21], [y], ls="none", marker="D", ms=8.5, mfc="white", mec=INK2, mew=2.0)
    kx.text(.55, y, "Ground skin (TSK)", ha="left", va="center", color=INK, fontproperties=mm.font(13.5))
    y -= .32
    kx.plot([.02, .4], [y, y], color=INK2, lw=2.0)
    kx.plot([.21], [y], ls="none", marker="o", ms=5.5, color=INK2, mec="white", mew=.8)
    kx.text(.55, y, "Model levels, 8–100 m", ha="left", va="center", color=INK, fontproperties=mm.font(13.5))
    # 10 m wind table
    wx = ms.inch_axes(fig, rx, 3.22, FIG_W - rx - .05, .98)
    wx.text(0, .9, "10 m wind (mph)", ha="left", va="top", color=INK2, fontproperties=mm.font(13))
    cols = {"t1-bref": 1.95, "t3-bmyj": 2.9}
    for tag, xx in cols.items():
        wx.text(xx, .9, "YSU" if tag == "t1-bref" else "MYJ", ha="right", va="top", color=INK2,
                fontproperties=mm.font(13))
    for k, (c, col, lab) in enumerate((("calm", C_CALM, "Calm cell"), ("ridge", C_RIDGE, "Windy ridge"))):
        yy = .52 - k * .34
        wx.text(0, yy, lab, ha="left", va="center", color=col, fontproperties=mm.font(13, "SemiBold"))
        for tag, xx in cols.items():
            v = float(SPL[(tag, c)]["mph"](q))
            wx.text(xx, yy, f"{v:.0f}", ha="right", va="center", color=INK, fontproperties=mm.font(13.5))
    inset(fig, rx, .1, 2.2)
    if gate:
        qa = fs.text_gate(fig)
        return fig, qa
    return fig, None


_INSET = {}


def inset(fig, x0, y0, w):
    ax, h = ms.map_axes(fig, x0, y0 + .42, w)
    key = (fig.dpi, round(w, 3))
    if key not in _INSET:
        nx, ny = ms.ax_pixels(fig, ax)
        X, Y = ms.pixel_xy(nx, ny)
        _INSET[key] = ms.base_rgb(X, Y)[0]
    ms.show(ax, _INSET[key])
    for sp in ax.spines.values():
        sp.set_visible(False)
    ax.add_patch(matplotlib.patches.Rectangle((ms.X0, ms.Y0), ms.FW, ms.FH, fill=False, ec=INK3, lw=.8, zorder=30))
    cx, cy = CELLS["calm"]["xy_km"]
    rx_, ry_ = CELLS["ridge"]["xy_km"]
    ax.plot([cx], [cy], ls="none", marker="o", ms=9, color=C_CALM, mec="white", mew=1.4, zorder=25)
    ax.plot([rx_], [ry_], ls="none", marker="^", ms=10, color=C_RIDGE, mec="white", mew=1.4, zorder=26)
    p = ms.PLACES["Santa Fe"]["xy"]
    ax.plot([p[0]], [p[1]], ls="none", marker="o", ms=5.5, color=INK, mec="white", mew=1.0, zorder=24)
    ax.text(p[0] - 1.6, p[1], "Santa Fe", ha="right", va="center", color=INK, fontproperties=mm.font(12, "SemiBold"),
            path_effects=mm.halo(2.6), zorder=27)
    kax = ms.inch_axes(fig, x0, y0, w + .7, .42)
    ms.scale_bar(kax, .02, .27, 10, w, .8)
    nax = ms.inch_axes(fig, x0 + w + .18, y0 + .42, .5, .8)
    ms.north_arrow(nax, .2, .05, .4, .8)
    return ax


# ---------------------------------------------------------------------------------------------- outputs
def frame_bytes(n):
    fig, _ = draw(model_time(n))
    fig.canvas.draw()
    buf = np.asarray(fig.canvas.buffer_rgba())[..., :3].copy()
    plt.close(fig)
    assert buf.shape == (1080, 1920, 3), buf.shape
    return buf.tobytes()


def ffmpeg():
    return subprocess.run([str(FFMPEG_PY), "-I", "-c", "import imageio_ffmpeg as i; print(i.get_ffmpeg_exe())"],
                          check=True, capture_output=True, text=True).stdout.strip()


def keep(p, rnd):
    if p.exists():
        PREV.mkdir(parents=True, exist_ok=True)
        shutil.move(str(p), PREV / f"{p.stem}_r{rnd - 1}{p.suffix}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--round", type=int, default=1)
    ap.add_argument("--keys-only", action="store_true")
    ap.add_argument("--workers", type=int, default=8)
    a = ap.parse_args()
    fs.configure(14)
    OUT.mkdir(parents=True, exist_ok=True)
    report = dict(cells=CELLS, class_means_7am=CM, cell_numbers=cell_numbers(),
                  limits=dict(temp_f=[TLO, THI], z_top_m=ZTOP, gap_f=[GLO, GHI]), keys={})
    for name, q in KEYS:
        p = OUT / f"decouple_{name}.png"
        keep(p, a.round)
        fig, qa = draw(q, dpi=2400 / FIG_W, gate=True)
        fig.savefig(p, dpi=2400 / FIG_W, facecolor="white")
        plt.close(fig)
        report["keys"][name] = dict(model_frame=q, mst=clock(q)[0], file=str(p), gate=qa)
        print(name, qa, flush=True)
    for q in np.linspace(0, 60, 13):                                  # text gate across the night at video size
        fig, qa = draw(float(q), gate=True)
        plt.close(fig)
    if not a.keys_only:
        out = OUT / "decouple.mp4"
        keep(out, a.round)
        cmd = [ffmpeg(), "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "1920x1080",
               "-framerate", str(FPS), "-i", "-", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18",
               "-preset", "slow", "-movflags", "+faststart", str(out)]
        t0 = time.time()
        enc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
        with mp.get_context("fork").Pool(min(a.workers, 8)) as pool:
            for n, b in enumerate(pool.imap(frame_bytes, range(NFRAMES), chunksize=4)):
                enc.stdin.write(b)
                if n % 120 == 0:
                    print(f"frame {n}/{NFRAMES} {time.time() - t0:.0f}s", flush=True)
        enc.stdin.close()
        assert enc.wait() == 0
        report["video"] = dict(file=str(out), frames=NFRAMES, fps=FPS, seconds=round(NFRAMES / FPS, 2),
                               mb=round(out.stat().st_size / 1e6, 2), wall_s=round(time.time() - t0))
        print(json.dumps(report["video"]), flush=True)
    (OUT / "decouple_numbers.json").write_text(json.dumps(report, indent=1, default=str) + "\n")
    print(json.dumps(dict(cells=CELLS, class_means_7am=CM), indent=1))


if __name__ == "__main__":
    main()
