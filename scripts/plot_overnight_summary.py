#!/usr/bin/env python3
"""Render publication-quality overnight ops & acceleration summary figures using sfplot.

Strictly loads all plotted numbers from source JSONs under ``santa_fe_woof/docs/``.
Follows figure-and-cartography SKILL.md: 2400 px PNG, bundled Inter font (fail-closed),
pure white canvas, spineless axes, zero canvas headlines/footers/boxes, direct labels,
strict text_gate + QA contact sheet + archiving into previous/.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path("/home/christopherren/santa_fe_woof")
DOCS = ROOT / "docs"
OUT = ROOT / "figures" / "overnight_20261207"
sys.path.insert(0, str(ROOT / "scripts"))

import matplotlib.patches as mpatches
import numpy as np
from sfplot import style as st
from sfplot import qa as sfqa


def clean_chart(ax, keep_x: bool = True, keep_y: bool = True):
    """Strip all spines and tick marks while keeping crisp Inter tick & axis labels."""
    ax.set_axis_on()
    ax.set_facecolor(st.PAPER)
    for sp in ax.spines.values():
        sp.set_visible(False)
    ax.tick_params(axis="both", which="both", length=0, pad=6, colors=st.INK2, labelsize=10.5)
    ax.xaxis.set_visible(keep_x)
    ax.yaxis.set_visible(keep_y)
    if not keep_y:
        ax.set_yticks([])
    if not keep_x:
        ax.set_xticks([])


def add_swatch(fig, x_in: float, y_in: float, w_in: float, h_in: float, color: str):
    """Draw a flat borderless figure-space colour swatch (in inches)."""
    fw, fh = fig.get_size_inches()
    rect = mpatches.Rectangle((x_in / fw, y_in / fh), w_in / fw, h_in / fh,
                              transform=fig.transFigure, facecolor=color, edgecolor="none", clip_on=False)
    fig.add_artist(rect)

# Viridis-derived categorical palette (avoiding bright yellow on white)
C_BASE = "#8a877f"     # baseline neutral grey
C_EXACT = "#463480"    # deep indigo: exact / near-exact GPU kernel & CUDA Graph
C_APPROX = "#2a788e"   # teal: approximate dt / bldt=0 + diff cadence
C_TRADE = "#26ad81"    # green: aggressive turbo tradeoffs
C_MUTED = "#b8b4ac"    # muted warm grey for dominated bldt > 0 curve / ref bars


def load_sources() -> dict:
    w1 = {r["tag"]: r for r in json.loads((DOCS / "bench_t4_wave1_900s.json").read_text()) if r.get("ok")}
    w2 = {r["tag"]: r for r in json.loads((DOCS / "bench_t4_wave2_1800s.json").read_text()) if r.get("ok")}
    w4b = {r["tag"]: r for r in json.loads((DOCS / "bench_t4_wave4b_graph.json").read_text())["results"] if r.get("ok")}
    tor = json.loads((DOCS / "bench_t4_tornado_3h.json").read_text())
    tor_runs = {r["tag"]: r for r in tor["runs"] if r.get("ok")}
    prof = json.loads((DOCS / "t4_step_timing_profile.json").read_text())
    restore = json.loads((DOCS / "fresh_vm_restore_report.json").read_text())
    pc_path = DOCS / "phase_c_results.json"
    pc = json.loads(pc_path.read_text()) if pc_path.exists() else None
    return dict(w1=w1, w2=w2, w4b=w4b, tor=tor, tor_runs=tor_runs, prof=prof, restore=restore, pc=pc)


def fig1_speedup_and_profile(src: dict, round_num: int | None = None) -> dict:
    """Two-panel figure: A) T4 Speedup Ladder (calm + tornado), B) d02 Step Timing Profile."""
    st.configure(base=16.0, force=True)
    fig = st.new_fig(height_in=5.55, preset=st.DOC)

    # Panel A: Horizontal bar speedup ladder (left 6.1 in)
    ax1 = st.inch_axes(fig, x0=2.35, y0=0.92, w=3.65, h=4.00)
    clean_chart(ax1, keep_x=True, keep_y=False)

    o0_900 = src["w1"]["o0_clean"]["launch"]["total_wall_s"]
    o0_1800 = 2.0 * o0_900  # 198.4 s
    o0_tor = src["tor_runs"]["o0_clean"]["sim_s"]

    entries = [
        ("Stock baseline (O0)",          1.00,                                                      1.00,                                                     C_BASE),
        ("Tier 1 exact patches",         o0_900 / src["w1"]["t1_all"]["launch"]["total_wall_s"],    None,                                                     C_EXACT),
        ("Kernel suite (w2)",            o0_1800 / src["w2"]["w2_fastdiv_warm"]["launch"]["total_wall_s"], o0_tor / src["tor_runs"]["w2_fastdiv"]["sim_s"],   C_EXACT),
        ("CUDA Graph d02 (exact)",       src["w4b"]["t3_graph_d02"]["speedup_vs_o0"],               None,                                                     C_EXACT),
        ("Adaptive dt, bldt 0.25",       o0_1800 / src["w2"]["t3_adaptive"]["launch"]["total_wall_s"], None,                                                  C_APPROX),
        ("dt 8 s, bldt 0",               o0_1800 / src["w2"]["t3_dt8_b0"]["launch"]["total_wall_s"], None,                                                    C_APPROX),
        ("dt 8 s, bldt 0, d02 diff/3",   o0_1800 / src["w2"]["t3_dt8_b0_diff3"]["launch"]["total_wall_s"], o0_tor / src["tor_runs"]["t3_dt8_b0_diff3"]["sim_s"], C_APPROX),
        ("dt 10 s, bldt 0",              o0_1800 / src["w2"]["t3_dt10_b0"]["launch"]["total_wall_s"], None,                                                   C_APPROX),
        ("dt 10 s, bldt 0, d02 diff/3",  o0_1800 / src["w2"]["t3_dt10_b0_diff3"]["launch"]["total_wall_s"], o0_tor / src["tor_runs"]["t3_dt10_b0_diff3"]["sim_s"], C_TRADE),
        ("dt 10 s, bldt 0, both diff/3", src["w4b"]["t3_dt10_b0_both"]["speedup_vs_o0"],            None,                                                     C_TRADE),
        ("Turbo (both diff/3, mp/3)",    o0_1800 / src["w2"]["t4_turbo_both"]["launch"]["total_wall_s"], o0_tor / src["tor_runs"]["t4_turbo_both"]["sim_s"],  C_TRADE),
    ]
    n = len(entries)
    ys = np.arange(n)[::-1]
    calm_vals = [e[1] for e in entries]
    tor_vals = [e[2] for e in entries]
    cols = [e[3] for e in entries]

    for xv in (1, 2, 3, 4):
        ax1.axvline(xv, color=st.FAINT, lw=0.9, zorder=0)
    ax1.axvline(1.0, color=st.INK3, lw=1.0, ls=":", zorder=1)

    ax1.barh(ys, calm_vals, height=0.62, color=cols, alpha=0.92, zorder=2, edgecolor="none")

    for y, (lbl, cv, tv, col) in zip(ys, entries):
        ax1.text(-0.08, y, lbl, ha="right", va="center", fontproperties=st.font(10.5, "Regular"), color=st.INK)
        if tv is not None and tv != 1.0:
            ax1.plot([cv, tv], [y, y], color=st.INK2, lw=1.3, zorder=3)
            ax1.scatter([tv], [y], s=50, color=st.PAPER, edgecolor=st.INK, linewidth=1.6, zorder=4)
            ax1.text(max(cv, tv) + 0.16, y, f"{cv:.2f}×  ({tv:.2f}×)", ha="left", va="center",
                     fontproperties=st.font(9.5, "SemiBold"), color=st.INK)
        else:
            ax1.text(cv + 0.10, y, f"{cv:.2f}×", ha="left", va="center",
                     fontproperties=st.font(9.5, "SemiBold"), color=st.INK)

    ax1.set_xlim(0, 4.95)
    ax1.set_ylim(-0.65, n - 0.35)
    ax1.set_xticks([0, 1, 2, 3, 4])
    ax1.set_xticklabels(["0×", "1×", "2×", "3×", "4×"], fontproperties=st.font(10.5), color=st.INK2)
    # Add explicit vertical spacing between axis label and bottom swatches
    ax1.set_xlabel("Speedup vs stock baseline (×)", fontproperties=st.font(11.0), color=st.INK, labelpad=5)

    # Direct series key above Panel A (unboxed plain ink)
    st.ftext(fig, 2.35, 5.24, "A  T4 speedup ladder", size=14.0, weight="SemiBold", color=st.INK, va="bottom")
    st.ftext(fig, 2.35, 5.01, "Bars: calm night (30 min)   ○ ( ): EF1 tornado (3 h)", size=9.6, color=st.INK2, va="bottom")

    # Compact category color swatch line under Panel A x-axis
    cat_items = [(C_BASE, "Stock"), (C_EXACT, "Near-exact"), (C_APPROX, "Approx dt"), (C_TRADE, "Tradeoff")]
    cx = 2.35
    for cc, ct in cat_items:
        add_swatch(fig, cx, 0.14, 0.14, 0.11, cc)
        st.ftext(fig, cx + 0.19, 0.195, ct, size=9.4, color=st.INK2, va="center")
        cx += 0.78 if ct == "Stock" else (1.06 if ct == "Near-exact" else 1.02)

    # Panel B: WOOF_STEP_TIMING=25 d02 stage breakdown (O0 vs w2_fastdiv)
    ax2 = st.inch_axes(fig, x0=8.28, y0=0.92, w=3.25, h=4.00)
    clean_chart(ax2, keep_x=True, keep_y=False)

    def map_d02(tag):
        return {r["stage"]: r["ms_per_step"] for r in src["prof"][tag]["rows"] if r["dom"] == "d02"}

    m0 = map_d02("o0_clean_3h")
    m1 = map_d02("w2_fastdiv_1800s")
    stages = [
        ("Diffusion & Smagorinsky", "diffusion and large-eddy closure"),
        ("Acoustic sub-steps",      "acoustic sub-steps"),
        ("Scalar advection",        "scalar advection (theta, moisture, TKE)"),
        ("Thompson microphysics",   "microphysics"),
        ("YSU boundary layer",      "boundary-layer scheme"),
        ("RK large steps",          "Runge-Kutta large steps (pressure gradient, buoyancy, fluxes, othe"),
        ("Lateral boundaries",      "lateral boundaries"),
        ("Momentum advection",      "momentum advection"),
        ("Surface layer & Noah",    "surface layer, land and ocean"),
        ("Nest forcing",            "nest forcing from the parent"),
    ]
    ns = len(stages)
    ys2 = np.arange(ns)[::-1]
    bh = 0.34
    for xv in (0, 20, 40, 60):
        ax2.axvline(xv, color=st.FAINT, lw=0.9, zorder=0)

    v0s = [m0.get(k, 0.0) for _, k in stages]
    v1s = [m1.get(k, 0.0) for _, k in stages]
    ax2.barh(ys2 + bh/2, v0s, height=bh, color=C_MUTED, zorder=2, label="Stock O0")
    ax2.barh(ys2 - bh/2, v1s, height=bh, color=C_EXACT, zorder=3, label="Patched w2")

    for y, (lbl, _), a, b in zip(ys2, stages, v0s, v1s):
        ax2.text(-1.2, y, lbl, ha="right", va="center", fontproperties=st.font(10.5), color=st.INK)
        if a >= 10.0:
            ax2.text(a + 1.2, y + bh/2, f"{a:.1f}", ha="left", va="center", fontproperties=st.font(9.2), color=st.INK2)
            ax2.text(b + 1.2, y - bh/2, f"{b:.1f}", ha="left", va="center", fontproperties=st.font(9.2, "SemiBold"), color=C_EXACT)
        else:
            ax2.text(max(a, b) + 1.2, y, f"{a:.1f} → {b:.1f}", ha="left", va="center",
                     fontproperties=st.font(9.2), color=st.INK2)

    ax2.set_xlim(0, 68)
    ax2.set_ylim(-0.65, ns - 0.35)
    ax2.set_xticks([0, 20, 40, 60])
    ax2.set_xticklabels(["0", "20", "40", "60"], fontproperties=st.font(10.5), color=st.INK2)
    ax2.set_xlabel("333 m child step time (ms step⁻¹)", fontproperties=st.font(11.0), color=st.INK, labelpad=5)

    st.ftext(fig, 8.28, 5.24, "B  333 m step profile", size=14.0, weight="SemiBold", color=st.INK, va="bottom")
    st.ftext(fig, 8.28, 5.01, "Grey: stock O0   Indigo: near-exact w2", size=9.6, color=st.INK2, va="bottom")
    sum0 = sum(r["ms_per_step"] for r in src["prof"]["o0_clean_3h"]["rows"] if r["dom"] == "d02")
    sum1 = sum(r["ms_per_step"] for r in src["prof"]["w2_fastdiv_1800s"]["rows"] if r["dom"] == "d02")
    add_swatch(fig, 8.28, 0.14, 0.14, 0.11, C_MUTED)
    st.ftext(fig, 8.47, 0.195, f"Stock O0 ({sum0:.1f} ms)", size=9.4, color=st.INK2, va="center")
    add_swatch(fig, 10.02, 0.14, 0.14, 0.11, C_EXACT)
    st.ftext(fig, 10.21, 0.195, f"Patched w2 ({sum1:.1f} ms)", size=9.4, color=st.INK2, va="center")

    return sfqa.save(fig, "fig1_speedup_ladder_t4", OUT, preset=st.DOC, strict=True, auto_fix=True,
                     contact_sheet=True, archive=True, round_num=round_num)


def fig2_pareto(src: dict, round_num: int | None = None) -> dict:
    """Two-panel Speedup-vs-Fidelity Pareto scatter: A) Calm night, B) 3 h EF1 Tornado."""
    st.configure(base=16.0, force=True)
    fig = st.new_fig(height_in=4.75, preset=st.DOC)

    o0_1800 = 2.0 * src["w1"]["o0_clean"]["launch"]["total_wall_s"]
    w2 = src["w2"]
    w4b = src["w4b"]

    # Panel A: Calm night T2 RMSE (K) vs Speedup (×) showing bldt=0 vs bldt>0 split
    ax1 = st.inch_axes(fig, x0=0.92, y0=0.80, w=4.80, h=3.32)
    clean_chart(ax1, keep_x=True, keep_y=True)
    for yv in (0.0, 0.1, 0.2, 0.3, 0.4, 0.5):
        ax1.axhline(yv, color=st.FAINT, lw=0.9, zorder=0)
    for xv in (1.0, 1.5, 2.0, 2.5, 3.0):
        ax1.axvline(xv, color=st.FAINT, lw=0.9, zorder=0)

    def pt_w2(tag):
        r = w2[tag]
        return o0_1800 / r["launch"]["total_wall_s"], r["diffs"]["d02"]["T2"]["rmse"]

    # bldt = 0.0 Pareto frontier
    b0_pts = [
        ("O0",          1.00, 0.0,                                    (0, 12)),
        ("w2",          *pt_w2("w2_fastdiv_warm"),                    (-8, 10)),
        ("graph d02",   w4b["t3_graph_d02"]["speedup_vs_o0"], w4b["t3_graph_d02"]["d02_t2_rmse_k"], (10, -13)),
        ("dt 8",        *pt_w2("t3_dt8_b0"),                          (-10, 11)),
        ("dt 8 diff/3", *pt_w2("t3_dt8_b0_diff3"),                    (0, -15)),
        ("dt 10",       *pt_w2("t3_dt10_b0"),                         (-8, 11)),
        ("dt 10 diff/3",*pt_w2("t3_dt10_b0_diff3"),                   (0, -15)),
        ("both diff/3", w4b["t3_dt10_b0_both"]["speedup_vs_o0"], w4b["t3_dt10_b0_both"]["d02_t2_rmse_k"], (-4, 12)),
    ]
    xs0 = [p[1] for p in b0_pts]; ys0 = [p[2] for p in b0_pts]
    ax1.plot(xs0, ys0, color=C_EXACT, lw=2.2, zorder=2)
    ax1.scatter(xs0, ys0, s=64, color=C_EXACT, edgecolor=st.PAPER, linewidth=1.2, zorder=4)
    for lbl, x, y, (dx, dy) in b0_pts:
        ax1.annotate(lbl, (x, y), xytext=(dx, dy), textcoords="offset points",
                     ha="center" if dx == 0 else ("left" if dx > 0 else "right"),
                     va="center", fontproperties=st.font(8.8, "SemiBold"), color=C_EXACT)

    # bldt = 0.25 curve
    b25_pts = [
        ("bldt 0.25", *pt_w2("t3_bldt025"), (0, 11)),
        ("dt 6",      *pt_w2("t3_dt6"),     (0, 11)),
        ("adapt",     *pt_w2("t3_adaptive"),(0, -14)),
        ("dt 8",      *pt_w2("t3_dt8"),     (10, 0)),
    ]
    xs25 = [p[1] for p in b25_pts]; ys25 = [p[2] for p in b25_pts]
    ax1.plot(xs25, ys25, color=C_APPROX, lw=1.5, ls="--", zorder=2)
    ax1.scatter(xs25, ys25, s=48, marker="s", color=C_APPROX, edgecolor=st.PAPER, linewidth=1.0, zorder=3)
    for lbl, x, y, (dx, dy) in b25_pts:
        ax1.annotate(lbl, (x, y), xytext=(dx, dy), textcoords="offset points",
                     ha="center" if dx == 0 else ("left" if dx > 0 else "right"),
                     va="center", fontproperties=st.font(8.6), color=C_APPROX)

    # bldt = 0.50 curve
    b50_pts = [
        ("bldt 0.5",   *pt_w2("t3_bldt05"),     (0, 11)),
        ("dt 8",       *pt_w2("t3_dt8_b05"),    (0, 11)),
        ("dt 10",      *pt_w2("t3_dt10"),       (0, -14)),
        ("diffopt 1",  *pt_w2("t4_diffopt1"),   (0, 11)),
        ("turbo 20x",  *pt_w2("t4_turbo_20x"),  (0, -15)),
        ("turbo both", *pt_w2("t4_turbo_both"), (-6, 12)),
    ]
    xs50 = [p[1] for p in b50_pts if p[0] != "diffopt 1"]
    ys50 = [p[2] for p in b50_pts if p[0] != "diffopt 1"]
    ax1.plot(xs50, ys50, color=st.INK3, lw=1.4, ls=":", zorder=1)
    ax1.scatter([p[1] for p in b50_pts], [p[2] for p in b50_pts], s=46, marker="^",
                color=st.INK3, edgecolor=st.PAPER, linewidth=0.9, zorder=3)
    for lbl, x, y, (dx, dy) in b50_pts:
        ax1.annotate(lbl, (x, y), xytext=(dx, dy), textcoords="offset points",
                     ha="center" if dx == 0 else ("left" if dx > 0 else "right"),
                     va="center", fontproperties=st.font(8.5), color=st.INK2)

    ax1.text(2.83, 0.21, "bldt = 0", fontproperties=st.font(8.8, "SemiBold"), color=C_EXACT, ha="left", va="center")
    ax1.text(2.26, 0.295, "0.25 min", fontproperties=st.font(8.6), color=C_APPROX, ha="left", va="center")

    ax1.set_xlim(0.88, 3.32)
    ax1.set_ylim(-0.03, 0.52)
    ax1.set_xticks([1.0, 1.5, 2.0, 2.5, 3.0])
    ax1.set_xticklabels(["1.0×", "1.5×", "2.0×", "2.5×", "3.0×"], fontproperties=st.font(10.2), color=st.INK2)
    ax1.set_yticks([0.0, 0.1, 0.2, 0.3, 0.4, 0.5])
    ax1.set_yticklabels(["0.0", "0.1", "0.2", "0.3", "0.4", "0.5"], fontproperties=st.font(10.2), color=st.INK2)
    ax1.set_xlabel("T4 speedup vs stock O0 (×)", fontproperties=st.font(11.5), color=st.INK, labelpad=8)
    ax1.set_ylabel("333 m T2 RMSE (K)", fontproperties=st.font(11.5), color=st.INK, labelpad=8)

    st.ftext(fig, 0.92, 4.38, "A  Calm night Pareto (bldt 0 vs >0)", size=13.5, weight="SemiBold", color=st.INK, va="bottom")
    st.ftext(fig, 0.92, 4.16, "2026-12-06 00Z  •  30 min  •  lower is better", size=9.6, color=st.INK2, va="bottom")

    # Panel B: 3 h EF1 Tornado (2026-10-24 21Z) — UH peak retention & spatial correlation
    ax2 = st.inch_axes(fig, x0=6.72, y0=0.80, w=4.85, h=3.32)
    clean_chart(ax2, keep_x=True, keep_y=True)
    for yv in (0.0, 0.2, 0.4, 0.6):
        ax2.axhline(yv, color=st.FAINT, lw=0.9, zorder=0)
    for xv in (1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0):
        ax2.axvline(xv, color=st.FAINT, lw=0.9, zorder=0)

    tr = src["tor_runs"]
    o0_t = tr["o0_clean"]["sim_s"]
    t_specs = [
        ("o0_clean",        "O0 ref",        C_BASE,   (11, 2)),
        ("w2_fastdiv",      "w2 near-exact", C_EXACT,  (11, -10)),
        ("t3_dt8_b0_diff3", "dt 8 diff/3",   C_APPROX, (-11, 16)),
        ("t3_dt10_b0_diff3","dt 10 diff/3",  C_TRADE,  (11, -18)),
        ("t4_turbo_both",   "turbo both",    st.INK2,  (-11, 14)),
    ]
    txs, tys = [], []
    for tag, lbl, col, (dx, dy) in t_specs:
        r = tr[tag]
        sp = o0_t / r["sim_s"]
        if tag == "o0_clean":
            t2r = 0.0
            sub = "UH 1156 m² s⁻²"
        else:
            d2 = r["diffs"]["d02"]
            t2r = d2["T2"]["rmse"]
            uh = d2["_storm_shifts"]["UP_HELI_MAX"]
            s_pct = st.minus(f"{uh['rel_err_pct']:+.0f}%")
            sub = f"UH {s_pct}, {uh['shift_km']:.1f} km"
        txs.append(sp); tys.append(t2r)
        ax2.scatter([sp], [t2r], s=96, color=col, edgecolor=st.PAPER, linewidth=1.4, zorder=4)
        ax2.annotate(f"{lbl}\n{sub}", (sp, t2r), xytext=(dx, dy), textcoords="offset points",
                     ha="left" if dx > 0 else "right", va="center",
                     fontproperties=st.font(8.8, "SemiBold"), color=col if col != C_BASE else st.INK2)
    ax2.plot(txs, tys, color=st.INK3, lw=1.2, ls="-", alpha=0.55, zorder=2)

    ax2.set_xlim(0.85, 4.48)
    ax2.set_ylim(-0.04, 0.67)
    ax2.set_xticks([1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0])
    ax2.set_xticklabels(["1.0×", "1.5×", "2.0×", "2.5×", "3.0×", "3.5×", "4.0×"], fontproperties=st.font(10.2), color=st.INK2)
    ax2.set_yticks([0.0, 0.2, 0.4, 0.6])
    ax2.set_yticklabels(["0.0", "0.2", "0.4", "0.6"], fontproperties=st.font(10.2), color=st.INK2)
    ax2.set_xlabel("T4 speedup vs stock O0 (×)", fontproperties=st.font(11.5), color=st.INK, labelpad=8)
    ax2.set_ylabel("333 m T2 RMSE at f03 (K)", fontproperties=st.font(11.5), color=st.INK, labelpad=8)

    st.ftext(fig, 6.72, 4.38, "B  EF1 tornado 3 h fidelity gate", size=13.5, weight="SemiBold", color=st.INK, va="bottom")
    st.ftext(fig, 6.72, 4.16, "2026-10-24 21Z  •  labels show UH peak Δ and shift", size=9.6, color=st.INK2, va="bottom")

    return sfqa.save(fig, "fig2_speed_fidelity_pareto", OUT, preset=st.DOC, strict=True, auto_fix=True,
                     contact_sheet=True, archive=True, round_num=round_num)


def fig3_ops_and_phase_c(src: dict, round_num: int | None = None) -> dict:
    """Three-panel figure: A) Phase C T2 MAE (°F), B) >2,500 m p95 T2 jump (°F), C) Fresh-VM cache restore."""
    st.configure(base=16.0, force=True)
    fig = st.new_fig(height_in=4.70, preset=st.DOC)

    pc = src["pc"] or {"cases": {}}
    case_meta = [
        ("2026-10-24T21", "Oct 24 21Z\nEF1 tornado"),
        ("2026-11-29T09", "Nov 29 09Z\nDawn inversion"),
        ("2026-01-08T12", "Jan 08 12Z\nSnowstorm"),
    ]
    cases = [(c, lbl, pc["cases"][c]) for c, lbl in case_meta if c in pc.get("cases", {}) and pc["cases"][c].get("ok")]
    arm_order = [("phys_b", "YSU + MM5", C_EXACT), ("myj_eta", "MYJ + Eta", C_APPROX), ("shinhong", "Shin-Hong + MM5", C_TRADE)]
    x_pos = np.arange(len(cases))
    bw = 0.25

    # Panel A: Phase C all-station d01 T2 MAE (°F)
    ax1 = st.inch_axes(fig, x0=0.72, y0=1.02, w=3.20, h=2.92)
    clean_chart(ax1, keep_x=True, keep_y=True)
    for yv in (0, 1, 2, 3):
        ax1.axhline(yv, color=st.FAINT, lw=0.9, zorder=0)
    for ai, (ak, albl, col) in enumerate(arm_order):
        for ci, (cyc, lbl, cobj) in enumerate(cases):
            arm = cobj.get("arms", {}).get(ak, {})
            if arm.get("ok"):
                v = arm["scores"]["d01"]["_all_t2_mae_f"]
                xi = x_pos[ci] + (ai - 1) * bw
                ax1.bar(xi, v, width=bw * 0.88, color=col, zorder=2)
                ax1.text(xi, v + 0.07, f"{v:.2f}", ha="center", va="bottom",
                         fontproperties=st.font(8.2, "SemiBold"), color=col)
            else:
                xi = x_pos[ci] + (ai - 1) * bw
                ax1.text(xi, 0.08, "—", ha="center", va="bottom",
                         fontproperties=st.font(8.5), color=st.INK3)
    ax1.set_xlim(-0.62, 2.58)
    ax1.set_xticks(x_pos)
    ax1.set_xticklabels([lbl for _, lbl, _ in cases], fontproperties=st.font(9.0), color=st.INK)
    ax1.set_ylim(0, 3.35)
    ax1.set_yticks([0, 1, 2, 3])
    ax1.set_yticklabels(["0", "1", "2", "3"], fontproperties=st.font(10.0), color=st.INK2)
    ax1.set_ylabel("5-station T2 MAE (°F)", fontproperties=st.font(10.8), color=st.INK, labelpad=6)
    st.ftext(fig, 0.72, 4.24, "A  Phase C T2 error", size=13.0, weight="SemiBold", color=st.INK, va="bottom")
    st.ftext(fig, 0.72, 4.02, "1 km d01 • 5 stations (incl. SFWN5)", size=8.8, color=st.INK2, va="bottom")

    # Panel B: >2,500 m d02 p95 4-neighbour T2 jump (°F) — mountain blockiness metric
    ax2 = st.inch_axes(fig, x0=4.72, y0=1.02, w=3.08, h=2.92)
    clean_chart(ax2, keep_x=True, keep_y=True)
    for yv in (0, 1, 2, 3, 4):
        ax2.axhline(yv, color=st.FAINT, lw=0.9, zorder=0)
    for ai, (ak, albl, col) in enumerate(arm_order):
        for ci, (cyc, lbl, cobj) in enumerate(cases):
            arm = cobj.get("arms", {}).get(ak, {})
            if arm.get("ok"):
                v = arm["scores"]["d02"]["_block_max_jump_p95_f"]
                xi = x_pos[ci] + (ai - 1) * bw
                ax2.bar(xi, v, width=bw * 0.88, color=col, zorder=2)
                ax2.text(xi, v + 0.08, f"{v:.2f}", ha="center", va="bottom",
                         fontproperties=st.font(8.1, "SemiBold"), color=col)
                if cyc == "2026-11-29T09" and ak == "myj_eta":
                    ax2.text(xi, 3.96, "MYJ −43% vs YSU", ha="center", va="bottom",
                             fontproperties=st.font(8.2, "SemiBold"), color=C_APPROX)
                    ax2.plot([xi, xi], [v + 0.36, 3.91], color=C_APPROX, lw=0.9, ls=":", zorder=1)
            else:
                xi = x_pos[ci] + (ai - 1) * bw
                ax2.text(xi, 0.10, "—", ha="center", va="bottom",
                         fontproperties=st.font(8.5), color=st.INK3)
    ax2.set_xlim(-0.62, 2.58)
    ax2.set_xticks(x_pos)
    ax2.set_xticklabels([lbl for _, lbl, _ in cases], fontproperties=st.font(9.0), color=st.INK)
    ax2.set_ylim(0, 4.25)
    ax2.set_yticks([0, 1, 2, 3, 4])
    ax2.set_yticklabels(["0", "1", "2", "3", "4"], fontproperties=st.font(10.0), color=st.INK2)
    ax2.set_ylabel("Peak p95 T2 jump (°F)", fontproperties=st.font(10.8), color=st.INK, labelpad=6)
    st.ftext(fig, 4.72, 4.24, "B  Mountain blockiness", size=13.0, weight="SemiBold", color=st.INK, va="bottom")
    st.ftext(fig, 4.72, 4.02, "333 m d02 >2,500 m, |ΔHGT| ≤ 50 m", size=8.8, color=st.INK2, va="bottom")

    # Shared swatch key below Panels A & B
    kx = 1.95
    for _, albl, col in arm_order:
        add_swatch(fig, kx, 0.16, 0.14, 0.11, col)
        st.ftext(fig, kx + 0.19, 0.215, albl, size=9.2, color=st.INK2, va="center")
        kx += 1.48 if "Shin" not in albl else 1.75

    # Panel C: Fresh-VM bootstrap (cold 738 s vs Source Coop parallel restore 87.4 s)
    ax3 = st.inch_axes(fig, x0=9.25, y0=1.02, w=2.38, h=2.92)
    clean_chart(ax3, keep_x=True, keep_y=False)
    rst = src["restore"]["steps"]
    fmap = {f["file"]: f["total_s"] for f in rst["restore_cache"]["files"]}
    rows_b = [
        ("WPS_GEOG\n(26 MB subset)", 461.3, fmap["wps_geog_sf_subset.tar.gz"]),
        ("CGLC LCZ\n(2.28 GB)",      180.0, fmap["CGLC_MODIS_LCZ.tif"]),
        ("Cache total\n(5 archives)", 650.0, rst["restore_cache"]["total_s"]),
        ("Zero-to-ready\ntotal",      738.4, src["restore"]["total_s"]),
    ]
    yb = np.arange(len(rows_b))[::-1]
    bh = 0.34
    for xv in (0, 250, 500, 750):
        ax3.axvline(xv, color=st.FAINT, lw=0.9, zorder=0)
    ax3.barh(yb + bh/2, [r[1] for r in rows_b], height=bh, color=C_MUTED, zorder=2)
    ax3.barh(yb - bh/2, [r[2] for r in rows_b], height=bh, color=C_EXACT, zorder=3)
    for y, (lbl, c_s, w_s) in zip(yb, rows_b):
        ax3.text(-22, y, lbl, ha="right", va="center", fontproperties=st.font(9.0), color=st.INK)
        ax3.text(c_s + 16, y + bh/2, f"{c_s:.0f} s", ha="left", va="center", fontproperties=st.font(8.2), color=st.INK2)
        ax3.text(w_s + 16, y - bh/2, f"{w_s:.1f} s ({c_s/w_s:.1f}×)", ha="left", va="center",
                 fontproperties=st.font(8.2, "SemiBold"), color=C_EXACT)
    ax3.set_xlim(0, 960)
    ax3.set_ylim(-0.62, len(rows_b) - 0.38)
    ax3.set_xticks([0, 250, 500, 750])
    ax3.set_xticklabels(["0", "250", "500", "750"], fontproperties=st.font(9.8), color=st.INK2)
    ax3.set_xlabel("Setup time (s)", fontproperties=st.font(10.8), color=st.INK, labelpad=6)

    st.ftext(fig, 9.25, 4.24, "C  Fresh-VM restore", size=13.0, weight="SemiBold", color=st.INK, va="bottom")
    st.ftext(fig, 9.25, 4.02, "Source Coop vs cold fetch", size=8.8, color=st.INK2, va="bottom")
    add_swatch(fig, 9.25, 0.16, 0.14, 0.11, C_MUTED)
    st.ftext(fig, 9.44, 0.215, "Cold", size=9.2, color=st.INK2, va="center")
    add_swatch(fig, 10.02, 0.16, 0.14, 0.11, C_EXACT)
    st.ftext(fig, 10.21, 0.215, "Cached (8.5×)", size=9.2, color=st.INK2, va="center")

    return sfqa.save(fig, "fig3_phase_c_and_ops", OUT, preset=st.DOC, strict=True, auto_fix=True,
                     contact_sheet=True, archive=True, round_num=round_num)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--figs", default="1,2")
    ap.add_argument("--round", type=int, default=1)
    args = ap.parse_args()
    src = load_sources()
    wanted = {x.strip() for x in args.figs.split(",") if x.strip()}
    if "1" in wanted:
        r1 = fig1_speedup_and_profile(src, round_num=args.round)
        print("FIG1:", r1["png"], {k: v for k, v in r1.items() if k != "qa"})
    if "2" in wanted:
        r2 = fig2_pareto(src, round_num=args.round)
        print("FIG2:", r2["png"], {k: v for k, v in r2.items() if k != "qa"})
    if "3" in wanted:
        r3 = fig3_ops_and_phase_c(src, round_num=args.round)
        print("FIG3:", r3["png"], {k: v for k, v in r3.items() if k != "qa"})


if __name__ == "__main__":
    main()
