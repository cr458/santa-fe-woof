#!/usr/bin/env python3
"""Raw real-ground heights for /api/forecast: web/v2/data/dem_<kind>.png (feet = R*256 + G) -> dem_<kind>.u16.

The forecast endpoint moves temperatures from the model's ground to the real ground, as the page does. Decoding these
PNGs on every request would cost the function more CPU time than Cloudflare's free plan gives it, so this writes the
same heights once as little-endian unsigned 16-bit feet, row 0 north, the PNG's width and height (from the run
manifest's `dem` block). The DEMs are static; rerun this only if the PNGs change.

    ~/last-street/.venv/bin/python -I scripts/build_dem_raw.py
"""
from pathlib import Path

import numpy as np
from PIL import Image

DATA = Path(__file__).resolve().parents[1] / "web" / "v2" / "data"
for kind in ("region", "crest"):
    a = np.asarray(Image.open(DATA / f"dem_{kind}.png").convert("RGB")).astype(np.uint16)
    ft = (a[..., 0] * 256 + a[..., 1]).astype("<u2")
    (DATA / f"dem_{kind}.u16").write_bytes(ft.tobytes())
    print(kind, ft.shape[1], "x", ft.shape[0], "->", (DATA / f"dem_{kind}.u16").stat().st_size, "bytes; feet", int(ft.min()), "to", int(ft.max()))
