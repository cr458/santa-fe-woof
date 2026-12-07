"""OpenStreetMap context for the 3D nest stills: roads, streets, buildings, waterways and named hills.

    /home/christopherren/sw_rain_2026/.venv/bin/python -I scripts/nest_stills/osm_city.py    # fetch + summary

Public Overpass API (overpass-api.de), ODbL. Each query is downloaded once and cached as JSON under
data/nest_stills/osm/ (the cache is data only: parsed with json, never executed). Nothing is fetched when a cache file
exists. Coordinates are returned in the model projection (km) by the caller's projection function.
"""
from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "data" / "nest_stills" / "osm"
URL = "https://overpass-api.de/api/interpreter"
UA = {"User-Agent": "nest-stills-script/1.0"}

# bounding boxes (south, west, north, east)
DOMAIN = (35.465, -106.152, 35.965, -105.628)            # the 333 m domain plus a little
CITY = (35.618, -106.022, 35.757, -105.855)              # ~15 x 15 km around the Plaza

QUERIES = {
    "roads_major": ('way["highway"~"^(motorway|motorway_link|trunk|trunk_link|primary|primary_link|secondary)$"]',
                    DOMAIN),
    "streets": ('way["highway"~"^(tertiary|tertiary_link|secondary_link|residential|unclassified|living_street)$"]',
                DOMAIN),
    "buildings": ('way["building"]', DOMAIN),
    "waterways": ('way["waterway"~"^(river|stream)$"]', DOMAIN),
    "peaks": ('node["natural"="peak"]', CITY),
}


def fetch(name):
    CACHE.mkdir(parents=True, exist_ok=True)
    f = CACHE / f"{name}.json"
    if f.exists():
        return json.loads(f.read_text())
    sel, (s, w, n, e) = QUERIES[name]
    q = f"[out:json][timeout:180];{sel}({s},{w},{n},{e});out {'geom' if sel.startswith('way') else 'body'};"
    data = urllib.parse.urlencode({"data": q}).encode()
    for attempt in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(URL, data=data, headers=UA), timeout=240) as r:
                raw = r.read()
            break
        except Exception:  # noqa: BLE001
            if attempt == 3:
                raise
            time.sleep(20 * (attempt + 1))
    js = json.loads(raw)
    assert "elements" in js, list(js)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(js))
    tmp.rename(f)
    return js


def ways(name):
    """[(tags, lon array, lat array)] for every way with geometry."""
    import numpy as np
    out = []
    for el in fetch(name)["elements"]:
        if el.get("type") == "way" and el.get("geometry"):
            g = el["geometry"]
            out.append((el.get("tags", {}), np.array([p["lon"] for p in g]), np.array([p["lat"] for p in g])))
    return out


def nodes(name):
    return [(el.get("tags", {}), el["lon"], el["lat"]) for el in fetch(name)["elements"] if el.get("type") == "node"]


if __name__ == "__main__":
    from collections import Counter
    for k in QUERIES:
        js = fetch(k)
        print(k, len(js["elements"]), "elements", (CACHE / f"{k}.json").stat().st_size // 1024, "KB")
    b = ways("buildings")
    lev = sum(1 for t, *_ in b if "building:levels" in t)
    hgt = sum(1 for t, *_ in b if "height" in t)
    print("buildings", len(b), "with building:levels", lev, "with height", hgt)
    print("major road classes", Counter(t.get("highway") for t, *_ in ways("roads_major")))
    names = Counter(t.get("name") for t, *_ in ways("roads_major"))
    print("major road names", [n for n, _ in names.most_common(30)])
    print("refs", Counter(t.get("ref") for t, *_ in ways("roads_major")).most_common(12))
    print("waterway names", Counter(t.get("name") for t, *_ in ways("waterways")).most_common(25))
    print("peaks", [(t.get("name"), t.get("ele")) for t, *_ in nodes("peaks")])
