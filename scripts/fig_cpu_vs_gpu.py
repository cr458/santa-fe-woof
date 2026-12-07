#!/usr/bin/env python3
"""Schematic: how WRF runs on CPUs against how WOOF runs on one GPU, with our measured 6 h pilot timeline.

    /home/christopherren/sw_rain_2026/.venv/bin/python -I scripts/fig_cpu_vs_gpu.py

House diagram grammar (02_how_steering_works.png): short bold section labels, flat #e6e4df blocks with Inter text,
one #463480 accent for the focal element, thin #555550 arrows, unboxed annotations, white canvas, no headline.
Every number is read from pilot/pilot_6h_timings.json at render time.
"""
import json, sys
from pathlib import Path

sys.path.insert(0, "/home/christopherren/aeromancy_p1b_figures_20261020")
import figstyle as fs  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.collections import LineCollection  # noqa: E402
from matplotlib.patches import FancyBboxPatch, Rectangle  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
T = json.loads((ROOT / "pilot/pilot_6h_timings.json").read_text())
NX, NY = T["grid"]["nx"], T["grid"]["ny"]
COLS = NX * NY
ST = T["stages_s"]
assert COLS == 21472, COLS
assert T["go_total_s"] >= sum(ST.values()), (T["go_total_s"], ST)
per_step = ST["forecast_gpu_6h"] / T["outer_steps_6h"]
dt_lo, dt_hi = T["adaptive_dt_s"]
busy = min(T["gpu_util_pct_during_forecast"])
mem_used = T["gpu_mem_used_mib"] / 1024
mem_total = T["gpu_mem_total_mib"] / 1024

ACCENT, FAINT, GREY = "#463480", fs.FAINT, fs.CONTROL
B = fs.BASE
SEC, BLK, ANN, SMALL = B * 1.1, B * .92, B * .86, B * .78

fs.configure()
W, H = 12.0, 17.2
fig = fs.new_fig(H)
ax = fig.add_axes([0, 0, 1, 1])
ax.set_xlim(0, W)
ax.set_ylim(H, 0)
ax.axis("off")
L = 0.25                      # left edge of everything
RX = 4.85                     # right column starts here
BW = 3.55
ANNX = RX + BW + 0.3


def block(x, y, w, h, text, accent=False, size=BLK, weight="normal", align="center"):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0,rounding_size=0.07", lw=0,
                                fc=ACCENT if accent else FAINT, zorder=2))
    tx = x + w / 2 if align == "center" else x + 0.22
    ax.text(tx, y + h / 2, text, ha=align, va="center", fontsize=size, color="white" if accent else fs.INK,
            fontweight=weight, linespacing=1.35, zorder=3)


def arrow(x0, y0, x1, y1, both=False, lw=1.6):
    ax.annotate("", xy=(x1, y1), xytext=(x0, y0), zorder=4,
                arrowprops={"arrowstyle": "<|-|>" if both else "-|>", "lw": lw, "color": fs.INK2,
                            "shrinkA": 0, "shrinkB": 0, "mutation_scale": 16})


def section(y, text):
    ax.text(L, y, text, ha="left", va="top", fontsize=SEC, fontweight="semibold", color=fs.INK)


DW = 3.95
DH = DW * NY / NX

# ---------------------------------------------------------------- 1. WRF on CPUs
y1 = 0.25
section(y1, "WRF on CPUs")
top = y1 + 0.72
gx, gy, gap = 4, 3, 0.05
tw, th = (DW - gap * (gx - 1)) / gx, (DH - gap * (gy - 1)) / gy
for j in range(gy):
    for i in range(gx):
        x, y = L + i * (tw + gap), top + j * (th + gap)
        ax.add_patch(Rectangle((x, y), tw, th, lw=0, fc=FAINT, zorder=2))
        ax.text(x + tw / 2, y + th / 2, f"core {j * gx + i + 1}", ha="center", va="center",
                fontsize=SMALL, color=fs.INK2, zorder=3)
for (i, j, horiz) in [(0, 0, True), (2, 1, True), (1, 1, False), (3, 0, False)]:
    x, y = L + i * (tw + gap), top + j * (th + gap)
    if horiz:   # across the vertical edge to the right of tile (i, j)
        ex, ey = x + tw + gap / 2, y + th * 0.80
        arrow(ex - 0.2, ey, ex + 0.2, ey, both=True, lw=1.3)
    else:       # across the horizontal edge below tile (i, j)
        ex, ey = x + tw * 0.80, y + th + gap / 2
        arrow(ex, ey - 0.17, ex, ey + 0.17, both=True, lw=1.3)
mid1 = top + DH / 2
block(RX, mid1 - 0.55, BW, 1.1, "model state in the\ncomputer's memory")
arrow(RX - 0.08, mid1, L + DW + 0.12, mid1, both=True)
ax.text(ANNX, mid1, "each core walks its own tile;\nneighbours swap edge values\nevery step",
        ha="left", va="center", fontsize=ANN, color=fs.INK2, linespacing=1.4)

# ---------------------------------------------------------------- 2. WOOF on one GPU
y2 = top + DH + 0.7
section(y2, "WOOF on one GPU")
stack_top = y2 + 0.66
hc, ha_, ho, g = 0.95, 1.05, 0.75, 0.62
yc, ya, yo = stack_top, stack_top + hc + g, stack_top + hc + g + ha_ + g
bw = BW
block(RX, yc, bw, hc, "CPU (Rust): read HRRR, build\nterrain, start and boundary data", size=BLK * .95)
block(RX, ya, bw, ha_, f"model state stays on the card\n{mem_used:.1f} of {mem_total:.0f} GB", accent=True,
      weight="semibold")
block(RX, yo, bw, ho, "output: hourly files and maps", size=BLK * .95)
cx = RX + bw / 2
arrow(cx, yc + hc + 0.04, cx, ya - 0.04)
arrow(cx, ya + ha_ + 0.04, cx, yo - 0.04)
ax.text(cx + 0.14, yc + hc + g / 2, "start state, then boundary data as it is built", ha="left", va="center", fontsize=SMALL, color=fs.INK3)
ax.text(cx + 0.14, ya + ha_ + g / 2, "only when writing output", ha="left", va="center", fontsize=SMALL,
        color=fs.INK3)
mid2 = ya + ha_ / 2
ltop = mid2 - DH / 2
nx_s, ny_s = 44, 31
xs = L + (np.arange(nx_s) + 0.5) * DW / nx_s
ys = ltop + (np.arange(ny_s) + 0.5) * DH / ny_s
tick = 0.2 * DH / ny_s
segs = [[(x, y - tick), (x, y + tick)] for y in ys for x in xs]
ax.add_collection(LineCollection(segs, colors=fs.INK3, linewidths=1.1, zorder=2))
arrow(RX - 0.08, mid2, L + DW + 0.12, mid2, both=True)
ax.text(ANNX, mid2, f"one thread per column:\n{COLS:,} columns at once", ha="left", va="center",
        fontsize=ANN, color=fs.INK2, linespacing=1.4)

# ---------------------------------------------------------------- 3. One model step
y3 = yo + ho + 0.7
section(y3, "One model step, both versions")
rowc = y3 + 1.4
sw, sh, ag = 1.7, 0.85, 0.45
xs3 = [L + k * (sw + ag) for k in range(3)]
for k, x in enumerate(xs3):
    block(x, rowc - sh / 2, sw, sh, f"RK3 stage {k + 1}")
    for t in range(6):
        tx = x + 0.28 + t * (sw - 0.56) / 5
        ax.plot([tx, tx], [rowc + sh / 2 + 0.14, rowc + sh / 2 + 0.34], color=fs.INK2, lw=1.4,
                solid_capstyle="butt")
    if k < 2:
        arrow(x + sw + 0.06, rowc, x + sw + ag - 0.06, rowc)
ax.text(xs3[1] + sw / 2, rowc + sh / 2 + 0.47, "acoustic substeps inside each stage", ha="center", va="top",
        fontsize=SMALL, color=fs.INK3)
px = xs3[2] + sw + ag
arrow(xs3[2] + sw + 0.06, rowc, px - 0.06, rowc)
pw, ph = W - L - px, 1.75
ax.add_patch(FancyBboxPatch((px, rowc - ph / 2), pw, ph, boxstyle="round,pad=0,rounding_size=0.07", lw=0,
                            fc=FAINT, zorder=2))
ax.text(px + 0.25, rowc - ph / 2 + 0.24, "physics, column by column", ha="left", va="top", fontsize=BLK,
        fontweight="semibold", color=fs.INK, zorder=3)
ax.text(px + 0.25, rowc - ph / 2 + 0.72, "snow and cloud\nmixing near the ground", ha="left", va="top",
        fontsize=SMALL * 1.04, color=fs.INK, linespacing=1.45, zorder=3)
ax.text(px + 0.25 + 2.75, rowc - ph / 2 + 0.72, "sunlight and heat\nsoil and snow", ha="left", va="top",
        fontsize=SMALL * 1.04, color=fs.INK, linespacing=1.45, zorder=3)
ax.text(L, rowc + ph / 2 + 0.62,
        "Same equations. On the GPU each piece is a kernel run across every column at once,\n"
        "with small steps fused so the data is read once.", ha="left", va="top", fontsize=ANN, color=fs.INK2,
        linespacing=1.4)

# ---------------------------------------------------------------- 4. Our 6 h forecast on an L4
y4 = rowc + ph / 2 + 1.7
section(y4, "Our 6 h forecast on an L4")
by, bh = y4 + 1.25, 0.62
order = [("fetch_hrrr", "fetch HRRR", GREY), ("setup_cpu_build_start_and_boundaries", "CPU setup", GREY),
         ("forecast_gpu_6h", "GPU forecast", ACCENT), ("render_maps", "maps", GREY)]
span = sum(ST[k] for k, _, _ in order)
scale = 9.25 / span
x = L
ends = []
for k, name, col in order:
    w = ST[k] * scale
    ax.add_patch(Rectangle((x, by), w, bh, lw=0, fc=col, zorder=2))
    ax.plot([x, x], [by, by + bh], color="white", lw=2.2, zorder=3)
    if w > 1.5:
        ax.text(x + w / 2, by + bh / 2, f"{name} {ST[k] / 60:.1f} min", ha="center", va="center",
                fontsize=ANN, color="white" if col == ACCENT else fs.INK, zorder=4)
    else:
        ax.plot([x + w / 2, x + w / 2], [by - 0.04, by - 0.3], color=fs.INK3, lw=1, zorder=3)
        ax.text(x + w / 2, by - 0.36, f"{name} {ST[k]:.0f} s", ha="center" if x > L + 0.5 else "left",
                va="bottom", fontsize=SMALL, color=fs.INK2)
    ends.append(x + w)
    x += w
for m in range(0, int(span // 60) + 1, 2):
    tx = L + m * 60 * scale
    ax.plot([tx, tx], [by + bh + 0.06, by + bh + 0.16], color=fs.INK3, lw=1)
    ax.text(tx, by + bh + 0.22, f"{m}", ha="center", va="top", fontsize=SMALL, color=fs.INK3)
ax.text(L + 11 * 60 * scale, by + bh + 0.22, "min", ha="center", va="top", fontsize=SMALL, color=fs.INK3)
ax.text(ends[-1] + 0.22, by + bh / 2, f"{T['go_total_s'] / 60:.1f} min end to end,\nwith kernel compile",
        ha="left", va="center", fontsize=SMALL, color=fs.INK2, linespacing=1.35)
ax.text(L, by + bh + 0.75,
        f"{T['outer_steps_6h']:,} steps of {dt_lo}–{dt_hi} s  ·  about {per_step:.2f} s each  ·  GPU {busy}% busy",
        ha="left", va="top", fontsize=ANN, color=fs.INK2)

fs.save(fig, "wrf_cpu_vs_woof_gpu", ROOT / "figures")
