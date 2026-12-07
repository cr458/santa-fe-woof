"""NWS radar reflectivity colour scale (dBZ), for the `_nws` versions of the tornado figures.

Source (official NWS): the reflectivity legend bar of the NWS Radar (RIDGE) standard image,
    https://radar.weather.gov/ridge/standard/KABX_0.gif
retrieved 6 Dec 2026 (image time 11:42 am MST) and kept at data/raw/tornado/nws/ridge_KABX_0.gif. The page that
serves these images is https://radar.weather.gov/. The GIF is palette-indexed, so its colours are exact.

How the table below was taken (extract() reproduces it; verify() checks it against the saved GIF):
- legend strip = rows 526-534, x 24-331; tick labels (rows 539-545) "-30 ... 80" sit at x = 35.5 ... 296.5, i.e.
  x = 106.5 + 2.375 * dBZ (13 labels, residual < 0.5 px);
- each 1 dBZ bin [d, d+1) takes the component-wise median colour of the strip at x = 106.5 + 2.375 * (d + 0.5),
  columns x-1..x+1, rows 526-534 (removes the GIF's single-pixel dither).
The legend is a nearly continuous ramp (grey-blue below 10, teal 10-20, greens 20-35, yellow 35-45, orange 45-50,
red 50-60, pink-magenta 60-70, purple 70-80, cyan 80-85, blue above), so it is kept at 1 dBZ resolution.

Other official sources tried: the NOAA map service radar/radar_base_reflectivity legend (returns only RGB band
swatches: the layer is pre-rendered) and the NCEP GeoServer conus_bref_qcd style (a plain raster style, no colour
map); www.weather.gov/jetstream/refl refused automated requests (HTTP 403).
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

SOURCE_URL = "https://radar.weather.gov/ridge/standard/KABX_0.gif"
SOURCE_PAGE = "https://radar.weather.gov/"
GIF = Path(__file__).resolve().parents[2] / "data" / "raw" / "tornado" / "nws" / "ridge_KABX_0.gif"
X0, PX_PER_DBZ = 106.5, 2.375
D_LO, D_HI = 5, 94                                    # table covers [5, 95) dBZ

# hex colour of each 1 dBZ bin from 5 dBZ to 94 dBZ (bin [d, d+1)), from extract() on the saved legend
NWS_DBZ_HEX = [
    "#566a9f", "#55689f", "#4c629f", "#425ca0", "#425ca0", "#425c9f", "#406e9d", "#40789b", "#408799", "#419797",
    "#419797", "#41a695", "#41b692", "#41c390", "#40d38c", "#3bce81", "#36c775", "#30c169", "#28b857", "#20b046",
    "#20af46", "#1aa939", "#0f9d22", "#0a9716", "#048d00", "#049100", "#2c9900", "#409e00", "#54a400", "#68aa00",
    "#90b500", "#90b500", "#b8c100", "#cdc600", "#e8cb00", "#eed000", "#eed000", "#eed000", "#eed000", "#eed000",
    "#eecb00", "#f3b700", "#fea400", "#fb9700", "#fc8800", "#f70000", "#f70000", "#f70000", "#f70000", "#f70000",
    "#ec0000", "#c00000", "#aa0000", "#970000", "#8e1313", "#ffc9ff", "#ffc9ff", "#ffc9ff", "#ffc9ff", "#ffc9ff",
    "#ffb3fc", "#ff91f8", "#ff4eef", "#ff2cec", "#ff0ae6", "#ac00ff", "#ac00ff", "#ac00ff", "#ac00ff", "#ac00ff",
    "#a400fa", "#9900f4", "#8700eb", "#7600e3", "#7600e3", "#00e1ec", "#00e1ec", "#00e1ec", "#00e1ec", "#00e1ec",
    "#3332cc", "#3332cc", "#3332cc", "#3332cc", "#3332cc", "#3332cc", "#3332cc", "#3332cc", "#3332cc", "#3332cc",
]


def extract(gif=GIF):
    """Re-derive the table from the saved NWS legend (see module docstring)."""
    from PIL import Image
    a = np.asarray(Image.open(gif).convert("RGB")).astype(int)
    assert a.shape == (550, 600, 3), a.shape
    # tick labels: bright text columns in rows 539-545, grouped by gaps
    lab = a[539:546, :345].max(axis=(0, 2))
    cols = np.where(lab > 110)[0]
    blobs, cur = [], [cols[0]]
    for c in cols[1:]:
        if c - cur[-1] > 3:
            blobs.append(cur)
            cur = [c]
        else:
            cur.append(c)
    blobs.append(cur)
    centres = np.array([(b[0] + b[-1]) / 2 for b in blobs])
    assert len(centres) == 14, centres                      # nd, -30 ... 80, dBZ
    dbz = np.arange(-30, 90, 10)
    fit = np.polyfit(dbz, centres[1:13], 1)
    assert abs(fit[0] - PX_PER_DBZ) < .01 and abs(fit[1] - X0) < .3, fit
    assert np.abs(np.polyval(fit, dbz) - centres[1:13]).max() < .6
    out = []
    for d in range(D_LO, D_HI + 1):
        x = int(round(X0 + PX_PER_DBZ * (d + .5)))
        block = a[526:535, x - 1:x + 2].reshape(-1, 3)
        out.append("#%02x%02x%02x" % tuple(int(v) for v in np.median(block, axis=0)))
    return out


def verify():
    if GIF.is_file():
        got = extract()
        assert got == NWS_DBZ_HEX, [(D_LO + i, a, b) for i, (a, b) in enumerate(zip(got, NWS_DBZ_HEX)) if a != b]
    assert len(NWS_DBZ_HEX) == D_HI - D_LO + 1
    return True


def cmap_norm(lo=20, hi=75):
    """ListedColormap + BoundaryNorm over 1 dBZ bins from lo to hi; values >= hi take the next legend colour."""
    from matplotlib.colors import BoundaryNorm, ListedColormap
    verify()
    cols = NWS_DBZ_HEX[lo - D_LO:hi - D_LO]
    cm = ListedColormap(cols, name="nws_reflectivity")
    cm.set_over(NWS_DBZ_HEX[hi - D_LO])
    return cm, BoundaryNorm(np.arange(lo, hi + 1), len(cols))


if __name__ == "__main__":
    t = extract()
    for i in range(0, len(t), 10):
        print("    " + ", ".join(f'"{c}"' for c in t[i:i + 10]) + ",")
    print("matches stored table:", t == NWS_DBZ_HEX, file=sys.stderr)
