#!/usr/bin/env python3
"""Add cloud cover to a site bundle made by ops/woof_to_site_nested.py: HRRR total cloud cover (scripts/fetch_hrrr_sky.py)
regridded to the bundle's 1 km lattice (f_sky.png, cloud fraction 0-1) and to each named point (series.sky), labelled as
HRRR's in the manifest. An interim source for the sky icons until WOOF's own cloud fraction is in the run's extract.

    /home/christopherren/sw_rain_2026/.venv/bin/python -I scripts/add_sky_to_site.py SITE_DIR data/hrrr/hrrr_2026120712_tcdc.npz
"""
import importlib.util, json, sys
from pathlib import Path
import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("w2s", ROOT / "ops" / "woof_to_site_nested.py")
w2s = importlib.util.module_from_spec(spec); spec.loader.exec_module(w2s)

site, src = Path(sys.argv[1]), Path(sys.argv[2])
z = np.load(src, allow_pickle=False)
meta = json.loads(str(z["meta"]))
m = json.loads((site / "manifest.json").read_text())
g = m["grid"]
nt = len(m["frame_hours"])
tc = z["tcdc"][:nt] / 100.0                                     # fraction
glat = (g["lat1"] - (np.arange(g["ny"]) + 0.5) * g["dlat"])[:, None] * np.ones((1, g["nx"]))
glon = (g["lon0"] + (np.arange(g["nx"]) + 0.5) * g["dlon"])[None, :] * np.ones((g["ny"], 1))
wg = w2s.build_weights(z["lat"], z["lon"], glat, glon)
stack = np.concatenate([w2s.apply_weights(wg, tc[t]) for t in range(nt)], axis=0)
off, sc = 0.0, 0.005
b = np.where(np.isfinite(stack), np.clip(np.round((stack - off) / sc), 0, 254), 255).astype(np.uint8)
Image.fromarray(b, "L").save(site / "f_sky.png", optimize=True)
m["fields"]["sky"] = {"label": "Cloud cover (HRRR)", "short": "cloud cover", "units": "fraction", "file": "f_sky.png",
                      "offset": off, "scale": sc, "missing": 255, "ramp": "none", "interp": "linear",
                      "min": round(float(np.nanmin(stack)), 2), "max": round(float(np.nanmax(stack)), 2),
                      "frame0_sum": int(b[:g["ny"]].astype(np.int64).sum()), "source": "hrrr",
                      "note": f"HRRR total cloud cover (3 km), cycle {meta['cycle']}Z, the model that drives this forecast"}
(m.get("not_available") or {}).pop("sky", None)
(site / "manifest.json").write_text(json.dumps(m, indent=1, ensure_ascii=False))
pj = json.loads((site / "points.json").read_text())
plat = np.array([p["lat"] for p in pj["points"]]); plon = np.array([p["lon"] for p in pj["points"]])
wp = w2s.build_weights(z["lat"], z["lon"], plat, plon)
for i, p in enumerate(pj["points"]):
    p["series"]["sky"] = [round(float(w2s.apply_weights(wp, tc[t])[i]), 2) for t in range(nt)]
(site / "points.json").write_text(json.dumps(pj, separators=(",", ":")))
print("sky added:", site, "grid", stack.shape, "points", len(pj["points"]), "| plaza", [p for p in pj["points"] if p["id"] == "plaza"][0]["series"]["sky"][:12])
