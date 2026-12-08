#!/usr/bin/env python3
"""Street and house-number index for the search box: web/v2/data/streets.json.

From the US Census TIGER/Line address-range files (ADDRFEAT, public domain): every street in the 1 km
forecast area, with the house numbers along it block by block, so the page can complete "1200 can..." to
"1200 Canyon Rd, Santa Fe, NM 87501" as it is typed, with no request to a server. An address is placed at
the middle of its block (each block is one Census edge, typically 50 to 150 m long): close enough for a
333 m forecast grid. Places (city, town or CDP) come from the TIGER PLACE polygons; a street outside every
place gets its county's name. Census abbreviations (Cam, Cll, Pso...) are written out in full.

    python -I scripts/build_streets.py <dir with tl_2024_35CCC_addrfeat.zip and tl_2024_35_place.zip>

Output (sfwx.streets/v2):
  origin [lon, lat]; places: names
  streets: [name, place index, ZIP, x, y, blocks]
    x, y: a point for the street as a whole, integer steps of 1e-5 degrees east and north of the origin
    blocks: flat [lowest number, highest - lowest, dx, dy, ...], one block per edge, by lowest number;
            dx, dy: the block's middle, integer steps of 1e-4 degrees from the street's x, y
"""
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
from pyogrio.raw import read as ogr_read
import shapely
from shapely.strtree import STRtree

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "web/v2/data/streets.json"
# the 1 km forecast grid (d01), as in functions/api/geocode.js
LAT0, LAT1, LON0, LON1 = 35.31, 36.39, -107.0, -105.07
ORIGIN = (-107.0, 35.3)
COUNTIES = {"001": "Bernalillo", "028": "Los Alamos", "033": "Mora", "039": "Rio Arriba", "043": "Sandoval",
            "047": "San Miguel", "049": "Santa Fe", "055": "Taos", "057": "Torrance"}
# Census abbreviations written out for display (the page matches either form)
EXPAND = {"Cam": "Camino", "Cll": "Calle", "Pso": "Paseo", "Vis": "Vista", "Plz": "Plaza", "Rdg": "Ridge",
          "Ent": "Entrada", "Cmt": "Caminito", "Pla": "Placita", "Vw": "View", "Lp": "Loop", "Rte": "Route",
          "Svc": "Service"}


def display(name):
    # state and US highways the way people say them: "NM 599", "US 84"
    name = re.sub(r"^(State Hwy|Nm|NM Hwy) ", "NM ", name)
    name = re.sub(r"^US Hwy ", "US ", name)
    w = name.split()
    out = [EXPAND.get(t, t) for t in w]
    if w and w[0] == "Co" and len(w) > 1:  # "Co Rd 84", "Co A3A"
        out[0] = "County"
    return " ".join(out)


def num(v):
    v = (v or "").strip()
    return int(v) if re.fullmatch(r"\d{1,6}", v) else 0


def xy(lon, lat):
    return int(round((lon - ORIGIN[0]) * 1e5)), int(round((lat - ORIGIN[1]) * 1e5))


def read(path, fields):
    meta, _, geom, cols = ogr_read(f"zip://{path}", columns=fields)
    names = list(meta["fields"])
    return shapely.from_wkb(geom), {k: cols[names.index(k)] for k in fields}


def main(src):
    src = Path(src)
    pgeom, pcols = read(src / "tl_2024_35_place.zip", ["NAME"])
    ptree = STRtree(pgeom)
    pnames = pcols["NAME"]

    places, pidx = [], {}
    streets = defaultdict(list)  # (name, place) -> segments
    n_in = 0
    for code, county in COUNTIES.items():
        f = src / f"tl_2024_35{code}_addrfeat.zip"
        geom, c = read(f, ["FULLNAME", "LFROMHN", "LTOHN", "RFROMHN", "RTOHN", "ZIPL", "ZIPR"])
        mids = shapely.line_interpolate_point(geom, 0.5, normalized=True)
        mx, my = shapely.get_x(mids), shapely.get_y(mids)
        keep = np.flatnonzero((my >= LAT0) & (my <= LAT1) & (mx >= LON0) & (mx <= LON1))
        hits = ptree.query(mids[keep], predicate="within")  # (input index, tree index)
        place_of = {}
        for i, t in zip(hits[0], hits[1]):
            place_of.setdefault(int(keep[i]), str(pnames[t]))
        for i in keep:
            name = (c["FULLNAME"][i] or "").strip()
            lf, lt, rf, rt = num(c["LFROMHN"][i]), num(c["LTOHN"][i]), num(c["RFROMHN"][i]), num(c["RTOHN"][i])
            if not name or not (lf or lt or rf or rt):
                continue
            place = place_of.get(int(i), f"{county} County")
            line = shapely.simplify(geom[i], 0.00005)
            pts = [v for p in shapely.get_coordinates(line) for v in xy(*p)]
            streets[(name, place)].append([lf, lt, rf, rt, num(c["ZIPL"][i]), num(c["ZIPR"][i]), pts])
            n_in += 1

    out = []
    for (name, place), segs in sorted(streets.items(), key=lambda kv: (display(kv[0][0]).lower(), kv[0][1])):
        if place not in pidx:
            pidx[place] = len(places)
            places.append(place)
        blocks = []
        for lf, lt, rf, rt, zl, zr, p in segs:
            # one block per side, or both sides together when their numbers overlap (the usual odd/even pair);
            # a side spanning more than 2,000 numbers is a Census data slip and is left out
            mx, my = (p[0] + p[-2]) / 2, (p[1] + p[-1]) / 2
            sides = [(min(a, b) or max(a, b), max(a, b), z) for a, b, z in ((lf, lt, zl), (rf, rt, zr)) if a or b]
            sides = [x for x in sides if x[1] - x[0] <= 2000]
            if len(sides) == 2 and max(sides[0][0], sides[1][0]) <= min(sides[0][1], sides[1][1]) + 100:
                sides = [(min(sides[0][0], sides[1][0]), max(sides[0][1], sides[1][1]), sides[0][2] or sides[1][2])]
            for lo, hi, z in sides:
                blocks.append((lo, hi, mx, my, z))
        if not blocks:
            continue
        blocks.sort()
        # a point for the street as a whole: the block nearest the middle of them all
        m = np.array([[b[2], b[3]] for b in blocks])
        rx, ry = m[np.argmin(((m - np.median(m, axis=0)) ** 2).sum(axis=1))]
        zips = Counter(b[4] for b in blocks if b[4])
        flat = []
        for lo, hi, mx, my, _ in blocks:
            flat += [lo, hi - lo, int(round((mx - rx) / 10)), int(round((my - ry) / 10))]
        out.append([display(name), pidx[place], zips.most_common(1)[0][0] if zips else 0, int(rx), int(ry), flat])

    doc = {
        "schema": "sfwx.streets/v2",
        "source": "US Census Bureau TIGER/Line 2024 address ranges (ADDRFEAT) and places (PLACE); public domain",
        "origin": list(ORIGIN),
        "places": places,
        "streets": out,
    }
    OUT.write_text(json.dumps(doc, separators=(",", ":"), ensure_ascii=False))
    print(f"{OUT}: {len(out)} streets, {n_in} blocks, {len(places)} places, {OUT.stat().st_size / 1e6:.2f} MB")


if __name__ == "__main__":
    main(sys.argv[1])
