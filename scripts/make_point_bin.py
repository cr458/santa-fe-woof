#!/usr/bin/env python3
"""Reference for the point file the pipeline is asked to write (docs/HANDOFF_AGY_POINT_FILE.md), built from a
finished run folder's own sprites (and its nest/ folder): adds point.bin and the manifest's "point" block.

    ~/last-street/.venv/bin/python -I scripts/make_point_bin.py <run folder>      # then again for <run folder>/nest
"""
import json, sys
from pathlib import Path
import numpy as np
from PIL import Image
d = Path(sys.argv[1])
m = json.loads((d / "manifest.json").read_text()); g = m["grid"]; nx, ny = g["nx"], g["ny"]; T = len(m["frame_hours"])
fields = [k for k in m["fields"]]
elev = np.asarray(Image.open(d / "elev.png"))                      # (ny, nx), elev encoding
cube = np.stack([np.asarray(Image.open(d / m["fields"][k]["file"])).reshape(T, ny, nx) for k in fields])   # (F, T, ny, nx)
blk = np.concatenate([elev[:, :, None], cube.transpose(2, 3, 0, 1).reshape(ny, nx, len(fields) * T)], axis=2).astype(np.uint8)
(d / "point.bin").write_bytes(blk.tobytes())
m["point"] = {"file": "point.bin", "fields": fields, "frames": T, "block_bytes": 1 + len(fields) * T,
              "layout": "cell-major: for cell iy*nx+ix (row 0 north) one block: model ground (elev encoding), then each field's frames in 'fields' order, in that field's sprite encoding"}
(d / "manifest.json").write_text(json.dumps(m))
print(d, "point.bin", blk.nbytes, "bytes;", len(fields), "fields x", T, "frames; block", 1 + len(fields) * T)
