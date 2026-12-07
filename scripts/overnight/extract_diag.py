"""Extract product + diagnostic fields from a WOOF nested run (docs/DIAGNOSTICS_TO_KEEP.md sections 2 and 3).

    python extract_diag.py RUN_DIR OUT_DIR TAG

Writes OUT_DIR/TAG_dNN_sfc.npz (2-D fields per output time), TAG_dNN_low.npz (lowest five model levels) and
TAG_dNN_static.npz (static fields from the first frame). float32. Fields WOOF did not write are listed, not invented.
"""
import glob
import json
import os
import sys

import numpy as np
import netCDF4

run, out, tag = sys.argv[1], sys.argv[2], sys.argv[3]
files = sorted(f for f in glob.glob(run + "/**/wrfout_d0*", recursive=True)
               if not os.path.splitext(f)[1] or f.endswith(".nc"))
TWO_D = ["T2", "Q2", "TH2", "PSFC", "U10", "V10", "WSPD10MAX", "RAINNC", "RAINC", "SNOWNC", "SNOWH", "SNOW", "SNOWC",
         "SNOWFALLAC", "TSK", "HFX", "LH", "QFX", "GRDFLX", "UST", "ZNT", "PBLH", "BR", "REGIME", "ZOL", "MOL", "RMOL",
         "GLW", "SWDOWN", "OLR", "LWUPB", "LWDNB", "SWUPB", "EMISS", "ALBEDO", "TS_URB", "TC_URB", "FRC_URB2D", "T2_URB"]
SOIL = ["TSLB", "SMOIS", "SH2O", "SMFR3D"]
STATIC = ["HGT", "LU_INDEX", "IVGTYP", "ISLTYP", "VEGFRA", "LAI", "ALBBCK", "SHDMAX", "SHDMIN", "LANDMASK", "XLAT",
          "XLONG", "COSALPHA", "SINALPHA", "MAPFAC_M", "UTYPE_URB", "FRC_URB2D"]
NK = 5
report = {}
for dom in sorted({os.path.basename(f)[7:10] for f in files}):
    fs = [f for f in files if os.path.basename(f).startswith(f"wrfout_{dom}_")]
    nc = netCDF4.Dataset(fs[0]); have = set(nc.variables)
    st = {v: np.asarray(nc.variables[v][0], dtype="float32") for v in STATIC if v in have}
    nc.close()
    np.savez_compressed(f"{out}/{tag}_{dom}_static.npz", **st)
    two = [v for v in TWO_D if v in have]; soil = [v for v in SOIL if v in have]
    sfc, low = {v: [] for v in two + [s + "_top2" for s in soil]}, {v: [] for v in ("T", "QVAPOR", "U", "V", "Z", "P")}
    for f in fs:
        d = netCDF4.Dataset(f)
        for v in two:
            sfc[v].append(np.asarray(d.variables[v][0], dtype="float32"))
        for v in soil:
            sfc[v + "_top2"].append(np.asarray(d.variables[v][0, :2], dtype="float32"))
        if "T" in d.variables:
            low["T"].append(np.asarray(d.variables["T"][0, :NK], dtype="float32") + 300.0)  # potential temperature, K
            low["QVAPOR"].append(np.asarray(d.variables["QVAPOR"][0, :NK], dtype="float32"))
            u = np.asarray(d.variables["U"][0, :NK], dtype="float32"); v_ = np.asarray(d.variables["V"][0, :NK], dtype="float32")
            low["U"].append(0.5 * (u[:, :, :-1] + u[:, :, 1:])); low["V"].append(0.5 * (v_[:, :-1, :] + v_[:, 1:, :]))
            ph = np.asarray(d.variables["PH"][0, :NK + 1], dtype="float32") + np.asarray(d.variables["PHB"][0, :NK + 1], dtype="float32")
            low["Z"].append(0.5 * (ph[:-1] + ph[1:]) / 9.81)                                    # mass-level height, m
            low["P"].append(np.asarray(d.variables["P"][0, :NK], dtype="float32") + np.asarray(d.variables["PB"][0, :NK], dtype="float32"))
        d.close()
    np.savez_compressed(f"{out}/{tag}_{dom}_sfc.npz", **{k: np.stack(v) for k, v in sfc.items() if v},
                        files=np.array([os.path.basename(f) for f in fs]))
    if low["T"]:
        np.savez_compressed(f"{out}/{tag}_{dom}_low.npz", **{k: np.stack(v) for k, v in low.items()})
    report[dom] = {"frames": len(fs), "first": os.path.basename(fs[0]), "last": os.path.basename(fs[-1]),
                   "two_d": two, "soil": soil, "static": list(st), "missing_two_d": [v for v in TWO_D if v not in have]}
    print(dom, len(fs), "frames;", len(two), "2-D fields;", "missing:", report[dom]["missing_two_d"])
json.dump(report, open(f"{out}/{tag}_extract.json", "w"), indent=1)
