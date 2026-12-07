"""sfplot — Fast, style-locked plotting package for Santa Fe WOOF figures and maps.

Preserves 100% visual parity with Christopher's authoritative cartography & figure
guidelines (white paper, bundled Inter with fail-closed verification, spineless axes,
2400 px default PNG with tight vertical crop, viridis sequential, diverging-at-zero
blue<->orange or PuOr for rain anomalies, warm pale hillshade at 88% field alpha,
and official NWS colour tables from ``web/v2/nws_colors.json`` plus NWS RIDGE radar
reflectivity).

Quick start::

    import sfplot as sp
    sp.configure()
    bm = sp.load_basemap("d02")
    sp.render_dual(
        lambda mode, ctx: sp.map_panel(bm, t2_f, mode=mode, kind="t2",
                                       when_str="7 am MST, Sun 6 Dec", ctx=ctx),
        stem="t2_7am",
        out_dir="figures/my_run",
        contact_sheet=True,
    )
"""
from __future__ import annotations

from .style import (
    ALPHA,
    ANIM_HD,
    BASE,
    CMAP,
    CMAP_DIV,
    CMAP_PUOR,
    COAST,
    CONTROL,
    DECREASE,
    DIVERGING_STOPS,
    DOC,
    DPI,
    DRAFT,
    FAINT,
    FIG_W,
    INCREASE,
    INK,
    INK2,
    INK3,
    LAND,
    LAND_HI,
    LAND_LO,
    LAND_RAMP,
    MPH,
    PAPER,
    PHONE,
    PUOR_STOPS,
    RELIEF_DEFAULT,
    RIVER,
    ROOT,
    WATER,
    WATER_OVER,
    Preset,
    Scale,
    as_on_map,
    c_f,
    cat,
    clean,
    configure,
    div_norm,
    div_scale,
    find_inter_dir,
    flat_ground_rgb,
    fmt_mdt,
    fmt_mst,
    fmt_mt,
    font,
    ftext,
    halo,
    inch_axes,
    k_f,
    load_nws_tables,
    minus,
    new_fig,
    nws_reflectivity_scale,
    parse_wrfout_utc,
    precip_scale,
    rain_cmap_water,
    signed,
    snow_scale,
    temp_scale,
    wind_scale,
    zero_line,
)
from .basemap import (
    Basemap,
    Grid,
    auto_scale_km,
    build_all_caches,
    build_d01_cache,
    build_d02_cache,
    default_cache_dir,
    draw_places,
    draw_rivers,
    draw_stations,
    isolines,
    key_bar,
    load_basemap,
    map_axes,
    north_arrow,
    place_label,
    scale_bar,
    scale_bar_lonlat,
    show_rgb,
)
from .qa import (
    archive_existing,
    crop_vertical_whitespace,
    save,
    save_contact_sheet,
    text_gate,
)
from .templates import (
    bar_ci,
    diff_panel,
    dot_ci,
    map_panel,
    multi_map,
    render_dual,
    timeseries,
)
from .parallel import (
    encode_mp4,
    render_batch,
)

__all__ = [
    # constants & presets
    "ROOT", "PAPER", "INK", "INK2", "INK3", "FAINT", "LAND", "LAND_LO", "LAND_HI",
    "LAND_RAMP", "COAST", "CONTROL", "RIVER", "ALPHA", "RELIEF_DEFAULT", "MPH",
    "CMAP", "CMAP_DIV", "CMAP_PUOR", "DIVERGING_STOPS", "PUOR_STOPS",
    "DECREASE", "INCREASE", "WATER", "WATER_OVER",
    "FIG_W", "DPI", "BASE", "Preset", "DOC", "PHONE", "DRAFT", "ANIM_HD",
    # style & scales
    "Scale", "configure", "find_inter_dir", "font", "halo", "cat", "div_norm",
    "clean", "zero_line", "new_fig", "inch_axes", "ftext",
    "load_nws_tables", "temp_scale", "wind_scale", "snow_scale", "precip_scale",
    "div_scale", "rain_cmap_water", "nws_reflectivity_scale",
    "flat_ground_rgb", "as_on_map",
    "k_f", "c_f", "minus", "signed", "parse_wrfout_utc", "fmt_mst", "fmt_mdt", "fmt_mt",
    # basemap & cartography
    "Basemap", "Grid", "default_cache_dir", "build_d01_cache", "build_d02_cache",
    "build_all_caches", "load_basemap", "map_axes", "show_rgb",
    "draw_places", "draw_rivers", "draw_stations", "place_label", "isolines",
    "auto_scale_km", "scale_bar", "scale_bar_lonlat", "north_arrow", "key_bar",
    # QA & saving
    "text_gate", "save_contact_sheet", "crop_vertical_whitespace", "archive_existing", "save",
    # templates
    "render_dual", "map_panel", "diff_panel", "multi_map", "dot_ci", "bar_ci", "timeseries",
    # parallel & video
    "render_batch", "encode_mp4",
]
