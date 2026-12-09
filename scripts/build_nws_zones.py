#!/usr/bin/env python3
"""The NWS zones that touch the forecast area, for matching alerts to a spot (web/v2/data/nws_zones.json).

NWS alerts name the zones they cover (forecast zones NMZ2xx, fire weather zones NMZ1xx, counties NMCxxx); storm-based
warnings also carry their own polygon. The page and /api/alerts use these outlines to tell which alerts cover a spot,
so the spot itself is never sent anywhere. Zones change rarely; rebuild when NWS redraws them.

    ~/last-street/.venv/bin/python -I scripts/build_nws_zones.py
"""
import json, time, urllib.request
from pathlib import Path
import shapely
from shapely.geometry import shape, box, mapping
from shapely.geometry.polygon import orient
OUT = Path(__file__).resolve().parents[1] / "web" / "v2" / "data" / "nws_zones.json"
AREA = box(-107.00, 35.31, -105.07, 36.39)          # the forecast area (lon0, lat0, lon1, lat1)
UA = {"User-Agent": "sf-forecast-zones-build/1.0", "Accept": "application/geo+json"}
def get(url):
    for i in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
                return json.load(r)
        except Exception as e:
            print("retry", url, e); time.sleep(2 + 3 * i)
    raise SystemExit(f"could not fetch {url}")
zones = []
for kind in ["forecast", "fire", "county"]:
    got = []
    ids = [f["properties"]["id"] for f in get(f"https://api.weather.gov/zones?area=NM&type={kind}")["features"]]
    for zid in ids:
        z = get(f"https://api.weather.gov/zones/{kind}/{zid}"); time.sleep(0.25)
        g = z.get("geometry")
        if not g: continue
        s = shape(g)
        if not s.intersects(AREA): continue
        # only the part inside the forecast area (plus a margin) matters for spots in it
        s = s.intersection(AREA.buffer(0.03, join_style=2))
        if s.geom_type == "GeometryCollection": s = shapely.MultiPolygon([g for g in s.geoms if g.geom_type == "Polygon"])
        if s.is_empty: continue
        got.append((zid, z["properties"]["name"], s))
    # each kind of zone tiles the state: simplify them together to about 300 m, so neighbours keep sharing the very same
    # border points (the page draws an alert's area as the union of its zones by dropping the borders they share)
    geoms = [s for _, _, s in got]
    print(kind, len(geoms), "zones, a clean coverage:", bool(shapely.coverage_is_valid(geoms)))
    for (zid, name, _), s in zip(got, shapely.coverage_simplify(geoms, 0.003)):
        polys = [s] if s.geom_type == "Polygon" else [g for g in s.geoms if g.geom_type == "Polygon"]
        rings = [[[round(x, 4), round(y, 4)] for x, y in orient(p, 1).exterior.coords] for p in polys]
        zones.append({"id": zid, "type": kind, "name": name, "rings": rings})
        print(kind, zid, name, sum(len(r) for r in rings), "points")
OUT.write_text(json.dumps({"schema": "sfwx.nws_zones/v1", "source": "api.weather.gov/zones (forecast, fire, county), clipped to the forecast area and simplified together to about 300 m (neighbouring zones share their border points)",
                           "built_utc": time.strftime("%Y-%m-%dT%H:%MZ", time.gmtime()), "zones": zones}, separators=(",", ":")))
print(OUT, OUT.stat().st_size, "bytes,", len(zones), "zones")
