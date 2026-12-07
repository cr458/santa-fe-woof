"""Command-line utilities for sfplot (basemap cache builder & standalone QA contact sheet).

Usage::

    python -m sfplot.cli build-cache [--overwrite] [--cache-dir DIR]
    python -m sfplot.cli contact-sheet path/to/fig.png [--out path/to/sheet.png]
    python -m sfplot.cli info
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from .basemap import build_all_caches, default_cache_dir, load_basemap
from .qa import save_contact_sheet
from .style import NWS_JSON, configure, find_inter_dir, load_nws_tables


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="sfplot")
    sub = ap.add_subparsers(dest="cmd", required=True)

    bc = sub.add_parser("build-cache", help="Precompute d01 and d02 static basemap caches offline")
    bc.add_argument("--overwrite", action="store_true")
    bc.add_argument("--cache-dir", default=None)

    cs = sub.add_parser("contact-sheet", help="Build a single-image 1:1 QA crop sheet from an existing PNG")
    cs.add_argument("png")
    cs.add_argument("--out", default=None)
    cs.add_argument("--max-tiles", type=int, default=6)

    sub.add_parser("info", help="Verify Inter font path, NWS tables, and basemap cache status")

    args = ap.parse_args(argv)
    if args.cmd == "build-cache":
        t0 = time.perf_counter()
        info = build_all_caches(cache_dir=args.cache_dir, overwrite=args.overwrite)
        info["elapsed_s"] = round(time.perf_counter() - t0, 3)
        print(json.dumps(info, indent=2))
        return 0
    if args.cmd == "contact-sheet":
        out = save_contact_sheet(args.png, out_path=args.out, max_tiles=args.max_tiles)
        print(str(out))
        return 0
    if args.cmd == "info":
        fam = configure()
        cdir = default_cache_dir()
        tables = sorted(load_nws_tables().keys())
        cached = sorted(p.name for p in cdir.glob("d0*_*.*")) if cdir.is_dir() else []
        out = {
            "inter_dir": str(find_inter_dir()),
            "font_family": fam,
            "nws_json": str(NWS_JSON),
            "nws_tables": tables,
            "cache_dir": str(cdir),
            "cache_files": cached,
        }
        for dom in ("d01", "d02"):
            if (cdir / f"{dom}_meta.json").is_file():
                t0 = time.perf_counter()
                bm = load_basemap(dom, use_mem_cache=False)
                dt_ms = (time.perf_counter() - t0) * 1e3
                out[f"{dom}_load_ms"] = round(dt_ms, 2)
                out[f"{dom}_places"] = len(bm.places)
                out[f"{dom}_stations"] = len(bm.stations)
                out[f"{dom}_rivers"] = len(bm.rivers)
        print(json.dumps(out, indent=2))
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
