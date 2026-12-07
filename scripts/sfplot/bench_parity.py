"""Parity verification & speed benchmark for ``sfplot`` against original Santa Fe WOOF figures.

Usage::

    /home/christopherren/sw_rain_2026/.venv/bin/python -I scripts/sfplot/bench_parity.py [--rebuild-cache]

Writes rendered PNGs, single-image QA contact sheets (``*_qa_sheet.png``), per-figure QA
JSONs, and ``bench_results.json`` into ``figures/sfplot_bench/``. Never modifies existing
user figures.
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from matplotlib.colors import to_hex
from PIL import Image

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

import sfplot as sp  # noqa: E402

OUT = ROOT / "figures" / "sfplot_bench"
SEVEN_AM = datetime(2026, 12, 6, 14)  # 7 am MST, Sun 6 Dec 2026


def _pixel_parity(orig_path: Path, new_path: Path) -> dict:
    """Compare two PNGs in RGB uint8 space (handling minor vertical crop padding differences)."""
    with Image.open(orig_path) as io, Image.open(new_path) as inew:
        a = np.asarray(io.convert("RGB"), dtype=np.int16)
        b = np.asarray(inew.convert("RGB"), dtype=np.int16)
    res = {
        "orig_px": [int(a.shape[1]), int(a.shape[0])],
        "new_px": [int(b.shape[1]), int(b.shape[0])],
        "width_exact": bool(a.shape[1] == b.shape[1]),
    }
    if a.shape[1] != b.shape[1]:
        return res
    h = min(a.shape[0], b.shape[0])
    # Align vertically within +-10 px if tight crop shifted by 1-2 rows
    best_mae = 1e9
    best_shift = 0
    for sh in range(-8, 9):
        a0 = max(0, sh)
        b0 = max(0, -sh)
        hh = min(a.shape[0] - a0, b.shape[0] - b0)
        if hh < int(0.95 * h):
            continue
        diff = np.abs(a[a0 : a0 + hh] - b[b0 : b0 + hh])
        mae = float(diff.mean())
        if mae < best_mae:
            best_mae = mae
            best_shift = sh
    a0 = max(0, best_shift)
    b0 = max(0, -best_shift)
    hh = min(a.shape[0] - a0, b.shape[0] - b0)
    diff = np.abs(a[a0 : a0 + hh] - b[b0 : b0 + hh])
    max_ch = diff.max(axis=2)
    res.update({
        "height_diff_px": int(b.shape[0] - a.shape[0]),
        "best_row_shift_px": int(best_shift),
        "mean_abs_rgb_diff": round(float(diff.mean()), 3),
        "p95_abs_rgb_diff": round(float(np.percentile(max_ch, 95)), 1),
        "pct_pixels_within_2_rgb": round(float((max_ch <= 2).mean() * 100.0), 2),
        "pct_pixels_within_5_rgb": round(float((max_ch <= 5).mean() * 100.0), 2),
    })
    return res


def _parallel_frame_worker(task: tuple[int, str, str]) -> str:
    """Top-level picklable worker rendering one draft-size T2 frame for batch benchmark."""
    idx, npz_path, out_dir = task
    bm = sp.load_basemap("d02")
    d2 = np.load(npz_path)
    t_f = sp.k_f(d2["T2"][idx])
    when = sp.fmt_mst(sp.parse_wrfout_utc(str(d2["files"][idx])))
    sc = sp.temp_scale([np.array([-5.0, 35.0])], mode="nws")
    res = sp.map_panel(
        bm, t_f, scale=sc, mode="nws", title="Temperature", when_str=when,
        relief=0.30, places="panel", preset=sp.DRAFT,
        out_dir=out_dir, stem=f"frame_{idx:03d}", archive=False, write_qa=False,
    )
    return str(res["png"])


def _load_overnight_t2_7am(tag: str) -> np.ndarray:
    p = ROOT / "pilot" / "overnight" / tag / f"{tag}_d02_sfc.npz"
    d = np.load(p)
    times = [sp.parse_wrfout_utc(str(f)) for f in d["files"]]
    idx = times.index(SEVEN_AM)
    return sp.k_f(d["T2"][idx])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rebuild-cache", action="store_true")
    ap.add_argument("--skip-parallel", action="store_true")
    args = ap.parse_args()

    OUT.mkdir(parents=True, exist_ok=True)
    results: dict = {"timestamp_mt": sp.fmt_mt(datetime.now(timezone.utc))}

    # 1. Verify Inter font & NWS reflectivity scale offline
    t0 = time.perf_counter()
    fam = sp.configure()
    refl_sc = sp.nws_reflectivity_scale(20, 75, mode="nws", verify=True)
    results["setup"] = {
        "font_family": fam,
        "inter_dir": str(sp.find_inter_dir()),
        "configure_ms": round((time.perf_counter() - t0) * 1e3, 2),
        "nws_tables": sorted(sp.load_nws_tables().keys()),
        "nws_reflectivity_bins": len(refl_sc.classes or []),
        "nws_reflectivity_verified": True,
    }

    # 2. Cold build vs warm disk load of static basemaps (d01 & d02)
    t_build = time.perf_counter()
    cinfo = sp.build_all_caches(overwrite=args.rebuild_cache)
    build_s = time.perf_counter() - t_build
    cinfo["build_or_check_s"] = round(build_s, 3)

    # Measure true fresh disk load (bypassing in-process dict cache)
    load_ms = {}
    for dom in ("d01", "d02"):
        runs = []
        for _ in range(3):
            t = time.perf_counter()
            bm_tmp = sp.load_basemap(dom, use_mem_cache=False)
            runs.append((time.perf_counter() - t) * 1e3)
        load_ms[f"{dom}_disk_median_ms"] = round(float(np.median(runs)), 2)
        load_ms[f"{dom}_disk_mmap_ms"] = round(
            float(
                (lambda s: (sp.load_basemap(dom, use_mem_cache=False, mmap=True), (time.perf_counter() - s) * 1e3)[1])(
                    time.perf_counter()
                )
            ),
            2,
        )
        load_ms[f"{dom}_layers"] = {
            "places": len(bm_tmp.places),
            "stations": len(bm_tmp.stations),
            "rivers": len(bm_tmp.rivers),
            "land_rgba_shape": list(bm_tmp.land_rgba.shape),
        }
    results["basemap_cache"] = {**cinfo, **load_ms}

    bm = sp.load_basemap("d02")

    # 3. Figure (a): 333 m nest_b coldest / 7 am MST T2 in BOTH NWS (first) and house (viridis + 25°F iso)
    d2_path = ROOT / "pilot" / "nest_b" / "nest_b_d02_sfc.npz"
    t_load_d2 = time.perf_counter()
    d2 = np.load(d2_path)
    t_all = sp.k_f(d2["T2"])
    cold_idx = int(np.argmin(t_all.reshape(len(t_all), -1).mean(axis=1)))
    t_cold = t_all[cold_idx]
    when_cold = sp.fmt_mst(sp.parse_wrfout_utc(str(d2["files"][cold_idx])))
    d2_load_s = time.perf_counter() - t_load_d2

    # First run includes populating panel_base cache at (1870, 2190); also measure warm dual pass
    t_dual = time.perf_counter()
    dual_res = sp.render_dual(
        lambda mode, ctx: sp.map_panel(
            bm, t_cold, mode=mode, kind="t2", title="Temperature",
            when_str=when_cold, relief=0.30, iso_house=(25.0,), scale_km=5.0,
            preset=sp.DOC, ctx=ctx,
        ),
        stem="hero_7am",
        out_dir=OUT,
        has_nws=True,
        preset=sp.DOC,
        contact_sheet=True,
        strict=True,
        archive=False,
    )
    dual_cold_panel_s = time.perf_counter() - t_dual

    t_dual_warm = time.perf_counter()
    _ = sp.render_dual(
        lambda mode, ctx: sp.map_panel(
            bm, t_cold, mode=mode, kind="t2", title="Temperature",
            when_str=when_cold, relief=0.30, iso_house=(25.0,), scale_km=5.0,
            preset=sp.DOC, ctx=ctx,
        ),
        stem="hero_7am",
        out_dir=OUT,
        has_nws=True,
        preset=sp.DOC,
        contact_sheet=False,
        strict=True,
        archive=True,
    )
    dual_warm_s = time.perf_counter() - t_dual_warm

    # Fast DRAFT preview (90 DPI, 1080 px)
    t_draft = time.perf_counter()
    draft_res = sp.render_dual(
        lambda mode, ctx: sp.map_panel(
            bm, t_cold, mode=mode, kind="t2", title="Temperature",
            when_str=when_cold, relief=0.30, iso_house=(25.0,), scale_km=5.0,
            preset=sp.DRAFT, ctx=ctx,
        ),
        stem="hero_7am_draft",
        out_dir=OUT,
        has_nws=True,
        preset=sp.DRAFT,
        contact_sheet=False,
        strict=True,
        archive=False,
    )
    draft_s = time.perf_counter() - t_draft

    results["fig_a_hero_7am"] = {
        "cold_idx": cold_idx,
        "when": when_cold,
        "data_load_s": round(d2_load_s, 3),
        "dual_first_with_sheets_s": round(dual_cold_panel_s, 3),
        "dual_warm_s": round(dual_warm_s, 3),
        "dual_draft_90dpi_s": round(draft_s, 3),
        "nws_qa": dual_res["nws"]["qa"],
        "house_qa": dual_res["house"]["qa"],
        "parity_nws_vs_orig": _pixel_parity(ROOT / "figures/nest_stills/hero_nws.png", OUT / "hero_7am_nws.png"),
        "parity_house_vs_orig": _pixel_parity(ROOT / "figures/nest_stills/hero.png", OUT / "hero_7am.png"),
    }

    # 4. Figure (b1): Single signed diff map MYJ - Reference (7 am MST, house diverging only)
    ref_7 = _load_overnight_t2_7am("t1-bref")
    myj_7 = _load_overnight_t2_7am("t3-bmyj")
    d_myj = myj_7 - ref_7

    t_b1 = time.perf_counter()
    b1_res = sp.diff_panel(
        bm, d_myj, labels="MYJ − Reference", subtitle="7 am MST, Sun 6 Dec",
        limit=10.0, step=5.0, units="°F", how="nearest", relief=0.0,
        places="hero", scale_km=5.0, preset=sp.DOC,
        out_dir=OUT, stem="myj_minus_b", contact_sheet=True, strict=True, archive=False,
    )
    b1_s = time.perf_counter() - t_b1
    results["fig_b1_myj_minus_b"] = {
        "render_s": round(b1_s, 3),
        "mean_diff_f": round(float(d_myj.mean()), 3),
        "p99_abs_f": round(float(np.percentile(np.abs(d_myj), 99)), 2),
        "frac_saturated": round(float((np.abs(d_myj) > 10.0).mean()), 4),
        "qa": b1_res["qa"],
    }

    # 5. Figure (b2): Full 4-panel overnight diff strip matching figures/overnight/b_diff.png
    diff_tags = [("t2-bmynn", "MYNN"), ("t3-bmyj", "MYJ"), ("t6-bstd", "Standard 30″ land"), ("t8-bnlcd", "NLCD 30 m land")]
    diffs_4 = [_load_overnight_t2_7am(t) - ref_7 for t, _ in diff_tags]
    t_b2 = time.perf_counter()
    b2_res = sp.diff_panel(
        bm, diffs_4, labels=[lbl for _, lbl in diff_tags],
        subtitle="°F, test minus reference, 7 am MST",
        how="nearest", places=("Santa Fe", "Santa Fe Baldy"), scale_km=10.0,
        saturate=True, preset=sp.DOC,
        out_dir=OUT, stem="b_diff_4panel", contact_sheet=True, strict=True, archive=False,
    )
    b2_s = time.perf_counter() - t_b2
    results["fig_b2_b_diff_4panel"] = {
        "render_s": round(b2_s, 3),
        "qa": b2_res["qa"],
        "parity_vs_orig": _pixel_parity(ROOT / "figures/overnight/b_diff.png", OUT / "b_diff_4panel.png"),
    }

    # 6. Figure (c): Station error dot-CI chart from figures/overnight/product_8m.json
    p8 = json.loads((ROOT / "figures/overnight/product_8m.json").read_text(encoding="utf-8"))
    rows_by_id = {r["id"]: r for r in p8["rows"]}
    group_specs = [("CWOP", "Citizen stations"), ("KSAF", "Santa Fe airport"), ("922", "Santa Fe SNOTEL"), ("921", "Elk Cabin SNOTEL")]
    myj_col = to_hex(sp.cat(1, 4))  # exact match to analyse.colour("t3-bmyj")
    prod_specs = [
        ("B T2", "B, 2 m", sp.INK, "o", False),
        ("MYJ T2", "MYJ, 2 m", myj_col, "o", False),
        ("B 8 m -> 2 m", "B, 8 m air", sp.INK, "o", True),
        ("MYJ 8 m -> 2 m", "MYJ, 8 m air", myj_col, "o", True),
        ("HRRR 3 km", "HRRR 3 km", sp.INK3, "D", False),
    ]
    series_list = []
    for pkey, plab, pcol, pmk, phollow in prod_specs:
        vals, cis = [], []
        for gid, _ in group_specs:
            sc = p8["citizen_group"][pkey] if gid == "CWOP" else rows_by_id[gid]["scores"][pkey]
            vals.append(sc["mae"])
            cis.append(sc["mae_ci"])
        series_list.append({"label": plab, "values": vals, "ci": cis, "color": pcol, "marker": pmk, "hollow": phollow})

    t_c = time.perf_counter()
    c_res = sp.dot_ci(
        [gname for _, gname in group_specs],
        series_list,
        xlabel="Mean absolute error, 7 pm to 8 am (°F)",
        group_sublabels={"Citizen stations": f"{p8['citizen_group']['B T2']['n_stations']} stations"},
        xtick_step=1.0,
        preset=sp.DOC,
        out_dir=OUT,
        stem="station_error_8m",
        contact_sheet=True,
        strict=True,
        archive=False,
    )
    c_s = time.perf_counter() - t_c
    results["fig_c_station_error_8m"] = {
        "render_s": round(c_s, 3),
        "qa": c_res["qa"],
        "parity_vs_orig": _pixel_parity(ROOT / "figures/overnight/h_product_8m.png", OUT / "station_error_8m.png"),
    }

    # 7. Auto-nudging text_gate verification on tightly clustered overnight Santa Fe Plaza timeseries
    nums = json.loads((ROOT / "figures/overnight/numbers.json").read_text(encoding="utf-8"))
    plaza = nums["points"]["Santa Fe"]["series"]
    ts_tags = [
        ("t1-bref", "Reference (YSU)", sp.INK, "-"),
        ("t2-bmynn", "MYNN", to_hex(sp.cat(0, 4)), "-"),
        ("t3-bmyj", "MYJ", to_hex(sp.cat(1, 4)), "-"),
        ("t6-bstd", "Standard land", to_hex(sp.cat(2, 4)), "-"),
        ("t8-bnlcd", "NLCD land", to_hex(sp.cat(3, 4)), "-"),
        ("hrrr", "HRRR 3 km", sp.INK3, "--"),
    ]
    # Hourly points 02..15 UTC = 7 pm to 8 am MST
    hrs = np.arange(2, 16)
    ts_series = []
    for tag, lab, col, ls in ts_tags:
        utcs = plaza[tag]["utc"]
        tvals = plaza[tag]["t_f"]
        ys = [tvals[utcs.index(datetime(2026, 12, 6, int(h)).isoformat())] for h in hrs]
        ts_series.append({"label": lab, "y": ys, "color": col, "ls": ls})
    xt = [2, 4, 6, 8, 10, 12, 14]
    xtl = [sp.fmt_mst(datetime(2026, 12, 6, h), day=False) for h in xt]
    t_ts = time.perf_counter()
    ts_res = sp.timeseries(
        hrs, ts_series,
        xlabel="Time (MST, Sat 5 – Sun 6 Dec)", ylabel="2 m temperature (°F)",
        panel_label="Santa Fe Plaza",
        xticks=xt, xticklabels=xtl,
        preset=sp.DOC, out_dir=OUT, stem="plaza_timeseries",
        contact_sheet=True, strict=True, archive=False,
    )
    results["fig_d_plaza_timeseries"] = {"render_s": round(time.perf_counter() - t_ts, 3), "qa": ts_res["qa"]}

    # Also deliberate collision + overflow stress test proving text_gate(auto_fix=True) resolves both
    fig_st = sp.new_fig(3.2, preset=sp.DOC)
    ax_st = sp.clean(fig_st.add_axes([0.08, 0.22, 0.88, 0.65]))
    ax_st.set_xlim(0, 10); ax_st.set_ylim(0, 10)
    for k_i, txt in enumerate(("Model A (very close)", "Model B (very close)", "Model C (very close)")):
        t = ax_st.annotate(txt, (9.95, 5.0 + k_i * 0.04), xytext=(6, 0), textcoords="offset points",
                           ha="left", va="center", fontproperties=sp.font(15, "SemiBold"))
        t._sfplot_movable = True
    qa_nofix = sp.text_gate(fig_st, auto_fix=False, strict=False)
    qa_fixed = sp.text_gate(fig_st, auto_fix=True, strict=True)
    import matplotlib.pyplot as plt
    plt.close(fig_st)
    results["text_gate_autofix_stress"] = {
        "before_overlaps": len(qa_nofix["overlaps"]),
        "before_overflows": len(qa_nofix["overflow"]),
        "after_status": qa_fixed["text_gate"],
        "after_overlaps": len(qa_fixed["overlaps"]),
        "after_overflows": len(qa_fixed["overflow"]),
        "iters": qa_fixed["auto_fix_iters"],
        "fixes": qa_fixed["fixes"],
    }

    # 8. Multiprocessing batch benchmark (8 draft T2 frames: serial vs 4 vs 8 workers)
    if not args.skip_parallel:
        frame_indices = list(range(0, 61, 8))[:8]
        par_bench = {}
        for nw in (1, 4, 8):
            with tempfile.TemporaryDirectory(prefix="sfplot_par_") as td:
                tasks = [(idx, str(d2_path), td) for idx in frame_indices]
                ts0 = time.perf_counter()
                out_files = sp.render_batch(tasks, _parallel_frame_worker, max_workers=nw)
                dt = time.perf_counter() - ts0
                assert len(out_files) == 8
                par_bench[f"workers_{nw}_s"] = round(dt, 3)
        par_bench["speedup_8w_vs_1w"] = round(par_bench["workers_1_s"] / max(par_bench["workers_8_s"], 1e-6), 2)
        results["parallel_8frame_draft"] = par_bench

    # 9. Verify archiving produced figures/sfplot_bench/previous/hero_7am_nws.png
    results["archive_verified"] = (OUT / "previous" / "hero_7am_nws.png").is_file()

    (OUT / "bench_results.json").write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(results, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
