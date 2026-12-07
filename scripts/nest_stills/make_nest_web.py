"""Web-sized copies of the 333 m night figures for web/v2/nest.html, written to web/v2/nest/.

    /home/christopherren/sw_rain_2026/.venv/bin/python -I scripts/nest_stills/make_nest_web.py

Stills: Lanczos to 1600 px wide (phone heroes stay 1080 px), JPEG quality 84, 4:4:4 chroma (keeps the keys and label
edges clean), progressive. Videos: the 1280 px web mp4s and their posters, copied as they are. Every weather field
comes in house and NWS colours where both exist (the standing rule); sky heat has no NWS convention (house only).
Items made by other agents (wind, peak wind, snow) are copied only if present, and the missing ones are listed.
Prints and writes each asset's pixel size and bytes (nest/assets.json), for the page's width/height attributes.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
FIG = ROOT / "figures" / "nest_stills"
A = FIG / "anim"
DST = ROOT / "web" / "v2" / "nest"
STILLS = {  # web name -> (source, width)
    "hero.jpg": (FIG / "hero.png", 1600),
    "hero_nws.jpg": (FIG / "hero_nws.png", 1600),
    "hero_phone.jpg": (FIG / "hero_phone.png", 1080),
    "hero_phone_nws.jpg": (FIG / "hero_nws_phone.png", 1080),
    "b_west.jpg": (FIG / "oblique" / "b_west.png", 1600),
    "city_w.jpg": (FIG / "oblique" / "city_w.png", 1600),
    "downtown_lidar.jpg": (FIG / "oblique" / "downtown_lidar.png", 1600),
    "downtown_lidar_nws.jpg": (FIG / "oblique" / "downtown_lidar_nws.png", 1600),
}
COPIES = {
    "night_sw.mp4": A / "night_sw_web.mp4", "night_sw_poster.jpg": A / "night_sw_poster_web.jpg",
    "night_sw_nws.mp4": A / "night_sw_nws_web.mp4", "night_sw_nws_poster.jpg": A / "night_sw_nws_poster_web.jpg",
    "sky_heat_sw.mp4": A / "sky_heat_sw_web.mp4", "sky_heat_sw_poster.jpg": A / "sky_heat_sw_poster_web.jpg",
}
# made by other agents: used only if present when the page is built
OPTIONAL_STILLS = {
    "peak_wind.jpg": (FIG / "peak_wind.png", 1600), "peak_wind_nws.jpg": (FIG / "peak_wind_nws.png", 1600),
    # snow depth in both colourings (snow_3d.png is snow water, which has no NWS version)
    "snow_3d_depth.jpg": (FIG / "snow" / "snow_3d_depth.png", 1600),
    "snow_3d_nws.jpg": (FIG / "snow" / "snow_3d_nws.png", 1600),
    # lidar building views (make_buildings.py): central city at 7 am (house only on the page: 24.7-28.4 F is one or
    # two NWS classes), and the 24 Oct storm's 7 pm rain on the tornado neighbourhood and on the central city
    "city_buildings.jpg": (FIG / "oblique" / "city_buildings.png", 1600),
    "tornado_buildings.jpg": (FIG / "oblique" / "tornado_buildings.png", 1600),
    "tornado_buildings_nws.jpg": (FIG / "oblique" / "tornado_buildings_nws.png", 1600),
    "city_buildings_storm.jpg": (FIG / "oblique" / "city_buildings_storm.png", 1600),
    "city_buildings_storm_nws.jpg": (FIG / "oblique" / "city_buildings_storm_nws.png", 1600),
}
OPTIONAL_COPIES = {
    "wind_foothills.mp4": A / "wind_foothills_web.mp4", "wind_foothills_poster.jpg": A / "wind_foothills_poster_web.jpg",
    "wind_foothills_nws.mp4": A / "wind_foothills_nws_web.mp4",
    "wind_foothills_nws_poster.jpg": A / "wind_foothills_nws_poster_web.jpg",
}


def still(src, w, dst):
    im = Image.open(src).convert("RGB")
    if im.width != w:
        im = im.resize((w, round(im.height * w / im.width)), Image.LANCZOS)
    im.save(dst, quality=84, subsampling=0, optimize=True, progressive=True)
    return dict(src=str(src), px=list(im.size), bytes=dst.stat().st_size)


def copy(src, dst):
    shutil.copy(src, dst)
    d = dict(src=str(src), bytes=dst.stat().st_size)
    if dst.suffix == ".jpg":
        d["px"] = list(Image.open(dst).size)
    return d


def main():
    DST.mkdir(parents=True, exist_ok=True)
    out, missing = {}, []
    for name, (src, w) in STILLS.items():
        assert src.exists(), src
        out[name] = still(src, w, DST / name)
    for name, src in COPIES.items():
        assert src.exists(), src
        out[name] = copy(src, DST / name)
    for name, (src, w) in OPTIONAL_STILLS.items():
        if src.exists():
            out[name] = still(src, w, DST / name)
        else:
            missing.append(str(src))
    for name, src in OPTIONAL_COPIES.items():
        if src.exists():
            out[name] = copy(src, DST / name)
        else:
            missing.append(str(src))
    out["_missing_optional"] = missing
    (DST / "assets.json").write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
