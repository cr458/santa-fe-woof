"""Ski Santa Fe's runs for the site's Trails section: web/v2/data/ski_runs.json.

    python -I scripts/build_ski_runs.py      (needs numpy and Pillow)

Runs (piste:type=downhill) and lifts from OpenStreetMap (contributors, ODbL; the page credits it), fetched once from
the public Overpass API into data/osm_site/ski_santa_fe_raw.json (data only). Each run's top and bottom are its highest
and lowest points on the site's 30 m crest DEM (web/v2/data/dem_crest.png, feet = R*256 + G). Runs are grouped by the
height of their top into three parts of the mountain, because the 333 m forecast differs between the summit and the
lower mountain (about 10 against 6 mph of wind on 7 Dec) but hardly along a single run (median 0.2 mph top to bottom).
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "osm_site" / "ski_santa_fe_raw.json"
OUT = ROOT / "web" / "v2" / "data" / "ski_runs.json"
DIFF = {"novice": "easiest", "easy": "easiest", "intermediate": "more difficult", "advanced": "most difficult",
        "expert": "experts only", "extreme": "experts only", "freeride": "experts only"}
PARTS = [("summit", "Summit", 11600, 99999), ("upper", "Upper mountain", 11000, 11600), ("lower", "Lower mountain", 0, 11000)]


def main():
    els = json.loads(RAW.read_text())["elements"]
    m = json.loads((ROOT / "web" / "v2" / "data" / "manifest.json").read_text())
    x0, y0, x1, y1 = m["dem"]["crest"]["bbox"]
    a = np.asarray(Image.open(ROOT / "web" / "v2" / "data" / "dem_crest.png").convert("RGB")).astype(float)
    Z = a[..., 0] * 256 + a[..., 1]
    h, w = Z.shape

    def zft(la, lo):
        return float(Z[int(round((y1 - la) / (y1 - y0) * (h - 1))), int(round((lo - x0) / (x1 - x0) * (w - 1)))])

    runs = {}
    for e in els:
        t = e.get("tags", {})
        if t.get("piste:type") != "downhill" or not t.get("name"):
            continue
        g = e["geometry"]
        el = [zft(p["lat"], p["lon"]) for p in g]
        i1, i0 = int(np.argmax(el)), int(np.argmin(el))
        im = int(np.argmin(np.abs(np.array(el) - (el[i1] + el[i0]) / 2)))   # the point halfway down, on the run
        r = dict(name=t["name"], difficulty=DIFF.get(t.get("piste:difficulty"), None), glade="Glade" in t["name"] or t.get("piste:grooming") == "backcountry",
                 top=dict(lat=round(g[i1]["lat"], 5), lon=round(g[i1]["lon"], 5), elev_ft=round(el[i1])),
                 bottom=dict(lat=round(g[i0]["lat"], 5), lon=round(g[i0]["lon"], 5), elev_ft=round(el[i0])),
                 mid=dict(lat=round(g[im]["lat"], 5), lon=round(g[im]["lon"], 5), elev_ft=round(el[im])), n=len(g))
        k = r["name"]
        if k in runs:      # a run drawn in pieces: keep its highest top, lowest bottom, and the middle of its longest piece
            if r["n"] > runs[k]["n"]:
                runs[k]["mid"], runs[k]["n"] = r["mid"], r["n"]
            if r["top"]["elev_ft"] > runs[k]["top"]["elev_ft"]:
                runs[k]["top"] = r["top"]
            if r["bottom"]["elev_ft"] < runs[k]["bottom"]["elev_ft"]:
                runs[k]["bottom"] = r["bottom"]
            runs[k]["difficulty"] = runs[k]["difficulty"] or r["difficulty"]
        else:
            runs[k] = r
    parts = []
    for key, label, lo, hi in PARTS:
        mem = sorted((r for r in runs.values() if lo <= r["top"]["elev_ft"] < hi), key=lambda r: -r["top"]["elev_ft"])
        if not mem:
            continue
        parts.append(dict(key=key, label=label, top_ft=[min(r["top"]["elev_ft"] for r in mem), max(r["top"]["elev_ft"] for r in mem)],
                          point=dict(lat=round(float(np.median([r["top"]["lat"] for r in mem])), 5), lon=round(float(np.median([r["top"]["lon"] for r in mem])), 5),
                                     elev_ft=round(float(np.median([r["top"]["elev_ft"] for r in mem])))),
                          n_runs=len(mem)))
        for r in mem:
            r["part"] = key
    lifts = [dict(name=e["tags"].get("name"), kind=e["tags"].get("aerialway")) for e in els if "aerialway" in e.get("tags", {})]
    # each run, for the page's search: a pick opens the forecast halfway down the run
    rl = [dict(name=r["name"], difficulty=r["difficulty"], part=r.get("part"), lat=r["mid"]["lat"], lon=r["mid"]["lon"],
               top_ft=r["top"]["elev_ft"], bottom_ft=r["bottom"]["elev_ft"]) for r in sorted(runs.values(), key=lambda r: r["name"])]
    out = dict(schema="sfwx.ski/v2", area="Ski Santa Fe", source="OpenStreetMap contributors, ODbL", parts=parts, runs=rl, lifts=lifts)
    OUT.write_text(json.dumps(out, separators=(",", ":"), ensure_ascii=False))
    print(OUT, OUT.stat().st_size, "bytes")
    for p in parts:
        print(p["label"], p["top_ft"], p["n_runs"], "runs; point", p["point"])


if __name__ == "__main__":
    main()
