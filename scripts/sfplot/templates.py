"""One-call figure & map templates locked to Christopher's house and NWS styling.

Key entry points:
- ``render_dual(draw_fn, stem, out_dir, has_nws=True, ...)`` — emits ``_nws.png`` FIRST
  (primary per user preference) and ``.png`` (house) in a single pass sharing computed state.
- ``map_panel(...)`` — single hero weather map (desktop right-column key or phone stacked).
- ``diff_panel(...)`` — single or multi-panel signed difference map strictly centred at 0.
- ``multi_map(...)`` — multi-panel comparison sharing one colour scale & bottom/slot key.
- ``dot_ci(...)`` — horizontal dot-and-CI chart (e.g., station MAE / bias scoreboards).
- ``bar_ci(...)`` — horizontal bar chart with optional error bars & direct tip labels.
- ``timeseries(...)`` — spineless line chart with collision-free direct end-of-line labels.
"""
from __future__ import annotations

from pathlib import Path
from typing import Callable, Sequence

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.colors import to_hex

from .basemap import (
    Basemap,
    Grid,
    ax_pixels,
    draw_places,
    draw_rivers,
    isolines as draw_isolines,
    key_bar,
    map_axes,
    north_arrow,
    scale_bar,
    show_rgb,
)
from .qa import save
from .style import (
    ALPHA,
    DOC,
    FAINT,
    INK,
    INK2,
    INK3,
    RELIEF_DEFAULT,
    Preset,
    Scale,
    cat,
    clean,
    configure,
    div_scale,
    font,
    ftext,
    inch_axes,
    new_fig,
    nws_reflectivity_scale,
    precip_scale,
    signed,
    snow_scale,
    temp_scale,
    wind_scale,
    zero_line,
)


def _auto_scale(kind: str, values, mode: str) -> Scale:
    k = kind.lower()
    if k in ("t2", "temp", "temperature"):
        return temp_scale(values, mode=mode, table="t2")
    if k in ("wchill", "wind_chill", "windchill"):
        return temp_scale(values, mode=mode, table="wchill")
    if k in ("wspd", "wind", "gust"):
        return wind_scale(values, mode=mode, kind="gust" if k == "gust" else "wspd")
    if k in ("snow", "snowfall"):
        return snow_scale(mode=mode)
    if k in ("precip", "rain", "qpf"):
        return precip_scale(mode=mode)
    if k in ("dbz", "refl", "reflectivity"):
        return nws_reflectivity_scale(mode=mode)
    raise ValueError(f"Unknown field kind {kind!r}; pass an explicit Scale.")


# --------------------------------------------------------------------------- dual NWS + house runner
def render_dual(
    draw_fn: Callable[[str, dict], plt.Figure | tuple[plt.Figure, dict]],
    stem: str,
    out_dir: Path | str,
    has_nws: bool = True,
    preset: Preset = DOC,
    modes: Sequence[str] = ("nws", "house"),
    contact_sheet: bool = False,
    contact_sheet_modes: Sequence[str] | None = None,
    **save_kw,
) -> dict:
    """Render both ``{stem}_nws.png`` (primary/first) and ``{stem}.png`` (house) in one pass.

    ``draw_fn(mode, ctx)`` receives ``mode`` (``"nws"`` or ``"house"``) and a mutable dict
    ``ctx`` persisted across calls so resampled fields, DEM shade, and isolines are only
    computed once.

    When ``has_nws=False`` (e.g., signed differences, updraft helicity, sky longwave, model
    levels), only ``{stem}.png`` is emitted and QA records that no NWS convention exists.
    """
    configure(preset.base_pt)
    ctx: dict = {}
    run_modes = list(modes) if has_nws else ["house"]
    sheet_set = set(contact_sheet_modes) if contact_sheet_modes is not None else set(run_modes)
    results = {}
    for m in run_modes:
        ret = draw_fn(m, ctx)
        if isinstance(ret, tuple):
            fig, meta = ret
        else:
            fig, meta = ret, {}
        meta = dict(meta or {})
        meta["mode"] = m
        if not has_nws:
            meta["nws"] = "none (no NWS convention)"
        out_stem = f"{stem}_nws" if m == "nws" else (stem if m == "house" else f"{stem}_{m}")
        if preset.phone and not out_stem.endswith("_phone"):
            out_stem = f"{out_stem}_phone"
        res = save(
            fig,
            out_stem,
            out_dir,
            preset=preset,
            contact_sheet=bool(contact_sheet and (m in sheet_set)),
            extra_meta=meta,
            **save_kw,
        )
        results[m] = res
    return results


# --------------------------------------------------------------------------- single hero map
def map_panel(
    bm: Basemap,
    field: np.ndarray,
    *,
    scale: Scale | None = None,
    mode: str = "nws",
    kind: str = "t2",
    title: str = "Temperature",
    when_str: str = "",
    units_label: str | None = None,
    grid: Grid | None = None,
    how: str = "bilinear",
    alpha: float = ALPHA,
    relief: float = RELIEF_DEFAULT,
    places: str | Sequence[str] | None = None,
    city: bool = True,
    rivers: bool = False,
    iso_house: Sequence[float] = (),
    iso_nws: Sequence[float] = (),
    iso_32f: bool = True,
    scale_km: float | None = 5.0,
    saturate_lo: bool = False,
    saturate_hi: bool = False,
    fmt=None,
    preset: Preset = DOC,
    ctx: dict | None = None,
    out_dir: Path | str | None = None,
    stem: str | None = None,
    **save_kw,
):
    """Single weather map panel with right-column key (doc/draft) or stacked key (phone).

    Reuses ``ctx`` across ``render_dual`` calls so resampling & fine isoline arrays run once.
    """
    configure(preset.base_pt)
    g = grid or bm.grid
    assert g is not None, "Basemap has no default grid; pass grid=Grid(...)"
    sc = scale if scale is not None else _auto_scale(kind, [field], mode)
    is_nws_or_stepped = bool(sc.classes)
    ulab = units_label if units_label is not None else sc.units
    k = preset.k
    W = preset.width_in

    if preset.phone:
        top, key_h = 0.62, 1.0
        mh = W * bm.fh / bm.fw
        H = top + mh + key_h
        fig = new_fig(H, preset=preset)
        ax, _ = map_axes(fig, bm, 0.0, key_h, W)
        fig.text(0.0, 1.0 - 0.04 / H, title, ha="left", va="top", color=INK, fontproperties=font(18.0 * k + 1.5, "SemiBold"))
        sub = f"{ulab} at {when_str}" if when_str else ulab
        fig.text(0.0, 1.0 - 0.34 / H, sub, ha="left", va="top", color=INK2, fontproperties=font(12.8 * k + 1.0))
        kax = inch_axes(fig, 0.0, 0.0, W, key_h - 0.06)
        key_bar(
            kax, sc, 0.12, key_h - 0.38, 2.9, 0.13, k, vertical=False,
            label_ink=(iso_32f and kind in ("t2", "temp", "temperature") and not is_nws_or_stepped),
            saturate_lo=saturate_lo, saturate_hi=saturate_hi, alpha=alpha, fmt=fmt,
        )
        _, _, used_km = scale_bar(kax, bm, W - 1.45, key_h - 0.31, W, km=scale_km, k=k)
        north_arrow(kax, bm, W - 0.14, key_h - 0.52, 0.30, k=k)
        default_places = "hero_phone" if bm.domain == "d02" else "d01_panel"
    else:
        mw, gap = W * (9.35 / 12.0), W * (0.32 / 12.0)
        mh = mw * bm.fh / bm.fw
        H = mh
        fig = new_fig(H, preset=preset)
        ax, _ = map_axes(fig, bm, 0.0, 0.0, mw)
        cx = mw + gap
        cw = W - cx
        col = inch_axes(fig, cx, 0.0, cw, H)
        t_pt = 19.5
        t_art = col.text(0.0, H - 0.02, title, ha="left", va="top", color=INK, fontproperties=font(t_pt, "SemiBold"))
        # Auto-shrink slightly only if a longer title would crowd the right canvas edge
        tw_in = t_art.get_window_extent(fig.canvas.get_renderer()).width / fig.dpi
        if tw_in > cw - 0.08:
            t_art.set_fontproperties(font(max(13.0, t_pt * (cw - 0.08) / tw_in), "SemiBold"))
        if when_str:
            if ", " in when_str:
                tm, day = when_str.split(", ", 1)
                col.text(0.0, H - 0.46, tm, ha="left", va="top", color=INK2, fontproperties=font(13.8))
                col.text(0.0, H - 0.76, day, ha="left", va="top", color=INK2, fontproperties=font(13.8))
            else:
                col.text(0.0, H - 0.46, when_str, ha="left", va="top", color=INK2, fontproperties=font(13.8))
        bar_thick = 0.26
        tri_hi = bar_thick * 0.9 if saturate_hi else 0.0
        tri_lo = bar_thick * 0.9 if saturate_lo else 0.0
        ky1 = H - 1.45 - tri_hi
        kl = min(5.0 - tri_hi - tri_lo, max(2.2, H - 2.9 - tri_hi - tri_lo))
        col.text(0.62, ky1 + tri_hi + 0.12, ulab, ha="left", va="bottom", color=INK2, fontproperties=font(13.8, "SemiBold"))
        key_bar(
            col, sc, 0.62, ky1 - kl, kl, bar_thick, k, vertical=True,
            label_ink=(iso_32f and kind in ("t2", "temp", "temperature") and not is_nws_or_stepped),
            saturate_lo=saturate_lo, saturate_hi=saturate_hi, alpha=alpha, fmt=fmt,
        )
        sb_y = max(0.55, ky1 - kl - tri_lo - 1.0)
        _, _, used_km = scale_bar(col, bm, 0.02, sb_y, mw, km=scale_km, k=k)
        north_arrow(col, bm, min(cw - 0.25, 1.95), max(0.35, sb_y - 0.2), 0.42, k=k)
        default_places = "hero" if bm.domain == "d02" else "d01"

    nx, ny = ax_pixels(fig, ax)
    cache_key = ("sampled", nx, ny, how, id(field))
    if ctx is not None and cache_key in ctx:
        v = ctx[cache_key]
    else:
        X, Y, _, _ = bm.panel_base(nx, ny)
        v = g.sample(field, X, Y, how=how, target_proj=bm.proj)
        if ctx is not None:
            ctx[cache_key] = v

    vmask = sc.alpha_mask(v)
    rgb = bm.compose(sc.rgb(v), nx, ny, alpha=alpha, relief=relief, valid_mask=vmask)
    show_rgb(ax, bm, rgb)
    if rivers:
        draw_rivers(ax, bm)

    place_spec = default_places if places is None else places
    missed = draw_places(ax, bm, place_spec, k=k, city=city) if place_spec else []

    iso_list = list(iso_nws if sc.is_nws else iso_house)
    need_fine = bool(iso_list) or (iso_32f and kind in ("t2", "temp", "temperature") and float(np.nanmax(v)) >= 32.0)
    has_32 = False
    if need_fine:
        fkey = ("fine", id(field))
        if ctx is not None and fkey in ctx:
            fine, xs, ys = ctx[fkey]
        else:
            fine, xs, ys = bm.fine_field(field, grid=g)
            if ctx is not None:
                ctx[fkey] = (fine, xs, ys)
        if iso_32f and kind in ("t2", "temp", "temperature") and float(np.nanmax(fine)) >= 32.0:
            draw_isolines(ax, fine, xs, ys, [(32.0, INK, 1.4, "32°F")], k=k)
            has_32 = True
        if iso_list:
            draw_isolines(ax, fine, xs, ys, [(lv, INK2, 0.8, f"{lv:g}{sc.units}") for lv in iso_list], k=k)

    meta = {
        "scale": [sc.lo, sc.hi],
        "scale_kind": sc.kind,
        "units": sc.units,
        "when": when_str,
        "scale_bar_km": used_km,
        "has_32F": has_32,
        "isolines": iso_list,
        "missed_labels": missed,
        "shown_min": round(float(np.nanmin(v)), 2),
        "shown_max": round(float(np.nanmax(v)), 2),
    }
    if out_dir is not None and stem is not None:
        return save(fig, stem, out_dir, preset=preset, extra_meta=meta, **save_kw)
    return fig, meta


# --------------------------------------------------------------------------- signed difference map(s)
def diff_panel(
    bm: Basemap,
    diffs: np.ndarray | Sequence[np.ndarray],
    *,
    labels: str | Sequence[str] | None = None,
    limit: float | None = None,
    step: float | None = None,
    p_clip: float = 99.0,
    round_to: float = 2.0,
    units: str = "°F",
    subtitle: str = "",
    grid: Grid | None = None,
    how: str = "nearest",
    alpha: float = ALPHA,
    relief: float = 0.0,
    puor: bool = False,
    places: str | Sequence[str] | None = None,
    city: bool = True,
    rivers: bool = False,
    scale_km: float | None = None,
    saturate: bool | None = None,
    preset: Preset = DOC,
    out_dir: Path | str | None = None,
    stem: str | None = None,
    **save_kw,
):
    """Single or multi-panel signed difference map strictly centred at zero (no NWS convention)."""
    configure(preset.base_pt)
    g = grid or bm.grid
    assert g is not None, "Basemap has no default grid; pass grid=Grid(...)"
    if isinstance(diffs, np.ndarray) and diffs.ndim == 2:
        arrs = [diffs]
        single = True
    else:
        arrs = [np.asarray(a, float) for a in diffs]
        single = len(arrs) == 1

    if labels is None:
        lab_list = ["" for _ in arrs]
    elif isinstance(labels, str):
        lab_list = [labels]
    else:
        lab_list = list(labels)
    assert len(lab_list) == len(arrs), (len(lab_list), len(arrs))

    if limit is None:
        p99 = max(float(np.nanpercentile(np.abs(a), p_clip)) for a in arrs)
        lim = max(round_to, float(round_to * np.ceil(p99 / round_to)))
    else:
        lim = float(limit)
        p99 = max(float(np.nanpercentile(np.abs(a), p_clip)) for a in arrs)
    sc = div_scale(lim, step=step if step is not None else lim / 2.0, units=units, puor=puor)

    sat_lo = any(float(np.nanmin(a)) < -lim for a in arrs) if saturate is None else bool(saturate)
    sat_hi = any(float(np.nanmax(a)) > lim for a in arrs) if saturate is None else bool(saturate)

    if single and not preset.phone:
        return map_panel(
            bm,
            arrs[0],
            scale=sc,
            mode="house",
            kind="diff",
            title=lab_list[0] or "Difference",
            when_str=subtitle,
            units_label=units,
            grid=g,
            how=how,
            alpha=alpha,
            relief=relief,
            places=("hero" if bm.domain == "d02" else "d01") if places is None else places,
            city=city,
            rivers=rivers,
            iso_32f=False,
            scale_km=5.0 if scale_km is None else scale_km,
            saturate_lo=sat_lo,
            saturate_hi=sat_hi,
            fmt=signed,
            preset=preset,
            out_dir=out_dir,
            stem=stem,
            **save_kw,
        )

    return multi_map(
        bm,
        arrs,
        lab_list,
        scale=sc,
        units_label=subtitle or f"{units}, difference",
        ncols=len(arrs) if not preset.phone else 1,
        grid=g,
        how=how,
        alpha=alpha,
        relief=relief,
        places=(("Santa Fe", "Santa Fe Baldy") if len(arrs) >= 3 else "panel") if places is None else places,
        city=city,
        rivers=rivers,
        saturate_lo=sat_lo,
        saturate_hi=sat_hi,
        fmt=signed,
        scale_km=10.0 if scale_km is None else scale_km,
        preset=preset,
        out_dir=out_dir,
        stem=stem,
        extra_info={"limit": lim, "p99_abs": round(p99, 2), "nws": "none (no NWS convention)"},
        **save_kw,
    )


# --------------------------------------------------------------------------- multi-panel maps
def multi_map(
    bm: Basemap,
    fields: Sequence[np.ndarray],
    labels: Sequence[str],
    scale: Scale,
    *,
    units_label: str = "",
    ncols: int | None = None,
    grid: Grid | Sequence[Grid] | None = None,
    how: str = "nearest",
    alpha: float = ALPHA,
    relief: float = 0.0,
    places: str | Sequence[str] = "panel_small",
    city: bool = True,
    rivers: bool = False,
    label_ink_32: bool = False,
    saturate_lo: bool = False,
    saturate_hi: bool = False,
    fmt=None,
    scale_km: float | None = None,
    preset: Preset = DOC,
    ctx: dict | None = None,
    out_dir: Path | str | None = None,
    stem: str | None = None,
    extra_info: dict | None = None,
    **save_kw,
):
    """Side-by-side or grid map small multiples sharing one scale, extent, and bottom key."""
    configure(preset.base_pt)
    n = len(fields)
    assert len(labels) == n and n >= 1
    if isinstance(grid, (list, tuple)):
        grids = list(grid)
    else:
        g0 = grid or bm.grid
        assert g0 is not None
        grids = [g0] * n

    W = preset.width_in
    if preset.phone:
        nc = 1
        nr = n
        gap, rgap, lab_h, key_h = 0.0, 0.16, 0.36, 1.0
        mw = W
        mh = mw * bm.fh / bm.fw
        k_lbl = 0.56
        k_key = 0.56
        title_pt = 11.6
    else:
        nc = ncols if ncols is not None else min(n, 4)
        nr = int(np.ceil(n / nc))
        gap = 0.18 if nc >= 4 else (0.22 if nc == 3 else 0.30)
        rgap = 0.22
        lab_h = 0.44
        key_h = 1.15
        mw = (W - (nc - 1) * gap) / nc
        mh = mw * bm.fh / bm.fw
        k_lbl = 0.56 if nc >= 4 else (0.74 if nc == 3 else 0.90)
        k_key = 0.90 if nc >= 4 else 1.0
        title_pt = 17.0 if nc >= 4 else 18.5

    H = nr * (lab_h + mh) + max(0, nr - 1) * rgap + key_h
    fig = new_fig(H, preset=preset)
    panels_meta = {}
    for idx, (f, g, lab) in enumerate(zip(fields, grids, labels)):
        r, c = divmod(idx, nc)
        x0 = c * (mw + gap)
        y0 = H - (r + 1) * (lab_h + mh) - r * rgap
        ax, _ = map_axes(fig, bm, x0, y0, mw)
        nx, ny = ax_pixels(fig, ax)
        ckey = ("multi", idx, nx, ny, how, id(f))
        if ctx is not None and ckey in ctx:
            v = ctx[ckey]
        else:
            X, Y, _, _ = bm.panel_base(nx, ny)
            v = g.sample(f, X, Y, how=how, target_proj=bm.proj)
            if ctx is not None:
                ctx[ckey] = v
        rgb = bm.compose(scale.rgb(v), nx, ny, alpha=alpha, relief=relief, valid_mask=scale.alpha_mask(v))
        show_rgb(ax, bm, rgb)
        if rivers:
            draw_rivers(ax, bm)
        missed = draw_places(ax, bm, places, k=k_lbl, city=city) if places else []
        if lab:
            ftext(fig, x0, y0 + mh + lab_h - 0.06, lab, size=title_pt, weight="SemiBold", va="top", ha="left")
        panels_meta[lab or f"panel_{idx}"] = {
            "shown_min": round(float(np.nanmin(v)), 2),
            "shown_max": round(float(np.nanmax(v)), 2),
            "mean": round(float(np.nanmean(v)), 3),
            "missed": missed,
        }

    kax = inch_axes(fig, 0.0, 0.0, W, key_h - 0.08)
    if preset.phone:
        if units_label:
            kax.text(0.0, key_h - 0.10, units_label, ha="left", va="top", color=INK2, fontproperties=font(12.8 * k_key + 1.0))
        key_bar(kax, scale, 0.22 if saturate_lo else 0.12, key_h - 0.62, 2.8, 0.13, k_key, False,
                label_ink=label_ink_32, saturate_lo=saturate_lo, saturate_hi=saturate_hi, alpha=alpha, fmt=fmt)
        _, _, used_km = scale_bar(kax, bm, W - 1.75, key_h - 0.55, mw, km=scale_km, k=k_key)
        north_arrow(kax, bm, W - 0.14, key_h - 0.78, 0.30, k=k_key)
    else:
        if units_label:
            kax.text(0.0, key_h - 0.20, units_label, ha="left", va="top", color=INK2, fontproperties=font(15.0))
        key_bar(kax, scale, 0.25 if saturate_lo else 0.15, key_h - 0.72, 4.6, 0.20, k_key, False,
                label_ink=label_ink_32, saturate_lo=saturate_lo, saturate_hi=saturate_hi, alpha=alpha, fmt=fmt)
        _, _, used_km = scale_bar(kax, bm, W - 2.75, key_h - 0.62, mw, km=scale_km, k=k_key)
        north_arrow(kax, bm, W - 0.25, key_h - 0.95, 0.42, k=k_key)

    meta = {"scale": [scale.lo, scale.hi], "scale_kind": scale.kind, "scale_bar_km": used_km, "panels": panels_meta}
    if extra_info:
        meta.update(extra_info)
    if out_dir is not None and stem is not None:
        return save(fig, stem, out_dir, preset=preset, extra_meta=meta, **save_kw)
    return fig, meta


# --------------------------------------------------------------------------- dot + CI chart
def dot_ci(
    groups: Sequence[str],
    series: Sequence[dict],
    xlabel: str,
    *,
    group_sublabels: dict[str, str] | None = None,
    xlim: tuple[float, float] | None = None,
    xtick_step: float | None = None,
    zero_ref: bool = False,
    direct_values: bool = False,
    value_fmt: str = "{:.2f}",
    left_in: float = 3.1,
    right_pad_in: float = 1.0,
    row_step_in: float = 0.20,
    group_gap_in: float = 0.42,
    legend_row: bool = True,
    preset: Preset = DOC,
    out_dir: Path | str | None = None,
    stem: str | None = None,
    **save_kw,
):
    """Horizontal dot-with-CI plot matching ``figures/overnight/h_product_8m.png``.

    Each item in ``series`` is a dict with keys:
    - ``label``: str (series name)
    - ``values``: sequence of floats, one per group
    - ``ci``: optional sequence of ``(lo, hi)`` tuples, one per group
    - ``color``: optional hex/RGB (defaults to well-separated viridis samples)
    - ``marker``: optional marker (default ``"o"``; use ``"D"`` for baseline/HRRR)
    - ``hollow``: optional bool (default ``False``)
    """
    configure(preset.base_pt)
    ng = len(groups)
    ns = len(series)
    assert ng >= 1 and ns >= 1
    k = preset.k
    W = preset.width_in
    lx = left_in * (0.58 if preset.phone else 1.0)
    rp = right_pad_in * (0.45 if preset.phone else 1.0)
    pw = W - lx - rp
    step = row_step_in * (0.85 if preset.phone else 1.0)
    ggap = group_gap_in * (0.85 if preset.phone else 1.0)
    gh = step * max(ns - 1, 1)
    top = (0.95 if legend_row else 0.32) * (0.85 if preset.phone else 1.0)
    bot = 0.78 * (0.85 if preset.phone else 1.0)
    H = top + ng * gh + max(0, ng - 1) * ggap + bot

    fig = new_fig(H, preset=preset)
    ax = fig.add_axes([lx / W, bot / H, pw / W, (H - top - bot) / H])
    clean(ax)
    ylo = -(ng - 1) * (gh + ggap) - gh - 0.10
    yhi = 0.10
    ax.set_ylim(ylo, yhi)

    all_vals = []
    resolved_cols = []
    for s_idx, s in enumerate(series):
        c = s.get("color") or to_hex(cat(s_idx, ns))
        resolved_cols.append(c)

    ms = 8.5 if not preset.phone else 5.8
    lw = 1.6 if not preset.phone else 1.2
    for g_idx, gname in enumerate(groups):
        yb = -g_idx * (gh + ggap)
        for s_idx, s in enumerate(series):
            y = yb - s_idx * step
            val = float(s["values"][g_idx])
            all_vals.append(val)
            ci = s.get("ci")
            col = resolved_cols[s_idx]
            if ci is not None and ci[g_idx] is not None:
                c_lo, c_hi = float(ci[g_idx][0]), float(ci[g_idx][1])
                all_vals.extend([c_lo, c_hi])
                ax.plot([c_lo, c_hi], [y, y], color=col, lw=lw, alpha=0.9, solid_capstyle="butt", zorder=2)
                tip = c_hi
            else:
                tip = val
            hollow = bool(s.get("hollow", False))
            mk = s.get("marker", "o")
            ax.plot(
                [val], [y], marker=mk, ms=ms, color=col,
                mfc="white" if hollow else col,
                mec=col if hollow else "white",
                mew=(1.8 if hollow else 0.8) * (0.75 if preset.phone else 1.0),
                ls="none", zorder=3,
            )
            if direct_values:
                t = ax.annotate(
                    value_fmt.format(val), (tip, y), xytext=(7, 0), textcoords="offset points",
                    ha="left", va="center", color=INK2, fontproperties=font(12.0 * k + 0.5),
                )
                t._sfplot_movable = True

        yc = bot + (H - top - bot) * (yb - gh / 2.0 - ylo) / (yhi - ylo)
        ftext(fig, lx - 0.20, yc, gname, size=15.5 if not preset.phone else 10.0, weight="Regular", ha="right", va="center")
        if group_sublabels and gname in group_sublabels:
            ftext(
                fig, lx - 0.20, yc - (0.30 if not preset.phone else 0.20), group_sublabels[gname],
                size=13.5 if not preset.phone else 8.8, weight="Regular", color=INK2, ha="right", va="center",
            )

    if xlim is not None:
        ax.set_xlim(*xlim)
    else:
        lo_v, hi_v = min(all_vals), max(all_vals)
        x0 = 0.0 if (lo_v >= 0 and not zero_ref) else lo_v - 0.1 * max(hi_v - lo_v, 1.0)
        pad_r = (0.14 if direct_values else 0.06) * max(hi_v - x0, 1.0)
        ax.set_xlim(x0, hi_v + max(0.35, pad_r))

    if xtick_step is not None:
        xl, xh = ax.get_xlim()
        ax.set_xticks(np.arange(np.ceil(xl / xtick_step) * xtick_step, xh + 1e-9, xtick_step))
    ax.set_yticks([])
    ax.grid(axis="x", color=FAINT, lw=1.0)
    ax.set_axisbelow(True)
    if zero_ref:
        zero_line(ax, "x")
    lbl_pt = 15.0 if not preset.phone else 9.8
    ax.set_xlabel(xlabel, fontproperties=font(lbl_pt), color=INK2)
    for tl in ax.get_xticklabels():
        tl.set_fontproperties(font(lbl_pt))

    if legend_row and ns > 1:
        r = fig.canvas.get_renderer()
        x = 0.35 if not preset.phone else 0.15
        y_leg = H - (0.40 if not preset.phone else 0.32)
        for s_idx, s in enumerate(series):
            col = resolved_cols[s_idx]
            hollow = bool(s.get("hollow", False))
            mk = s.get("marker", "o")
            mw_box = 0.20 if not preset.phone else 0.14
            lax = fig.add_axes([x / W, (y_leg - mw_box / 2.0) / H, mw_box / W, mw_box / H])
            lax.axis("off")
            lax.plot(
                [0.5], [0.5], marker=mk, ms=ms, color=col,
                mfc="white" if hollow else col,
                mec=col if hollow else "white",
                mew=(1.8 if hollow else 0.8) * (0.75 if preset.phone else 1.0),
            )
            lax.set_xlim(0, 1)
            lax.set_ylim(0, 1)
            t = ftext(fig, x + mw_box + 0.05, y_leg, s["label"], size=lbl_pt, weight="Regular", ha="left", va="center")
            tw_in = t.get_window_extent(r).width / fig.dpi
            x += mw_box + 0.05 + tw_in + (0.38 if not preset.phone else 0.18)

    meta = {"groups": list(groups), "series": [s["label"] for s in series]}
    if out_dir is not None and stem is not None:
        return save(fig, stem, out_dir, preset=preset, extra_meta=meta, **save_kw)
    return fig, meta


# --------------------------------------------------------------------------- horizontal bar + CI chart
def bar_ci(
    labels: Sequence[str],
    values: Sequence[float],
    *,
    ci: Sequence[tuple[float, float]] | None = None,
    xlabel: str = "",
    colors: Sequence | None = None,
    direct_values: bool = True,
    value_fmt: str = "{:.2f}",
    zero_ref: bool = False,
    left_in: float = 3.0,
    row_h_in: float = 0.56,
    preset: Preset = DOC,
    out_dir: Path | str | None = None,
    stem: str | None = None,
    **save_kw,
):
    """Spineless horizontal bar chart with optional 95% error bars and direct value labels."""
    configure(preset.base_pt)
    n = len(labels)
    vals = np.asarray(values, float)
    W = preset.width_in
    lx = left_in * (0.58 if preset.phone else 1.0)
    rp = 1.1 if direct_values else 0.5
    top, bot = 0.28, 0.78
    H = top + max(2.2, n * row_h_in) + bot
    fig = new_fig(H, preset=preset)
    ax = fig.add_axes([lx / W, bot / H, (W - lx - rp) / W, (H - top - bot) / H])
    clean(ax)
    ys = np.arange(n)[::-1]
    cols = list(colors) if colors is not None else [cat(0, 1)] * n
    ax.barh(ys, vals, height=0.60, color=cols, edgecolor="none", zorder=2)

    all_x = list(vals)
    if ci is not None:
        for y, (lo, hi) in zip(ys, ci):
            all_x.extend([lo, hi])
            ax.plot([lo, hi], [y, y], color=INK, lw=1.8, solid_capstyle="butt", zorder=3)

    lo_x = min(0.0, min(all_x)) if not zero_ref else min(all_x)
    hi_x = max(0.0, max(all_x))
    span = max(hi_x - lo_x, 1e-6)
    ax.set_xlim(lo_x - (0.05 * span if lo_x < 0 else 0.0), hi_x + (0.14 * span if direct_values else 0.05 * span))
    ax.set_yticks(ys)
    pt = 15.0 if not preset.phone else 9.8
    ax.set_yticklabels(list(labels), fontproperties=font(pt), color=INK)
    ax.grid(axis="x", color=FAINT, lw=1.0)
    ax.set_axisbelow(True)
    if zero_ref or lo_x < 0:
        zero_line(ax, "x")
    if xlabel:
        ax.set_xlabel(xlabel, fontproperties=font(pt), color=INK2)
    for tl in ax.get_xticklabels():
        tl.set_fontproperties(font(pt))

    if direct_values:
        for idx, (y, v) in enumerate(zip(ys, vals)):
            anchor = ci[idx][1] if (ci is not None and v >= 0) else (ci[idx][0] if ci is not None else v)
            ha = "left" if v >= 0 else "right"
            ox = 7 if v >= 0 else -7
            t = ax.annotate(
                value_fmt.format(v), (anchor, y), xytext=(ox, 0), textcoords="offset points",
                ha=ha, va="center", color=INK2, fontproperties=font(pt * 0.88),
            )
            t._sfplot_movable = True

    meta = {"n": n}
    if out_dir is not None and stem is not None:
        return save(fig, stem, out_dir, preset=preset, extra_meta=meta, **save_kw)
    return fig, meta


# --------------------------------------------------------------------------- timeseries with direct end labels
def timeseries(
    x: Sequence[float],
    series: Sequence[dict],
    *,
    xlabel: str = "",
    ylabel: str = "",
    panel_label: str = "",
    xticks: Sequence[float] | None = None,
    xticklabels: Sequence[str] | None = None,
    ylim: tuple[float, float] | None = None,
    zero_ref: bool = False,
    direct_labels: bool = True,
    height_in: float = 4.6,
    right_label_in: float = 2.0,
    preset: Preset = DOC,
    out_dir: Path | str | None = None,
    stem: str | None = None,
    **save_kw,
):
    """Spineless line chart with pre-spaced, auto-nudged direct end-of-line labels."""
    configure(preset.base_pt)
    xv = np.asarray(x, float)
    ns = len(series)
    W = preset.width_in
    H = height_in * (0.72 if preset.phone else 1.0)
    lx = 1.05 if not preset.phone else 0.72
    rx = (right_label_in if direct_labels else 0.35) * (0.65 if preset.phone else 1.0)
    top = (0.55 if panel_label else 0.25)
    bot = 0.78 if xlabel else 0.45

    fig = new_fig(H, preset=preset)
    ax = fig.add_axes([lx / W, bot / H, (W - lx - rx) / W, (H - top - bot) / H])
    clean(ax)

    pt = 14.5 if not preset.phone else 9.5
    ends = []
    for idx, s in enumerate(series):
        yv = np.asarray(s["y"], float)
        col = s.get("color") or to_hex(cat(idx, ns))
        lw = float(s.get("lw", 2.4 if not preset.phone else 1.7))
        ls = s.get("ls", "-")
        ax.plot(xv, yv, color=col, lw=lw, ls=ls, zorder=3)
        if s.get("band") is not None:
            lo_b, hi_b = s["band"]
            ax.fill_between(xv, lo_b, hi_b, color=col, alpha=0.14, edgecolor="none", zorder=1)
        valid = np.where(np.isfinite(yv))[0]
        if valid.size:
            last = valid[-1]
            ends.append((float(yv[last]), float(xv[last]), s["label"], col))

    xspan = max(float(xv.max() - xv.min()), 1e-6)
    ax.set_xlim(float(xv.min()) - 0.03 * xspan, float(xv.max()) + 0.01 * xspan)
    if ylim is not None:
        ax.set_ylim(*ylim)
    else:
        y0, y1 = ax.get_ylim()
        pad = 0.08 * max(y1 - y0, 1e-6)
        ax.set_ylim(y0 - pad, y1 + pad)

    if xticks is not None:
        ax.set_xticks(list(xticks))
    if xticklabels is not None:
        ax.set_xticklabels(list(xticklabels))
    ax.grid(axis="y", color=FAINT, lw=1.0)
    ax.set_axisbelow(True)
    if zero_ref:
        zero_line(ax, "y")
    if xlabel:
        ax.set_xlabel(xlabel, fontproperties=font(pt), color=INK2)
    if ylabel:
        ax.set_ylabel(ylabel, fontproperties=font(pt), color=INK2)
    for tl in list(ax.get_xticklabels()) + list(ax.get_yticklabels()):
        tl.set_fontproperties(font(pt * 0.92))
    if panel_label:
        ftext(fig, lx, H - 0.10, panel_label, size=17.5 if not preset.phone else 11.2, weight="SemiBold", va="top", ha="left")

    if direct_labels and ends:
        # Sort bottom-to-top and enforce minimum vertical gap in data coords before text_gate refines
        ends.sort(key=lambda e: e[0])
        y0, y1 = ax.get_ylim()
        ax_h_pt = (H - top - bot) * 72.0
        min_dy = (pt * 1.25 / max(ax_h_pt, 1.0)) * (y1 - y0)
        ys_placed = [e[0] for e in ends]
        for i in range(1, len(ys_placed)):
            if ys_placed[i] - ys_placed[i - 1] < min_dy:
                ys_placed[i] = ys_placed[i - 1] + min_dy
        # Pull down gently if top overflowed ylim
        if ys_placed[-1] > y1:
            shift = ys_placed[-1] - y1
            ys_placed = [y - shift for y in ys_placed]
        if ys_placed[0] < y0:
            ax.set_ylim(min(y0, ys_placed[0] - 0.3 * min_dy), max(y1, ys_placed[-1] + 0.3 * min_dy))
        # Thin leader stubs whenever a label had to shift away from its curve endpoint
        ax_w_in = W - lx - rx
        dx_stub = (0.14 / max(ax_w_in, 0.5)) * (ax.get_xlim()[1] - ax.get_xlim()[0])
        for (y_raw, x_end, lab, col), y_lbl in zip(ends, ys_placed):
            if abs(y_lbl - y_raw) > 0.18 * min_dy:
                ax.plot(
                    [x_end + 0.08 * dx_stub, x_end + 0.92 * dx_stub],
                    [y_raw, y_lbl],
                    color=col, lw=0.9, alpha=0.55, clip_on=False, zorder=2,
                )
            t = ax.annotate(
                lab,
                (x_end + dx_stub, y_lbl),
                xytext=(4, 0),
                textcoords="offset points",
                ha="left",
                va="center",
                color=col,
                fontproperties=font(pt * 0.92, "SemiBold"),
                annotation_clip=False,
            )
            t._sfplot_movable = True

    meta = {"series": [s["label"] for s in series]}
    if out_dir is not None and stem is not None:
        return save(fig, stem, out_dir, preset=preset, extra_meta=meta, **save_kw)
    return fig, meta
