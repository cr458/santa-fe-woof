"""Keep everything a WOOF run wrote that we may want later, compressed losslessly, as flat files the orchestrator can fetch.

    python pack_full.py GO_DIR OUT_DIR

- WRF netCDF (wrfout, wrfinput, wrfbdy, wrflowinp, auxhist, wrfxtrm, geo_em) -> OUT/full__<relative path with __>.nc,
  rewritten as netCDF4 with zlib level 4 + shuffle (lossless; every variable, attribute and dimension kept).
- Small text files (json, jsonl, logs, namelists, toml, yaml, txt; < 50 MB) -> OUT/full__<relative path>.
- Skipped on purpose: restart checkpoints (gpuwmrst*, wrfrst*), met_em (re-creatable from the HRRR cycle), GRIB.
- OUT/full_manifest.json lists every file under GO_DIR with its size and what happened to it.
"""
import json
import os
import shutil
import sys
import time
from concurrent.futures import ProcessPoolExecutor

import netCDF4

root, out = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
NC = ("wrfout_", "wrfinput_", "wrfbdy_", "wrflowinp_", "auxhist", "wrfxtrm", "geo_em")
SKIP = ("gpuwmrst", "wrfrst", "met_em")
TEXT = (".json", ".jsonl", ".log", ".txt", ".toml", ".yaml", ".yml", ".input", ".wps", ".csv")


def flat(p):
    return "full__" + os.path.relpath(p, root).replace(os.sep, "__")


def compress(src):
    try:
        return _compress(src)
    except Exception as e:  # one unreadable file must not stop the rest; keep the original instead
        dst = os.path.join(out, flat(src) + ".raw")
        shutil.copy2(src, dst)
        return dict(src=os.path.relpath(src, root), bytes=os.path.getsize(src), kept=os.path.basename(dst),
                    kept_bytes=os.path.getsize(dst), seconds=0, error=f"{type(e).__name__}: {e}"[:200])


def _compress(src):
    dst = os.path.join(out, flat(src) + ("" if src.endswith(".nc") else ".nc"))
    if os.path.exists(dst):  # already packed by an earlier attempt
        return dict(src=os.path.relpath(src, root), bytes=os.path.getsize(src), kept=os.path.basename(dst),
                    kept_bytes=os.path.getsize(dst), seconds=0)
    t = time.time()
    with netCDF4.Dataset(src) as a, netCDF4.Dataset(dst + ".part", "w", format="NETCDF4") as b:
        b.setncatts({k: a.getncattr(k) for k in a.ncattrs()})
        for n, d in a.dimensions.items():
            b.createDimension(n, None if d.isunlimited() else len(d))
        for n, v in a.variables.items():
            v.set_auto_maskandscale(False)
            fill = v.getncattr("_FillValue") if "_FillValue" in v.ncattrs() else None
            comp = v.dtype.kind in "fiu" and v.ndim >= 1
            w = b.createVariable(n, v.dtype, v.dimensions, zlib=comp, complevel=4, shuffle=comp, fill_value=fill)
            w.set_auto_maskandscale(False)
            w.setncatts({k: v.getncattr(k) for k in v.ncattrs() if k != "_FillValue"})
            w[...] = v[...]
    os.replace(dst + ".part", dst)
    return dict(src=os.path.relpath(src, root), bytes=os.path.getsize(src), kept=os.path.basename(dst),
                kept_bytes=os.path.getsize(dst), seconds=round(time.time() - t, 1))


def main():
    files = sorted(os.path.join(d, f) for d, _, fs in os.walk(root) for f in fs)
    manifest, jobs = [], []
    for f in files:
        b, size = os.path.basename(f), os.path.getsize(f)
        is_nc = any(b.startswith(x) for x in NC) and not b.endswith(TEXT) and (b.endswith(".nc") or "." not in b)
        if any(b.startswith(x) for x in SKIP):
            manifest.append(dict(src=os.path.relpath(f, root), bytes=size, action="skipped (checkpoint/met_em)"))
        elif is_nc:
            jobs.append(f)
        elif (b.endswith(TEXT) or b.startswith("namelist")) and size < 50e6:
            shutil.copy2(f, os.path.join(out, flat(f)))
            manifest.append(dict(src=os.path.relpath(f, root), bytes=size, action="copied", kept=flat(f)))
        else:
            manifest.append(dict(src=os.path.relpath(f, root), bytes=size, action="not kept"))
    workers = max(1, min(8, int(os.environ.get("PYTHON_CPU_COUNT", "4"))))
    with ProcessPoolExecutor(workers) as ex:
        for r in ex.map(compress, jobs):
            r["action"] = "compressed"; manifest.append(r)
            print(r["src"], round(r["bytes"] / 1e6, 1), "MB ->", round(r["kept_bytes"] / 1e6, 1), "MB", flush=True)
    tot = sum(m["bytes"] for m in manifest if m["action"] == "compressed")
    kept = sum(m["kept_bytes"] for m in manifest if m["action"] == "compressed")
    json.dump(dict(root=root, netcdf_files=len(jobs), netcdf_mb=round(tot / 1e6), kept_mb=round(kept / 1e6), files=manifest),
              open(os.path.join(out, "full_manifest.json"), "w"), indent=1)
    print(f"PACK_DONE {len(jobs)} netCDF files, {tot / 1e6:.0f} MB -> {kept / 1e6:.0f} MB")


if __name__ == "__main__":
    main()
