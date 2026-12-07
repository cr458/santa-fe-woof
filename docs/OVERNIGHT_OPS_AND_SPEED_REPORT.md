# Santa Fe WOOF-ArWen — Overnight Ops, Acceleration & Physics Report

**Session window:** Sunday 6 Dec 2026, 11:37 pm MST (`2026-12-07T06:37Z`) → Monday 7 Dec 2026, 7:55 am MST (`2026-12-07T14:55Z`)  
**Budget status:** Started **`869.69 CU`** → Finished **`859.60 CU`** (**`10.09 CU` spent**, **`89.91 CU` under the `100 CU` hard cap**, hard floor `769.69 CU`). RunPod spend: **`\$0.00`**. Active Colab sessions at exit: **`0` (`0.00 CU/hr`)**.  
**Backfill status:** **NOT launched** (stopped cleanly at morning decision gate as instructed).

---

## 1. Executive Summary

| Thread | Key Deliverable | Verified Outcome |
|---|---|---|
| **1 · Live Ops & Archive** | Source Coop Icechunk v2 + Zarr v3 store, nested web bundle, sanitized static cache, `sm_75` kernel pack, private GitHub repo | **100% LIVE.** [store.icechunk](https://data.source.coop/geovibes/aeromancy/forecasts/santa-fe-woof/store.icechunk) seeded (`19.80 MB` / 15 h nested cycle, `~125 GB` projected for all 2,196 HRRRv4 12Z days, anonymous HTTP point query `1.12 s`). Fresh-VM bootstrap dropped from **`~738 s` → `87.4 s` (`8.5×`)**. Repo pushed to [cr458/santa-fe-woof](https://github.com/cr458/santa-fe-woof). |
| **2 · WOOF 1.2.2 Acceleration** | 47 reversible Apache-2.0 env-gated patches + bit-exact full-step CUDA Graphs + calm & EF1 tornado fidelity gates | **Up to `3.08×` warm (`3.83×` vs cold tornado ref) on a single 70 W Colab T4** — and **`2.66×` calm / `2.67×` warm (`3.43×` cold-ref) tornado at `T2 RMSE = 0.169 K` (calm) / `0.482 K` (tornado)** by keeping **`bldt = 0.0`**. Full-step nested CUDA Graphs verified **bit-for-bit exact** (`1,759` replays, `0` errors, `d02` host dispatch **`1.0 ms`** vs `88.7 ms`). Discovered **6 upstream WOOF 1.2.2 bugs** (incl. step-0 nested crash under stock `GPUWM_FWD_SPEED=1`). |
| **2b · Phase C Physics** | 3-regime PBL comparison (`YSU+MM5` vs `MYJ+Eta` vs `Shin-Hong+MM5`) on shared prepared HRRR trees, 5 verified stations incl. NWS `SFWN5` | **`MYJ+Eta` cuts dawn `>2,500 m` `T2` `p95` 4-neighbour jump by `−42.7%` (`3.56 → 2.04 °F`)**, proving blockiness comes from the MM5/YSU nocturnal stability switch (`Shin-Hong+MM5` matched `YSU` at `3.57 °F`). On `d02` (333 m), `SFWN5` tornado MAE dropped `1.54 → 0.46 °F` (`3.3×` sharper). |
| **3 · Plotting (`sfplot/`)** | Profiled 31 transcripts (`552.6 MB`) + 96 scripts; built canonical `scripts/sfplot/` package with pixel parity | Basemap **`405×`** (`2.41 s → 5.95 ms`); dual `hero` **`4.75×`** (`15.3 → 3.22 s`, `0.005/255` diff); `b_diff` 4-panel **`10.68×`** (`15.1 → 1.41 s`); projected session savings **`−29% to −42%`** (`−190 to −274 min`). Draft rule at [DRAFT_CLAUDE_PLOTTING_RULE.md](file:///home/christopherren/santa_fe_woof/docs/DRAFT_CLAUDE_PLOTTING_RULE.md) (`~/.claude/` untouched). |

> **Honest note on the 10×–20× target:** On a single Colab **Tesla T4** (`70 W` TDP, thermally throttled to `630–1,020 MHz`, `320 GB/s` DRAM), single-forecast WOOF is **strictly DRAM-bandwidth bound at 100% GPU utilization** (verified via `nvidia-smi` and `CUDA MPS B=2`). Therefore **2.2–3.1×** warm per-cycle (`~3.6–4.9×` with 2-stage Day-1 333 m / Day-2 1 km restart) is the honest physical ceiling on a 70 W T4 without discarding the 333 m nest or switching GPUs. Stacking our verified patches + `1.0 ms` full-step CUDA Graphs + 2-stage Day-1 nest onto faster cards (`L4`, `RTX 3090/4090`, `A100/H100`) provides the multiplicative path to **10×–20×** wall-clock throughput. All 12 Colab `L4`, `G4`, `A100`, and `T4 --high-mem` probes timed out overnight (`rc=124`), so L4/high-end figures below are clearly flagged as analytical projections rather than measurements.

---

## 2. Live Deployment & Operational Readiness (Thread 1)

All public objects live strictly under the isolated prefix `s3://geovibes/aeromancy/forecasts/santa-fe-woof/` (existing unrelated `geovibes/aeromancy/` folders untouched). Permanent Service Account keys (`geovibes--sf-woof`, `~/.config/source-coop/env`, `chmod 600`) **never** touch Colab — all remote uploads used 1-hour in-memory STS tokens from [mint_source_coop_sts.py](file:///home/christopherren/santa_fe_woof/ops/mint_source_coop_sts.py) (`AWS_ENDPOINT_URL_STS=https://data.source.coop/.sts`).

- **Transactional Icechunk v2 + Zarr v3 store:** `https://data.source.coop/geovibes/aeromancy/forecasts/santa-fe-woof/store.icechunk` (`icechunk 2.4.1`, `zarr 3.4.2`, init commit `20RSND85CD3DAR79JMAG`, seeded 15 h nested Physics B cycle `2026-12-06T00Z` / 5 Dec 5:00 pm MST at index `8780`, commit `NW888PENPKE3GBM14QJ0`, SNODAS `20261205`).
  - Layout: `forecasts/{d01,d02}/<VAR>` (`shard=(1,49,sy,sx)`, `inner=(1,49,32,32)`), `analysis/{d01,d02}/<VAR>` (`shard=(8736,8,8)`, `inner=(168,8,8)` — 1 yr × 8×8 pixels), `static/{d01,d02}/<VAR>`.
  - Size: **`19.80 MB`** (`150` objects) vs `147 MB` raw `.npz` (`~55–60 MB` per 48 h cycle → **`~125 GB`** projected for all **2,196 HRRRv4 12Z days**).
  - Anonymous HTTP readback verified: `open = 1,154 ms`; single-point `d02` (333 m) 16-lead `T2` query at Santa Fe Plaza `(80, 70)` = **`1,118 ms`** (`[-2.59, -3.15, -3.77, -3.77, -3.34] °C`). Local `stitch_analysis(2026, 12, skip_spinup_h=1)` smoke test passed (`12.74 s`).
  - `SNOWFALLAC` units verified **`mm`**. *(Important catch from Phase C: `GPUWM_HISTORY_PRESET=minimal` omits `SNOWFALLAC` — disable `minimal` or explicitly include `SNOWFALLAC` for production Icechunk appends.)*
- **Live nested web bundle:** `https://data.source.coop/geovibes/aeromancy/forecasts/santa-fe-woof/live/latest.json` (`HTTP 200`, `CORS: *`, `CF-Cache-Status: DYNAMIC`) → `live/runs/2026-12-06T00Z/` (`2.23 MB`, `28` objects, `d01` `142×120` + `d02` `132×150` + 12 named points).
- **Sanitized open-licensed static cache + `sm_75` NVRTC kernel pack:** `https://data.source.coop/geovibes/aeromancy/forecasts/santa-fe-woof/cache/woof-1.2.2/manifest.json` (zero raw Copernicus GLO-30 tiles, zero credentials):

| Archive | Size | Cold fetch (s) | Fresh-VM restore (s) | Speedup | Licence / Notes |
|---|---:|---:|---:|---:|---|
| `wps_geog_sf_subset.tar.gz` | `26.47 MB` (`23` files) | `461.3 s` (`26 GiB` unpacked) | **`5.73 s`** (`1.34` dl + `4.38` untar) | **`80.5×`** | NCAR/MODIS/GMTED2010/SoilGrids (`982×` smaller unpacked) |
| `CGLC_MODIS_LCZ.tif` | `2,281.91 MB` | `~180.0 s` (Zenodo) | **`64.74 s`** (`35.2 MB/s`) | **`2.8×`** | CC-BY-4.0 (Demuzere et al. 2023) |
| `thompson_tables.tar.gz` | `289.68 MB` | `8.6 s` | `25.17 s` (parallel) | — | Apache-2.0 / WRF public tables |
| `woof_bridges_1.2.2.tar.gz` | `13.58 MB` | on-demand | **`3.44 s`** | — | Apache-2.0 (`recastsystems/woof 1.2.2`) |
| `soilgrids_d02.tar.gz` | `4.53 MB` | on-demand | **`2.04 s`** | — | CC-BY-4.0 (ISRIC SoilGrids v2) |
| `thompson_wif.tar.gz` | `149.13 MB` | `31.8 s` | skipped (`mp=8`) | — | Optional aerosol climatology (`mp=28` only) |
| **`cupy_kernels_sm75_fwdspeed.tar.gz`** *(NEW)* | **`7.35 MB` (`272` files)** | `67–360 s` NVRTC compile | `~0.5 s` (est.) | **`>100×`** | Uploaded in **`1.63 s`** via STS; `HTTP 200`, `CORS: *`, SHA-256 verified |
| **Total fresh-VM zero-to-ready** | **`2.62 GiB`** | **`~738.4 s` (`12.3 min`)** | **`87.38 s` (`1.46 min`)** | **`8.5×`** | Parallel cache (`65.1 s`) overlapped w/ `uv` install (`71.6 s`) + 47 patches + `woof check` (`14.2 s`) |

Verified end-to-end on fresh `sf-t4`: [fresh_vm_restore_report.json](file:///home/christopherren/santa_fe_woof/docs/fresh_vm_restore_report.json); subsequent `woof go --prepare-only` succeeded `rc=0` using the `26.47 MB` `WPS_GEOG` subset across 3 distinct 2026 cases (`2026-10-24T21` cold static `1,005.8 s`; warm static `2026-11-29T09` **`292.5 s`**, `2026-01-08T12` **`291.5 s`**).

- **HRRRv4 archive completeness & mirror speed:** **`2,196 / 2,196` daily 12Z cycles (`100.0%`, zero gaps, `2020-12-02` → `2026-12-06`)** on `noaa-hrrr-bdp-pds` ([phase_a_probe_results.json](file:///home/christopherren/santa_fe_woof/docs/phase_a_probe_results.json)). On Colab `euw4a0`, AWS S3 (`--transport s3`, **`29.6 MiB/s`**, `3.37 s` / 100 MiB) is **23% faster** than GCS (`24.1 MiB/s`, `4.15 s`).
- **Verified `SFWN5` coordinate:** `35.68686°N, -105.86031°W, 2,361.9 m` (official NWS API, matching MADIS `2,362 m` and 30 m DEM `2,358 m`; [stations_verified.json](file:///home/christopherren/santa_fe_woof/ops/stations_verified.json)).

---

## 3. WOOF-ArWen 1.2.2 Acceleration Ladder (Thread 2)

All 47 reversible env-gated patches live in [apply_woof_speed_patches.py](file:///home/christopherren/santa_fe_woof/patches/apply_woof_speed_patches.py) (`revert`/`apply` clean) with source JSONs in [bench_t4_wave1_900s.json](file:///home/christopherren/santa_fe_woof/docs/bench_t4_wave1_900s.json), [bench_t4_wave2_1800s.json](file:///home/christopherren/santa_fe_woof/docs/bench_t4_wave2_1800s.json), [bench_t4_wave4b_graph.json](file:///home/christopherren/santa_fe_woof/docs/bench_t4_wave4b_graph.json), and [t4_step_timing_profile.json](file:///home/christopherren/santa_fe_woof/docs/t4_step_timing_profile.json).

### 3.1 Calm-Night Benchmark Ladder (`2026-12-06T00Z` / 5 Dec 5:00 pm MST, Colab T4 `1.32 CU/hr`)

*Baseline: unpatched `o0_clean` (`dt=5/1.67 s, ns=4, bldt=0`) = `99.20 s` (`900 s` window) / `198.40 s` (`1800 s` equiv.; full 3 h cold = `1,154.9 s`, `385.0 s/fhr`). All diffs measured at end of window on the 333 m child domain `d02` against unpatched `O0`.*

| Tier / Tag | Category | Key Config (`dt/dt2, ns, bldt`) | Sim (s) | Speedup | `d02` med (ms) | `d02 T2 RMSE` (K) | `d02 U10 RMSE` (m/s) | `RAIN max` (mm) |
|---|---|---|---:|---:|---:|---:|---:|---:|
| `o0_clean` (`900 s`) | Baseline | `5/1.67 s, ns=4, bldt=0` (stock) | `99.20` (`198.4` eq.) | `1.00×` | `118.2` | `0.000` | `0.000` | `0.000` |
| `o2_warm` (`900 s`) | Near-exact built-in | `GPUWM_FWD_SPEED=1` (warm) | `104.00` | `0.95×` | `125.4` | `0.062` | `0.014` | `8.8e-5` |
| `o2_smagw` (`900 s`, cold) | Near-exact built-in | `+ GPUWM_SMAG_W_STRESS_CACHE=1` | `138.40` (cold) | `1.10×` step | **`107.5`** | **`0.062`** (`0` Δ vs `o2`) | `0.014` | `8.8e-5` |
| `t1_all` (`900 s`) | Exact patch | Tier 1 exact (drain, ring LBC, `(32,4,1)`, EOS) | `93.90` | `1.06×` | `109.1` | **`0.043`** | **`0.013`** | — |
| `t2_kernels_prof` (`900 s`) | Near-exact patch | `+ smag/diff6` zero-skip + Thompson FP32/alg | `78.40` (w/ prof) | `1.27×` | `89.8` | `0.056` | `0.015` | — |
| `w2_fastdiv_warm` (`1800 s`) | Near-exact patch | `+ fast-div, pd_fast, acoustic_join` | `143.60` | `1.38×` | `88.7` | **`0.072`** | **`0.055`** | `1.1e-4` |
| **`t3_graph_d02`** (`1800 s`) | **Exact CUDA Graph** | `w2 + d02/force` graphs (`1,055+357` replays) | **`136.20`** | **`1.46×`** | **`1.0` host** | **`0.072`** *(bit-exact)* | **`0.055`** | `1.1e-4` |
| `t3_graph_both` (`1800 s`) | Exact CUDA Graph | `w2 + d01+d02+force` (`1,759` replays, `0` err) | `143.40` | `1.38×` | `88.1` | **`0.072`** *(bit-exact)* | **`0.055`** | `1.1e-4` |
| `t3_bldt025` (`1800 s`) | Approx cadence | `5/1.67 s, ns=4, bldt=0.25` | `135.70` | `1.46×` | `81.3` | `0.278` | `0.349` | `0.0028` |
| `t3_bldt05` (`1800 s`) | Approx cadence | `5/1.67 s, ns=4, bldt=0.50` *(dominated)* | `138.20` | `1.44×` | `83.0` | `0.370` | `0.578` | `0.0051` |
| `t3_adaptive` (`1800 s`) | Approx adaptive | `--clock adaptive, bldt=0.25` | `104.80` | `1.89×` | `85.6` | `0.280` | `0.345` | — |
| `t3_dt8_b0` (`1800 s`) | Approx `dt` | `8/2.67 s, ns=6, bldt=0.0` | `101.50` | `1.95×` | `94.5` | **`0.139`** | **`0.117`** | `0.0018` |
| `t3_dt8` (`1800 s`) | Approx `dt` | `8/2.67 s, ns=6, bldt=0.25` *(dominated)* | `99.20` | `2.00×` | `90.1` | `0.294` | `0.368` | `0.0038` |
| **`t3_dt8_b0_diff3`** (`1800 s`) | **Recommended (`balanced`)** | `8/2.67 s, ns=6, bldt=0.0, d02 diff/3` | **`88.60`** | **`2.24×`** | **`38.1`** | **`0.127`** | **`0.114`** | **`0.0018`** |
| `t3_dt10_b0` (`1800 s`) | Approx `dt` | `10/3.33 s, ns=6, bldt=0.0` | `83.50` | `2.38×` | `95.7` | `0.169` | `0.155` | `0.0029` |
| **`t3_dt10_b0_diff3`** (`1800 s`) | **Recommended (`fast`)** | `10/3.33 s, ns=6, bldt=0.0, d02 diff/3` | **`74.60`** | **`2.66×`** | **`38.1`** | **`0.169`** | **`0.154`** | **`0.0029`** |
| `t3_dt10_b0_both` (`1800 s`) | Tradeoff | `10/3.33 s, ns=6, bldt=0.0, d01+d02 diff/3` | `71.70` | `2.77×` | `38.9` | `0.221` | `0.284` | `0.0039` |
| `t4_diffopt1` (`1800 s`) | Tradeoff | `8/2.67 s, bldt=0.5, diff_opt=1` *(dominated)* | `84.40` | `2.35×` | `74.6` | `0.460` | `0.698` | `0.0066` |
| `t4_turbo_20x` (`1800 s`) | Tradeoff | `10/3.33 s, bldt=0.5, d02 diff/3 & mp/3, adv=3` | `67.60` | `2.93×` | `31.4` | `0.424` | `0.612` | `0.0058` |
| **`t4_turbo_both`** (`1800 s`) | **Max speed (`turbo`)** | `+ d01 diff/3, nwp=0` | **`64.40`** | **`3.08×`** | **`31.1`** | `0.444` | `0.646` | `0.0062` |
| `t3_dt12` (`1800 s`) | Stability ceiling | `12/4.00 s, ns=8` | FAIL | — | — | unstable | — | — |

**Key scientific finding — keep `bldt = 0.0`:** Raising `bldt` from `0.0 → 0.25` min saved only `2.3 s` (`~2%`) while worsening calm `T2 RMSE` **`2.1×` (`0.139 → 0.294 K`)** and `U10 RMSE` **`3.1×` (`0.117 → 0.368 m/s`)**. Raising `bldt` to `0.50` gave zero extra speedup at `dt=5` and degraded `T2 RMSE` to `0.370 K`. Conversely, `SF_D02_DIFF_EVERY=3` (holding `prepare_fixed_tendencies` `smag_r*` buffers across 3 child substeps = `8–10 s`) shaved **`12.9 s` (`−12.7%`)** at **`≤ +0.0007 K`** `T2 RMSE` delta, strictly dominating `diff_opt=1`.

### 3.2 `WOOF_STEP_TIMING=25` Stage Breakdown (`d02` 333 m, calm night)

| Stage (`d02`) | Stock `O0` (ms/step) | Patched `w2_fastdiv` (ms/step) | Speedup / Δ |
|---|---:|---:|---:|
| Diffusion & large-eddy closure (`smag2d` + `diff6`) | **`57.79`** | **`29.90`** (`29.32` in `t2`) | **`1.93×` (`−27.9 ms`)** |
| Acoustic sub-steps | `17.42` | `17.49` | `1.00×` |
| Scalar advection (`theta`, moisture, TKE) | `15.13` | `14.65` | `1.03×` |
| Thompson microphysics (`mp8`) | `7.28` | `6.79` | `1.07×` |
| Boundary-layer scheme (`ysu_480`) | `6.71` | `6.36` | `1.05×` |
| Runge-Kutta large steps | `6.22` | `6.44` | `0.97×` |
| Lateral boundaries | `3.98` | **`1.81`** | **`2.20×`** |
| Momentum advection | `2.59` | `2.77` | `0.94×` |
| Surface layer & Noah LSM | `2.05` | **`0.45`** | **`4.56×`** |
| Nest forcing from parent | `1.64` | **`0.41`** | **`4.00×`** |
| **Sum of timed `d02` stages** | **`128.4 ms`** | **`91.7 ms`** | **`1.40×`** |

### 3.3 Full-Step Nested CUDA Graphs, `CUDA MPS`, & `SF_D02_END_SECONDS`

- **Full-step nested CUDA Graphs (`SF_PATCH_GRAPH=1`):** Fixed three subtle capture bugs: (1) kept `self.pbl_tendencies` backing pointers invariant via `cp.copyto` + pre-seeded `MemoryPool` slabs (`physics.py:7980`), (2) replaced single 4-byte pinned `dtbc` slot with a 4,096-slot pinned ring buffer to prevent CPU race-ahead overwrites, and (3) keyed captured graphs on radiation epoch `phys.call_counts["radiation"]` + `rthratenlw`/`rthratensw` pointers because `_run_radiation()` (`physics.py:3317`) rebinds them to new CuPy arrays every `radt = 600 s` (earlier causing `surface.tsk = 403.59 K` at `t = 740 s` from reading recycled memory!). Result: **`1,759` replays (`347 d01 + 1,055 d02 + 357 force`), `0` errors, bit-for-bit identical diff to 6 decimals** (`T2 = 0.071866 K`, `U10 = 0.054958 m/s`, `RAIN = 0.000105 mm`), cutting `d02` host dispatch **`88.7 ms → 1.0 ms`**.
- **`CUDA MPS` batching (`900 s`, `t3_dt10_b0_diff3`, T4; [bench_t4_mps.json](file:///home/christopherren/santa_fe_woof/docs/bench_t4_mps.json)):** `B=1` used `3,329 MiB` VRAM (`17.75 sim fhr/hr`, `11.25 cli fhr/hr`); `B=2` under MPS ran cleanly (`rc=[0,0]`, `6,663 MiB` VRAM — room for 4 processes in 15 GiB) delivering **`18.04 sim fhr/hr` (`+1.6%`)** and **`12.03 cli fhr/hr` (`+6.9%` via overlapped CPU startup/I/O)**, confirming DRAM saturation at `B=1` on T4.
- **`SF_D02_END_SECONDS` live test ([bench_t4_day1_half.json](file:///home/christopherren/santa_fe_woof/docs/bench_t4_day1_half.json)):** WOOF 1.2.2's `clock.py:1066` `build_schedule()` rejects non-periodic mid-run child shutdown inside a single `woof sim` call (`RuntimeError: schedule is not periodic`). Implement **Day-1 333 m (`0–24 h`) / Day-2 1 km (`24–48 h`)** as a clean **2-stage restart** (`0.625×` total 48 h runtime = **`1.60×` extra speedup**).

### 3.4 Six Upstream WOOF 1.2.2 Bugs Discovered

1. **`woof/core/preflight.py:9320` (CRITICAL):** Stock `GPUWM_FWD_SPEED=1` (`WOOF_REGIONAL_PHY_PREP_REUSE=1`) crashes **every** nested forecast at step 0 with `KeyError: "scratch slot 'physics_prep_layer' has no lifetime audit row"`. Patched in [apply_woof_speed_patches.py](file:///home/christopherren/santa_fe_woof/patches/apply_woof_speed_patches.py).
2. **`woof/core/model.py:2399`:** Blocking `step_ledger.drain()` runs every single step (43,200×), contradicting `HealthLedger`'s docstring.
3. **`woof/core/regional_speed.py:175`:** Omitted `"noah_ua_sfcdiags"` (`gfk_pow` at `noah_ua_sfcdiags.cu:9`).
4. **`woof/core/physics.py:7621 & 5766`:** `bldt > 0` silently disables `YSU_REUSE` and still executes `_prepare_atmosphere` unconditionally every step.
5. **`woof/core/kernels/lbc_state.cu:1088`:** `finalize_state_field` re-couples/uncouples all 1.1M interior cells every step (~160 MB/step wasted + 1-ULP noise).
6. **`woof/core/kernels/thompson.cu` (`L5631, 6203, 6747, 7498`):** 62 FP64 `pow()` calls including 4 `pow(shifted_lambda, -7.0)` calls that underflow FP32 if naively replaced with `powf` (replaced with exact-range algebraic double multiplies).

---

## 4. Mandatory 3-Hour Wet/Severe EF1 Tornado Fidelity Gate (`2026-10-24T21Z`)

**Case:** 24 Oct 2026, 3:00–6:00 pm MDT (`2026-10-24T21Z` → `2026-10-25T00Z`, 3 h nested, `10,800 s`), strong rotating supercell (`REFD_MAX = 55.91 dBZ`, `UP_HELI_MAX = 1,155.5 m²/s²`, `W_UP_MAX = 22.74 m/s`, `WSPD10MAX = 31.14 m/s` [70 mph], `RAINNC = 43.56 mm` [1.72 in]). Source: [bench_t4_tornado_3h.json](file:///home/christopherren/santa_fe_woof/docs/bench_t4_tornado_3h.json).

*Transparency note:* `o0_clean` (`1,627.1 s`) and `w2_fastdiv` (`1,166.2 s`) ran with cold `sm_75` NVRTC compile on fresh `sf-t4`; we report **both** speedup vs raw `1,627.1 s` **and** vs warm steady-state step-time estimate (`1,267.4 s` from `d01=148.7 ms`, `d02=146.0 ms` medians). Notice warm tornado speedups (`2.17× / 2.67× / 2.98×`) match warm calm-night speedups (`2.24× / 2.66× / 3.08×`) almost identically!

| Variant (all 100% stable!) | Sim (s) | vs Cold Ref | vs Warm Ref (`1,267 s`) | `d02 T2 RMSE` (K) / `r` | `RAINNC RMSE` (mm) / `r` | `REFD_MAX` (dBZ, shift) | `UP_HELI_MAX` (m²/s², Δ%, shift) | `W_UP_MAX` (m/s, shift) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `o0_clean` (stock ref) | `1,627.1` | `1.00×` | `1.00×` | `0.000` / `1.0000` | `0.000` / `1.0000` | `55.91` (`0.0 km`) | `1,155.5` (`0%`, `0.0 km`) | `22.74` (`0.0 km`) |
| **`w2_fastdiv`** (`near-exact`) | `1,166.2`* | `1.40×` | `1.37×` step | **`0.110` / `0.9994`** | **`0.133` / `0.9998`** | **`55.80` (`−0.1`, `7.4 km`)** | **`1,172.2` (`+1.4%`, `0.00 km`!)** | **`22.81` (`+0.3%`, `5.3 km`)** |
| **`t3_dt8_b0_diff3`** (`balanced`) | `584.6` | **`2.78×`** | **`2.17×`** | `0.375` / `0.9929` | `2.937` / `0.8791` | `54.35` (`−1.6`, `5.1 km`) | `1,381.6` (`+19.6%`, **`1.69 km`**) | `27.46` (`4.0 km`) |
| **`t3_dt10_b0_diff3`** (`fast`) | `474.6` | **`3.43×`** | **`2.67×`** | `0.482` | `3.623` | **`55.60` (`−0.3`, `1.4 km`)** | **`1,136.5` (`−1.6%`, `2.73 km`)** | `29.05` (`2.1 km`) |
| `t4_turbo_both` (`turbo`, `nwp=1`) | `425.3` | **`3.83×`** | **`2.98×`** | `0.569` | `3.516` | `54.51` (`−1.4`, `1.2 km`) | **`811.1` (`−29.8%`**, `4.9 km`) | `25.49` (`0.8 km`) |

*\*`w2_fastdiv` included its own cold fast-libm NVRTC compile; `d02` median step dropped `146.0 → 106.6 ms` (`1.37×`).*  
**Takeaway:** `w2_fastdiv` matches unpatched stock WOOF with `r = 0.992–1.000` across all 333 m storm swaths and **`0.00 km` mesocyclone peak shift**. Both `bldt = 0.0` tiers (`balanced` & `fast`) stayed rock-solid through `27–29 m/s` updrafts with `1.4–2.7 km` storm core shift (slightly sharper peak `W_UP_MAX` when `smag2d` runs every 3rd child step). By contrast, **`t4_turbo_both` damped peak mesocyclone `UP_HELI_MAX` by `−29.8%`** (`bldt=0.5 + d01 diff/3 + d02 mp/3 + adv=3`) — **do NOT use `turbo` on severe convective days.**

---

## 5. Phase C — Multi-Day Physics Parameter Comparison

Executed on `sf-t4` at `dt=10/3.33 s, ns=6, bldt=0.0, SF_D02_DIFF_EVERY=3` sharing **one prepared HRRR tree per case** (`SF_ALLOW_SIM_OVERRIDE=1`, incl. live `'e_sgs'` patch for Shin-Hong) with identical **Thompson `mp=8` + `RTE-RRTMGP` radiation + Noah LSM**. Re-scored offline using clean routine **`report_type=3` METARs** (`KSAF, KLAM, KLVS, KAXX`) plus **NWS-verified `SFWN5` RAWS** (`35.68686°N, -105.86031°W, 2,361.9 m`, inside `d02`) after catching an IEM `:00` HFMETAR `tmpf=M` overwrite ([phase_c_results.json](file:///home/christopherren/santa_fe_woof/docs/phase_c_results.json), [phase_c_obs_cache.json](file:///home/christopherren/santa_fe_woof/ops/phase_c_obs_cache.json)). *(USDA NRCS SNOTEL returned `HTTP 504` during overnight maintenance; full hourly model series at SNOTEL `922/921/854/708/1254` are preserved in `phase_c_results.json` for instant offline re-scoring once USDA recovers.)*

| Case (MT window, length) | Arm (`bl, sf`) | Wall (s) | `d01` 5-st `T2 MAE` (bias) | `d02` 2-st `T2 MAE` (bias) | `SFWN5` `d01→d02` MAE | `>2,500 m` `max s.d.` | **`>2,500 m` `p95` jump** | `SN922` `RAINNC` (mm) |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| **`2026-10-24T21`** (3–6 pm MDT, 3 h EF1 tornado) | `phys_b` (`YSU+MM5`) | `486.5` | `2.10 °F` (`−1.66`) | **`0.83 °F`** (`+0.50`) | `1.54 → 0.46 °F` | `1.30 °F` | `0.92 °F` | `0.8` |
| | `myj_eta` (`MYJ+Eta`) | `510.6` | **`1.99 °F`** (`−1.65`) | `0.89 °F` (`+0.69`) | `1.12 → 0.70 °F` | `1.38 °F` | `1.04 °F` | `1.5` |
| | `shinhong` (`bl=11`) | — | *(pre-`e_sgs` patch)* | — | — | — | — | — |
| **`2026-11-29T09`** (2–8 am MST, 6 h clear dry dawn) | `phys_b` (`YSU+MM5`) | `840.8` | **`2.44 °F`** (`+1.70`) | `2.23 °F` (`+1.21`) | `1.68 → 2.78 °F` | `3.57 °F` | `3.56 °F` | `0.0` |
| | `myj_eta` (`MYJ+Eta`) | `855.6` | `2.77 °F` (`+1.72`) | `2.51 °F` (`+1.33`) | `2.23 → 3.09 °F` | **`3.35 °F`** | **`2.04 °F` (`−42.7%`!)** | `0.0` |
| | `shinhong` (`SH+MM5`) | `919.9` | `2.45 °F` (`+1.66`) | **`2.19 °F`** (`+1.15`) | `1.68 → 2.71 °F` | `3.56 °F` | `3.57 °F` | `0.0` |
| **`2026-01-08T12`** (5–11 am MST, 6 h winter snowstorm) | `phys_b` (`YSU+MM5`) | `903.1` | **`2.01 °F`** (`−0.39`) | **`1.85 °F`** (`+0.27`) | `1.85 → 1.31 °F` | `1.04 °F` | **`0.90 °F`** | `5.3` |
| | `myj_eta` (`MYJ+Eta`) | `925.9` | `2.11 °F` (`+0.02`) | `1.97 °F` (`+0.37`) | `1.38 → 1.34 °F` | `1.30 °F` | `1.26 °F` | **`7.6` (`+43%`)** |
| | `shinhong` (`SH+MM5`) | `967.7` | `2.10 °F` (`−0.31`) | `1.91 °F` (`+0.08`) | `1.81 → 1.40 °F` | **`1.02 °F`** | `0.95 °F` | **`7.0` (`+32%`)** |

**Key physics conclusions:**
1. **Nocturnal mountain blockiness mechanism solved:** `Shin-Hong + MM5` (`bl=11, sf=1`) reproduces YSU's sharp dawn `p95` 4-neighbour jump almost identically (`3.57` vs `3.56 °F`) because Shin-Hong reduces to YSU-like stable closure at night and shares MM5 `sfclay`. Switching to **`MYJ + Eta` (`bl=2, sf=2`)** cuts the `p95` jump by **`−42.7%` (`3.56 → 2.04 °F`)**, isolating the artifact to the **MM5/YSU nocturnal stability switch** (trading `+0.28–0.33 °F` dawn MAE).
2. **Value of the 333 m nest:** At NWS-verified `SFWN5` (`2,361.9 m`), `d02` improved `T2 MAE` on both active weather events (`1.54 → 0.46 °F` tornado; `1.85 → 1.31 °F` snowstorm).
3. **Orographic mountain snowfall:** During `2026-01-08T12` (`Tmin = 5 °F` at `3,499 m` `SN922`), `MYJ+Eta` (`7.6 mm`) and `Shin-Hong` (`7.0 mm`) produced **+32% to +43% more liquid-equivalent snow** than `YSU` (`5.3 mm`) — verify against SNOTEL 922 SWE (`+0.8 in` daily Jan 9) once USDA AWDB exits maintenance.
4. **Operational recommendation:** Keep **`phys_b` (`YSU+MM5`)** for lowest overall temperature MAE if slightly crisper cold-pool edges are acceptable, or choose **`myj_eta` (`MYJ+Eta`)** (`+2%` runtime) if smooth dawn mountain `T2` maps on the website + enhanced orographic precip are preferred; skip `shinhong` (`+9%` runtime, zero blockiness reduction).

---

## 6. Operational Monthly & HRRRv4 Backfill Cost Estimates

Measured **Colab T4 (`1.32 CU/hr`)** throughput (pure simulation from calm `1800 s` verified against 6 h Phase C steady-state: `140.1 s/fhr` dry dawn, `150.5 s/fhr` snowstorm). *"Day-1 nest"* applies a 2-stage restart (`0–24 h` nested 333 m + `24–48 h` `d01`-only 1 km = `0.625×` sim time).

| Tier | Sim (s/fhr) | CU/fhr (sim) | 48 h cycle (sim) | Monthly `4×48 h` sim CU *(Day-1 nest)* | Monthly `4×48 h` **w/ 2-vCPU prep** *(Day-1)* | HRRRv4 2,196 d `25 h` analysis | HRRRv4 2,196 d `48 h` *(Day-1)* |
|---|---:|---:|---:|---:|---:|---:|---:|
| `o0_clean` (stock) | `385.0` | `0.1412` | `5.13 h` | `813 CU` *(508)* | — | `7,749 CU` | `14,879 CU` *(9,299)* |
| `w2_fastdiv` (`near-exact`) | `287.2` | `0.1053` | `3.83 h` | `607 CU` *(379)* | — | `5,781 CU` | `11,100 CU` *(6,938)* |
| `t3_graph_d02` (`exact graph`) | `272.4` | `0.0999` | `3.63 h` | `575 CU` *(360)* | — | `5,483 CU` | `10,528 CU` *(6,580)* |
| **`t3_dt8_b0_diff3` (`balanced`)** | **`177.2`** | **`0.0650`** | **`2.36 h`** | **`374 CU` *(234)*** | `481 CU` *(341)* | **`3,567 CU`** | `6,849 CU` *(4,280)* |
| **`t3_dt10_b0_diff3` (`fast`)** | **`149.2`** | **`0.0547`** | **`1.99 h`** | **`315 CU` *(197)*** | **`422 CU` *(304)*** | **`3,003 CU`** | `5,767 CU` *(3,604)* |
| `t4_turbo_both` (`turbo`) | `128.8` | `0.0472` | `1.72 h` | `272 CU` *(170)* | `379 CU` *(277)* | `2,593 CU` | `4,978 CU` *(3,111)* |

*Prep overhead note:* On a 2-vCPU standard T4, measured warm HRRR boundary prep was `292 s / 6 fhr` (`~48.6 s/fhr`, adding `~39 min` / `0.86 CU` per 48 h cycle). On a 12-vCPU **Colab L4** or consumer **`RTX 3090/4090`** (e.g., vast.ai `~0.15–0.35 \$/hr`, `936–1,008 GB/s` DRAM = `3×` T4 bandwidth + `1.0 ms` CUDA Graph dispatch), prep drops ~`5×` and projected `fast` 25 h backfill across all **2,196 days (`~54,900 fhr`)** drops to **`~750–900 GPU-hours` (`~\$150–\$280` total vs `~3,003 CU` on T4)**. Projected Icechunk storage: **`~125 GB`** (48 h daily) or **`~65 GB`** (25 h daily stitched analysis).

---

## 7. Plotting Acceleration & `sfplot/` Package (Thread 3)

Full profiling & benchmark report: [PLOTTING_ACCELERATION.md](file:///home/christopherren/santa_fe_woof/docs/PLOTTING_ACCELERATION.md). Draft rule (for user review; **`~/.claude/` untouched**): [DRAFT_CLAUDE_PLOTTING_RULE.md](file:///home/christopherren/santa_fe_woof/docs/DRAFT_CLAUDE_PLOTTING_RULE.md).

- Profiled 31 `sf-woof` subagent transcripts (`552.6 MB`) + 96 scripts (`1,427 KB`): 17 data-plotting subagents consumed `652.2 min` active (`99.1%` of visual time; LLM `57.6%`, Bash plot/crop `22.2%`; `91%` of image `Read`s were serial 1-image turns; `48` deduplicated `text_gate` failures).
- Built reusable `scripts/sfplot/` (`style.py`, `basemap.py`, `qa.py`, `templates.py`, `parallel.py`, `cli.py`, `bench_parity.py`) and verified **100% visual parity** (`0.005/255` mean abs RGB diff, `100.00%` px `≤ 2`):
  - `d02` basemap: `2.41 s → 5.95 ms` (`2.07 ms` mmap, **`405×`**)
  - Dual `hero` (`_nws` + house, `2400×2195`): `15.31 s → 3.22 s` (**`4.75×`**, `15 LOC` vs `1,189`; draft 90 DPI `1.47 s`, **`10.41×`**)
  - `b_diff` 4-panel: `15.06 s → 1.41 s` (**`10.68×`**)
  - `station_error_8m`: `3.09 s → 0.93 s` (**`3.32×`**)
  - 8-worker multiprocessing: **`2.15×`**
  - Projected session savings: **`−190 to −274 min` (`−29% to −42%`)** and **70–85% fewer tool turns**.
- All 3 summary figures in this report were produced with `scripts/sfplot/` (`plot_overnight_summary.py`, 3 render–inspect–refine rounds each, fail-closed Inter font, `text_gate(strict=True)`).

---

## 8. Operational Lessons & Colab GPU Availability

1. **Colab ~20-min Jupyter idle reaper:** Detached `Popen` processes keeping the GPU at 100% do **not** prevent Colab from reclaiming a runtime if Jupyter sees zero kernel activity for ~20–25 min (`sf-probe-t4` was reclaimed at `~10:50Z` after a 25-min gap). Switching to **8-min heartbeats** kept `sf-t4` alive continuously for nearly 4 hours (`10:58Z → 14:47Z`) with zero drops. Documented in [ops/README.md](file:///home/christopherren/santa_fe_woof/ops/README.md).
2. **Colab GPU allocation probes (`19` logged in [alloc_probe_log.jsonl](file:///home/christopherren/santa_fe_woof/ops/alloc_probe_log.jsonl)):** Even with **0 active sessions** (`10:57Z` & `14:49Z`), `L4`, `G4`, `A100`, and `T4 --high-mem` all timed out (`rc=124`), while standard `T4` allocated in **`3.1 s`**.
3. **IEM ASOS rate limiting & HFMETAR overwrite:** Batch all ASOS stations (`SAF, LAM, LVS, AXX`) into one request with `&report_type=3` (routine `:53` METARs only) and sleep `≥2.5 s` before `hads.py` to avoid `HTTP 429`. Fixed permanently in [phase_c_physics.py](file:///home/christopherren/santa_fe_woof/ops/phase_c_physics.py).
4. **Budget Accounting:**

| Window (MST / UTC) | Event / Session | Balance (CU) | Cumulative Spent |
|---|---|---:|---:|
| 11:37 pm (`06:37Z`) | Session start (hard floor `769.69 CU`) | `869.69` | `0.00 CU` |
| 2:47 am (`09:47Z`) | `sf-probe-t4` (cold `O0` 3 h, cache upload, Waves 1–3) | `865.98` | `3.71 CU` |
| 3:56 am (`10:56Z`) | `sf-probe-t4` idle reap (after Waves 4 & 4b CUDA Graphs) | `864.55` | `5.14 CU` |
| 5:45 am (`12:45Z`) | `sf-t4` (fresh restore, full 3 h tornado gate, MPS, `sm_75` pack) | `862.24` | `7.45 CU` |
| 6:55 am (`13:55Z`) | `sf-t4` (Phase C tornado + Nov 29 dawn inversion, all 3 arms) | `860.70` | `8.99 CU` |
| **7:47 am (`14:47Z`)** | **`sf-t4` stopped (after Jan 8 snowstorm, all 3 arms) — `0` active** | **`859.60`** | **`10.09 CU`** |

---

## 9. Figures & Key Artifacts

- [fig1_speedup_ladder_t4.png](file:///home/christopherren/santa_fe_woof/figures/overnight_20261207/fig1_speedup_ladder_t4.png) — T4 speedup ladder (calm night + 3 h EF1 tornado) & `WOOF_STEP_TIMING=25` 333 m stage breakdown.
- [fig2_speed_fidelity_pareto.png](file:///home/christopherren/santa_fe_woof/figures/overnight_20261207/fig2_speed_fidelity_pareto.png) — Speedup vs 333 m `T2 RMSE` Pareto curves (`bldt=0` vs `bldt>0`) & EF1 tornado `UP_HELI_MAX` shift gate.
- [fig3_phase_c_and_ops.png](file:///home/christopherren/santa_fe_woof/figures/overnight_20261207/fig3_phase_c_and_ops.png) — Phase C 3-regime 5-station `T2 MAE`, `>2,500 m` dawn blockiness `p95` jump (`MYJ −43%`), & fresh-VM cache restore (`8.5×`).
- Reproducible plot script: [plot_overnight_summary.py](file:///home/christopherren/santa_fe_woof/scripts/plot_overnight_summary.py) (prior render rounds archived in `figures/overnight_20261207/previous/`).

---

## 10. Morning Decision Gates

1. **Speed tier for live 4×48 h ops:** Enable **`balanced`** (`t3_dt8_b0_diff3`, `2.24×` calm / `2.17×` warm tornado, `T2 RMSE 0.127 K`) or **`fast`** (`t3_dt10_b0_diff3`, `2.66×` calm / `2.67×` warm tornado, `T2 RMSE 0.169 K`), and whether to turn on **2-stage Day-1 333 m / Day-2 1 km** (`~304–341 CU/mo` incl. 2-vCPU prep vs `~422–481 CU/mo` full 48 h nested).
2. **Physics baseline (`phys_b` vs `myj_eta`):** Keep `YSU+MM5` (`phys_b`, slightly lower `T2 MAE`) or switch to `MYJ+Eta` (`−42.7%` smoother dawn mountain `T2` maps, `+43%` Jan 8 orographic precip at `SN922`; re-score SNOTEL once USDA AWDB exits maintenance).
3. **HRRRv4 2,196-day backfill backend:** Approve a modest **Colab pilot** (e.g., 30–60 recent days) vs renting a high-bandwidth **`RTX 3090/4090`** node (`~\$150–\$280` for all 2,196 × 25 h days with our patches + bit-exact CUDA Graphs) instead of spending `~3,003 CU` on 2-vCPU T4s.
4. **Install draft plotting rule?** Review [DRAFT_CLAUDE_PLOTTING_RULE.md](file:///home/christopherren/santa_fe_woof/docs/DRAFT_CLAUDE_PLOTTING_RULE.md) before copying into `~/.claude/`.
5. **History preset fix before production Icechunk appends:** Ensure `SNOWFALLAC` is explicitly retained in `wrfout` (not stripped by `GPUWM_HISTORY_PRESET=minimal`).
