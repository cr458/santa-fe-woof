"""Candidate 500 m nest over Santa Fe and the crest: zoom map plus the nest numbers.

    /home/christopherren/sw_rain_2026/.venv/bin/python -I scripts/plot_nest_zoom.py [outdir] [--draft]

Same projection, palette and sources as scripts/plot_domain.py; relief from Terrarium zoom 13 (about 15 m) sampled on
the map's own pixels. Writes nest_zoom.png and nest_numbers.json into outdir (default figures/).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
from scipy.ndimage import uniform_filter

sys.path.insert(0, str(Path(__file__).resolve().parent))
import plot_domain as pdm  # noqa: E402

import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.patches import Patch, PathPatch, Rectangle  # noqa: E402
from matplotlib.path import Path as MPath  # noqa: E402
from PIL import Image  # noqa: E402
import shapefile  # noqa: E402
import shapely  # noqa: E402

fs, PROJ, GEOD = pdm.fs, pdm.PROJ, pdm.GEOD
ZOOM = 13
PAD = 5.0                                          # km of frame beyond the nest
NX0, NX1, NY0, NY1 = pdm.nest_bounds()
FX0, FX1, FY0, FY1 = NX0 - PAD, NX1 + PAD, NY0 - PAD, NY1 + PAD
FIG_W = 12.0
MAP_H = FIG_W * (FY1 - FY0) / (FX1 - FX0)
BAND_H = 1.55
FIG_H = MAP_H + BAND_H
PX_W = 2400
PX_H = int(round(PX_W * (FY1 - FY0) / (FX1 - FX0)))
CITY = fs.cat(0, 3)
HALO = pdm.HALO

AREA_LABELS = {  # OSM (Nominatim) points labelled as areas: name -> (lon, lat, dx pt, dy pt, ha)
    "Rancho Viejo": (-106.00257, 35.59442, 0, -6, "center"),                 # place=village
    "Community College": (-105.99333, 35.60343, 6, 4, "center"),           # amenity=college, Santa Fe CC
}
POINTS = {  # name -> (lon, lat, kind); peaks snapped to the DEM below
    "Plaza": (-105.93853, 35.68742, "plaza"),                  # OSM "The Santa Fe Plaza" (leisure=park)
    "Ski area base": (-105.80137, 35.79597, "ski"),            # OSM "Ski Santa Fe" (sports centre, base area)
}
PLACE_LABELS = {  # TIGER name -> (label, dx pt, dy pt, ha)
    "Santa Fe": ("Santa Fe", -40, 8, "center"),
    "Tesuque": ("Tesuque", 0, 9, "center"),
    "Eldorado at Santa Fe": ("Eldorado", 0, 0, "center"),
    "Agua Fria": ("Agua Fria", -6, 10, "right"),
    "La Cienega": ("La Cienega", 0, 0, "center"),
    "Pojoaque": ("Pojoaque", 0, 0, "center"),
    "Hyde Park": ("Hyde Park", 8, -10, "left"),
    "Glorieta": ("Glorieta", 0, 0, "center"),
}
MARK_LABELS = {  # point -> (dx pt, dy pt, ha)
    "Plaza": (9, -8, "left"), "Ski area base": (-10, 0, "right"), "KSAF": (10, 0, "left"),
    "921 Elk Cabin": (10, -2, "left"), "922 Santa Fe": (-10, -6, "right"),
    "Santa Fe Baldy": (10, 4, "left"), "Deception & Lake Peak": (10, -6, "left"),
}


def pixel_grid():
    xs = FX0 + (np.arange(PX_W) + .5) / PX_W * (FX1 - FX0)
    ys = FY1 - (np.arange(PX_H) + .5) / PX_H * (FY1 - FY0)
    X, Y = np.meshgrid(xs, ys)
    lon, lat = PROJ(X * 1e3, Y * 1e3, inverse=True)
    return xs, ys, X, Y, lon, lat


def xy(lon, lat):
    x, y = PROJ(lon, lat)
    return x / 1e3, y / 1e3


def snap(lon, lat, z, xs, ys, r=.15):
    x, y = xy(lon, lat)
    near = (np.abs(xs[None, :] - x) < r) & (np.abs(ys[:, None] - y) < r)
    i, j = np.unravel_index(np.argmax(np.where(near, z, -1)), z.shape)
    return float(xs[j]), float(ys[i]), float(z[i, j])


def places_in_frame():
    r = shapefile.Reader(str(pdm.RAW / "tiger" / "tl_2024_35_place.shp"))
    out = []
    for sr in r.iterShapeRecords():
        d = sr.record.as_dict()
        pts = np.asarray(sr.shape.points)
        x, y = xy(pts[:, 0], pts[:, 1])
        if x.max() < FX0 or x.min() > FX1 or y.max() < FY0 or y.min() > FY1:
            continue
        parts = list(sr.shape.parts) + [len(pts)]
        verts, codes, rings = [], [], []
        for a, b in zip(parts[:-1], parts[1:]):
            ring = np.c_[x[a:b], y[a:b]]
            rings.append(ring)
            verts += ring.tolist()
            codes += [MPath.MOVETO] + [MPath.LINETO] * (len(ring) - 2) + [MPath.CLOSEPOLY]
        # shapefile rings: clockwise = outer, anticlockwise = hole of the outer that contains it
        outers, holes = [], []
        for ring in rings:
            (outers if not shapely.LinearRing(ring).is_ccw else holes).append(ring)
        polys = [shapely.Polygon(o) for o in outers]
        for h in holes:
            hp = shapely.Polygon(h)
            k = next(i for i, q in enumerate(polys) if q.contains(hp.representative_point()))
            polys[k] = polys[k].difference(hp)
        geom = shapely.make_valid(shapely.union_all(polys))
        out.append(dict(name=d["NAME"], city=d["NAME"] == "Santa Fe" and d["CLASSFP"].startswith("C"),
                        path=MPath(verts, codes), geom=geom))
    return out


def numbers(z, xs, ys, X, Y, pts, pls):
    nest = shapely.box(NX0, NY0, NX1, NY1)
    city = [p for p in pls if p["city"]]
    assert len(city) == 1
    cg = city[0]["geom"]
    out = {"nest_km": dict(west=round(NX0, 2), east=round(NX1, 2), south=round(NY0, 2), north=round(NY1, 2),
                           size=[round(NX1 - NX0, 1), round(NY1 - NY0, 1)],
                           cells_500m=[int(round((NX1 - NX0) / pdm.NEST_DX)), int(round((NY1 - NY0) / pdm.NEST_DX))]),
           "santa_fe_city_area_km2": round(cg.area, 1),
           "santa_fe_city_share_inside_nest": round(cg.intersection(nest).area / cg.area, 3),
           "santa_fe_city_share_inside_boundary_strip": round(
               cg.intersection(nest.difference(shapely.box(NX0 + pdm.NEST_RELAX, NY0 + pdm.NEST_RELAX,
                                                           NX1 - pdm.NEST_RELAX, NY1 - pdm.NEST_RELAX))).area
               / cg.area, 3),
           "santa_fe_city_min_distance_inside_km": dict(
               west=round(cg.bounds[0] - NX0, 1), south=round(cg.bounds[1] - NY0, 1),
               east=round(NX1 - cg.bounds[2], 1), north=round(NY1 - cg.bounds[3], 1))}
    dist = {}
    for n, (x, y, _) in pts.items():
        if n in ("Ski area base",):
            continue
        dist[n] = dict(west=round(x - NX0, 1), east=round(NX1 - x, 1), south=round(y - NY0, 1),
                       north=round(NY1 - y, 1))
    out["distance_inside_from_each_edge_km"] = dist
    dx = xs[1] - xs[0]
    k = max(int(round(pdm.NEST_DX / dx)), 1)
    z5 = uniform_filter(z, k)
    gy, gx = np.gradient(z5, dx * 1e3)
    slope = np.degrees(np.arctan(np.hypot(gx, gy)))
    inner = (X >= NX0) & (X <= NX1) & (Y >= NY0) & (Y <= NY1)
    S = pdm.NEST_RELAX
    strips = {"north": inner & (Y >= NY1 - S), "south": inner & (Y <= NY0 + S),
              "east": inner & (X >= NX1 - S), "west": inner & (X <= NX0 + S)}
    st = {}
    for side, m in strips.items():
        i = np.argmax(np.where(m, z, -1))
        lon, lat = PROJ(X.flat[i] * 1e3, Y.flat[i] * 1e3, inverse=True)
        st[side] = dict(max_elev_m=round(float(z.flat[i])), at_lat_lon=[round(lat, 3), round(lon, 3)],
                        max_slope_deg_500m=round(float(slope[m].max()), 1),
                        km2_above_3000m=round(float((m & (z > 3000)).sum() * dx * dx), 1))
    out["boundary_strip_2p5km_inside"] = st
    eld = [p for p in pls if p["name"] == "Eldorado at Santa Fe"][0]["geom"]
    lac = [p for p in pls if p["name"] == "La Cienega"][0]["geom"]
    out["eldorado_share_inside_nest"] = round(eld.intersection(nest).area / eld.area, 3)
    out["la_cienega_share_inside_nest"] = round(lac.intersection(nest).area / lac.area, 3)
    return out


def draw(rgb, pls, pts, out_png, strict):
    fs.configure()
    fig = plt.figure(figsize=(FIG_W, FIG_H), dpi=fs.DPI)
    ax = fig.add_axes([0, BAND_H / FIG_H, 1, MAP_H / FIG_H])
    ax.imshow(rgb, extent=(FX0, FX1, FY0, FY1), origin="upper", interpolation="lanczos", zorder=0)
    ax.set_xlim(FX0, FX1)
    ax.set_ylim(FY0, FY1)
    ax.set_aspect("equal")
    ax.axis("off")
    for p in pls:
        if p["city"]:
            ax.add_patch(PathPatch(p["path"], facecolor=CITY, alpha=.20, edgecolor="none", zorder=2))
            ax.add_patch(PathPatch(p["path"], facecolor="none", edgecolor=CITY, lw=2.0, zorder=2.2))
        else:
            ax.add_patch(PathPatch(p["path"], facecolor=CITY, alpha=.07, edgecolor="none", zorder=2))
            ax.add_patch(PathPatch(p["path"], facecolor="none", edgecolor=CITY, lw=.6, alpha=.45, zorder=2.1))
    S = pdm.NEST_RELAX
    ring = MPath.make_compound_path(
        MPath([(NX0, NY0), (NX1, NY0), (NX1, NY1), (NX0, NY1), (NX0, NY0)], [1, 2, 2, 2, 79]),
        MPath([(NX0 + S, NY0 + S), (NX0 + S, NY1 - S), (NX1 - S, NY1 - S), (NX1 - S, NY0 + S), (NX0 + S, NY0 + S)],
              [1, 2, 2, 2, 79]))
    ax.add_patch(PathPatch(ring, facecolor=fs.INK, alpha=.10, edgecolor="none", zorder=3))
    ax.add_patch(Rectangle((NX0, NY0), NX1 - NX0, NY1 - NY0, fill=False, edgecolor=fs.INK, lw=2.6,
                           linestyle=(0, (6, 3.5)), zorder=4))
    # place labels at the centre of the part of each place that lies in the frame
    frame = shapely.box(FX0, FY0, FX1, FY1)
    for p in pls:
        if p["name"] not in PLACE_LABELS:
            continue
        lab, dx, dy, ha = PLACE_LABELS[p["name"]]
        c = p["geom"].intersection(frame).representative_point()
        city = p["city"]
        ax.annotate(lab, (c.x, c.y), xytext=(dx, dy), textcoords="offset points", ha=ha, va="center",
                    fontsize=fs.BASE * (1.0 if city else .76), fontweight="semibold" if city else "normal",
                    color=fs.INK, path_effects=HALO, zorder=7)
    for lab, (lo, la, dx, dy, ha) in AREA_LABELS.items():
        ax.annotate(lab, xy(lo, la), xytext=(dx, dy), textcoords="offset points", ha=ha, va="center",
                    fontsize=fs.BASE * .70, color=fs.INK, fontstyle="italic", path_effects=HALO, zorder=7)
    style = {"plaza": dict(marker="*", ms=17, color=fs.INK, mec="white", mew=1.2),
             "ski": dict(marker="D", ms=9, color=fs.INK, mec="white", mew=1.2),
             "peak": dict(marker="^", ms=11, color=fs.INK, mec="white", mew=1.0),
             "snotel": dict(marker="o", ms=11, color=pdm.SNOTEL_C, mec="white", mew=1.3),
             "asos": dict(marker="s", ms=10, color=pdm.ASOS_C, mec="white", mew=1.3)}
    for n, (x, y, kind) in pts.items():
        ax.plot(x, y, lw=0, zorder=6.5, **style[kind])
        dx, dy, ha = MARK_LABELS[n]
        col = pdm.SNOTEL_C if kind == "snotel" else fs.INK2 if kind == "peak" else fs.INK
        ax.annotate(n, (x, y), xytext=(dx, dy), textcoords="offset points", ha=ha, va="center",
                    fontsize=fs.BASE * .74, color=col, fontstyle="italic" if kind == "peak" else "normal",
                    fontweight="semibold" if kind in ("snotel", "asos") else "normal", path_effects=HALO, zorder=7)

    # band under the map: scale bar and north arrow on the left, key on the right
    band = fig.add_axes([0, 0, 1, BAND_H / FIG_H])
    band.set_xlim(FX0, FX1)
    band.set_ylim(0, 1)
    band.axis("off")
    km = 5.0
    bx = FX0 + 2.5
    lon0, lat0 = PROJ(bx * 1e3, (NY0 + NY1) / 2 * 1e3, inverse=True)
    lon1, lat1 = PROJ((bx + km) * 1e3, (NY0 + NY1) / 2 * 1e3, inverse=True)
    assert abs(GEOD.inv(lon0, lat0, lon1, lat1)[2] / 1e3 - km) < .01
    band.plot([bx, bx + km], [.42, .42], color=fs.INK2, lw=2.4, solid_capstyle="butt")
    for xx in (bx, bx + km):
        band.plot([xx, xx], [.36, .48], color=fs.INK2, lw=2.4)
    band.text(bx + km / 2, .56, "5 km", ha="center", va="bottom", fontsize=fs.BASE * .75, color=fs.INK2)
    xc, yc = (FX0 + FX1) / 2, (FY0 + FY1) / 2
    lon, lat = PROJ(xc * 1e3, yc * 1e3, inverse=True)
    x2, y2 = xy(lon, lat + .02)
    ang = np.arctan2(x2 - xc, y2 - yc)
    nx_ = bx + km + 4.0
    band.annotate("", xy=(nx_ + .9 * np.sin(ang), .80), xytext=(nx_, .24),
                  arrowprops=dict(arrowstyle="-|>", lw=1.6, color=fs.INK2, mutation_scale=22))
    band.text(nx_ + 1.1, .55, "N", ha="left", va="center", fontsize=fs.BASE * .75, color=fs.INK2)
    handles = [Line2D([], [], color=fs.INK, lw=2.6, linestyle=(0, (6, 3.5)), label="Candidate 500 m nest"),
               Patch(facecolor=fs.INK, alpha=.10, edgecolor="none", label="2.5 km boundary strip"),
               Patch(facecolor=CITY, alpha=.25, edgecolor=CITY, lw=2.0, label="Santa Fe city limits"),
               Patch(facecolor=(*__import__("matplotlib").colors.to_rgb(CITY), .08),
                     edgecolor=(*__import__("matplotlib").colors.to_rgb(CITY), .45), lw=.6, label="Other places"),
               Line2D([], [], lw=0, label="Plaza", **style["plaza"]),
               Line2D([], [], lw=0, label="Ski area base", **style["ski"]),
               Line2D([], [], lw=0, label="Peak", **style["peak"]),
               Line2D([], [], lw=0, label="SNOTEL", **style["snotel"]),
               Line2D([], [], lw=0, label="Airport (ASOS)", **style["asos"])]
    band.legend(handles=handles, loc="center right", bbox_to_anchor=(.995, .5), ncol=3, frameon=False,
                fontsize=fs.BASE * .72, handlelength=2.9, labelspacing=.55, columnspacing=1.6, labelcolor=fs.INK)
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
    z, ntiles = pdm.dem(lon, lat, zoom=ZOOM)
    dx_m = (xs[1] - xs[0]) * 1e3
    rgb = pdm.relief_rgb(z, pdm.hillshade(z, dx_m, zf=1.15))
    pls = places_in_frame()
    pts = {}
    for n, (lo, la, kind) in POINTS.items():
        pts[n] = (*xy(lo, la), kind)
    snotel, asos = pdm.stations()
    for s in snotel:
        if s["id"] in ("921", "922"):
            pts[f"{s['id']} {s['name']}"] = (s["x"], s["y"], "snotel")
    pts["KSAF"] = next((s["x"], s["y"], "asos") for s in asos if s["id"] == "KSAF")
    peaks = {"Santa Fe Baldy": "Santa_Fe_Baldy", "Deception & Lake Peak": "Deception_Peak__New_Mexico"}
    for n, f in peaks.items():
        h = [h for h in json.loads((pdm.RAW / "nominatim" / f"{f}.json").read_text()) if h["type"] == "peak"][0]
        x, y, _ = snap(float(h["lon"]), float(h["lat"]), z, xs, ys)
        pts[n] = (x, y, "peak")
    nums = numbers(z, xs, ys, X, Y, pts, pls)
    nums["dem"] = f"Terrarium z{ZOOM}, {ntiles} tiles, sampled at {dx_m:.0f} m"
    outdir.mkdir(parents=True, exist_ok=True)
    (outdir / "nest_numbers.json").write_text(json.dumps(nums, indent=1, ensure_ascii=False) + "\n")
    draw(rgb, pls, pts, outdir / "nest_zoom.png", "--draft" not in sys.argv)


if __name__ == "__main__":
    main()
