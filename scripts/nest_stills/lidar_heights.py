"""Building heights for downtown Santa Fe from USGS 3DEP lidar (Santa_Fe_County_QL2_Lidar, flown 2014).

Run in the lidar venv, isolated, with every path passed as an argument (the LAZ files are untrusted downloads):

    /home/christopherren/santa_fe_woof/.venv_lidar/bin/python -I scripts/nest_stills/lidar_heights.py \
        --laz data/raw/lidar_3dep/*.laz --osm data/nest_stills/osm/buildings.json \
        --osm data/nest_stills/osm/buildings_rel_downtown.json --box -105.9555 35.6755 -105.9318 35.6965 \
        --out data/nest_stills/downtown_lidar.npz --table data/nest_stills/downtown_lidar_buildings.json

The standard method:
  * ground model (DTM): class-2 (ground) points, mean per 1 m cell, gaps (under buildings, trees) filled by linear
    interpolation on a Delaunay triangulation of the filled cells (a TIN), the edge by nearest;
  * surface model (DSM): the highest first return per 1 m cell (noise classes 7 and 18 and withheld points dropped),
    small gaps filled by the same TIN;
  * height above ground = DSM - DTM;
  * per OSM footprint: the 90th percentile of the 1 m height-above-ground cells whose centres lie inside it, after
    shrinking the footprint 0.5 m so wall and ground hits at its edge do not count (used unshrunk when shrinking
    would remove more than half of it). These tiles have no class 6 (buildings), so trees over a roof count too.
    Sensitivity check: the same percentile from single returns only (trees mostly give several returns), or from
    class-6 points when a tile has them.
Units: the tiles are NAD83(HARN) New Mexico Central in US survey feet, NAVD88 heights in US survey feet. Grids keep
the tiles' horizontal CRS (feet) with 1 m cells; every height written out is in metres.
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import shapely
from pyproj import CRS, Transformer
from scipy.interpolate import LinearNDInterpolator, NearestNDInterpolator

FT = 1200.0 / 3937.0                          # US survey foot in metres
NOISE = (7, 18)


def read_box(paths, box_ll):
    """Points of every tile inside the lon/lat box (plus nothing else), in the tiles' CRS."""
    import laspy                                          # only in the lidar venv; the helpers below are shared
    crs = None
    parts, info = [], []
    for p in paths:
        with laspy.open(p) as f:
            h = f.header
            c = h.parse_crs()
            assert c is not None, p
            crs = crs or c
            assert c == crs, (p, "tiles must share one CRS")
            tr = Transformer.from_crs("EPSG:4326", c, always_xy=True)
            W, S, E, N = box_ll
            xs, ys = tr.transform([W, E, E, W], [S, S, N, N])
            x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
            pts = f.read()
            m = (pts.x >= x0) & (pts.x <= x1) & (pts.y >= y0) & (pts.y <= y1)
            d = dict(x=np.asarray(pts.x)[m], y=np.asarray(pts.y)[m], z=np.asarray(pts.z)[m],
                     cls=np.asarray(pts.classification)[m].astype(np.uint8),
                     rn=np.asarray(pts.return_number)[m].astype(np.uint8),
                     nr=np.asarray(pts.number_of_returns)[m].astype(np.uint8))
            d["withheld"] = np.asarray(pts.withheld)[m].astype(bool) if "withheld" in pts.point_format.dimension_names \
                else np.zeros(m.sum(), bool)
            gps = np.asarray(pts.gps_time)[m] if "gps_time" in pts.point_format.dimension_names else None
            parts.append(d)
            info.append(dict(file=Path(p).name, version=str(h.version), point_format=h.point_format.id,
                             points=int(h.point_count), in_box=int(m.sum()),
                             adjusted_gps=adjusted(h),
                             gps_min=float(gps.min()) if gps is not None and len(gps) else None,
                             gps_max=float(gps.max()) if gps is not None and len(gps) else None,
                             creation=str(h.creation_date), software=str(h.generating_software).strip("\x00 "),
                             scales=[float(s) for s in h.scales]))
    pts = {k: np.concatenate([d[k] for d in parts]) for k in parts[0]}
    return pts, crs, info


def adjusted(h):
    ge = h.global_encoding
    t = getattr(ge, "gps_time_type", None)
    if t is not None:
        return "STANDARD" in str(t).upper()
    return bool(int(getattr(ge, "value", ge)) & 1)


def gps_dates(info):
    """Adjusted standard GPS time (seconds since 1980-01-06 minus 1e9) -> UTC dates, ignoring leap seconds."""
    out = []
    for i in info:
        if i["gps_min"] is None:
            continue
        # GPS week time never exceeds 604,800 s; larger values are adjusted standard GPS time even when the
        # header's global-encoding bit is not set (these PDAL 1.1 re-writes leave it unset)
        if i["adjusted_gps"] or i["gps_min"] > 604800:
            t0 = datetime(1980, 1, 6) + timedelta(seconds=i["gps_min"] + 1e9)
            t1 = datetime(1980, 1, 6) + timedelta(seconds=i["gps_max"] + 1e9)
            how = "flagged" if i["adjusted_gps"] else "inferred from the values (bit not set)"
            out.append((i["file"], t0.strftime("%Y-%m-%d"), t1.strftime("%Y-%m-%d"), how))
        else:
            out.append((i["file"], "GPS week time (no date)", "", ""))
    return out


def grid_cells(x, y, gx0, gy1, cell, ny, nx):
    j = np.floor((x - gx0) / cell).astype(np.int64)
    i = np.floor((gy1 - y) / cell).astype(np.int64)
    ok = (i >= 0) & (i < ny) & (j >= 0) & (j < nx)
    return i, j, ok


def tin_fill(grid, cell_xy):
    """Fill NaN cells by linear interpolation on a Delaunay TIN of the filled cells; nearest outside the hull."""
    gx, gy = cell_xy
    have = np.isfinite(grid)
    if have.all():
        return grid
    pts = np.c_[gx[have], gy[have]]
    lin = LinearNDInterpolator(pts, grid[have])
    out = grid.copy()
    miss = ~have
    out[miss] = lin(gx[miss], gy[miss])
    still = ~np.isfinite(out)
    if still.any():
        out[still] = NearestNDInterpolator(pts, grid[have])(gx[still], gy[still])
    return out


def footprints(osm_files, crs, bounds):
    """OSM building ways and multipolygon relations -> shapely polygons in the tiles' CRS (feet)."""
    tr = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    x0, y0, x1, y1 = bounds
    out = []
    for f in osm_files:
        js = json.loads(Path(f).read_text())
        for el in js["elements"]:
            tags = el.get("tags", {})
            if tags.get("building", "no") == "no":     # building=no is an area that is NOT a building
                continue
            rings_out, rings_in = [], []
            if el["type"] == "way" and el.get("geometry"):
                rings_out.append([(p["lon"], p["lat"]) for p in el["geometry"]])
            elif el["type"] == "relation":
                rings_out, rings_in = relation_rings(el)
            else:
                continue
            polys = []
            for r in rings_out:
                if len(r) < 4:
                    continue
                xs, ys = tr.transform([p[0] for p in r], [p[1] for p in r])
                polys.append(shapely.Polygon(np.c_[xs, ys]))
            holes = []
            for r in rings_in:
                if len(r) < 4:
                    continue
                xs, ys = tr.transform([p[0] for p in r], [p[1] for p in r])
                holes.append(shapely.Polygon(np.c_[xs, ys]))
            if not polys:
                continue
            g = shapely.union_all([shapely.make_valid(p) for p in polys])
            if holes:
                g = shapely.difference(g, shapely.union_all([shapely.make_valid(h) for h in holes]))
            bx0, by0, bx1, by1 = g.bounds
            if bx1 < x0 or bx0 > x1 or by1 < y0 or by0 > y1:
                continue
            out.append(dict(id=f"{el['type']}/{el['id']}", tags=tags, geom=g))
    return out


def relation_rings(el):
    """Join a multipolygon relation's member ways into closed outer and inner rings (lon, lat)."""
    def join(ways):
        ways = [list(w) for w in ways if len(w) >= 2]
        rings = []
        while ways:
            cur = ways.pop(0)
            changed = True
            while cur[0] != cur[-1] and changed:
                changed = False
                for k, w in enumerate(ways):
                    if w[0] == cur[-1]:
                        cur += w[1:]
                    elif w[-1] == cur[-1]:
                        cur += w[::-1][1:]
                    elif w[-1] == cur[0]:
                        cur = w + cur[1:]
                    elif w[0] == cur[0]:
                        cur = w[::-1] + cur[1:]
                    else:
                        continue
                    ways.pop(k)
                    changed = True
                    break
            if cur[0] == cur[-1]:
                rings.append(cur)
        return rings
    outer, inner = [], []
    for m in el.get("members", []):
        if m.get("type") != "way" or not m.get("geometry"):
            continue
        g = [(p["lon"], p["lat"]) for p in m["geometry"]]
        (inner if m.get("role") == "inner" else outer).append(g)
    return join(outer), join(inner)


def osm_height(tags):
    """OSM `height` in metres (plain number = metres; 'ft' or ' suffix = feet), else None."""
    h = tags.get("height")
    if h is None:
        return None
    s = h.strip().lower().replace(",", ".")
    try:
        if s.endswith("ft") or s.endswith("'"):
            return float(s.rstrip("ft'").strip()) * 0.3048
        return float(s.replace("m", "").strip())
    except ValueError:
        return None


def osm_levels(tags):
    v = tags.get("building:levels")
    try:
        return float(v) if v is not None else None
    except ValueError:
        return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--laz", nargs="+", required=True)
    ap.add_argument("--osm", action="append", required=True)
    ap.add_argument("--box", nargs=4, type=float, required=True, metavar=("W", "S", "E", "N"))
    ap.add_argument("--out", required=True)
    ap.add_argument("--table", required=True)
    ap.add_argument("--mode", default="points", choices=["points", "grid"],
                    help="points: the downtown run (per-point footprint stats); grid: cell grids, for big boxes")
    ap.add_argument("--cell", type=float, default=1.0, help="grid mode: cell size in metres")
    a = ap.parse_args()
    if a.mode == "grid":
        return main_grid(a)

    pts, crs, info = read_box(a.laz, a.box)
    ucrs = CRS.from_user_input(crs)
    unit = ucrs.axis_info[0].unit_name
    hfac = FT if "US survey foot" in unit else (0.3048 if "foot" in unit else 1.0)
    vunit = ucrs.sub_crs_list[1].axis_info[0].unit_name if ucrs.is_compound else unit
    vfac = FT if "US survey foot" in vunit else (0.3048 if "foot" in vunit else 1.0)
    cell = 1.0 / hfac                                     # 1 m in the tiles' horizontal unit
    keep = ~pts["withheld"] & ~np.isin(pts["cls"], NOISE)
    classes = {int(c): int(n) for c, n in zip(*np.unique(pts["cls"], return_counts=True))}
    x0, x1 = float(pts["x"].min()), float(pts["x"].max())
    y0, y1 = float(pts["y"].min()), float(pts["y"].max())
    nx, ny = int(np.ceil((x1 - x0) / cell)), int(np.ceil((y1 - y0) / cell))
    gx0, gy1 = x0, y1
    xc = gx0 + (np.arange(nx) + .5) * cell
    yc = gy1 - (np.arange(ny) + .5) * cell
    GX, GY = np.meshgrid(xc, yc)
    z_m = pts["z"] * vfac
    # ground model
    g = keep & (pts["cls"] == 2)
    i, j, ok = grid_cells(pts["x"][g], pts["y"][g], gx0, gy1, cell, ny, nx)
    s = np.zeros((ny, nx)); n = np.zeros((ny, nx))
    np.add.at(s, (i[ok], j[ok]), z_m[g][ok]); np.add.at(n, (i[ok], j[ok]), 1)
    dtm = np.where(n > 0, s / np.maximum(n, 1), np.nan)
    ground_cover = float((n > 0).mean())
    dtm = tin_fill(dtm, (GX, GY))
    # surface model: highest first return per cell
    fr = keep & (pts["rn"] == 1)
    i, j, ok = grid_cells(pts["x"][fr], pts["y"][fr], gx0, gy1, cell, ny, nx)
    dsm = np.full((ny, nx), -np.inf)
    np.maximum.at(dsm, (i[ok], j[ok]), z_m[fr][ok])
    dsm[~np.isfinite(dsm)] = np.nan
    first_cover = float(np.isfinite(dsm).mean())
    dsm = tin_fill(dsm, (GX, GY))
    hag_grid = np.clip(dsm - dtm, 0, None)
    # height above ground of every kept point (bilinear DTM at the point)
    fi = (gy1 - pts["y"]) / cell - .5
    fj = (pts["x"] - gx0) / cell - .5
    from scipy.ndimage import map_coordinates
    hag = z_m - map_coordinates(dtm, [fi, fj], order=1, mode="nearest")
    has6 = classes.get(6, 0) > 0
    # sensitivity check: single returns only (trees mostly give several returns; roofs one)
    single = keep & (pts["rn"] == 1) & (pts["nr"] == 1) & (pts["cls"] != 2)
    if has6:
        single = keep & (pts["cls"] == 6)
    ux, uy, uh = pts["x"][single], pts["y"][single], hag[single]
    allfr = keep & (pts["rn"] == 1)
    ax_, ay_ = pts["x"][allfr], pts["y"][allfr]
    # footprints
    fps = footprints(a.osm, crs, (x0, y0, x1, y1))
    rows = []
    for fp in fps:
        geom = fp["geom"]
        inner = geom.buffer(-0.5 / hfac)
        shrunk = (not inner.is_empty) and inner.area >= .5 * geom.area
        gg = inner if shrunk else geom
        bx0, by0, bx1, by1 = gg.bounds
        # primary: the 1 m height-above-ground cells (DSM - DTM) whose centres are inside the footprint
        ci = np.flatnonzero((yc >= by0) & (yc <= by1))
        cj = np.flatnonzero((xc >= bx0) & (xc <= bx1))
        hv = np.array([])
        if len(ci) and len(cj):
            sub_x, sub_y = np.meshgrid(xc[cj], yc[ci])
            m = shapely.contains_xy(gg, sub_x, sub_y)
            hv = hag_grid[np.ix_(ci, cj)][m]
        if not len(hv):                                   # footprint smaller than a cell: the cell it sits in
            cxy = gg.representative_point()
            ii, jj = int((gy1 - cxy.y) // cell), int((cxy.x - gx0) // cell)
            if 0 <= ii < ny and 0 <= jj < nx:
                hv = np.array([hag_grid[ii, jj]])
        # lidar points actually inside (first returns), and the single-return sensitivity height
        sel = np.flatnonzero((ax_ >= bx0) & (ax_ <= bx1) & (ay_ >= by0) & (ay_ <= by1))
        if len(sel):
            sel = sel[shapely.contains_xy(gg, ax_[sel], ay_[sel])]
        s1 = np.flatnonzero((ux >= bx0) & (ux <= bx1) & (uy >= by0) & (uy <= by1))
        if len(s1):
            s1 = s1[shapely.contains_xy(gg, ux[s1], uy[s1])]
        cx, cy = geom.centroid.x, geom.centroid.y
        inside_cov = (x0 <= cx <= x1) and (y0 <= cy <= y1)
        rows.append(dict(id=fp["id"], name=fp["tags"].get("name"), building=fp["tags"].get("building"),
                         area_m2=round(geom.area * hfac ** 2, 1), shrunk=bool(shrunk), cells=int(len(hv)),
                         first_returns=int(len(sel)), single_returns=int(len(s1)),
                         p90=round(float(np.percentile(hv, 90)), 2) if len(hv) else None,
                         p50=round(float(np.percentile(hv, 50)), 2) if len(hv) else None,
                         p99=round(float(np.percentile(hv, 99)), 2) if len(hv) else None,
                         p90_single=round(float(np.percentile(uh[s1], 90)), 2) if len(s1) >= 5 else None,
                         osm_height=osm_height(fp["tags"]), osm_levels=osm_levels(fp["tags"]),
                         centroid_in_grid=bool(inside_cov)))
    meta = dict(crs_name=ucrs.name, horizontal_unit=unit, vertical_unit=vunit, horizontal_m_per_unit=hfac,
                vertical_m_per_unit=vfac, cell_units=cell, grid_shape=[ny, nx], grid_x0=gx0, grid_y1=gy1,
                box_lonlat=a.box, tiles=info, flight_dates_from_gps=gps_dates(info), classes_in_box=classes,
                class6_present=has6, points_in_box=int(len(pts["x"])), points_kept=int(keep.sum()),
                first_returns_kept=int(fr.sum()), ground_points=int(g.sum()),
                area_m2=round((x1 - x0) * (y1 - y0) * hfac ** 2),
                ground_cells_with_points=round(ground_cover, 4), first_return_cells_with_points=round(first_cover, 4),
                height_points="class 6" if has6 else "first returns (no class 6 in the tiles)",
                footprints=len(rows))
    np.savez_compressed(a.out, dtm=dtm.astype(np.float32), dsm=dsm.astype(np.float32),
                        hag=hag_grid.astype(np.float32), meta=json.dumps(meta), crs_wkt=ucrs.to_wkt())
    Path(a.table).write_text(json.dumps(dict(meta=meta, buildings=rows), indent=1, ensure_ascii=False) + "\n")
    print(json.dumps(meta, indent=1, default=str))



# ---------------------------------------------------------------------------------------------- grid mode
def main_grid(a):
    """The same method on cell grids, accumulated tile by tile (memory-light, fast for many tiles): ground mean per
    cell (class 2), highest first return per cell, highest single return per cell (not ground), first-return count per
    cell. Footprint statistics come from the cells: 90th percentile of DSM - DTM (primary), of single-return height
    (sensitivity), and the first-return count inside (no-lidar check)."""
    import laspy
    from scipy.ndimage import distance_transform_edt
    W, S, E, N = a.box
    crs = None
    info, classes = [], {}
    grids = None
    for p in a.laz:
        with laspy.open(p) as f:
            h = f.header
            c = h.parse_crs()
            crs = crs or c
            assert c == crs, p
            if grids is None:
                ucrs = CRS.from_user_input(crs)
                unit = ucrs.axis_info[0].unit_name
                hfac = FT if "US survey foot" in unit else (0.3048 if "foot" in unit else 1.0)
                vunit = ucrs.sub_crs_list[1].axis_info[0].unit_name if ucrs.is_compound else unit
                vfac = FT if "US survey foot" in vunit else (0.3048 if "foot" in vunit else 1.0)
                tr = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
                xs_, ys_ = tr.transform([W, E, E, W], [S, S, N, N])
                x0, x1, y0, y1 = min(xs_), max(xs_), min(ys_), max(ys_)
                cell = a.cell / hfac
                nx, ny = int(np.ceil((x1 - x0) / cell)), int(np.ceil((y1 - y0) / cell))
                gx0, gy1 = x0, y1
                grids = dict(gs=np.zeros((ny, nx)), gn=np.zeros((ny, nx), np.int32),
                             dsm=np.full((ny, nx), -np.inf), smax=np.full((ny, nx), -np.inf),
                             fn=np.zeros((ny, nx), np.int32))
            pts = f.read()
            dn = pts.point_format.dimension_names
            x, y = np.asarray(pts.x), np.asarray(pts.y)
            m = (x >= x0) & (x <= x1) & (y >= y0) & (y <= y1)
            x, y = x[m], y[m]
            z = np.asarray(pts.z)[m] * vfac
            cls = np.asarray(pts.classification)[m].astype(np.uint8)
            rn = np.asarray(pts.return_number)[m]
            nr = np.asarray(pts.number_of_returns)[m]
            wh = np.asarray(pts.withheld)[m].astype(bool) if "withheld" in dn else np.zeros(m.sum(), bool)
            gps = np.asarray(pts.gps_time)[m] if "gps_time" in dn else None
            for cc, nn in zip(*np.unique(cls, return_counts=True)):
                classes[int(cc)] = classes.get(int(cc), 0) + int(nn)
            info.append(dict(file=Path(p).name, version=str(h.version), point_format=h.point_format.id,
                             points=int(h.point_count), in_box=int(m.sum()), adjusted_gps=adjusted(h),
                             gps_min=float(gps.min()) if gps is not None and len(gps) else None,
                             gps_max=float(gps.max()) if gps is not None and len(gps) else None))
            keep = ~wh & ~np.isin(cls, NOISE)
            i = np.floor((gy1 - y) / cell).astype(np.int64)
            j = np.floor((x - gx0) / cell).astype(np.int64)
            ok = keep & (i >= 0) & (i < ny) & (j >= 0) & (j < nx)
            g = ok & (cls == 2)
            np.add.at(grids["gs"], (i[g], j[g]), z[g])
            np.add.at(grids["gn"], (i[g], j[g]), 1)
            fr = ok & (rn == 1)
            np.maximum.at(grids["dsm"], (i[fr], j[fr]), z[fr])
            np.add.at(grids["fn"], (i[fr], j[fr]), 1)
            sg = fr & (nr == 1) & (cls != 2)
            np.maximum.at(grids["smax"], (i[sg], j[sg]), z[sg])
            del pts, x, y, z, cls, rn, nr, wh, i, j
    G = grids
    xc = gx0 + (np.arange(nx) + .5) * cell
    yc = gy1 - (np.arange(ny) + .5) * cell
    dtm = np.where(G["gn"] > 0, G["gs"] / np.maximum(G["gn"], 1), np.nan)
    ground_cover = float((G["gn"] > 0).mean())
    GX, GY = np.meshgrid(xc, yc)
    dtm = tin_fill(dtm, (GX, GY))                         # TIN under buildings and trees
    dsm = G["dsm"]
    first_cover = float(np.isfinite(dsm).mean())
    miss = ~np.isfinite(dsm)                              # few DSM gaps: nearest filled cell
    if miss.any():
        idx = distance_transform_edt(miss, return_distances=False, return_indices=True)
        dsm = dsm[tuple(idx)]
    hag = np.clip(dsm - dtm, 0, None)
    hs = np.where(np.isfinite(G["smax"]), G["smax"] - dtm, np.nan)
    has6 = classes.get(6, 0) > 0
    fps = footprints(a.osm, crs, (x0, y0, x1, y1))
    rows = []
    for fp in fps:
        geom = fp["geom"]
        inner = geom.buffer(-0.5 / hfac)
        shrunk = (not inner.is_empty) and inner.area >= .5 * geom.area
        gg = inner if shrunk else geom
        bx0, by0, bx1, by1 = gg.bounds
        ci = np.flatnonzero((yc >= by0) & (yc <= by1))
        cj = np.flatnonzero((xc >= bx0) & (xc <= bx1))
        hv, sv, nfr = np.array([]), np.array([]), 0
        if len(ci) and len(cj):
            sx, sy = np.meshgrid(xc[cj], yc[ci])
            mm_ = shapely.contains_xy(gg, sx, sy)
            hv = hag[np.ix_(ci, cj)][mm_]
            sv = hs[np.ix_(ci, cj)][mm_]
            sv = sv[np.isfinite(sv)]
            nfr = int(G["fn"][np.ix_(ci, cj)][mm_].sum())
        if not len(hv):
            pt = gg.representative_point()
            ii, jj = int((gy1 - pt.y) // cell), int((pt.x - gx0) // cell)
            if 0 <= ii < ny and 0 <= jj < nx:
                hv = np.array([hag[ii, jj]])
                nfr = int(G["fn"][ii, jj])
        cx_, cy_ = geom.centroid.x, geom.centroid.y
        rows.append(dict(id=fp["id"], name=fp["tags"].get("name"), building=fp["tags"].get("building"),
                         area_m2=round(geom.area * hfac ** 2, 1), shrunk=bool(shrunk), cells=int(len(hv)),
                         first_returns=nfr, single_return_cells=int(len(sv)),
                         p90=round(float(np.percentile(hv, 90)), 2) if len(hv) else None,
                         p50=round(float(np.percentile(hv, 50)), 2) if len(hv) else None,
                         p99=round(float(np.percentile(hv, 99)), 2) if len(hv) else None,
                         p90_single=round(float(np.percentile(sv, 90)), 2) if len(sv) >= 5 else None,
                         osm_height=osm_height(fp["tags"]), osm_levels=osm_levels(fp["tags"]),
                         centroid_in_grid=bool((x0 <= cx_ <= x1) and (y0 <= cy_ <= y1))))
    meta = dict(mode="grid", crs_name=ucrs.name, horizontal_unit=unit, vertical_unit=vunit,
                horizontal_m_per_unit=hfac, vertical_m_per_unit=vfac, cell_units=cell, cell_m=a.cell,
                grid_shape=[ny, nx], grid_x0=gx0, grid_y1=gy1, box_lonlat=a.box, tiles=info,
                flight_dates_from_gps=gps_dates(info), classes_in_box=classes, class6_present=has6,
                points_in_box=int(sum(t["in_box"] for t in info)), area_m2=round((x1 - x0) * (y1 - y0) * hfac ** 2),
                ground_cells_with_points=round(ground_cover, 4), first_return_cells_with_points=round(first_cover, 4),
                height_points="cells of DSM - DTM" + ("" if not has6 else " (class 6 present)"), footprints=len(rows))
    np.savez_compressed(a.out, dtm=dtm.astype(np.float32), dsm=dsm.astype(np.float32), hag=hag.astype(np.float32),
                        meta=json.dumps(meta), crs_wkt=ucrs.to_wkt())
    Path(a.table).write_text(json.dumps(dict(meta=meta, buildings=rows), indent=1, ensure_ascii=False) + "\n")
    print(json.dumps({k: v for k, v in meta.items() if k != "tiles"}, indent=1, default=str))



if __name__ == "__main__":
    main()
