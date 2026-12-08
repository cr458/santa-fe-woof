#!/usr/bin/env python3
"""Detail layers for the zoomed-in map on the Plain page (web/v2/data/detail_roads.json, ski_lines.json).

    python -I scripts/build_map_detail.py <dir with tl_2024_35CCC_roads.zip> <ski_santa_fe_raw.json> <out dir>

Writes, into <out dir>:
  detail_roads.json  every road in the 1 km area from the US Census TIGER/Line 2024 county road files (public
                     domain): state highways at full detail, local streets, private and 4WD roads. Lines as
                     [class, x0, y0, dx, dy, ...]: integer steps of 1e-4 degrees (about 10 m) east and north of
                     the origin, each point after the first relative to the one before. Class 3 = interstate or freeway (S1100), 0 = state or US
                     highway (S1200), 1 = street or ramp (S1400, S1630, S1740), 2 = 4WD track (S1500).
  ski_lines.json     Ski Santa Fe runs (with difficulty) and lifts from OpenStreetMap (ODbL), same encoding.
"""
import json
import sys
from pathlib import Path

import shapely
from pyogrio.raw import read as ogr_read

LAT0, LAT1, LON0, LON1 = 35.31, 36.39, -107.0, -105.07
ORIGIN = (-107.0, 35.3)
CLS = {"S1100": 3, "S1200": 0, "S1400": 1, "S1630": 1, "S1740": 1, "S1500": 2}
TOL = 0.00008   # ~8 m


def enc(coords, cls):
    pts = [(round((x - ORIGIN[0]) * 1e4), round((y - ORIGIN[1]) * 1e4)) for x, y in coords]
    out, px, py = [cls], None, None
    for x, y in pts:
        if px is None:
            out += [x, y]
        elif (x, y) != (px, py):
            out += [x - px, y - py]
        px, py = x, y
    return out if len(out) >= 5 else None


def roads(src):
    lines = []
    for f in sorted(Path(src).glob("tl_2024_35*_roads.zip")):
        meta, _, geom, cols = ogr_read(f"zip://{f}", columns=["MTFCC"])
        mt = cols[list(meta["fields"]).index("MTFCC")]
        g = shapely.from_wkb(geom)
        clip = shapely.box(LON0, LAT0, LON1, LAT1)
        for gi, m in zip(g, mt):
            if m not in CLS or not shapely.intersects(gi, clip):
                continue
            gi = shapely.simplify(shapely.intersection(gi, clip), TOL)
            for part in getattr(gi, "geoms", [gi]):
                if part.geom_type != "LineString":
                    continue
                e = enc(shapely.get_coordinates(part), CLS[m])
                if e:
                    lines.append(e)
    return lines


def ski(raw):
    d = json.loads(Path(raw).read_text())
    runs, lifts = [], []
    DIFF = {"novice": 0, "easy": 0, "intermediate": 1, "advanced": 2, "expert": 3, "freeride": 3, "extreme": 3}
    for e in d.get("elements", []):
        if e.get("type") != "way" or not e.get("geometry"):
            continue
        t, co = e.get("tags", {}), [(p["lon"], p["lat"]) for p in e["geometry"]]
        if t.get("piste:type") == "downhill":
            r = enc(co, DIFF.get(t.get("piste:difficulty", ""), 1))
            if r:
                runs.append(r)
        elif t.get("aerialway"):
            r = enc(co, 0)
            if r:
                lifts.append([t.get("name", "")] + r)
    return runs, lifts


def main(src, raw, out):
    out = Path(out)
    L = roads(src)
    (out / "detail_roads.json").write_text(json.dumps({
        "schema": "sfwx.detail-roads/v1", "origin": ORIGIN, "step": 1e-4,
        "source": "US Census Bureau TIGER/Line 2024 county roads (public domain)", "lines": L}, separators=(",", ":")))
    runs, lifts = ski(raw)
    (out / "ski_lines.json").write_text(json.dumps({
        "schema": "sfwx.ski-lines/v1", "origin": ORIGIN, "step": 1e-4,
        "source": "OpenStreetMap contributors (ODbL)", "runs": runs, "lifts": lifts}, separators=(",", ":")))
    for n in ("detail_roads.json", "ski_lines.json"):
        print(out / n, f"{(out / n).stat().st_size / 1e6:.2f} MB")
    print(len(L), "road lines;", sum(c[0] == 1 for c in L), "streets;", len(runs), "runs;", len(lifts), "lifts")


if __name__ == "__main__":
    main(*sys.argv[1:4])
