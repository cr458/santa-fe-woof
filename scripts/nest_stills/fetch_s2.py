"""Sentinel-2 L2A windows over the Santa Fe 333 m nest, from the Element84 earth-search STAC (AWS open data, no login).

    /home/christopherren/seagrass-mapping/.venv/bin/python -I scripts/nest_stills/fetch_s2.py \
        --search data/raw/satellite/stac/s2c1_search.json --out data/raw/satellite/s2 \
        --bbox -106.16,35.46,-105.62,35.97 (--screen | --date 2026-12-01)

Runs under a venv with rasterio (the sw_rain_2026 venv has none). Downloads are treated as untrusted: run with -I,
every path is an argument, nothing downloaded is executed or imported, and only raster pixels and the STAC JSON are
read.

--screen   reads only SCL (20 m) of every scene in the search file over the window, mosaicking the MGRS tiles of
           one datatake, and writes screen.json: per date, the share of the window with data and the SCL class shares.
--date D   downloads the window for every tile of that date: B02/B03/B04/B08 (10 m), B11 (20 m), SCL (20 m), TCI
           (10 m), as GeoTIFF windows in <out>/<item id>/, then a mosaic npz <out>/s2_<date>_mosaic.npz on one UTM 13N
           grid (10 m and 20 m), tile 13SDV preferred where both have data.
"""
from __future__ import annotations

import argparse
import json
import math
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import rasterio
from pyproj import Transformer
from rasterio.windows import from_bounds

UA = "Mozilla/5.0 (generic research script)"
ENV = dict(GDAL_HTTP_USERAGENT=UA, GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", AWS_NO_SIGN_REQUEST="YES",
           CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".tif", GDAL_HTTP_MULTIRANGE="YES",
           GDAL_HTTP_MERGE_CONSECUTIVE_RANGES="YES", GDAL_HTTP_MAX_RETRY="4", GDAL_HTTP_RETRY_DELAY="2")
ASSETS10 = ("blue", "green", "red", "nir", "visual")
ASSETS20 = ("swir16", "scl")
EPSG = 32613


def grid(bbox, res):
    """UTM 13N grid (aligned to the S2 lattice: origin multiples of res from x=...960 / y=...020) covering bbox."""
    lo0, la0, lo1, la1 = bbox
    tr = Transformer.from_crs(4326, EPSG, always_xy=True)
    lon = np.r_[np.linspace(lo0, lo1, 50), np.full(50, lo1), np.linspace(lo1, lo0, 50), np.full(50, lo0)]
    lat = np.r_[np.full(50, la0), np.linspace(la0, la1, 50), np.full(50, la1), np.linspace(la1, la0, 50)]
    x, y = tr.transform(lon, lat)
    ox, oy = 399960.0, 4000020.0                         # 13SDV upper-left corner; all zone-13 tiles share it mod 60 m
    x0 = ox + math.floor((x.min() - ox) / 60) * 60
    x1 = ox + math.ceil((x.max() - ox) / 60) * 60
    y1 = oy + math.ceil((y.max() - oy) / 60) * 60
    y0 = oy + math.floor((y.min() - oy) / 60) * 60
    return x0, y0, x1, y1, int(round((x1 - x0) / res)), int(round((y1 - y0) / res))


def read(href, bounds, res, outfile=None):
    x0, y0, x1, y1, nx, ny = bounds
    with rasterio.Env(**ENV):
        with rasterio.open(href) as src:
            assert src.crs.to_epsg() == EPSG, (href, src.crs)
            assert abs(src.transform.a - res) < 1e-6, (href, src.transform)
            w = from_bounds(x0, y0, x1, y1, src.transform)
            arr = src.read(window=w, boundless=True, fill_value=0, out_shape=(src.count, ny, nx))
            prof = dict(driver="GTiff", width=nx, height=ny, count=src.count, dtype=arr.dtype, crs=src.crs,
                        transform=rasterio.transform.from_origin(x0, y1, res, res), compress="deflate", tiled=True)
    if outfile is not None:
        with rasterio.open(outfile, "w", **prof) as dst:
            dst.write(arr)
    return arr


def items_by_date(search):
    out = {}
    for f in json.loads(Path(search).read_text())["features"]:
        d = f["properties"]["datetime"][:10]
        dt = f["id"].split("_")[2]                         # datatake start: tiles of one datatake mosaic together
        out.setdefault((d, dt), []).append(f)
    return out


def mosaic(parts):
    """Prefer 13SDV (most of the box), fill from the others where SDV is empty (0 = no data in S2 L2A)."""
    parts = sorted(parts, key=lambda p: 0 if "T13SDV" in p[0] else 1)
    out = parts[0][1].copy()
    src = np.zeros(out.shape[-2:], np.uint8)
    for k, (_, a) in enumerate(parts[1:], 1):
        empty = (out == 0).all(axis=0) if out.ndim == 3 else (out == 0)
        fill = empty & ((a != 0).any(axis=0) if a.ndim == 3 else (a != 0))
        if out.ndim == 3:
            out[:, fill] = a[:, fill]
        else:
            out[fill] = a[fill]
        src[fill] = k
    return out, src


def screen(args):
    b20 = grid(args.bbox, 20)
    res = {}
    groups = items_by_date(args.search)

    def one(key):
        feats = groups[key]
        parts = [(f["id"], read(f["assets"]["scl"]["href"], b20, 20)[0]) for f in feats]
        scl, _ = mosaic(parts)
        n = scl.size
        cls = {int(c): round(float((scl == c).sum()) / n, 5) for c in range(12)}
        valid = scl > 0
        nv = max(int(valid.sum()), 1)
        return key, dict(items=[f["id"] for f in feats], data_share=round(float(valid.mean()), 4),
                         cloud_or_shadow_share_of_data=round(float(np.isin(scl, (3, 8, 9, 10)).sum()) / nv, 4),
                         cloud_share_of_data=round(float(np.isin(scl, (8, 9, 10)).sum()) / nv, 4),
                         snow_share_of_data=round(float((scl == 11).sum()) / nv, 4),
                         scl_class_share_of_window=cls,
                         tile_cloud_cover=[f["properties"].get("eo:cloud_cover") for f in feats],
                         sun_elevation=[f["properties"].get("view:sun_elevation") for f in feats],
                         datetime=[f["properties"]["datetime"] for f in feats])

    with ThreadPoolExecutor(6) as ex:
        for key, r in ex.map(one, sorted(groups)):
            res[f"{key[0]} {key[1]}"] = r
            print(key, json.dumps({k: v for k, v in r.items() if k != "scl_class_share_of_window"}), flush=True)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "screen.json").write_text(json.dumps(dict(bbox=args.bbox, grid20=b20, scenes=res), indent=1) + "\n")


def fetch(args):
    out = Path(args.out)
    groups = items_by_date(args.search)
    keys = [k for k in groups if k[0] == args.date and (not args.datatake or k[1] == args.datatake)]
    assert len(keys) == 1, ("one datatake per date expected; pass --datatake", keys)
    feats = groups[keys[0]]
    b10, b20 = grid(args.bbox, 10), grid(args.bbox, 20)
    assert b10[:4] == b20[:4]
    jobs = []
    for f in feats:
        d = out / f["id"]
        d.mkdir(parents=True, exist_ok=True)
        (d / "item.json").write_text(json.dumps(f, indent=1) + "\n")
        for a in ASSETS10 + ASSETS20:
            jobs.append((f["id"], a, f["assets"][a]["href"], b10 if a in ASSETS10 else b20,
                         10 if a in ASSETS10 else 20, d / f"{a}.tif"))
    arrs = {}

    def one(j):
        iid, a, href, b, r, fn = j
        return iid, a, read(href, b, r, fn)

    with ThreadPoolExecutor(6) as ex:
        for iid, a, arr in ex.map(one, jobs):
            arrs[(iid, a)] = arr
            print("got", iid, a, arr.shape, arr.dtype, flush=True)
    m = {}
    for a in ASSETS10 + ASSETS20:
        mos, src = mosaic([(f["id"], arrs[(f["id"], a)]) for f in feats])
        m[a] = mos if mos.shape[0] > 1 else mos[0]
        m[f"src_{a}"] = src
    np.savez_compressed(out / f"s2_{args.date}_mosaic.npz", **m, epsg=EPSG, grid10=np.array(b10, float),
                        grid20=np.array(b20, float), items=np.array([f["id"] for f in feats]),
                        datetime=np.array([f["properties"]["datetime"] for f in feats]),
                        boa_offset=np.array([f["assets"]["green"].get("raster:bands", [{}])[0].get("offset", 0)
                                             for f in feats], float),
                        boa_scale=np.array([f["assets"]["green"].get("raster:bands", [{}])[0].get("scale", 1)
                                            for f in feats], float))
    print("mosaic written", out / f"s2_{args.date}_mosaic.npz", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--search", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--bbox", required=True, type=lambda s: [float(v) for v in s.split(",")])
    ap.add_argument("--screen", action="store_true")
    ap.add_argument("--date", default="")
    ap.add_argument("--datatake", default="")
    a = ap.parse_args()
    if a.screen:
        screen(a)
    if a.date:
        fetch(a)


if __name__ == "__main__":
    main()
