# What to keep from every run, so model problems can be diagnosed

6 December 2026. Written after the 333 m nest tests. Colab sessions and RunPod pods delete their disks when they stop.
Both of tonight's problems could only be diagnosed partly, because the raw output was gone:
- the RUC crash "transp must be finite", 6:55 pm MST forecast time, twice;
- the blocky calm-cell cold patches on the mountain at dawn.

**Rule:**
- Before a machine is stopped, copy the items below to durable storage: this workstation now; the run bucket later.
- If a run fails, keep everything for at least a week. If it succeeds, keep everything for 3 days and the slim
  extract for good.

## 1. Always (small, every run)

| Item | Where it is on the machine | Why |
|---|---|---|
| Run config `*.toml` and the WRF namelist WOOF writes | next to the run, plus `run-*/` | the exact physics, grids and time steps |
| WOOF version, build (cu12 or cu13), GPU name and driver, CPU count and quota | `woof --version`, `nvidia-smi`, `nproc`, `/sys/fs/cgroup/cpu.max` | builds and cards can give different answers |
| `launch.log` (per-step timings, the traceback, SUCCESS/FAIL line) | `run-*/launch.log` | speed, and where in model time a run failed |
| The `woof go` console log and our script log | `/content/*.log`, `/workspace/*.log` | stage timings and the failure message |
| HRRR cycle used, and which host served it (NOMADS or AWS) | `fetch hrrr:` lines in the logs | input provenance |
| GPU use log (1 per minute) | `gpu_*.log` | whether the card or the host is the limit |

## 2. Static fields of every grid (once per domain, re-keep whenever the domain changes)

From the first output file of each grid, or WOOF's prepared static fields:
- terrain: `HGT`;
- land cover and soil: `LU_INDEX`, `IVGTYP`, `ISLTYP`;
- vegetation: `VEGFRA` (or `SHDMAX`/`SHDMIN`), `LAI`, `ALBBCK`;
- `LANDMASK`;
- grid geometry: `XLAT`, `XLONG`, `COSALPHA`, `SINALPHA`, `MAPFAC_M`.

The RUC crash happened only on the 333 m grid, which uses 100 m CGLC-MODIS-LCZ land cover and SoilGrids soil. Its
first suspect is a land or soil class RUC doesn't handle, so these fields are needed to find the bad column.

## 3. A diagnostic surface extract, every output time (~200-300 MB per nested run, float32)

Beyond the product fields (`T2`, `Q2`, `U10`, `V10`, `PSFC`, rain, snow, `WSPD10MAX`), keep the fields that explain
the surface layer and the land:

| Group | Fields |
|---|---|
| Surface energy and stability | `TSK`, `HFX`, `LH`, `QFX`, `GRDFLX`, `UST`, `ZNT`, `PBLH`, `TH2`, and `BR`/`REGIME`/`ZOL` if WOOF writes them |
| Radiation at the ground | `GLW`, `SWDOWN`, `LWUPB` or `OLR`, `EMISS`, `ALBEDO` |
| Snow | `SNOW`, `SNOWH`, `SNOWC`, `SNOWFALLAC` |
| Soil, top two layers | `TSLB`, `SMOIS`, `SH2O` (+ `SMFR3D` with RUC) |
| Lowest model levels, k = 1-5 | `T` (or θ), `QVAPOR`, `U`, `V`, and level height from `PH`+`PHB` |

The calm-cell decoupling (cell-to-cell scatter 3.6 °F at 7 am, linked to 10 m wind with r = 0.68) can only be
confirmed with `T2` minus the lowest-level temperature, `UST`, `HFX` and the stability fields. We didn't keep them.

## 4. When a run fails

1. **Keep the last complete checkpoint before the failure** (`restart_interval_s = 3600` writes one each model hour).
   - Use `--keep-checkpoints 0` on test runs so every hour is kept.
   - With the checkpoint, `woof resume --health-debug` reproduces the failure in minutes. The RUC crash is 55 model
     minutes after the 01 UTC checkpoint, about 3 minutes on an L4.
   - It writes per-step health diagnostics that should locate the bad column.
2. Keep the failing domain's static fields (section 2) and the last output file before the crash.
3. Note the model time, domain and message. Tonight's was d02, about 01:55 UTC (6:55 pm MST forecast time),
   "ValueError: transp must be finite" from `woof/core/ruc_gpu.py`.
   - The same time with two different physics packages that both use RUC points at the land data, not the
     atmosphere.

## 5. Not needed

- WOOF's PNG products (`--products none`).
- Full 3-D volumes at every output time, except one or two frames around a problem.
- The HRRR GRIB files: they can be downloaded again from AWS.

## To build into the run scripts

- `extract_nest.py` writes sections 2 and 3 alongside the product fields.
- The run script copies sections 1-4 off the machine before it stops. On a failure it keeps the checkpoint and does
  not auto-delete.
- Test runs use `--keep-checkpoints 0`.
