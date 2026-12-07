"""Round-0 look tests: camera and cloud treatment at 7:00 pm MDT (low resolution)."""
import sys, time
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parent))
import scene as S
from scene import fd, OB
from PIL import Image

fs, ts = fd.files()
d = fd.load(fs[24])
out = S.OUT / "tests"
views = {"se": dict(look_az=320.0, dist=120.0, pitch=17.0, ve=1.0, floor_m=1300.0),
         "sw": dict(look_az=40.0, dist=120.0, pitch=17.0, ve=1.0, floor_m=1300.0),
         "e": dict(look_az=275.0, dist=120.0, pitch=14.0, ve=1.0, floor_m=1300.0)}
which = sys.argv[1:] or list(views)
for name in which:
    t = time.time()
    img, dpx, cam = S.terrain(views[name], width=1400, ss=1)
    print(name, "terrain", round(time.time() - t, 1), img.shape, flush=True)
    for tag, dens, kext, cap in (("liq", d["liq"], 3.0, .93), ("liqveil", d["liq"] + .06 * d["ice"], 3.0, .93),
                                 ("liqsoft", d["liq"] + .03 * d["ice"], 1.5, .8)):
        t = time.time()
        sun = S.sun_volume(dens, kext)
        o = S.air(img, dpx, cam, dens=dens, sunT=sun, kext=kext, cap=cap,
                  iso=[(d["w"], 10.0, S.UPDRAFT, .95)], step_km=.12)
        print(name, tag, round(time.time() - t, 1), flush=True)
        Image.fromarray((np.clip(o, 0, 1) * 255).astype(np.uint8)).save(out / f"view_{name}_{tag}.png")
