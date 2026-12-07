"""Stage A station list, built from the saved NRCS and IEM station inventories (docs/nm_sntl.json, docs/nm_asos.json)."""
import json, pathlib
ROOT = pathlib.Path(__file__).resolve().parents[2]
SNOTEL = ["921", "922", "854", "708", "1254", "1083", "1173", "491"]
ASOS = ["SAF", "LAM", "LVS", "AXX"]

def stations():
    out = []
    sn = {r["stationTriplet"].split(":")[0]: r for r in json.load(open(ROOT / "docs/nm_sntl.json"))}
    for s in SNOTEL:
        r = sn[s]
        out.append(dict(id=f"SNOTEL {s}", kind="snotel", name=r["name"], lat=float(r["latitude"]), lon=float(r["longitude"]),
                        elev_m=float(r["elevation"]) * 0.3048, triplet=r["stationTriplet"]))
    g = json.load(open(ROOT / "docs/nm_asos.json"))
    feats = {f["properties"]["sid"]: f for f in g["features"]}
    for s in ASOS:
        f = feats[s]; lon, lat = f["geometry"]["coordinates"][:2]
        out.append(dict(id=f"K{s}", kind="asos", name=f["properties"]["sname"], lat=float(lat), lon=float(lon),
                        elev_m=float(f["properties"].get("elevation") or 0), sid=s))
    return out

if __name__ == "__main__":
    for s in stations(): print(s)
