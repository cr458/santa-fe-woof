"""Main roads for the site maps, written to web/v2/data/roads.json, simplified for a phone-sized map.

    /home/christopherren/last-street/.venv/bin/python -I scripts/build_roads.py

Source: US Census Bureau TIGER/Line 2024, primary and secondary roads for New Mexico (public domain):
https://www2.census.gov/geo/tiger/TIGER2024/PRISECROADS/tl_2024_35_prisecroads.zip, downloaded once to
data/raw/tiger_roads/ (read with pyshp; nothing in it is executed). Primary roads (MTFCC S1100: interstates and
other limited-access highways) and secondary roads (S1200: US and state highways) inside the 1 km grid plus a margin.
"""
from __future__ import annotations

import json
import re
import urllib.request
import zipfile
from collections import Counter
from pathlib import Path

import shapefile
from shapely.geometry import LineString, box

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw" / "tiger_roads"
ZIP = RAW / "tl_2024_35_prisecroads.zip"
URL = "https://www2.census.gov/geo/tiger/TIGER2024/PRISECROADS/tl_2024_35_prisecroads.zip"
OUT = ROOT / "web" / "v2" / "data" / "roads.json"
BBOX = (-107.02, 35.29, -105.05, 36.41)   # west, south, east, north: the 1 km grid plus a margin
TOL = 0.0012                              # degrees (~110 m), finer than a phone map pixel (~400 m)


def ref_of(name, rttyp):
    m = re.search(r"(\d+[A-Z]?)\b", name or "")
    if not m:
        return ""
    return {"I": "I-", "U": "US ", "S": "NM "}.get(rttyp, "") + m.group(1) if rttyp in ("I", "U", "S") else ""


def main():
    if not ZIP.exists():
        RAW.mkdir(parents=True, exist_ok=True)
        urllib.request.urlretrieve(URL, ZIP)
    shp = RAW / "tl_2024_35_prisecroads.shp"
    if not shp.exists():
        with zipfile.ZipFile(ZIP) as z:
            for n in z.namelist():
                if "/" not in n and ".." not in n:
                    z.extract(n, RAW)
    clip = box(*BBOX)
    r = shapefile.Reader(str(shp))
    f = [x[0] for x in r.fields[1:]]
    roads = []
    for sr in r.iterShapeRecords():
        rec = dict(zip(f, sr.record))
        ln = LineString(sr.shape.points)
        if not ln.intersects(clip):
            continue
        ln = ln.intersection(clip)
        parts = list(getattr(ln, "geoms", [ln]))
        cls = "motorway" if rec["MTFCC"] == "S1100" else "primary"
        ref = ref_of(rec.get("FULLNAME", ""), rec.get("RTTYP", ""))
        for part in parts:
            sl = part.simplify(TOL, preserve_topology=False)
            coords = [[round(x, 4), round(y, 4)] for x, y in sl.coords]
            if len(coords) >= 2:
                roads.append({"class": cls, "ref": ref, "name": rec.get("FULLNAME", ""), "coords": coords})
    out = {"schema": "sfwx.roads/v1", "source": "US Census Bureau TIGER/Line 2024 (public domain)", "bbox": BBOX, "roads": roads}
    OUT.write_text(json.dumps(out, separators=(",", ":"), ensure_ascii=False))
    print(f"{len(roads)} lines, {sum(len(x['coords']) for x in roads)} points, {OUT.stat().st_size / 1024:.0f} KB -> {OUT}")
    print(Counter(x["class"] for x in roads))
    print(Counter(x["ref"] for x in roads if x["ref"]).most_common(30))


if __name__ == "__main__":
    main()
