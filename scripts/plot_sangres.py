"""Alternative "Sangre de Cristo forecast" 1 km domain over the same warm relief, with the Santa Fe domain and both
candidate 500 m nests for comparison; edge check and cell counts.

    /home/christopherren/sw_rain_2026/.venv/bin/python -I scripts/plot_sangres.py [outdir] [--draft]

Same relief recipe, palette and sources as scripts/plot_domain.py (Terrarium z11; TIGER 2024 places for New Mexico
and Colorado; OSM summits via Nominatim, snapped to the DEM within 400 m; Natural Earth 10m state lines).
Lambert conformal centred on this domain. Writes sangres_option.png and sangres_numbers.json into outdir.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
from pyproj import Proj
from scipy.ndimage import uniform_filter

sys.path.insert(0, str(Path(__file__).resolve().parent))
import plot_domain as pdm  # noqa: E402

import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.patches import Patch, PathPatch  # noqa: E402
from matplotlib.path import Path as MPath  # noqa: E402
from PIL import Image  # noqa: E402
import shapefile  # noqa: E402

fs, GEOD, HALO = pdm.fs, pdm.GEOD, pdm.HALO
W_, E_, S_, N_ = -106.15, -104.95, 35.45, 37.05          # candidate Sangres domain
LAT0, LON0 = (S_ + N_) / 2, (W_ + E_) / 2
PROJ = Proj(proj="lcc", lat_1=LAT0, lat_2=LAT0, lat_0=LAT0, lon_0=LON0, ellps="WGS84")
TAOS_C, TAOS_H = (-105.430, 36.572), 15.0                # 30 x 30 km nest between Taos Ski Valley and Wheeler Peak
MARGIN = dict(w=25.0, e=62.0, s=20.0, n=22.0)            # km; the plains to the east hold the key
GREY = "#8a877f"


def xy(lon, lat):
    x, y = PROJ(lon, lat)
    return np.asarray(x) / 1e3, np.asarray(y) / 1e3


DX0, DX1 = xy(W_, LAT0)[0], xy(E_, LAT0)[0]
DY0, DY1 = xy(LON0, S_)[1], xy(LON0, N_)[1]
FX0, FX1, FY0, FY1 = DX0 - MARGIN["w"], DX1 + MARGIN["e"], DY0 - MARGIN["s"], DY1 + MARGIN["n"]
FIG_W = 12.0
FIG_H = FIG_W * (FY1 - FY0) / (FX1 - FX0)
PX_W = 2400
PX_H = int(round(PX_W * (FY1 - FY0) / (FX1 - FX0)))
TX, TY = xy(*TAOS_C)

LABELS = {  # TIGER name -> (label, dx pt, dy pt, ha, bold)
    "Santa Fe": ("Santa Fe", 0, -2, "center", True), "Española": ("Española", 14, 18, "center", False),
    "Taos": ("Taos", -10, -12, "right", False), "Red River": ("Red River", 10, 14, "left", False),
    "Angel Fire": ("Angel Fire", 10, -10, "left", False), "Mora": ("Mora", 10, -4, "left", False),
    "Las Vegas": ("Las Vegas", 10, 0, "left", False), "Pecos": ("Pecos", 18, -6, "left", False),
    "Questa": ("Questa", -10, 0, "right", False),
}
PEAKS = {  # label -> (nominatim file, dx pt, dy pt, ha)
    "Santa Fe Baldy": ("Santa_Fe_Baldy", 10, 2, "left"), "Truchas Peak": ("Truchas_Peak", 10, 2, "left"),
    "Jicarita Peak": ("Jicarita_Peak", 10, 0, "left"), "Wheeler Peak": ("Wheeler_Peak", 10, -6, "left"),
    "Culebra Peak": ("Culebra_Peak", 10, 0, "left"),
}


def pixel_grid():
    xs = FX0 + (np.arange(PX_W) + .5) / PX_W * (FX1 - FX0)
    ys = FY1 - (np.arange(PX_H) + .5) / PX_H * (FY1 - FY0)
    X, Y = np.meshgrid(xs, ys)
    lon, lat = PROJ(X * 1e3, Y * 1e3, inverse=True)
    return xs, ys, X, Y, lon, lat


def outline_from(proj_src, x0, x1, y0, y1, n=200):
    """A rectangle drawn in another Lambert projection (km), densified and carried into this one."""
    xs = np.r_[np.linspace(x0, x1, n), np.full(n, x1), np.linspace(x1, x0, n), np.full(n, x0)]
    ys = np.r_[np.full(n, y0), np.linspace(y0, y1, n), np.full(n, y1), np.linspace(y1, y0, n)]
    lon, lat = proj_src(xs * 1e3, ys * 1e3, inverse=True)
    return np.c_[xy(lon, lat)]


def places():
    out = []
    for st in ("35", "08"):
        r = shapefile.Reader(str(pdm.RAW / "tiger" / f"tl_2024_{st}_place.shp"))
        for sr in r.iterShapeRecords():
            d = sr.record.as_dict()
            pts = np.asarray(sr.shape.points)
            if not len(pts):
                continue
            x, y = xy(pts[:, 0], pts[:, 1])
            if x.max() < FX0 or x.min() > FX1 or y.max() < FY0 or y.min() > FY1:
                continue
            inc = d["CLASSFP"].startswith("C")
            if st == "35" and d["NAME"] in LABELS:
                pass
            elif not inc and d["ALAND"] < 15e6:
                continue
            parts = list(sr.shape.parts) + [len(pts)]
            verts, codes = [], []
            for a, b in zip(parts[:-1], parts[1:]):
                ring = np.c_[x[a:b], y[a:b]]
                verts += ring.tolist()
                codes += [MPath.MOVETO] + [MPath.LINETO] * (len(ring) - 2) + [MPath.CLOSEPOLY]
            out.append(dict(name=d["NAME"], state=st, inc=inc, path=MPath(verts, codes),
                            pt=np.array(xy(float(d["INTPTLON"]), float(d["INTPTLAT"])))))
    return out


def state_lines():
    rd = shapefile.Reader(str(Path.home() / ".local/share/cartopy/shapefiles/natural_earth/cultural/"
                              "ne_10m_admin_1_states_provinces.shp"))
    segs = []
    for sr in rd.iterShapeRecords():
        d = sr.record.as_dict()
        if d.get("admin") != "United States of America" or d.get("name") not in ("New Mexico", "Colorado"):
            continue
        pts = np.asarray(sr.shape.points)
        parts = list(sr.shape.parts) + [len(pts)]
        for a, b in zip(parts[:-1], parts[1:]):
            segs.append(np.c_[xy(pts[a:b, 0], pts[a:b, 1])])
    return segs


def peaks(z, xs, ys):
    out = {}
    for lab, (f, *_r) in PEAKS.items():
        hits = [h for h in json.loads((pdm.RAW / "nominatim" / f"{f}.json").read_text()) if h["type"] == "peak"]
        x, y = xy(float(hits[0]["lon"]), float(hits[0]["lat"]))
        if not (FX0 < x < FX1 and FY0 < y < FY1):
            continue
        near = (np.abs(xs[None, :] - x) < .4) & (np.abs(ys[:, None] - y) < .4)
        i, j = np.unravel_index(np.argmax(np.where(near, z, -1)), z.shape)
        out[lab] = (float(xs[j]), float(ys[i]), float(z[i, j]))
    return out


def edge_numbers(z, X, Y, xs, sf_nest_xy, sf_dom_xy, pk):
    dx = xs[1] - xs[0]
    k = max(int(round(1.0 / dx)), 1)
    gy, gx = np.gradient(uniform_filter(z, k), dx * 1e3)
    slope = np.degrees(np.arctan(np.hypot(gx, gy)))
    bands = {"north": (np.abs(Y - DY1) <= 10) & (X >= DX0) & (X <= DX1),
             "south": (np.abs(Y - DY0) <= 10) & (X >= DX0) & (X <= DX1),
             "east": (np.abs(X - DX1) <= 10) & (Y >= DY0) & (Y <= DY1),
             "west": (np.abs(X - DX0) <= 10) & (Y >= DY0) & (Y <= DY1)}
    edges = {}
    for side, m in bands.items():
        i = np.argmax(np.where(m, z, -1))
        lon, lat = PROJ(X.flat[i] * 1e3, Y.flat[i] * 1e3, inverse=True)
        edges[side] = dict(max_elev_m=round(float(z.flat[i])), at_lat_lon=[round(lat, 3), round(lon, 3)],
                           km2_above_3000m=round(float((m & (z > 3000)).sum() * dx * dx), 1),
                           max_slope_deg_1km=round(float(slope[m].max()), 1))
    ew, ns = DX1 - DX0, DY1 - DY0

    def inside(pxy):
        return dict(west=round(float(pxy[:, 0].min() - DX0), 1), east=round(float(DX1 - pxy[:, 0].max()), 1),
                    south=round(float(pxy[:, 1].min() - DY0), 1), north=round(float(DY1 - pxy[:, 1].max()), 1))
    sfx0, sfx1, sfy0, sfy1 = pdm.nest_bounds()
    return {
        "sangres_domain": dict(lon=[W_, E_], lat=[S_, N_], size_km=[round(ew, 1), round(ns, 1)],
                               cells_1km=int(round(ew)) * int(round(ns))),
        "santa_fe_domain": dict(size_km=[2 * pdm.DOM_HX, 2 * pdm.DOM_HY],
                                cells_1km=int(2 * pdm.DOM_HX) * int(2 * pdm.DOM_HY)),
        "santa_fe_nest_500m": dict(size_km=[round(sfx1 - sfx0, 1), round(sfy1 - sfy0, 1)],
                                   cells=int(round((sfx1 - sfx0) / .5)) * int(round((sfy1 - sfy0) / .5)),
                                   distance_inside_sangres_domain_km=inside(sf_nest_xy)),
        "taos_nest_500m": dict(centre_lon_lat=list(TAOS_C), size_km=[2 * TAOS_H, 2 * TAOS_H],
                               cells=int(2 * TAOS_H / .5) ** 2,
                               distance_inside_sangres_domain_km=dict(west=round(TX - TAOS_H - DX0, 1),
                                                                      east=round(DX1 - TX - TAOS_H, 1),
                                                                      south=round(TY - TAOS_H - DY0, 1),
                                                                      north=round(DY1 - TY - TAOS_H, 1))),
        "santa_fe_domain_vs_sangres_domain_km": inside(sf_dom_xy),
        "edges_within_10km_either_side": edges,
        "peaks_inside_km": {n: round(float(min(x - DX0, DX1 - x, y - DY0, DY1 - y)), 1) for n, (x, y, _) in pk.items()},
    }


def draw(rgb, pls, pk, segs, sf_dom, sf_nest, out_png, strict):
    fs.configure()
    fig = plt.figure(figsize=(FIG_W, FIG_H), dpi=fs.DPI)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.imshow(rgb, extent=(FX0, FX1, FY0, FY1), origin="upper", interpolation="lanczos", zorder=0)
    ax.set_xlim(FX0, FX1)
    ax.set_ylim(FY0, FY1)
    ax.set_aspect("equal")
    ax.axis("off")
    for s in segs:
        ax.plot(s[:, 0], s[:, 1], color=fs.INK3, lw=1.4, dashes=(7, 2.5, 1.5, 2.5), zorder=1.5)
    for p in pls:
        ax.add_patch(PathPatch(p["path"], facecolor=pdm.PLACE_INK, alpha=.20 if p["inc"] else .14,
                               edgecolor="none", zorder=2))
        ax.add_patch(PathPatch(p["path"], facecolor="none", edgecolor=pdm.PLACE_INK, lw=.9 if p["inc"] else .6,
                               alpha=.85, zorder=2.1))
    # Sangres domain, its 5 km band, the Santa Fe domain in grey, and the two nests
    R = pdm.RELAX
    ring = MPath.make_compound_path(
        MPath([(DX0, DY0), (DX1, DY0), (DX1, DY1), (DX0, DY1), (DX0, DY0)], [1, 2, 2, 2, 79]),
        MPath([(DX0 + R, DY0 + R), (DX0 + R, DY1 - R), (DX1 - R, DY1 - R), (DX1 - R, DY0 + R), (DX0 + R, DY0 + R)],
              [1, 2, 2, 2, 79]))
    ax.add_patch(PathPatch(ring, facecolor=fs.INK, alpha=.10, edgecolor="none", zorder=3))
    ax.plot([DX0, DX1, DX1, DX0, DX0], [DY0, DY0, DY1, DY1, DY0], color=fs.INK, lw=2.6, zorder=4,
            solid_joinstyle="miter")
    ax.plot(sf_dom[:, 0], sf_dom[:, 1], color=GREY, lw=1.6, zorder=3.8)
    ax.plot(sf_nest[:, 0], sf_nest[:, 1], color=fs.INK, lw=2.0, dashes=(5, 3), zorder=4.2)
    ax.plot([TX - TAOS_H, TX + TAOS_H, TX + TAOS_H, TX - TAOS_H, TX - TAOS_H],
            [TY - TAOS_H, TY - TAOS_H, TY + TAOS_H, TY + TAOS_H, TY - TAOS_H], color=fs.INK, lw=2.0,
            dashes=(5, 3), zorder=4.2)
    for p in pls:
        if p["state"] == "35" and p["name"] in LABELS:
            lab, dx, dy, ha, bold = LABELS[p["name"]]
            ax.annotate(lab, p["pt"], xytext=(dx, dy), textcoords="offset points", ha=ha, va="center",
                        fontsize=fs.BASE * (.88 if bold else .76), fontweight="semibold" if bold else "normal",
                        color=fs.INK, path_effects=HALO, zorder=7)
    for lab, (x, y, _) in pk.items():
        _f, dx, dy, ha = PEAKS[lab]
        ax.plot(x, y, marker="^", ms=9, color=fs.INK, mec="white", mew=1.0, zorder=6)
        ax.annotate(lab, (x, y), xytext=(dx, dy), textcoords="offset points", ha=ha, va="center",
                    fontsize=fs.BASE * .72, color=fs.INK2, fontstyle="italic", path_effects=HALO, zorder=7)
    # state names either side of the line, in the western margin
    for txt, dy in (("COLORADO", 7.5), ("NEW MEXICO", -7.5)):
        ax.text(FX0 + 6, xy(-106.45, 37.0)[1] + dy, txt, ha="left", va="center", fontsize=fs.BASE * .62,
                color=fs.INK2, path_effects=HALO, zorder=7)
    handles = [Line2D([], [], color=fs.INK, lw=2.6, label="Sangres 1 km domain"),
               Patch(facecolor=fs.INK, alpha=.10, edgecolor="none", label="5 km boundary zone"),
               Line2D([], [], color=GREY, lw=1.6, label="Santa Fe 1 km domain"),
               Line2D([], [], color=fs.INK, lw=2.0, dashes=(5, 3), label="Candidate 500 m nests"),
               Patch(facecolor=pdm.PLACE_INK, alpha=.25, edgecolor=pdm.PLACE_INK, label="City or town"),
               Line2D([], [], marker="^", ms=9, color=fs.INK, mec="white", lw=0, label="Peak")]
    leg = ax.legend(handles=handles, loc="lower right", bbox_to_anchor=(.992, .006), ncol=1,
                    fontsize=fs.BASE * .72, frameon=True, framealpha=.9, facecolor="white", edgecolor="none",
                    borderpad=.6, handlelength=2.4, labelspacing=.45, labelcolor=fs.INK)
    leg.set_zorder(10)
    # scale bar and north arrow in the south-west margin
    km = 20.0
    x0, y0 = FX0 + 6, FY0 + 7
    lon0, lat0 = PROJ(x0 * 1e3, y0 * 1e3, inverse=True)
    lon1, lat1 = PROJ((x0 + km) * 1e3, y0 * 1e3, inverse=True)
    assert abs(GEOD.inv(lon0, lat0, lon1, lat1)[2] / 1e3 - km) / km < .003
    ax.plot([x0, x0 + km], [y0, y0], color=fs.INK2, lw=2.4, solid_capstyle="butt", zorder=9)
    for xx in (x0, x0 + km):
        ax.plot([xx, xx], [y0 - .9, y0 + .9], color=fs.INK2, lw=2.4, zorder=9)
    ax.text(x0 + km / 2, y0 + 2.2, "20 km", ha="center", va="bottom", fontsize=fs.BASE * .75, color=fs.INK2,
            path_effects=HALO, zorder=9)
    xn, yn = x0 + km + 10, y0 - 2
    lon, lat = PROJ(xn * 1e3, yn * 1e3, inverse=True)
    x2, y2 = xy(lon, lat + .05)
    ang = np.arctan2(x2 - xn, y2 - yn)
    ax.annotate("", xy=(xn + 9 * np.sin(ang), yn + 9 * np.cos(ang)), xytext=(xn, yn),
                arrowprops=dict(arrowstyle="-|>", lw=1.6, color=fs.INK2, mutation_scale=22), zorder=9)
    ax.text(xn + 10.2 * np.sin(ang), yn + 10.2 * np.cos(ang), "N", ha="center", va="bottom",
            fontsize=fs.BASE * .75, color=fs.INK2, path_effects=HALO, zorder=9)
    # the key must sit east of the domain outline and clear of every label
    fig.canvas.draw()
    rend = fig.canvas.get_renderer()
    kb = leg.get_window_extent(rend)
    east_px = ax.transData.transform((DX1, 0))[0]
    assert kb.x0 > east_px + 6, ("key reaches the domain outline", kb.x0, east_px)
    own = set(map(id, leg.get_texts()))
    for t in ax.texts:
        if id(t) in own or not t.get_text().strip():
            continue
        tb = t.get_window_extent(rend)
        assert not (min(kb.x1, tb.x1) > max(kb.x0, tb.x0) and min(kb.y1, tb.y1) > max(kb.y0, tb.y0)), t.get_text()
    try:
        qa = fs.text_gate(fig)
    except AssertionError as e:
        qa = {"text_gate_FAILED": str(e)}
        if strict:
            raise
    out_png.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_png, dpi=fs.DPI)
    plt.close(fig)
    with Image.open(out_png) as im:
        assert im.width == 2400, im.size
        qa["saved_px"] = list(im.size)
    print(json.dumps({"figure": str(out_png), **qa}))


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    outdir = Path(args[0]) if args else pdm.ROOT / "figures"
    xs, ys, X, Y, lon, lat = pixel_grid()
    z, ntiles = pdm.dem(lon, lat)
    rgb = pdm.relief_rgb(z, pdm.hillshade(z, (xs[1] - xs[0]) * 1e3))
    pls = places()
    pk = peaks(z, xs, ys)
    sf_dom = outline_from(pdm.PROJ, -pdm.DOM_HX, pdm.DOM_HX, -pdm.DOM_HY, pdm.DOM_HY)
    sf_nest = outline_from(pdm.PROJ, *pdm.nest_bounds())
    nums = edge_numbers(z, X, Y, xs, sf_nest, sf_dom, pk)
    nums["dem"] = f"Terrarium z11, {ntiles} tiles, sampled at {(xs[1] - xs[0]) * 1e3:.0f} m"
    outdir.mkdir(parents=True, exist_ok=True)
    (outdir / "sangres_numbers.json").write_text(json.dumps(nums, indent=1, ensure_ascii=False) + "\n")
    draw(rgb, pls, pk, state_lines(), sf_dom, sf_nest, outdir / "sangres_option.png", "--draft" not in sys.argv)


if __name__ == "__main__":
    main()
