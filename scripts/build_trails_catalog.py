#!/usr/bin/env python3
"""Build an open-licensed Santa Fe hiking, MTB, and Nordic/backcountry trail catalog.

Sources (all open-licensed / public domain, ZERO proprietary scraping):
  1. USFS National Forest System Trails ArcGIS REST API (Public Domain)
  2. OpenStreetMap via Overpass API (ODbL 1.0, © OpenStreetMap contributors)
  3. Local real-ground DEM (`web/v2/data/dem_crest.png` ~70 m & `dem_region.png` ~250 m)
     for accurate trailhead and high-point elevations + dominant aspect.

Output: `config/sf_trails.geojson` (compact FeatureCollection ~100-250 KB) consumed by
`ops/woof_to_site_nested.py --trails config/sf_trails.geojson` to generate per-run `trails.json`.
"""
from __future__ import annotations

import json
import math
import re
import urllib.parse
import urllib.request
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "web" / "v2" / "data"
OUT_PATH = ROOT / "config" / "sf_trails.geojson"

USFS_URL = "https://apps.fs.usda.gov/arcx/rest/services/EDW/EDW_TrailNFSPublish_01/MapServer/0/query"
OVERPASS_HOSTS = (
    "https://overpass.private.coffee/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
    "https://overpass-api.de/api/interpreter",
)

# Santa Fe 333 m nest interior bounds (strictly inside d02 hull)
D02_BOUNDS = (35.49, 35.94, -106.13, -105.65)

# Curated USFS Santa Fe National Forest trails (matched by trail_no or exact name)
USFS_CURATED = [
    {"id": "winsor-254",      "match_no": "254", "name": "Winsor Trail (#254)",      "area": "Sangre de Cristo", "activities": ["mtb", "hike"]},
    {"id": "borrego-150",     "match_no": "150", "name": "Borrego Trail (#150)",     "area": "Sangre de Cristo", "activities": ["mtb", "hike"]},
    {"id": "atalaya-170",     "match_no": "170", "name": "Atalaya Mountain (#170)",  "area": "Foothills",        "activities": ["hike"]},
    {"id": "chamisa-183",     "match_no": "183", "name": "Chamisa Trail (#183)",     "area": "Foothills",        "activities": ["mtb", "hike"]},
    {"id": "norski-255",      "match_no": "255", "name": "Norski Trail (#255)",      "area": "Ski Basin",        "activities": ["ski", "snowshoe", "hike"]},
    {"id": "winsor-ridge-271","match_no": "271", "name": "Winsor Ridge (#271)",      "area": "Ski Basin",        "activities": ["hike", "ski"]},
    {"id": "baldy-175",       "match_no": "175", "name": "Santa Fe Baldy (#175)",    "area": "Pecos Wilderness", "activities": ["hike"]},
    {"id": "rio-en-medio-163","match_no": "163", "name": "Rio en Medio (#163)",      "area": "Sangre de Cristo", "activities": ["hike"]},
    {"id": "rio-nambe-160",   "match_no": "160", "name": "Nambe Lake / Rio Nambe (#160)", "area": "Pecos Wilderness", "activities": ["hike"]},
    {"id": "tesuque-creek-152","match_no": "152","name": "Tesuque Creek (#152)",     "area": "Sangre de Cristo", "activities": ["hike"]},
    {"id": "aspen-spur-860",  "match_no": "860", "name": "Aspen Spur / Vista (#860)","area": "Ski Basin",        "activities": ["hike", "mtb", "ski"]},
    {"id": "glorieta-baldy-272","match_no": "272","name": "Glorieta Baldy (#272)",   "area": "Glorieta",         "activities": ["mtb", "hike"]},
    {"id": "saddleback-232",  "match_no": "232", "name": "Saddleback Trail (#232)",  "area": "Sangre de Cristo", "activities": ["mtb", "hike"]},
    {"id": "holy-ghost-283",  "match_no": "283", "name": "Holy Ghost Canyon (#283)", "area": "Pecos Wilderness", "activities": ["hike"]},
    {"id": "jacks-creek-257", "match_no": "257", "name": "Jacks Creek (#257)",       "area": "Pecos Wilderness", "activities": ["hike"]},
    {"id": "dome-151",        "match_no": "151", "name": "Dome / Big Tesuque (#151)","area": "Sangre de Cristo", "activities": ["hike"]},
    {"id": "camino-real-303", "match_no": "303", "name": "Camino Real (#303)",       "area": "Sangre de Cristo", "activities": ["mtb", "hike"]},
]

# Curated municipal / county / preserve trails from OpenStreetMap (ODbL)
OSM_CURATED = [
    {"id": "dale-ball-north",  "name": "Dale Ball Trails (North)",  "area": "Foothills",       "activities": ["mtb", "hike"],
     "bbox": (35.693, -105.915, 35.726, -105.870), "name_re": "."},
    {"id": "dale-ball-south",  "name": "Dale Ball Trails (South)",  "area": "Foothills",       "activities": ["mtb", "hike"],
     "bbox": (35.664, -105.915, 35.693, -105.865), "name_re": "."},
    {"id": "dorothy-stewart",  "name": "Dorothy Stewart Trail",     "area": "Foothills",       "activities": ["mtb", "hike"],
     "bbox": (35.665, -105.920, 35.700, -105.880), "name_re": "Dorothy Stewart"},
    {"id": "picacho-peak",     "name": "Picacho Peak Trail",        "area": "Foothills",       "activities": ["hike"],
     "bbox": (35.665, -105.910, 35.692, -105.870), "name_re": "Picacho Peak"},
    {"id": "sun-mountain",     "name": "Sun Mountain Trail",        "area": "Foothills",       "activities": ["hike"],
     "bbox": (35.650, -105.925, 35.675, -105.890), "name_re": "Sun Mountain"},
    {"id": "la-tierra",        "name": "La Tierra Trails",          "area": "La Tierra",       "activities": ["mtb", "hike"],
     "bbox": (35.690, -106.050, 35.750, -105.965), "name_re": "La Tierra|Frijoles|Hustler|Calabasas|Tank|Hustle|Buckman|Canyon|Loop|Trail"},
    {"id": "galisteo-basin",   "name": "Galisteo Basin Preserve",   "area": "Galisteo Basin",  "activities": ["mtb", "hike"],
     "bbox": (35.430, -105.940, 35.520, -105.820), "name_re": "Galisteo|Cowboy|Cottonwood|Cholla|Buster|Badger|Juniper|Trail|Loop"},
    {"id": "arroyo-hondo",     "name": "Arroyo Hondo Open Space",   "area": "Foothills",       "activities": ["hike", "mtb"],
     "bbox": (35.575, -105.955, 35.640, -105.870), "name_re": "Arroyo Hondo"},
    {"id": "santa-fe-rail-trail","name": "Santa Fe Rail Trail",     "area": "Santa Fe Metro",  "activities": ["mtb", "hike"],
     "bbox": (35.530, -106.000, 35.685, -105.860), "name_re": "Santa Fe Rail Trail"},
    {"id": "glorieta-mtb",     "name": "Glorieta Trails (Broken Arrow / 30 Acre)", "area": "Glorieta", "activities": ["mtb", "hike"],
     "bbox": (35.565, -105.810, 35.630, -105.735), "name_re": "Glorieta|Broken Arrow|30 Acre|BA Grunt|Chili Dog|Jedi"},
    {"id": "aspen-vista-road", "name": "Aspen Vista Trail",         "area": "Ski Basin",       "activities": ["hike", "mtb", "ski"],
     "bbox": (35.745, -105.850, 35.815, -105.775), "name_re": "Aspen Vista|Tesuque Peak|102"},
    {"id": "tsankawi",         "name": "Tsankawi Trail (Bandelier)","area": "Pajarito Plateau","activities": ["hike"],
     "bbox": (35.845, -106.245, 35.880, -106.195), "name_re": "Tsankawi"},
]


class DemSampler:
    """Fast real-ground elevation & aspect sampler using repo `dem_crest.png` (~70 m) + `dem_region.png` (~250 m)."""

    def __init__(self) -> None:
        m = json.loads((DATA_DIR / "manifest.json").read_text())
        self.layers = []
        for key in ("crest", "region"):
            info = m["dem"][key]
            arr = np.asarray(Image.open(DATA_DIR / info["file"]))
            ft = arr[:, :, 0].astype(np.float32) * 256.0 + arr[:, :, 1].astype(np.float32)
            lon0, lat0, lon1, lat1 = info["bbox"]
            self.layers.append((ft, lon0, lat0, lon1, lat1))

    def sample_ft(self, lat: float, lon: float) -> float:
        for ft, lon0, lat0, lon1, lat1 in self.layers:
            if lat0 <= lat <= lat1 and lon0 <= lon <= lon1:
                h, w = ft.shape
                ix = np.clip((lon - lon0) / (lon1 - lon0) * (w - 1), 0, w - 1)
                iy = np.clip((lat1 - lat) / (lat1 - lat0) * (h - 1), 0, h - 1)
                x0, y0 = int(ix), int(iy)
                x1, y1 = min(x0 + 1, w - 1), min(y0 + 1, h - 1)
                dx, dy = ix - x0, iy - y0
                v = (
                    ft[y0, x0] * (1 - dx) * (1 - dy)
                    + ft[y0, x1] * dx * (1 - dy)
                    + ft[y1, x0] * (1 - dx) * dy
                    + ft[y1, x1] * dx * dy
                )
                return float(v)
        return 7000.0

    def sample_aspect(self, lat: float, lon: float) -> str:
        # Finite-difference slope direction on ~300 m stencil -> compass aspect facing downhill
        d = 0.0025
        dz_n = self.sample_ft(lat + d, lon) - self.sample_ft(lat - d, lon)
        dz_e = self.sample_ft(lat, lon + d) - self.sample_ft(lat, lon - d)
        if abs(dz_n) < 5.0 and abs(dz_e) < 5.0:
            return "Flat"
        # Downhill direction vector is (-dz_e, -dz_n); compass azimuth 0=N, 90=E
        az = (math.degrees(math.atan2(-dz_e, -dz_n)) + 360.0) % 360.0
        dirs = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")
        return dirs[int((az + 22.5) // 45) % 8]


def haversine_mi(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    r = 3958.7613
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(a)))


def simplify_line(pts: list[list[float]], tol: float = 0.0003) -> list[list[float]]:
    if len(pts) <= 2:
        return [[round(p[0], 5), round(p[1], 5)] for p in pts]
    out = [pts[0]]
    for p in pts[1:-1]:
        if abs(p[0] - out[-1][0]) >= tol or abs(p[1] - out[-1][1]) >= tol:
            out.append(p)
    out.append(pts[-1])
    return [[round(p[0], 5), round(p[1], 5)] for p in out]


def fetch_usfs_trails() -> dict[str, list[list[list[float]]]]:
    qs = urllib.parse.urlencode({
        "where": "1=1",
        "geometry": "-106.25,35.42,-105.55,35.98",
        "geometryType": "esriGeometryEnvelope",
        "inSR": "4326",
        "outSR": "4326",
        "spatialRel": "esriSpatialRelIntersects",
        "outFields": "trail_name,trail_no,gis_miles",
        "returnGeometry": "true",
        "maxAllowableOffset": "0.00025",
        "f": "geojson",
        "resultRecordCount": "600",
    })
    req = urllib.request.Request(f"{USFS_URL}?{qs}", headers={"User-Agent": "santa-fe-woof-trails/1.0"})
    data = json.loads(urllib.request.urlopen(req, timeout=45).read())
    by_no: dict[str, list[list[list[float]]]] = {}
    for feat in data.get("features", []):
        no = str(feat.get("properties", {}).get("trail_no") or "").strip()
        geom = feat.get("geometry") or {}
        gtype = geom.get("type")
        coords = geom.get("coordinates") or []
        if not no or not coords:
            continue
        lines = [coords] if gtype == "LineString" else (coords if gtype == "MultiLineString" else [])
        for ln in lines:
            if len(ln) >= 2:
                by_no.setdefault(no, []).append(simplify_line(ln))
    return by_no


def fetch_all_osm_ways() -> list[tuple[str, list[list[float]]]]:
    """Fetch curated Santa Fe municipal/county/preserve trail ways in ONE fast Overpass query."""
    q = """[out:json][timeout:30];
(
  way["highway"~"path|track|cycleway|footway"]["name"~"Dale Ball|Sierra del Norte|Dorothy Stewart|Picacho Peak|Sun Mountain|Arroyo Hondo|Santa Fe Rail Trail|Glorieta|Broken Arrow|30 Acre|BA Grunt|Chili Dog|Jedi|Aspen Vista|Tesuque Peak|Tsankawi",i](35.43,-106.25,35.89,-105.72);
  way["highway"~"path|track|footway"]["name"](35.43,-105.94,35.52,-105.82);
  way["highway"~"path|track|footway"]["name"](35.69,-106.05,35.75,-105.965);
);
out tags geom;"""
    for host in OVERPASS_HOSTS:
        try:
            req = urllib.request.Request(
                host,
                data=urllib.parse.urlencode({"data": q}).encode("utf-8"),
                headers={"User-Agent": "santa-fe-woof-trails/1.0"},
            )
            d = json.loads(urllib.request.urlopen(req, timeout=50).read())
            out = []
            seen = set()
            for el in d.get("elements", []):
                eid = el.get("id")
                if eid in seen:
                    continue
                seen.add(eid)
                g = el.get("geometry") or []
                if len(g) >= 2:
                    nm = str(el.get("tags", {}).get("name") or "")
                    pts = simplify_line([[pt["lon"], pt["lat"]] for pt in g], tol=0.00035)
                    out.append((nm, pts))
            if out:
                print(f"  OSM batched query ({host}) returned {len(out)} ways", flush=True)
                return out
        except Exception as e:
            print(f"  OSM host {host} failed: {e}", flush=True)
    return []


def filter_osm_lines(
    all_ways: list[tuple[str, list[list[float]]]],
    bbox: tuple[float, float, float, float],
    name_re: str,
) -> list[list[list[float]]]:
    s, w, n, e = bbox
    pat = re.compile(name_re, re.I) if name_re != "." else None
    lines = []
    for nm, pts in all_ways:
        # Way midpoint inside bbox
        mlon = 0.5 * (pts[0][0] + pts[-1][0])
        mlat = 0.5 * (pts[0][1] + pts[-1][1])
        if not (s <= mlat <= n and w <= mlon <= e):
            continue
        if pat is not None and not pat.search(nm):
            continue
        lines.append(pts)
    return lines


def summarize_trail(lines: list[list[list[float]]], dem: DemSampler) -> dict:
    # Cap total vertices per trail network so GeoJSON stays snappy in browsers
    all_pts = [p for ln in lines for p in ln]
    elevs = [dem.sample_ft(p[1], p[0]) for p in all_pts]
    i_min = int(np.argmin(elevs))
    i_max = int(np.argmax(elevs))
    th_lon, th_lat = all_pts[i_min]
    hi_lon, hi_lat = all_pts[i_max]
    dist_mi = sum(
        haversine_mi(ln[i][0], ln[i][1], ln[i + 1][0], ln[i + 1][1])
        for ln in lines for i in range(len(ln) - 1)
    )
    mid_lon = float(np.mean([p[0] for p in all_pts]))
    mid_lat = float(np.mean([p[1] for p in all_pts]))
    in_d02 = (
        D02_BOUNDS[0] <= th_lat <= D02_BOUNDS[1]
        and D02_BOUNDS[2] <= th_lon <= D02_BOUNDS[3]
        and D02_BOUNDS[0] <= hi_lat <= D02_BOUNDS[1]
        and D02_BOUNDS[2] <= hi_lon <= D02_BOUNDS[3]
    )
    return {
        "trailhead": {"lat": round(th_lat, 5), "lon": round(th_lon, 5), "elev_ft": int(round(elevs[i_min]))},
        "high_point": {"lat": round(hi_lat, 5), "lon": round(hi_lon, 5), "elev_ft": int(round(elevs[i_max]))},
        "center": {"lat": round(mid_lat, 5), "lon": round(mid_lon, 5)},
        "distance_mi": round(dist_mi, 1),
        "elev_span_ft": int(round(elevs[i_max] - elevs[i_min])),
        "dominant_aspect": dem.sample_aspect(mid_lat, mid_lon),
        "in_d02": in_d02,
    }


def main() -> None:
    dem = DemSampler()
    print("Fetching USFS Santa Fe NF trails...", flush=True)
    usfs = fetch_usfs_trails()
    print(f"  USFS matched {len(usfs)} trail numbers", flush=True)

    features = []
    for spec in USFS_CURATED:
        lines = usfs.get(spec["match_no"])
        if not lines:
            print(f"  WARN missing USFS #{spec['match_no']} ({spec['name']})")
            continue
        meta = summarize_trail(lines, dem)
        features.append({
            "type": "Feature",
            "properties": {
                "id": spec["id"],
                "name": spec["name"],
                "area": spec["area"],
                "activities": spec["activities"],
                "source": "USFS National Forest System Trails (Public Domain)",
                **meta,
            },
            "geometry": {
                "type": "LineString" if len(lines) == 1 else "MultiLineString",
                "coordinates": lines[0] if len(lines) == 1 else lines,
            },
        })

    print("Fetching OpenStreetMap municipal/county/preserve trails (single batched query)...", flush=True)
    osm_ways = fetch_all_osm_ways()
    for spec in OSM_CURATED:
        lines = filter_osm_lines(osm_ways, spec["bbox"], spec["name_re"])
        if not lines:
            print(f"  WARN missing OSM {spec['name']}")
            continue
        # Keep top longest segments if a dense network (like Galisteo/La Tierra) has >45 tiny spurs
        if len(lines) > 45:
            lines = sorted(
                lines,
                key=lambda ln: sum(haversine_mi(ln[i][0], ln[i][1], ln[i + 1][0], ln[i + 1][1]) for i in range(len(ln) - 1)),
                reverse=True,
            )[:45]
        meta = summarize_trail(lines, dem)
        features.append({
            "type": "Feature",
            "properties": {
                "id": spec["id"],
                "name": spec["name"],
                "area": spec["area"],
                "activities": spec["activities"],
                "source": "OpenStreetMap contributors (ODbL 1.0)",
                **meta,
            },
            "geometry": {
                "type": "LineString" if len(lines) == 1 else "MultiLineString",
                "coordinates": lines[0] if len(lines) == 1 else lines,
            },
        })

    fc = {
        "type": "FeatureCollection",
        "name": "santa-fe-woof-trails-v1",
        "attribution": "USFS National Forest System Trails (Public Domain) & OpenStreetMap contributors (ODbL 1.0)",
        "features": features,
    }
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(fc, separators=(",", ":")) + "\n")
    print(f"Wrote {len(features)} curated trails -> {OUT_PATH} ({OUT_PATH.stat().st_size/1e3:.1f} KB)")
    for f in features:
        p = f["properties"]
        print(f"  {p['id']:22s} | {p['name']:38s} | {p['trailhead']['elev_ft']:5d}-{p['high_point']['elev_ft']:5d} ft | {p['distance_mi']:4.1f} mi | {p['dominant_aspect']:4s} | d02={p['in_d02']}")


if __name__ == "__main__":
    main()
