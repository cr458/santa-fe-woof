#!/usr/bin/env python3
"""Classic NWS colour tables for the public maps, taken from the published sources (never typed from memory).

    /home/christopherren/sw_rain_2026/.venv/bin/python -I scripts/nws_colors.py OUT.json

Sources (all public, fetched at run time):
  temperature  NDFD temperature map service legend, 1 F classes (NWS mapservices, ArcGIS REST legend JSON)
  snowfall     NOHRSC National Snowfall Analysis map: the palette of its own legend swatches
  precip       WPC QPF map service legend (24 h Day 1 layer), class swatches
  wind, gust   NDFD graphical CONUS wind speed / gust images: the legend bar along the top edge
Temperature is grouped into 5 F bands, each taking the NDFD colour of its middle 1 F class; wind and gust classes
take the legend-bar colour at the class midpoint. Snowfall and precipitation classes are the published classes.
"""
import base64, io, json, sys, urllib.request
from datetime import datetime, timezone
from PIL import Image

UA = {"User-Agent": "Mozilla/5.0 (colour-table extraction script)"}
def get(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=90).read()
def hexc(rgb):
    return "#%02x%02x%02x" % tuple(int(v) for v in rgb[:3])
def swatch(item):
    im = Image.open(io.BytesIO(base64.b64decode(item["imageData"]))).convert("RGBA")
    return im.getpixel((im.width // 2, im.height // 2))

out = {"schema": "sfwx.colors/v1", "retrieved": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ"), "tables": {}}

# --- temperature: NDFD 1 F classes -> 5 F bands
U_T = "https://mapservices.weather.noaa.gov/raster/rest/services/NDFD/NDFD_temp/MapServer/legend?f=json"
lay = [L for L in json.loads(get(U_T))["layers"] if L["layerName"] == "Image"][0]
ndfd = []
for it in lay["legend"]:
    lo, hi = [float(x) for x in it["label"].replace(" - ", "|").split("|")]
    ndfd.append((lo, hi, hexc(swatch(it))))
def ndfd_at(v):
    for lo, hi, c in ndfd:
        if lo < v <= hi or (v <= lo and lo == ndfd[0][0]):
            return c
    return ndfd[-1][2]
bands = list(range(-30, 105, 5))
out["tables"]["t2"] = {
    "kind": "steps", "units": "°F", "source": U_T,
    "method": "5 °F bands; each takes the NDFD colour of its middle 1 °F class (lo+2..lo+3)",
    "classes": [{"lo": b, "hi": b + 5, "color": ndfd_at(b + 2.5)} for b in bands],
    "ndfd_1F": [{"lo": lo, "hi": hi, "color": c} for lo, hi, c in ndfd],
}

# --- snowfall: NOHRSC National Snowfall Analysis legend swatches (palette PNG)
U_S_PAGE = "https://www.nohrsc.noaa.gov/snowfall/"
page = get(U_S_PAGE).decode("utf-8", "ignore")
import re
src = re.search(r'src="(data/\d{6}/sfav2_CONUS_[^"]+\.png)"', page).group(1)
U_S = U_S_PAGE + src
im = Image.open(io.BytesIO(get(U_S))).convert("RGB")
# legend swatches of the 1500 x 978 map: 19 boxes, about 16.4 px tall, from y 858-873 (white, no snow) upwards
assert im.size == (1500, 978), im.size
from collections import Counter
def box_colour(yc):
    px = [im.getpixel((xx, yy)) for xx in range(1306, 1326) for yy in range(yc - 4, yc + 5)]
    return Counter(px).most_common(1)[0][0]
centres = [865, 849, 833, 816, 799, 783, 767, 750, 734, 717, 701, 684, 668, 651, 635, 618, 602, 585, 569]
sw = [box_colour(y) for y in centres]
assert sw[0] == (255, 255, 255), sw[0]
ticks = [0, 0.1, 1, 2, 3, 4, 6, 8, 12, 18, 24, 30, 36, 48, 60, 72, 96, 120]
classes = [{"lo": ticks[i], "hi": ticks[i + 1] if i + 1 < len(ticks) else None, "color": hexc(c)} for i, c in enumerate(sw[1:])]
out["tables"]["snow"] = {
    "kind": "steps", "units": "in", "source": U_S, "page": U_S_PAGE,
    "method": "swatches read from the legend of the published National Snowfall Analysis map; 0-0.1 is NOHRSC's trace class",
    "classes": classes,
}

# --- snow depth: NOHRSC National Snow Analysis, from the NWS map service legend (layer "Snow Depth" > "Image").
# NOHRSC's classes are metric (1, 5, 10, 25, 50, 100, 150, 250, 500, 750, 1000, 2000 cm); the legend labels them in
# inches (0.39, 2.0, 3.9, ...). Its 0-0.39 in class is transparent: no snow.
U_D = "https://mapservices.weather.noaa.gov/raster/rest/services/snow/NOHRSC_Snow_Analysis/MapServer/legend?f=json"
lay = [L for L in json.loads(get(U_D))["layers"] if L["layerId"] == 3][0]
dep = []
for it in lay["legend"]:
    lo, hi = [float(x) for x in it["label"].replace("-", "|").split("|")]
    px = swatch(it)
    dep.append({"lo": lo, "hi": hi, "color": hexc(px), "alpha": px[3]})
assert dep[0]["lo"] == 0 and dep[0]["alpha"] == 0 and all(c["alpha"] == 255 for c in dep[1:]), dep[:2]
out["tables"]["snowd"] = {
    "kind": "steps", "units": "in", "source": U_D, "page": "https://www.nohrsc.noaa.gov/nsa/",
    "method": "class swatches of the NOHRSC Snow Depth layer legend (NWS map service); the classes are metric "
              "(1, 5, 10, 25 cm ...) labelled in inches; the transparent 0-0.39 in class is left out",
    "classes": [{"lo": c["lo"], "hi": c["hi"], "color": c["color"]} for c in dep[1:]],
}

# --- precipitation: WPC QPF classes
U_P ="https://mapservices.weather.noaa.gov/vector/rest/services/precip/wpc_qpf/MapServer/legend?f=json"
lay = json.loads(get(U_P))["layers"][0]
qpf = sorted(((float(it["label"].split()[0]), hexc(swatch(it))) for it in lay["legend"]), key=lambda t: t[0])
qpf = [(v, c) for v, c in qpf if v > 0]
want = [0.01, 0.1, 0.25, 0.5, 1.0, 1.5, 2.0, 3.0]
wpc = dict(qpf)
out["tables"]["precip"] = {
    "kind": "steps", "units": "in", "source": U_P,
    "method": "WPC QPF legend (layer: QPF 24 Hour Day 1); each class takes the WPC colour of its lower bound, so 0.50-1.00 uses WPC's 0.50 colour",
    "classes": [{"lo": v, "hi": (want[i + 1] if i + 1 < len(want) else None), "color": wpc[v]} for i, v in enumerate(want)],
    "wpc_classes": [{"lo": v, "color": c} for v, c in qpf],
}

# --- wind and gust: NDFD graphical legend bar (top rows of the CONUS image)
def bar(url):
    """The legend bar has white 5 mph ticks along its top edge (row 1): tick k is k*5 mph."""
    im = Image.open(io.BytesIO(get(url))).convert("RGB")
    ticks = [x for x in range(im.width) if sum(im.getpixel((x, 1))) >= 740]
    ticks = [t for i, t in enumerate(ticks) if i == 0 or t - ticks[i - 1] > 3][:-1]   # drop the closing edge
    def at(v):
        k = min(len(ticks) - 2, int(v // 5))
        xx = ticks[k] + (v - 5 * k) / 5 * (ticks[k + 1] - ticks[k])
        from collections import Counter
        xi = int(round(min(im.width - 3, xx)))
        px = [im.getpixel((x2, y2)) for x2 in range(xi - 1, xi + 2) for y2 in range(3, 27)]
        px = [c for c in px if min(c) < 235] or px
        return hexc(Counter(px).most_common(1)[0][0])
    return at, ticks

U_W = "https://graphical.weather.gov/images/conus/WindSpd1_conus.png"
U_G = "https://graphical.weather.gov/images/conus/WindGust1_conus.png"
w_at, wc = bar(U_W)
g_at, gc = bar(U_G)
wb = [0, 5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 55, None]
gb = [0, 10, 15, 20, 25, 30, 35, 40, 45, 50, 60, 70, 80, None]
def cls(bounds, at):
    res = []
    for i in range(len(bounds) - 1):
        lo, hi = bounds[i], bounds[i + 1]
        mid = (lo + hi) / 2 if hi is not None else lo + 2.5
        res.append({"lo": lo, "hi": hi, "color": at(mid)})
    return res
out["tables"]["wspd"] = {"kind": "steps", "units": "mph", "source": U_W,
                         "method": "colour of the NDFD graphical wind-speed legend bar at each class midpoint (5 mph tick marks located on the bar)",
                         "classes": cls(wb, w_at)}
out["tables"]["gust"] = {"kind": "steps", "units": "mph", "source": U_G,
                         "method": "colour of the NDFD graphical wind-gust legend bar at each class midpoint (5 mph tick marks located on the bar)",
                         "classes": cls(gb, g_at)}
# wind chill shares the temperature bands (NWS shows apparent temperature on the temperature scale)
out["tables"]["wchill"] = dict(out["tables"]["t2"], method=out["tables"]["t2"]["method"] + "; wind chill uses the temperature bands")
out["tables"]["wchill"].pop("ndfd_1F", None)
# differences and verification stay diverging at zero (no NWS convention)
div = ["#1d4e89", "#5f97c9", "#c4dcf0", "#f6f3ee", "#f2c29e", "#e08a5a", "#b34a20"]
out["tables"]["dt2"] = {"kind": "diverging", "units": "°F", "center": 0, "half": 8, "ramp": div, "source": "house diverging ramp (no NWS convention)"}
out["tables"]["dsnow"] = {"kind": "diverging", "units": "in", "center": 0, "half": 6, "ramp": div, "source": "house diverging ramp (no NWS convention)"}
json.dump(out, open(sys.argv[1], "w"), indent=1, ensure_ascii=False)
for k, t in out["tables"].items():
    if t["kind"] == "steps":
        print(k, " ".join(f"{c['lo']}:{c['color']}" for c in t["classes"]))
