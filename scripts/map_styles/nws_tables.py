"""Classic NWS colour classes, read from their published sources (never typed from memory).

    /home/christopherren/sw_rain_2026/.venv/bin/python -I scripts/map_styles/nws_tables.py

Downloads (cached in data/raw/nws/, decoded here, never executed):
- snowfall: the NWS Central Region snowfall page (NOHRSC National Snowfall Analysis viewer), whose legend CSS gives one
  RGB per class (0, <1, 1-2, 2-3, 3-4, 4-6, 6-8, 8-12, 12-18, 18-24, 24-30, 30-36, >36 in);
- 2 m temperature: the NWS NDFD temperature map service legend (TempF), one 20x20 swatch per 1 F bin, decoded;
- precipitation: the NWS RFC QPE map service legend (24 h layer), one swatch per class, decoded;
- MetPy's precipitation colour table (BSD), for reference only: its .tbl file carries colours without class bounds.
Writes data/map_styles/nws_tables.json and figures/map_styles/NWS_TABLES.md.
"""
import base64
import io
import json
import re
import urllib.request
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data" / "raw" / "nws"
SRC = {
    "snow": "https://www.weather.gov/crh/snowfall",
    "temp": "https://mapservices.weather.noaa.gov/raster/rest/services/NDFD/NDFD_temp/MapServer/legend?f=json",
    "qpe": "https://mapservices.weather.noaa.gov/raster/rest/services/obs/rfc_qpe/MapServer/legend?f=json",
    "metpy": "https://raw.githubusercontent.com/Unidata/MetPy/main/src/metpy/plots/colortable_files/precipitation.tbl",
}
SNOW_CLASSES = [.1, 1, 2, 3, 4, 6, 8, 12, 18, 24]
PRECIP_CLASSES = [.01, .1, .25, .5, 1, 1.5, 2, 3]


def fetch(key):
    RAW.mkdir(parents=True, exist_ok=True)
    f = RAW / {"snow": "crh_snowfall.html", "temp": "ndfd_temp_legend.json", "qpe": "rfc_qpe_legend.json",
               "metpy": "metpy_precipitation.tbl"}[key]
    if not f.exists():
        req = urllib.request.Request(SRC[key], headers={"User-Agent": "Mozilla/5.0 (colour-table script)"})
        with urllib.request.urlopen(req, timeout=120) as r:
            f.write_bytes(r.read())
    return f


def hexrgb(t):
    return "#%02x%02x%02x" % tuple(int(v) for v in t[:3])


def swatches(f, layer):
    d = json.loads(f.read_text())
    L = [x for x in d["layers"] if x["layerId"] == layer][0]
    out = []
    for e in L["legend"]:
        im = Image.open(io.BytesIO(base64.b64decode(e["imageData"]))).convert("RGBA")
        cols = sorted(im.getcolors(1024), reverse=True)
        fill = [c for n, c in cols if c[3] == 255]
        out.append((e["label"], hexrgb(fill[0]) if fill else None))
    return out, L["layerName"]


def snow():
    html = fetch("snow").read_text()
    css = dict(re.findall(r"#(\w+)\s*\{\s*background-color:\s*rgb\(([\d,\s]+)\)", html))
    labels = dict(re.findall(r'<li class="legendAmnts" id="(\w+)">([^<]+)</li>', html))
    order = ["lessthanone", "onetotwo", "twotothree", "threetofour", "fourtosix", "sixtoeight", "eighttotwelve",
             "twelvetoeighteen", "eighteentotwentyfour", "twentyfourtothirty"]
    out = []
    for lo, key in zip(SNOW_CLASSES, order):
        rgb = [int(v) for v in css[key].split(",")]
        hi = SNOW_CLASSES[SNOW_CLASSES.index(lo) + 1] if lo != SNOW_CLASSES[-1] else None
        out.append(dict(lo=lo, hi=hi, hex=hexrgb(rgb), source_class=labels[key]))
    return out


def temperature():
    sw, _ = swatches(fetch("temp"), 4)
    bins = {}
    for lab, hx in sw:
        m = re.match(r"\s*(-?[\d.]+)\s*-\s*(-?[\d.]+)\s*$", lab)
        if m and hx:
            bins[(float(m.group(1)), float(m.group(2)))] = (lab, hx)
    out = []
    for lo in range(-30, 110, 5):
        c = lo + 2.5                                     # the band's colour is the 1 F bin holding its centre
        hit = [(k, v) for k, v in bins.items() if k[0] < c <= k[1]]
        assert len(hit) == 1, (lo, hit)
        out.append(dict(lo=lo, hi=lo + 5, hex=hit[0][1][1], source_class=hit[0][1][0].strip()))
    return out


def precipitation():
    sw, name = swatches(fetch("qpe"), 4)
    by = {lab.replace("  ", " ").strip(): hx for lab, hx in sw}
    pick = {.01: "0.01 to 0.1", .1: "0.1 to 0.25", .25: "0.25 to 0.5", .5: "0.5 to 0.75", 1: "1 to 1.5",
            1.5: "1.5 to 2", 2: "2 to 2.5", 3: "3 to 4"}
    out = []
    for i, lo in enumerate(PRECIP_CLASSES):
        hi = PRECIP_CLASSES[i + 1] if i + 1 < len(PRECIP_CLASSES) else None
        out.append(dict(lo=lo, hi=hi, hex=by[pick[lo]], source_class=pick[lo]))
    return out, name, sw


def metpy():
    rows = [tuple(float(v) for v in ln.strip("()\n").split(","))
            for ln in fetch("metpy").read_text().splitlines() if ln.strip()]
    return [hexrgb([round(255 * v) for v in r]) for r in rows]


def main():
    sn, tp = snow(), temperature()
    pr, qname, qall = precipitation()
    mp = metpy()
    out = dict(snow=sn, temperature=tp, precipitation=pr, metpy_precipitation=mp, sources=SRC)
    (ROOT / "data" / "map_styles" / "nws_tables.json").write_text(json.dumps(out, indent=1) + "\n")
    md = ["# NWS colour tables used in the comparison and the quad sheet", "",
          "Read by `scripts/map_styles/nws_tables.py` from the published sources below on 5 Dec 2026; nothing typed "
          "from memory. Raw downloads are in `data/raw/nws/`.", "",
          "## 24 h new snow (inches)", "",
          f"Source: NWS Central Region snowfall page (NOHRSC National Snowfall Analysis viewer), legend CSS, "
          f"<{SRC['snow']}>. The page's classes run 0, <1, 1-2, 2-3, 3-4, 4-6, 6-8, 8-12, 12-18, 18-24, 24-30, "
          "30-36, >36 in; the requested classes start at 0.1 in, so 0.1-1 takes the page's <1 colour and 24+ takes "
          "its 24-30 colour.", "", "| Class (in) | Colour | Page class |", "|---|---|---|"]
    md += [f"| {r['lo']:g}{'–' + format(r['hi'], 'g') if r['hi'] else '+'} | `{r['hex']}` | {r['source_class']} |"
           for r in sn]
    md += ["", "## 2 m temperature (°F, 5 °F bands)", "",
           f"Source: NWS NDFD temperature map service legend (layer TempF, 1 °F bins), swatches decoded, <{SRC['temp']}>. "
           "NDFD colours change every 1 °F; each 5 °F band takes the colour of the 1 °F bin holding its centre "
           "(e.g. 30–35 °F uses the 32–33 °F bin). The 32 °F isotherm is drawn heavier on top.", "",
           "| Band (°F) | Colour | NDFD bin |", "|---|---|---|"]
    md += [f"| {r['lo']}–{r['hi']} | `{r['hex']}` | {r['source_class']} |" for r in tp]
    md += ["", "## 24 h precipitation (inches)", "",
           f"Source: NWS RFC QPE map service legend ({qname}, 24 h layer), swatches decoded, <{SRC['qpe']}>. "
           "Where a requested class spans two NWS classes (0.5–1, 2–3, 3+) it takes the lower NWS class's colour.",
           "", "| Class (in) | Colour | NWS class |", "|---|---|---|"]
    md += [f"| {r['lo']:g}{'–' + format(r['hi'], 'g') if r['hi'] else '+'} | `{r['hex']}` | {r['source_class']} |"
           for r in pr]
    md += ["", "Full RFC QPE legend as published: " + ", ".join(f"{lab.strip()} `{hx}`" for lab, hx in qall if hx), "",
           "## Reference only: MetPy `precipitation` colour table", "",
           f"Source: MetPy (BSD-3), <{SRC['metpy']}>. The `.tbl` file lists {len(mp)} colours without class bounds, "
           "so it is not used for the classes above: " + ", ".join(f"`{h}`" for h in mp) + ".", ""]
    p = ROOT / "figures" / "map_styles" / "NWS_TABLES.md"
    p.write_text("\n".join(md))
    print(p)
    print(json.dumps({k: out[k] for k in ("snow", "precipitation")}, indent=0)[:1500])


if __name__ == "__main__":
    main()
