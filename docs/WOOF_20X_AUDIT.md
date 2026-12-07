# WOOF-ArWen 1.2.2 Deep Performance Audit: Pushing Santa Fe Nested Forecasts Toward 5×–20× on Colab L4

- **Audit date:** 2026-12-07 (read-only static audit of installed wheel)
- **Codebase audited:** `/tmp/claude-1001/-home-christopherren/5e487f96-4338-47a8-b64c-09be8273faa5/scratchpad/woofcpu/lib/python3.13/site-packages/woof` (WOOF-ArWen `1.2.2`, 784 `.cu`/`.cuh` files total, 519 under `core/kernels/`)
- **Target hardware:** NVIDIA L4 (`sm_89`, 58 SMs, 24 GB VRAM / 21.34 GiB usable, 300 GB/s peak / ~240 GB/s sustained DRAM BW, 30.3 TFLOPS FP32, **0.47 TFLOPS FP64 = 1/64 FP32 rate**, 12 vCPU)
- **Target experiment:** [`pilot/nest_b/sf_nest_b.toml`](file:///home/christopherren/santa_fe_woof/pilot/nest_b/sf_nest_b.toml) — 15 h (`54,000 s`) 1-way nested (`feedback = 0`), Physics B (`thompson-mp8-ysu-mm5-noah-rte-rrtmgp-v1`: `mp_physics=8`, `bl_pbl_physics=1` [`ysu_version="wrf_480"`], `sf_sfclay_physics=91`, `sf_surface_physics=2`, `ra_lw/sw_physics=4` [`rte-rrtmgp`, `radt=12 min`], `km_opt=4`, `diff_6th_opt=2` [`noaa_wrf39`, `slopeopt=1`], `damp_opt=3`, `w_damping=1`, `upper_wind_limiter_form="noaa_wrf39"`, `moist_adv_opt=1`, `mp_zero_out=2`, `mp_zero_out_all=1`, `nwp_diagnostics=1`, `uh_layers=1`, `bldt=0.0`, `time_step_sound=4`, `epssm=0.5`, `smdiv=0.1`, `emdiv=0.01`, `hybrid_opt=2`, `hypsometric_opt=2`, `spec_zone=1`, `relax_zone=4`, `spec_bdy_width=5`, `map_proj=1` Lambert).
- **Grid geometry & FP32 footprint:**
  - `d01` (`1 km`, `dt = 5 s`): `146 × 154 × 49` = `22,484` columns, `1,101,716` cells (**4.407 MB** per FP32 3-D field; `sz=1` perimeter = 596 cols = 2.65%).
  - `d02` (`333.3 m`, `dt = 1.667 s`, `ratio=3`): `138 × 162 × 49` = `22,356` columns, `1,095,444` cells (**4.382 MB** per FP32 3-D field; `sz=1` perimeter = 596 cols = 2.67%; `w=5` boundary ring = 2,900 cols = 12.97%).
  - Peak forecast VRAM envelope: **3.48 GiB** of 21.34 GiB usable (**17.86 GiB headroom**, [`go_b.log:6`](file:///home/christopherren/santa_fe_woof/pilot/nest_b/go_b.log#L6)).

---

## Executive Summary & Baseline Roofline

Verified directly from [`pilot/nest_b/launch_b.log`](file:///home/christopherren/santa_fe_woof/pilot/nest_b/launch_b.log) (15 h = `54,000 s`, `43,200` total model steps):

| Component | Count | Total (s) | Share | Median / Mean | Notes |
|---|---:|---:|---:|---:|---|
| `d01 main` (`1 km`, `dt=5 s`) | 10,800 | 633.16 | 22.8% | 56.86 ms / 58.63 ms | p10=55.31, p90=58.32, p99=104.41, max=2,402.1 ms (step 1) |
| `d02 main` (`333 m`, `dt=1.667 s`) | 32,400 | 1,936.69 | 69.9% | 59.16 ms / 59.77 ms | p10=57.94, p90=60.56, p99=72.81, max=330.3 ms (step 1) |
| `wrfout_d01` (`3600 s`) | 16 | 12.36 | 0.4% | 0.77 s/frame | NetCDF-4 deflate level 4 + shuffle (default) |
| `wrfout_d02` (`900 s`) | 61 | 50.50 | 1.8% | 0.83 s/frame | NetCDF-4 deflate level 4 + shuffle (default) |
| `restart` (`3600 s`) | 15 | 55.23 | 2.0% | 3.68 s/ckpt | Parallel ZIP64 `.npz` (`io/parallel_npz.py`) |
| Untimed (`on_force` + executor + log flush) | 10,800 periods | 83.96 | 3.0% | **7.77 ms / parent step** | `on_force(d02←d01)` sits *outside* `Timing for main:` |
| **Total forecast** | **43,200 steps** | **2,771.9** | **100.0%** | **46.2 min** | Spikes (>2× med): `d01` 93 (19.31 s; 14.02 s excess) + `d02` 97 (17.13 s; 11.39 s excess) = **36.44 s (1.3%)** |

*(Side note: `go_b.log:62` shows `prepare` took an additional **552.2 s = 9.2 min** on CPU before `forecast` started; once `forecast` drops to 2–5 min, pre-caching static grids / overlapping GRIB prep becomes the operational bottleneck.)*

**Why a single `d02` step takes `59.2 ms` instead of the `3–5 ms` L4 roofline floor:**
1. **Per-step blocking GPU→CPU sync bug (`core/model.py:2399`):** `step_ledger.drain()` executes **two** blocking waits (`event.synchronize()` + `cp.asnumpy()`) on *every single step* (`43,200` times!), directly contradicting `HealthLedger`'s own docstring (`core/health_ledger.py:54-56`) and preventing *any* CPU/GPU overlap.
2. **CPU Python/CuPy launch overhead (~596 launches per `d02` step, ~529 per `d01` step; see §2B):** At ~35–60 µs/launch in Python (including dict/shape/overlap validation on every Thompson, YSU, and sfclay call), dispatch alone burns **~20–35 ms/step**.
3. **1/64-rate FP64 software glibc shims (`GPUWM_FWD_SPEED` was OFF!):** `noah.cu` (50 `gfk_*`), `sfclay` + `sfclay_classic.cuh` (33 `gfk_*`), `ysu_480.cu` (24 `gfk_*`), and `noah_ua_sfcdiags.cu` (1 `gfk_pow`) execute `glibc_flt32.cuh` FP64 polynomial reductions at **0.47 TFLOPS** on every column of every step.
4. **FP64 math + 19-kernel streaming inside `thompson.cu` (NOT touched by `GPUWM_FWD_SPEED=1`!):** `thompson.cu` contains **1,303 `double` tokens**, **659 double literals**, and **275 FP64 math calls** (`22 exp`, `62 pow`, `33 log`, `1 log10`, including integer powers `pow(lambda, 3.0)` and recomputed constants `log(dr_last/dr_first)`), plus 388 MB of FP64 lookup tables, plus **40 `ElementwiseKernel` launches** inside `microphysics_zero_out`.
5. **Unnecessary full-volume DRAM traffic (~2.8–3.5 GB/step → 12–15 ms at 240 GB/s):** 7 calls to `update_diagnostics` (3 redundant!), 31 full-volume 4.4 MB memsets on nested `d02` LBCs, 13 full-volume `finalize_state_field` launches, 46.1% idle threads in `diff6`/`smag2d` (`_TPB=128` on `nx=138`), and `bldt=0.0` running full `sfclay + noah + ysu_480` every **1.67 s**.
6. **Amdahl's Law ceiling on non-step time (`202.0 s` = `7.3%`):** Even an infinitely fast `step()` caps speedup at `2771.9 / 202.0 = 13.7×` unless `on_force` (`84.0 s`), `restart` (`55.2 s`), and `wrfout` (`62.9 s`) are addressed too.

**Bottom line — achievable stacked speedups on Colab L4:**
- **Zero-code env/config tuning (today, exact/near-exact):** **~2.0×–3.2×** (`14–23 min`) via `GPUWM_FWD_SPEED=1`, `restart_interval_s=0` (or `14400`), `GPUWM_HISTORY_COMPRESSION=none`, `bldt=0.25–0.5`, and `dt=6/2 s` (or `8/2.67 s`, `time_step_sound=6`).
- **+ Small surgical Python/CUDA patches (no sync, fused `mp_zero_out`, skip redundant EOS & `_prepare_atmosphere`, `noah_ua_sfcdiags` fast-libm, Thompson FP32 math & dry-col skip):** **~4.5×–7×** (`6.5–10 min`).
- **+ Full-step + 3-substep `d02` CUDA Graph capture (including `on_force`):** **~8×–14×** (`3.3–5.8 min`) preserving Thompson `mp8` + `ysu_480` + `noah` fidelity!
- **+ Algorithmic step/scheme levers (`dt=9–10 s` / `time_step_sound=6`, `bldt=0.5`, and/or `mp_physics=6` WSM6 or day-1-only 333 m nest):** **~14×–24×** (`1.9–3.3 min`).

---

## 1. Built-in `GPUWM_FWD_SPEED=1` (`woof/core/regional_speed.py`) & Existing Fast Paths

Master switch `GPUWM_FWD_SPEED=1` (`core/regional_speed.py:45-103`) is **OFF by default** and refused with `ValueError` under `GPUWM_NUMERICS=strict` or `GPUWM_WRF_EXACT=1` (`L91-99`). It enables 6 sub-switches (`L47-61`):

| Sub-switch | Location | Active for Physics B (`sf_nest_b.toml`)? | What it actually does / caveats |
|---|---|---|---|
| `WOOF_REGIONAL_FAST_LIBM` | `regional_speed.py:163-268`, `core/kernels/__init__.py:607-720,846-851` | **Partial (YES for YSU/sfclay/Noah/acoustic; NO for Thompson & 3 others)** | Appends `#define gfk_exp expf`, `gfk_log logf`, `gfk_pow powf`, `gfk_log10 log10f`, `gfk_cbrt cbrtf`, `glibc_exp exp`, `glibc_sinf sinf`, etc. after header inclusion; rewrites 2 Rayleigh `sinf` → `__sinf` in `acoustic.cu`. |
| `WOOF_REGIONAL_DYCORE_FAST` → `WOOF_STAGE_FACE_FLUX` | `regional_speed.py:145-147`, `core/dycore.py:395-463` | **YES** | Fuses `stage_face_masses` + `_couple_momentum_kernel` into `_couple_momentum_faces_kernel` (saves 2 launches + 2 face-mass 2-D writes per RK stage = 6 launches/step). |
| `WOOF_REGIONAL_DYCORE_FAST` → `WOOF_ACOUSTIC_GRAPH` | `regional_speed.py:150-152`, `core/dycore.py:3895-3973,5136-5276` | **YES** | Captures each RK stage's `nsub` (`1, 2, 4`) acoustic substeps into a per-`(state, stage)` CUDA Graph after 1 warmup run. Works with `specified=True`/`nested=True` (`not (cfg.open_x or cfg.open_y)`). `upper_wind_limiter` preserves `graph_operands` (`core/acoustic.py:779-780`). |
| `WOOF_REGIONAL_DYCORE_FAST` → cached unit `msf` in `launch_diff6` | `core/dycore.py:3418-3428` | **NO-OP on Santa Fe** | Only triggers when `msfu/msfv/msft is None`. Santa Fe uses `map_proj = 1` (Lambert), so all 3 map factors are non-None. |
| `WOOF_REGIONAL_PHY_PREP_REUSE` | `regional_speed.py:114-115`, `core/physics.py:2228-2270` | **Partial** | Fuses `u,v` destaggering (4 ops → 1 kernel) and `z_interface,dz` (3 ops → 1 kernel), and reuses `state.scratch("physics_prep_layer")` for `layer`. **Still runs 11+ `cp.empty` allocations per step** (`u, v, z_interface, dz, temperature, rho, p_interface, pressure, theta, mu, exner`). |
| `WOOF_REGIONAL_YSU_REUSE` | `regional_speed.py:118-119`, `core/physics.py:5761-5772`, `core/ysu.py:105-115,367-371` | **YES at `bldt=0.0`; BROKEN (turns OFF) when `bldt > 0`!** | Reuses `state.scratch("ysu_out_*")` (8 3-D + 7 2-D arrays) and thread/stream-cached `ws`. **Trap:** gated on `not physics_retains_ysu_output(cfg)` (`core/physics_inventory.py:184-196`), which returns `True` whenever `cfg.bl_pbl_physics == 1 and cfg.bldt > 0.0`! |
| `WOOF_REGIONAL_RUC_DEVICE_EXNER` | `regional_speed.py:122-123` | **N/A** (Noah, not RUC) | Would help if switching to `sf_surface_physics = 3` (RUC). |
| `WOOF_REGIONAL_MYNN_SCRATCH` | `regional_speed.py:126-127`, `core/mynn_pbl_runtime.py:343` | **N/A** (YSU, not MYNN) | Would help if switching to MYNN PBL. |

*(Note: `GPUWM_SMAG_W_STRESS_CACHE` is deliberately left OFF by `WOOF_REGIONAL_DYCORE_FAST` due to real-case W-tendency word divergence, `regional_speed.py:24-25`.)*

### Module-by-Module `FAST_LIBM_MODULES` Coverage

| Scheme / Module | Kernel unit(s) | In `FAST_LIBM_MODULES` (`regional_speed.py:163-215`)? | Software glibc shims replaced? | Important finding |
|---|---|---|---|---|
| **YSU PBL (`bl_pbl_physics=1`)** | `ysu_480.cu` (default, `config.py:1541`, `ysu_generations.py:5`), `ysu_default.cu` (`wrf_461`) | **YES** (`"ysu"`, `"ysu_480"`) | 24 `gfk_*` (`ysu_480.cu`) / 29 `gfk_*` (`ysu_default.cu`) | Still retains 80 `__f*_rn` intrinsics (`ysu_480.cu`) + 103 in `ysu_480_topo.cuh`. |
| **MM5 sfclay (`sf_sfclay_physics=91`)** | `sfclay.cu` + `sfclay_classic.cuh` | **YES** (`"sfclay"`, `"sfclay_dx2d"`, `"sfclay_tofd"`) | 3 + 30 = **33 `gfk_*`** | Retains 25 + 370 = **395 `__f*_rn`** intrinsics. |
| **Noah LSM (`sf_surface_physics=2`)** | `noah.cu` | **YES** (`"noah"`) | **50 `gfk_*`** | Comment at `core/kernels/__init__.py:148` falsely claims *"The ordinary land column calls none of them."* Actually `noah_tdfcnd` (7), `noah_frh2o` (5), `noah_wdfcnd` (4), `noah_canres` (3), `noah_snfrac` (2), `noah_alcalc` (2), `noah_srt` (2) all call `gfk_*` on every land column! Also **752 `__f*_rn`**! |
| **Noah 2 m sfcdiags** | `noah_ua_sfcdiags.cu` (`core/noah_sfcdiags.py`) | **NO (OMITTED BUG!)** | **1 `gfk_pow` (`L9`)** missed! | Called every Noah step (`physics.py:7925 → 5741`) on all 22,356 columns. Trivial 1-line fix: add `"noah_ua_sfcdiags"` to `FAST_LIBM_MODULES`. |
| **RTE+RRTMGP (`ra=4`)** | `rrtmgp_gas_default.cu`, `rrtmgp_rte_default.cu`, `rrtmgp_cloud.cu` | NO (uses CUDA FP32 math in default mode, `kernels/__init__.py:651-652`) | 0 `gfk_*` in default mode | Only 1.3% of wall time (`36.4 s` spikes total). |
| **Acoustic (`acoustic.cu`)** | `acoustic.cu` | **YES** (`FAST_LIBM_DYCORE_MODULES`) | 2 Rayleigh `sinf` → `__sinf` (`L1469, L1785`) | Misses a 3rd `sinf(__fdiv_rn(...))` at `acoustic.cu:1977`. |
| **Upper wind limiter** | `upper_wind_limiter.cu` (`noaa_wrf39`) | **NO** | 1 `gfk_pow` (`L29`) | Early-outs at `u²+v² ≤ 12,100` (`110 m/s`, `L17-18`), so `gfk_pow` is dead on Santa Fe, though the kernel still launches 7×/step and disables `joined_column` (`acoustic.py:704`). |
| **2-D Smagorinsky (`km_opt=4`)** | `smag2d.cu` | **NO** | 18 `gfk_*` (`L2145-2965`) | For `km_opt=4`, those 18 `gfk_*` live in `km_opt=2/3` (TKE / 3-D Smag) kernels. **Matters immediately if adopting gray-zone LES `km_opt=3` on `d02`!** |
| **6th-order diff / advection / nest** | `diff6.cu`, `diff6_seam.cu`, `advection.cu`, `pd_advection.cu`, `nest.cu` | N/A (`0 gfk_*`) | 0 | `nest.cu:176,236` have 1 FP64 `rdt = 1.0/(double)cdt` per strip point; `advection.cu:112,141` use `double` only inside WENO weights (not active at default `momentum_adv_opt=1`). |
| **NWP hail diag (`nwp_diagnostics=1`)** | `nwp_hail.cu` | **NO** | 0 `gfk_*` in default mode (`kernels/__init__.py:646-647`), **37 `double`** | Uses native FP64 `pow`/`exp` in a hail-bin loop (`nwp_hail.cu:83-125`) every step. |
| **MYJ PBL / sfclay** | `myjpbl.cu`, `myjsfc.cu` | **YES** (`"myjpbl"`, `"myjsfc"`) | 5 + 20 = 25 `gfk_*` | Fully covered (`gfk_exp_fma → expf` too, `regional_speed.py:242-243`). |
| **Shin-Hong PBL** | `shinhong.cu`, `shinhong_480.cu` | **YES** (`"shinhong"`, `"shinhong_480"`) | 23 / 26 `gfk_*` | Fully covered. |
| **WSM6 / Kessler (comparison)** | `wsm6.cu` / `kessler.cu` | **YES** (`"wsm6"`) / **NO** (`"kessler"`) | 30 `gfk_*` + 15 `glibc_*` in `wsm6` (still 109 `double` in refl/tables); 7 `gfk_*` missed in `kessler` | Adding `"kessler"` is 1 line if ever benchmarked. |
| **Thompson `mp8`** | `thompson.cu` (default), `thompson_column.cu` (`wrf_44`), `thompson_classic.cu` (`WRF_EXACT`) | **NO (NONE of the 3!)** | See deep dive below | **Largest physics gap in `GPUWM_FWD_SPEED=1`.** |

### Deep Dive: Thompson (`mp_physics = 8`) Microphysics

There are **three** classic Thompson backends in WOOF 1.2.2 (`thompson_generations.py:16-19`, `core/microphysics.py:646-676, 945-970`):
1. **Production default (`thompson_version = "wrf_461"`, `core/microphysics.py:654-941` → `core/thompson.py` → `core/kernels/thompson.cu`):**
   - `9,672` lines, `104` `__global__` entry points, compiled with `("-std=c++17",)` (FTZ=true appended by CuPy `RawModule`, FMA allowed in fast mode, NO `glibc_flt32.cuh` — hence `gfk=0, glibc=0`).
   - **Massive native FP64 hotspot (1/64 rate on L4 `sm_89`!):** `1,303` occurrences of `double`, `659` unsuffixed double literals, **`275` FP64 math calls** (`22 exp`, `62 pow`, `33 log`, `1 log10`, plus `fabs/fmin/fmax/round`), e.g.:
     - Integer powers computed with FP64 `pow()` (`thompson.cu:537,636,728,896,906,911,1010,1484,1485,2753,2757,4164,4341,4465`): e.g. `pow(lambda, 3.0)`, `pow(lambda, 4.0)`, `pow(lambda + 195.0, -5.0)`, `pow(inverse_lambda, 2.0)`!
     - Compile-time bin constants recomputed per cell with FP64 `log()`/`exp()` (`thompson.cu:3460-3461, 3579-3580, 3847, 3885-3891, 4860-4870`): e.g. `log(dr_last / dr_first)`, `exp(0.5 / 100.0 * log_ratio)`, `exp(99.5 / 100.0 * log_ratio)`.
     - **388 MB of Fortran-ordered `float64` lookup tables** (`qr_acr_qgV3.dat` 90.0 MB, `qr_acr_qsV2.dat` 43.8 MB, `freezeH2O.dat` 254.9 MB; `core/thompson_column.py:13-17`, `core/thompson_runtime.py:202,225`) double L2/DRAM cache pressure during random 4-D index gathers in cloudy cells.
   - **19 separate kernel launches + 2 ring copies + 40 `mp_zero_out` launches = 61 launches/step** (streaming `1.1M` cells to/from DRAM repeatedly via 10 transient 3-D scratch buffers: `mp_th`, `mp_pii`, `mp_thompson_temperature`, `mp_dz8w`, `frozen_reference_density`, `frozen_reference_temperature`, `rain_reference_density`, `snow_melt_marker`, `graupel_melt_marker`, `snow_velocity_boost`, `graupel_number_shadow` — **48 MB** working set exceeding L4's 48 MB L2 once state arrays are included!).
   - **Exner computed via 2 unfused CuPy ops (`core/microphysics.py:746`):** `pii[...] = cp.power(state.p / DTYPE(c.P0), DTYPE(c.RCP))` — allocates a 4.4 MB temp every step (comment cites 1 ULP diff on 9% of cells when fused into `thompson_adapter_prepare`).
   - **Cold network missing dry-column early-out before saturation polynomials (`thompson.cu:7257-7296`):** `thompson_adapter_entry` (`microphysics.py:800`) *already computes* the exact column `micro_columns` dry-exit mask, yet `thompson_frozen_vapor_cloud_network` (`L7206`) does **not** check `micro_columns`! On every cold cell (`T < 273.15 K`, >80% of Santa Fe winter cells), it computes full 8th-order Horner polynomials `thompson_rsif` (`L61`) and `thompson_rslf` (`L43`) and reads `qi, qs, qg, qr, qc` before returning at `L7296`. (By contrast, `thompson_effective_radius` at `L390` does have an exact zero-condensate shortcut, though it still reads `qc, qi, qs` and writes `effc, effi, effs` every step even though radiation only reads them once every `radt = 12 min = 432 d02 steps`!)
   - **Suboptimal block width on `sm_89` (`core/thompson.py:25-32`):** `_warm_network_threads` returns `256` only for `major in (9, 10)` and **`64` for Ada `sm_89` (`major == 8`)**! Cold network has `__launch_bounds__(256, 2)` (`thompson.cu:7202`, gated by `#ifdef`). Fallout kernels *already* use 2-D level-parallel `(8, 64)` blocks (`columns_per_block=8`, `32` for graupel) for `nz ≤ 64` (`core/thompson.py:41-55`).
   - **Heavy Python wrapper overhead:** Every single `launch_*` in `core/thompson.py` calls `_validate_fields` (`L87-100`) and `_arrays_overlap` (`L59-84`, inspecting `__cuda_array_interface__` on pairs of 10+ arrays) on every step!
2. **Generated column backend (`thompson_version = "wrf_44"`, `core/thompson_column.py` → `thompson_column.cu` + `thompson_column_generated.cuh`):**
   - Only **1 main column launch** (`(32,)` threads/block, `core/thompson_column.py:136`), `KMAX=64` tier, compiled with `--ftz=false` (`kernels/__init__.py:989`).
   - **Not faster as-is:** Pulls in `glibc_flt32.cuh`, `glibc_flt64.cuh`, AND `thompson_aerosol_libm.cuh` (`kernels/__init__.py:110-112`), is **not** in `FAST_LIBM_MODULES`, requires downloading separate 389 MB `wrf_44` tables (`thompson_column.py:13-17`), and has **219 `double` + 26 FP64 math calls** in `thompson_column_generated.cuh` plus 10 unfused CuPy ops in `apply_generated` (`L103-155`). *However*, if someone added `thompson_column` to `FAST_LIBM_MODULES` and converted its FP64 math to FP32, a **single-launch column kernel** skips almost all DRAM round-trips! (Caution: watch register spilling / local-memory frame size at `KMAX=64`.)
3. **Strict backend (`GPUWM_WRF_EXACT=1`, `core/thompson_classic.py` → `thompson_classic.cu`):**
   - 4 main launches (`tc_entry`, `tc_sources`, `tc_column`, `tc_finish`) + `tc_effective_radius` + `thompson_negative_vapour_fill`, **but** allocates **40 stacked 3-D scratch planes** (`NTEN=11, NWORK=18, NCOLPLANES=11`, ~176 MB/domain!) and uses `545 double`, `84 gfk_*`, `70 glibc_*` (`core/thompson_classic.py:39-41`). Not a fast path unless heavily rewritten.

---

## 2. Exact Per-Step Kernel Launch, Allocation, and Sync Audit

Trace starts from `prepared_domain_tree_forecast.py:4776` → `core/model.py:1863` (`execute_experiment`) → `on_step` (`L2329`) → `core/dycore.py:4815` (`step`) → `_step_epilogue` (`L5423`). Below is **ONE non-radiation, non-history step** (`dt = 1.667 s` on `d02`, `dt = 5 s` on `d01`, `8` moist species `qv, qc, qr, qi, qs, qg, ni, nr`, `bldt = 0.0`, `time_step_sound = 4` → RK3 acoustic substeps `(1, 2, 4) = 7`, `km_opt = 4`, `diff_6th_opt = 2`, `nwp_diagnostics = 1`, `mp_zero_out = 2`, `mp_zero_out_all = 1`).

### 2A. EVERY Host↔Device Sync, Readback, and Guard in the Hot Loop

| # | File & Line | Operation | Runs in `sf_nest_b`? | Sync / Cost |
|---|---|---|---|---|
| **S1** | [`core/model.py:2399`](file:///tmp/claude-1001/-home-christopherren/5e487f96-4338-47a8-b64c-09be8273faa5/scratchpad/woofcpu/lib/python3.13/site-packages/woof/core/model.py#L2396-L2399) → `health_ledger.py:231,235` | `step_ledger.drain()` → `event.synchronize()` + `cp.asnumpy(self._slots)` | **YES — EVERY STEP (43,200×!)** | **CRITICAL BUG.** Full GPU pipeline drain right after `step()`! `ysu` and `microphysics` always populate `_describe`, so `drain()` *never* early-returns. Completely destroys CPU/GPU overlap across steps. |
| **S2** | `core/model.py:2474` → `health_ledger.py:142-151` | `step_ledger.poll()` → `cp.cuda.alloc_pinned_memory(256)` + async D2H + `Event.record()` + `fill(0)` | **YES — EVERY STEP (43,200×!)** | Async itself, **but** allocates fresh pinned host memory every step, and S1 synchronously waits on its event at the *very next* step! |
| **S3** | `core/model.py:2448` → `core/streaming.py:9304-9321` | `defer_step_health` → `stability_device_record` (`health_partial` + `health_final`) + 6 CuPy ops + `bitwise_or` | **YES — EVERY STEP (43,200×!)** | Device-only (no sync), but reads `u, w, thp, php, phb` (~22 MB) + launches **9 kernels** every single step! |
| **S4** | `core/physics.py:5810` → `core/ysu.py:422-466` | `validate_ysu_outputs` → `status.fill(0)` + `ysu_validate_outputs` + `health_ledger.read_status` (`bitwise_or`) | **YES — EVERY STEP** | Deferred (no immediate sync), reads 8 3-D + 5 2-D arrays (**35.6 MB**) every step, triggers S1! |
| **S5** | `core/physics.py:3096` | `_validate_native_microphysics` → `status.fill(0)` + validation kernel + `bitwise_or` | **YES — EVERY STEP** | Deferred (no immediate sync), checks 2-D surface arrays, triggers S1! |
| **S6** | `core/dycore.py:4467-4479` (`take_wrf_cfl`) | `cp.asnumpy(device_buf[slot])` | Only under `--clock adaptive` | **1 blocking sync per domain per root period** (`10,800 × 2` if adaptive; 0 on fixed clock). |
| **S7** | `core/physics.py:4465` | `bool(cp.any(ice_component))` | **NO** for Noah (`ice_params is None`); **YES** for RUC (`sf_surface_physics=3`) | Safe on Physics B. |
| **S8** | `core/model.py:2491` | `_trim_default_pool()` (`free_all_blocks`) | **NO on Linux** (`_POOL_TRIM_DEFAULTS` is `win32` only, `model.py:1571-1576`) | Safe on Linux/Colab. |
| **S9** | `progress_log.py:1246,1252` | `self._stream.flush()` / `self._text.flush()` on every `Timing for main:` line | **YES — EVERY STEP (43,200×!)** | Host syscall/pipe flush per step (~20–100 µs/step on Colab redirected log; `1–4 s` total). |
| **S10** | `core/model.py:2612,2634,2873` | `drain_health()` at history / restart / end | 77 + 15 + 1 = 93× | Intentional, negligible — **this is where `drain()` belongs.** |

### 2B. Complete Phase-by-Phase CUDA Kernel Launch & Allocation Count (1 Step)

| Phase | File & Lines | `d02` Launches (Baseline) | `d01` Launches (Baseline) | `d02` w/ `FWD_SPEED=1` | Fresh `cp.empty` Temps (Baseline → `FWD_SPEED=1`) |
|---|---|---:|---:|---:|---|
| 1. Save time-`t` (`u,v,w,thp,php,mup` + 8 moist) | `dycore.py:4952, 94-159` (`rk_copy_words`) | 1 | 1 | 1 | 0 |
| 2. EOS #1 `update_diagnostics` *(redundant w/ prev epilogue #7!)* | `dycore.py:4975` → `diagnostics.py:89` | 1 | 1 | 1 | 0 |
| 3. `nwp_diagnostics.prepare` (`nwp_prepare_resident`) | `dycore.py:4979` → `nwp_diagnostics.py:73` | 1 | 1 | 1 | 0 |
| 4. `physics._prepare_atmosphere_fused` (`total_theta`, `total_mu`, `exner` `/, **`, `u,v` destagger 4 ops, `z_iface,dz` 3 ops, mass, column) | `physics.py:7621, 2190-2300` | 13 | 13 | **8** | **13 → 11** (`u,v,z,dz,T,rho,pi,p,th,mu,exner`) |
| 5. `p_hyd` copy + `pbl_history_rates` coupling (if any) + `rad` flux accum + `psfc` copy | `physics.py:7635, 7640, 7724, 7765` | 4–8 | 4–8 | 4–8 | 1–2 |
| 6. MM5 `sfclay` (opt 91, `sfclay_column`) | `physics.py:7776` → `sfclay.py:177` | 1 | 1 | 1 | 0 |
| 7. Noah LSM (`noah_column`) + `accumulate_surface_energy` + `noah_ua_sfcdiags` + `cap_land_q2` | `physics.py:7912, 7922, 7925, 7959` | 6 | 6 | 6 | 1–2 (2-D) |
| 8. YSU PBL (`ysu_480:ysu_column`, tiled on 58 SMs: `tile = 58×res×32`, est. **2–7 tiles**; plus `rthraten` add) | `physics.py:5773-5799` → `ysu.py:373-389` | 5* | 5* | 5* | **17 → 1** (`rthraten`; 16 saved at `bldt=0`!) |
| 9. `validate_ysu_outputs` (`fill`, kernel, `bitwise_or`) + 4 output copies (`pblh,kpbl,exch_h,exch_m`) | `physics.py:5810-5825` → `ysu.py:422-466` | 7 | 7 | 7 | 0 |
| 10. `_couple_pbl_slot` (`couple_ysu_tendencies` + `materialize`) + `_compose_tendencies` | `physics.py:5832, 5839, 8106` | ~10 | ~10 | ~10 | 2–3 |
| 11. EOS #2 `update_diagnostics` *(100% redundant — zero state change since #1!)* | `dycore.py:5087` | 1 | 1 | 1 | 0 |
| 12. `nwp_diagnostics.sample_helicity` (`uh_columns` + `uh_smooth_max`) | `dycore.py:5091` → `nwp_diagnostics.py:92` | 2 | 2 | 2 | 0 |
| 13. `prepare_fixed_tendencies`: zero 12 `smag_r*` + `mu_t` add | `dycore.py:2779-2789` | 13 | 13 | 13 | 1 (2-D `mu_t`) |
| 14. `km_opt=4` Smagorinsky (`wrf_smag_deform`, `km`, `km_bc` + 12 `wrf_smag_hd_*` + 12 zero memsets + 2 copies `diff6_x/y` → `smag_ru/v`) | `dycore.py:2418-2448` | 29 | 29 | 29 | 0 |
| 15. `diff_6th_opt=2` (12 fields `diff6` + 2 `diff6_seam_u/v`) + `_couple_dry_mixing_map_factor` (4 divs) | `dycore.py:2823-2847` | 18 | 18 | 18 | 0 |
| 16. **RK3 Stage loop × 3** (`istage = 0, 1, 2`): | `dycore.py:5139-5357` | | | | |
|   - 16a. `zero_tendencies` (`rk_zero_words`) × 3 | `dycore.py:5140` | 3 | 3 | 3 | 0 |
|   - 16b. EOS #3,#4,#5 `update_diagnostics` × 3 *(stage 0 is 100% redundant w/ #1 and #2!)* | `dycore.py:5142` | 3 | 3 | 3 | 0 |
|   - 16c. `stage_fluxes` (`total_mu` + `stage_face_masses` [2] + `couple_momentum` [2] + `omega_ref` [1]) × 3 | `dycore.py:5144, 449-481` | 18 | 18 | **12** | 3 (2-D `mu`) |
|   - 16d. `prepare_moist_cq` (`calc_cq`) × 3 | `dycore.py:5150` | 3 | 3 | 3 | 0 |
|   - 16e. `_add_slow_tendencies` (`theta_transport` + 4× `flux_div` + `slow_pgf` + `slow_buoyancy` + `slow_geopotential` + `coriolis_curvature` + `total_mu`) × 3 | `dycore.py:5159, 976-1042` | 30 | 30 | 30 | 3 (2-D `mu`) |
|   - 16f. `physics.add_to_slow` (`ru,rv,rth` × 3) + `add_held_heating` × 3 + `add_fixed_dry` (1 batched) × 3 + `w_damp` × 3 | `dycore.py:5192-5196` | 18 | 18 | 18 | 0 |
|   - 16g. Dry lateral BCs (`apply_state_lateral_boundaries`): `d02` nested (`5×[zero + 2×relax] + mu`) × 3 = **48**; `d01` spec (`4×[relax]` stage 0 + `4×add` + `mu`) ≈ **20** | `dycore.py:5198` → `lateral_bc.py:2996-3048` | **48** | **20** | 48 | 0 |
|   - 16h. `small_step_init` (`uv`+`col`) × 3 + `calc_coefs` × 3 + `mudf=0` (stage 0) + `zero_sumflux` × 3 | `dycore.py:5208-5264` | 13 | 13 | 13 | 0 |
|   - 16i. **Acoustic substeps** (`1+2+4 = 7` total): `acoustic_uv_substep` (emdiv joined) + `advance_mu_th_msf` + `advance_w_phi_msf` + `upper_wind_limiter` + `advance_frame_phi_w_ring` + `accumulate_sumflux` = **6 × 7 = 42** | `dycore.py:5277-5286` → `acoustic.py:721-751` | **42** | **42** | **3 graphs** (42 device nodes) | 0 |
|   - 16j. `refresh_saved_wind_fluxes` (`noaa_wrf39`) × 3 + `small_step_finish` (`uv`+`col`) × 3 + `finish_sumflux` × 3 | `dycore.py:5300-5317` | 15 | 15 | 15 | 0 |
|   - 16k. **Moist scalar advection stages 0 & 1** (`8` species × `2` stages = 16): `tend=0`, `flux_div_scalar`, `tend*=msft` (`d02` all 8; `d01` qv+recomp), `apply_scalar_lbc` (`d02` 8; `d01` 1+recomp), `_update_scalar_in_place` | `dycore.py:5328` → `moist.py:1116-1287` | **80** | **~58** | 80 | 0 |
|   - 16l. **Moist scalar PD advection stage 2** (`8` species): `chm0` (2 ops), per species: `tend=0` + `apply_scalar_lbc` (`d02`), `_pd_fold_sources`, `tend=0`, `launch_pd_fluxes` (3), `launch_pd_renorm_apply` (1), `_exclude_specified_ring_advection` (4 edge zeros!), `_update_scalar_in_place` (1) | `dycore.py:5328` → `moist.py:1074-1247` | **106** | **~92** | 106 | 2 (`chm0` 4.4 MB!) |
| 17. Epilogue: `apply_state_boundary_values` (`install_mu_boundary` + 13× `finalize_state_field` on `d02` / ~6–11 on `d01`) + `set_surface_w` + EOS #6 | `dycore.py:5434-5437` → `lateral_bc.py:3097-3122` | 16 | ~13 | 16 | 0 |
| 18. `update_up_heli_max` (`uh_smooth_max` / `uh_columns`) | `dycore.py:5442` | 2 | 2 | 2 | 0 |
| 19. **Microphysics (`mp_physics=8`):** `mp_ring_copy` (save) + `pii` (`/` + `power`) + 16 Thompson kernels + `thompson_negative_vapour_fill` + `mp_ring_copy` (restore) + **`microphysics_zero_out` (`8 × 5 = 40` ElementwiseKernels!)** | `dycore.py:5472` → `microphysics.py:746-935, 1867-1889, 2018-2034` | **61** | **61** | 61 | 1 (`p / P0` 4.4 MB!) |
| 20. `accept_microphysics` (3 validation ops + 4× `cp.maximum` + 4× `+=`) + EOS #7 `update_diagnostics` | `dycore.py:5476-5478` → `physics.py:3096-3191` | 12 | 12 | 12 | 4 (2-D `maximum`) |
| 21. `nwp_diagnostics.update` (`nwp_window_resident` + `nwp_hail`) | `dycore.py:5487` → `nwp_diagnostics.py:142-160` | 2 | 2 | 2 | 0 |
| 22. `defer_step_health` (`health_partial`, `health_final`, 6 CuPy ops, `bitwise_or`) + `poll()` (`fill(0)`) | `model.py:2448, 2474` → `streaming.py:9304-9321` | 10 | 10 | 10 | 6 scalar + **1 pinned host alloc** |
| **TOTAL host kernel launches / step** | | **~596** | **~529** | **~546** *(−39 acoustic, −6 face, −5 prep)* | **~48 → ~28 allocs/step** |

*(\*YSU tile count assumes `resident ≈ 4 blk/SM` → `4` tile launches + `1` `rthraten` add; on L4's 58 SMs `YSU_BLOCK=32`, `resident=1/2/4/8/16` yields `13/7/4/2/1` launches and `6.7/13.4/26.7/53.5/106.9 MB` workspace, `physics_inventory.py:990-1023`. Plus once per parent step = every 3 `d02` steps, `on_force(d02←d01)` adds ~42 launches for 14 fields `u,v,w,t,ph,mu,qv,qc,qr,qi,qs,qg,nr,ni`, `core/nest.py:945-1040`, `nest_fields.py:65-115`.)*

**WAIT — appreciate that exact count: ~596 CUDA kernel launches per `d02` step (~529 per `d01` step)!**
At `59.16 ms / 596 = 99 µs` average wall time per launch (Python dispatch + driver + GPU execution, zero overlap because of S1 `step_ledger.drain()`!), this single table explains:
1. Why **`d02` (`59.16 ms`) is `2.30 ms/step` slower than `d01` (`56.86 ms`)** despite having 6,272 fewer cells: `d02` issues **~67 extra kernel launches/step** plus **31 extra full-volume 4.4 MB memsets** (`15` `held[...] = 0` in `lateral_bc.py:3030` + `16` extra `tend[...] = 0` in `moist.py:1077,1207` = **136 MB/step**!) because `cfg.nested` re-evaluates dry and scalar LBCs on every stage instead of caching `held`!
2. Why `WOOF_ACOUSTIC_GRAPH=1` alone only removes **39 of 596 launches (6.5%)** — ~546 Python launches STILL execute every step! That is why **full-step / 3-substep CUDA Graph capture** is transformative.
3. Why the `40` `microphysics_zero_out` launches (`microphysics.py:2018-2034`) and `32` `_exclude_specified_ring_advection` slice zeros (`moist.py:631-634`, 4 per species × 8 species) alone account for **72 tiny CuPy launches per step (12% of the entire step!)**.

---

## 3. Full-Step CUDA Graph Capture Feasibility & Minimal Patch Architecture

### 3A. Existing CUDA Graph Patterns in WOOF 1.2.2

| Mechanism | File & Lines | Pattern | Relevant Lesson for Regional Santa Fe |
|---|---|---|---|
| `WOOF_ACOUSTIC_GRAPH=1` | `core/dycore.py:3895-3973` | Keys per-`(state, stage)` graph on `_graph_key(operands)` (pointers, shapes, strides, scalar exact bytes, `CUfunction` ptr). Warms up eager on 1st sight; captures on 2nd sight using `cp.cuda.Stream(non_blocking=True)`. Auto-yields if outer `stream.is_capturing()` (`L3945`). | **Plays cleanly inside an outer full-step graph!** Zero conflict. |
| `gfs_v17_fast_graph.py` | `core/gfs_v17_fast_graph.py:1-197, 420-435` | Packs all per-step scalars (`kdt, solhr, dt_phys, dt_dyn, rdt, ...`) + 19 dynamic pointers into one 280-byte `__align__(8)` device struct `GfsStepParamsF32`. Uses a pinned staging ring + 1 async H2D copy before `graph.launch(stream)`. | **Exact pattern to reuse for `d01` LBC `dtbc` and `nwp_window_resident` clock scalars!** |
| `hex/cuda_subcycle_graphs.py` | `hex/cuda_subcycle_graphs.py:1-90, 550, 771` | Captures dynamics subcycle with private pool; leaves boundary interpolation eager when `dtbc` changes (`L3-4`). Notes on huge 40,962-col global mesh replay gained ~1%, whereas small meshes (like 22k cols!) win big. | Confirms 22k-column grids (`1.1M` cells) are squarely in the **launch-bound CUDA-Graph sweet spot**. |
| `WOOF_NOAHMP_CUDA_GRAPH=1` | `core/noahmp_runtime.py:2629-2815` | Uses `streamCaptureModeThreadLocal` (`L2809`), requires `itimestep >= 2` and `health_ledger.active() is not None`. | Proves `streamCaptureModeThreadLocal` works safely with `HealthLedger.record()` (`bitwise_or`). |
| `woof/native_step/` *(experimental!)* | `native_step/README.md`, `__init__.py`, `recorder.c` | `LD_PRELOAD` CUDA driver launch recorder (`libawstep.so`). Intercepts `cuLaunchKernel`, copies raw param bytes via `cuKernelGetParamInfo`, allows `Plan.bind(op, arg, Frame, field)` for live scalar slots, `Plan.when()` predicates, and `Plan.zero_guard()` / `finite_guard()`. **Not wired to `dycore.step` yet** (`README.md:3-4`). | **Zero-kernel-change fallback** if an edge-case kernel resists CUDA Graph capture, though **true CUDA Graphs are faster** (1 GPU `cuGraphLaunch` ~5 µs vs 550 C-side `cuLaunchKernel` calls ~1.5 ms) and require no `LD_PRELOAD`! |

### 3B. Every Blocker Preventing Full-Step CUDA Graph Capture (and Exact Fix)

| # | Blocker | File & Line | Why capture fails / breaks correctness | Minimal fix |
|---|---|---|---|---|
| **B1** | Per-step `step_ledger.drain()` | `core/model.py:2399` | Blocking D2H `cp.asnumpy()` illegal during capture; destroys multi-step graph pipelining. | Move to `step_ledger.poll()` only (reuse 1 preallocated pinned 256-byte buffer instead of `alloc_pinned_memory` per step); `drain()` only at history/restart/end (`model.py:2612,2634,2873`). |
| **B2** | Transient `cp.empty` inside step | `physics.py:2238-2279` (11 arrays), `physics.py:5786` (`rthraten`), `physics.py:3179-3190` (`cp.maximum` × 4), `ysu.py:108-109` (`_borrow_ysu_workspace` allocates `cp.empty` under `is_capturing()`!), `moist.py:975` (`chm0`), `microphysics.py:746` (`p / P0`), `dycore.py:450,1331,2789` (`total_mu`), `streaming.py:9305` (6 scalar temps) | If CuPy pool misses, `cudaMalloc` fails capture; if pool hits, freed blocks get reused and overwritten by other streams/domains, silently corrupting graph replay pointers! | Route all ~20 intermediates to persistent `state.scratch(..., name)` slots (total cost: **~75 MB/domain**, trivial vs 17.86 GiB free VRAM!), and pre-borrow `ysu` workspace from a persistent `state.scratch` slot *before* checking `is_capturing()`. |
| **B3** | Lazy host-to-device table uploads on 1st step | `microphysics.py:254-257` (`_RING_TABLES`), `dycore.py:124` (`rk_bookkeeping`), `thompson_runtime.py` tables, `lateral_bc.py:1597-1600` (`fcx, gcx`) | First-call H2D `cp.asarray` aborts graph capture (`microphysics.py:254` even checks `is_capturing()` and silently falls back to slow slice copies!). | Run **1 full eager warmup step** (e.g. step 2 after step 1 radiation) before capturing on step 3. |
| **B4** | Per-step host scalar **`dtbc`** in LBC kernels | `ingest/lateral_bc.py:1701, 3099, 3125` (`lbc_state.cu`: `state_specified_relaxation`, `install_mu_boundary`, `finalize_state_field`) | **On `d01`**, `dtbc` advances `0, 5, 10, ..., 3595 s` inside each 1-hour HRRR forcing interval (720 distinct values!), so baking `dtbc` as a by-value kernel arg breaks replay. **On `d02` (huge discovery!):** after `on_force(d02←d01)` resets `dtbc = 0`, the 3 `d02` substeps ALWAYS take the exact **3 constant values** `dtbc = (0, dt_2, 2·dt_2)` and `dtbc_final = (dt_2, 2·dt_2, 3·dt_2)`! | **For `d02`:** capture all **3 substeps** (and even `on_force`!) into **ONE fixed-`dtbc` mega-graph — ZERO `lbc_state.cu` edits needed!** **For `d01`:** pass `const float* dtbc_ptr` (from a 32-byte `RegionalStepParams` device struct uploaded via 1 async `cudaMemcpyAsync` before `graph.launch()`), and invalidate/update the graph only once per forcing hour (15× total) when the HRRR interval table pointers swap! |
| **B5** | Per-step host scalars in `nwp_window_resident` | `core/nwp_diagnostics.py:148` (`elapsed_seconds/60`, `step`) | Resets window max on first step after each history frame based on `step` and `elapsed_seconds/60`. | Either pass `const int* step_ptr, const float* elapsed_min_ptr` via `RegionalStepParams`, OR run `nwp_diagnostics.update` eagerly (only 2 launches!) right outside the graph, OR set `nwp_diagnostics = 0`. |
| **B6** | `NestCoupler.force` dict/metadata mutation | `core/nest.py:996, 1036-1040` | `attach_nest_boundaries` rebinds `node.state.lateral_boundaries` wrapper object, though `self._rolling_out(kind)` reuses backing device strips! | Assert backing `.data.ptr` stability for all 14 rolling strips; update host clock/metadata (`node.clock.mark_force()`) after `mega_graph.launch()`. |
| **B7** | Python-side host bookkeeping (`elapsed_seconds`, `call_counts`, `microphysics_updates`, `carriers`) | `dycore.py:5420`, `physics.py:7777,7940,7986,3191`, `model.py:2406` | Skipped when Python doesn't run the step body. | Replay a 10-line host-side metadata tick alongside `graph.launch()` (increment `elapsed_seconds`, `call_counts`, `microphysics_updates`, `clock.advance()`). |
| **B8** | Adaptive `dt` changing every step | `core/adaptive_clock.py` | Each unique `dt` bakes new `dt`, `dtau`, `coef`, and possibly `time_step_sound` (`4` vs `6`). | **Fixed-`dt` bucketed graph cache:** quantize adaptive `dt` to coarse buckets (e.g., `0.5 s` on `d01` → only 6–8 buckets in `5..8 s`!) or pass `(dt, dtau, rdt, diff6_coef)` via `RegionalStepParams` keyed only by `time_step_sound ∈ {4, 6}`. |
| **B9** | Radiation & history steps | `physics.py:7682` (`radt=12 min` = 75 steps/domain), `refl_10cm_due` (16 `d01` + 61 `d02` steps) | Only 1.3% of wall time; different topology (`_run_radiation`, `refl_10cm`). | **Do NOT capture radiation or history steps!** Fall back to eager `step()` on those ~1.3% of steps (invalidating nothing; graph stays cached!). |

### 3C. Recommended Minimal Patch Architecture: Two Graphs Per Forecast

```
For each parent period (10,800 periods at dt=5s, or 5,400 at dt=10s):
  1. d01 step:
     - If radiation_due or history_due or step <= 2 or bdy_interval_changed:
         run eager step(d01)  [warm up & re-capture on step after interval change]
     - Else:
         async H2D 32 B -> d01_params_dev (dtbc_rk, dtbc_final, elapsed_min, nwp_step)
         d01_graph[pbl_due].launch(stream)    # 1 launch replaces ~529 launches!
         tick_host_metadata(d01)
  2. d02 3-substep mega-graph (includes on_force(d02 <- d01)!):
     - If ANY of the 3 substeps has radiation_due or history_due or period <= 2:
         run eager on_force(d02) + 3x eager step(d02)
     - Else:
         d02_mega_graph[pbl_mask_3bit].launch(stream)  # 1 launch replaces ~1,830 launches!
         tick_host_metadata(d02, n=3)
  3. Health check:
     - Poll 1 reusable pinned 256 B buffer every K=32 parent periods (zero wait!).
     - Blocking drain_health() ONLY before wrfout, restart, and final exit.
```

- **Note on `pbl_mask_3bit`:** When `bldt = 0.0`, only **1** `d02_mega_graph` exists (`mask = 0b111`). When `bldt = 0.25 min` (`15 s` = `9 d02 steps`), only **2** mega-graphs exist (`0b000` for 2/3 of parent steps, and `0b001` when `stepbl` hits every 3rd parent step!). Each graph instance uses ~5–15 MB driver metadata — negligible in 17.86 GiB free VRAM.
- **Expected dispatch reduction:** **`(529 + 42 + 3 × 596) = 2,359` Python/CuPy launches per parent period → `2` `cuGraphLaunch` calls (`1,180×` fewer host launches!)**.

---

## 4. C/CUDA Kernel Fusion, Compiler Options & FP64 Elimination Hotspots

### 4A. Compiler Options Audit (`woof/numerics.py` & `core/kernels/__init__.py`)

- **Default mode (`GPUWM_NUMERICS=fast`, `numerics.py:40,116-117`):**
  - **Strips `--fmad=false`** from all forecast kernels at the NVRTC compile boundary (except `GPUWM_PREPARATION_IDENTITY`, `GPUWM_MSKF_OPERATION_ORDER`, `GPUWM_AD_NO_CONTRACTION`).
  - **Preserves `--ftz=false`** for `_NO_FTZ_MODULES` (`kernels/__init__.py:988-990`) compiled via direct NVRTC (bypassing CuPy `RawModule`'s appended `-ftz=true`). In Physics B, that includes **`sfclay`**, **`ysu_480`**, **`nwp_windows`** (`_PORT_IEEE_DIVISION_MODULES`, `L1019`), **`noah_ua_sfcdiags`** (`L1512`), and **`thompson_column`** (`wrf_44`).
  - **`--use_fast_math` is NEVER passed** (`numerics.py:10-11`). Do **not** add it globally: subnormal flushing breaks land snow/drainage (`numerics.py:9`), and fast rcp/div degrades hydrostatic pressure perturbation cancellation. Selective `--prec-div=false --prec-sqrt=false` (already used by WOOF itself for `eeps` PBL at `kernels/__init__.py:1032`!) is safe to test on `ysu_480`, `sfclay`, `noah`, and `thompson`.
  - **`--maxrregcount`** is only used on `keps` (`--maxrregcount=112`, `kernels/__init__.py:1038,1305`). Profiling `thompson.cu`'s `thompson_frozen_vapor_cloud_network` and `ysu_480.cu:ysu_column` with `--maxrregcount=96` or `128` on L4 (`65,536` regs/SM) can raise occupancy from 1–2 to 4–6 warps/SM (check `local_size_bytes` via `kernel.attributes` so spilling stays low).
  - **Hidden FMA blocker — explicit `__fadd_rn` / `__fsub_rn` / `__fmul_rn` / `__fdiv_rn`:** Even though `numerics.py` strips `--fmad=false`, kernels with hardcoded `__f*_rn` **cannot contract FMAs or fold constant divisions**! Look at the precedent already inside WOOF (`kernels/__init__.py:583-584, 740-742` for `flg` and `kfcup`): aliasing `#define __fadd_rn(a,b) ((a)+(b))` (etc.) in fast mode unlocks FMA contraction across **752** calls in `noah.cu`, **395** in `sfclay`, **250** in `smag2d.cu`, **140** in `uh_diag.cu`, **105** in `thompson.cu`, and **80** in `ysu_480.cu`!

### 4B. Full Static FP64 / Libm / Intrinsics Census of Physics B Kernels

*(Comments stripped; `dbl` = `double` keyword, `dlit` = unsuffixed float literal e.g. `0.5`, `dmath` = FP64 math call `exp/pow/log/log10/sqrt/sin/cos/fabs/fmin/fmax/round(...)`, `fmath` = FP32 `*f(...)`, `f_rn`/`d_rn` = explicit `__f*_rn`/`__d*_rn`.)*

| File (`woof/core/kernels/`) | Lines | `dbl` | `dlit` | `gfk_*` | `glibc_*` | `dmath` | `fmath` | `f_rn` | Status under `GPUWM_FWD_SPEED=1` |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| **`thompson.cu`** *(mp=8 default)* | 9,672 | **1,303** | **659** | 0 | 0 | **275** | 830 | 105 | **UNTOUCHED — #1 FP64 hotspot!** |
| `thompson_classic.cu` *(strict only)* | 2,636 | 545 | 207 | 84 | 70 | 74 | 131 | 3 | Strict-only |
| `thompson_column_generated.cuh` *(wrf_44)* | 4,293 | 219 | 21 | 0 | 0 | 26 | 0 | 0 | Untouched (unused on `wrf_461`) |
| `refl.cu` *(history frames only)* | 686 | 192 | 209 | 0 | 0 | 69 | 11 | 1 | History-only (`77×/run`, low impact) |
| **`noah.cu`** | 3,414 | 5 | 7 | **50** | 0 | 1 | 47 | **752** | `gfk_*` fixed; `752 f_rn` remain |
| **`sfclay_classic.cuh`** *(opt 91)* | 539 | 4 | 4 | **30** | 0 | 4 | 1 | **370** | `gfk_*` fixed; `370 f_rn` remain |
| `sfclay.cu` | 790 | 5 | 2 | **3** | 0 | 2 | 69 | 25 | `gfk_*` fixed |
| **`noah_ua_sfcdiags.cu`** | ~20 | 0 | 0 | **1** | 0 | 0 | 0 | 2 | **UNTOUCHED BUG (`gfk_pow` @ L9)!** |
| **`ysu_480.cu`** *(default YSU)* | 1,232 | 2 | 8 | **24** | 0 | 0 | 11 | **80** | `gfk_*` fixed; `80 f_rn` remain |
| **`nwp_hail.cu`** *(every step!)* | 132 | **37** | **22** | 0 | 0 | 0* | 12 | 2 | **UNTOUCHED (`nh_pow64`/`nh_exp64`)!** |
| `nest.cu` *(on `on_force`)* | 644 | 34 | — | 0 | 0 | 0 | — | — | Only 2 lines (`L176,236` `1.0/(double)cdt`) in forecast; rest in init `nest_adjust_tempqv` |
| `smag2d.cu` *(km_opt=4)* | 2,984 | 0 | 0 | 18† | 0 | 0 | 73 | 250 | †`gfk_*` only in `km_opt=2/3` (`L2145-2965`) |
| `acoustic.cu` | 2,412 | 0 | 0 | 0 | 2‡ | 0 | 3 | 36 | 2 `sinf→__sinf` fixed; L1977 missed; ‡strict `#if` |
| `advection.cu` | 2,253 | 2§ | 4§ | 0 | 0 | 0 | 44 | 19 | §WENO-only (`L112,141`) |
| `pd_advection.cu` | 647 | 0 | 0 | 0 | 0 | 0 | 23 | 21 | Clean FP32 |
| `dycore.cu` | 1,994 | 0 | 0 | 0 | 0 | 0 | 2 | 4 | Clean FP32 |
| `diff6.cu` / `diff6_seam.cu` | 204 / 221 | 0 | 0 | 0 | 0 | 0 | 22 / 30 | 25 / 48 | Clean FP32 (but **46% dead threads!**) |
| `diagnostics.cu` | 262 | 0 | 0 | 2‡ | 0 | 0 | 0 | 36 | ‡`DIAGNOSTICS_ENABLED` only |
| `coriolis_map.cu` / `bandwidth_glue.cu` / `face_mass.cu` / `held_heating.cu` / `openbc.cu` / `surface_w.cu` / `health.cu` / `nwp_windows.cu` | 15–491 | 0 | 0 | 0 | 0 | 0 | 0–13 | 0–49 | Clean FP32 |
| `upper_wind_limiter.cu` | 38 | 0 | 0 | 1 | 0 | 0 | 2 | 19 | Early-out `≤ 110 m/s` (`L18`) |
| `rrtmgp_gas_default.cu` / `rte_default.cu` / `cloud.cu` | 688/1046/314 | 1/0/15 | 0/0/1 | 0 | 0 | 0 | 13/37/8 | 10/81/4 | 1.3% of runtime |
| *Ref: `glibc_flt32.cuh`* | 572 | **71** | 27 | 27 | 0 | 1 | 0 | 5 | Software FP64 core of `gfk_*`! |
| *Ref: `wsm6.cu` (mp=6)* | 1,463 | 109 | 75 | 30 | 15 | 8 | 42 | 28 | Covered by `FAST_LIBM_MODULES` |
| *Ref: `myjpbl.cu` / `myjsfc.cu`* | 580 / 566 | 0 / 0 | 0 / 0 | 5 / 20 | 0 | 0 | 24 / 60 | 0 / 4 | Covered by `FAST_LIBM_MODULES` |
| *Ref: `shinhong.cu` / `shinhong_480.cu`* | 1685 / 1093 | 5 / 1 | 1 / 1 | 23 / 26 | 0 | 1 / 1 | 25 / 14 | 89 / 24 | Covered by `FAST_LIBM_MODULES` |

### 4C. Top Small-Op / Kernel-Fusion & Memory-Traffic Wins

1. **Fuse `microphysics_zero_out` (`40 → 1` launch, `core/microphysics.py:2018-2034`):** Currently runs 4 edge-slice `floor_zero` + 1 interior `floor_zero`/`zero_below` per species × 8 species = **40 launches**! One raw CUDA kernel taking 8 pointers + `(sz, thresh, ny, nx, nz)` with a single `if (j==0 || j==ny-1 || i==0 || i==nx-1) x = fmaxf(x,0.f); else if (interior) x = (x < thr ? 0.f : x);` cuts 39 launches and writes back **only when `x` actually changed** (skipping ~99% of DRAM writes, saving **~35 MB/step**!).
2. **Eliminate 3 redundant `update_diagnostics` EOS calls per step (`7 → 4`, `core/dycore.py:4975, 5087, 5142`):**
   - Step `n-1` ends with `update_diagnostics` at `L5478`. On `d01` (and `d02` when `feedback=0`), *nothing* modifies `thp, php, mup, qv` before step `n`'s `L4975` (#1), `L5087` (#2), and `L5142` `istage==0` (#3)! Calling EOS **4 consecutive times** (`L5478`, `L4975`, `L5087`, `L5142[0]`) writes `p, al, alt` (13.2 MB) and reads ~35 MB = **~145 MB of identical wasted DRAM traffic/step**. Skip #1 (when `state._eos_fresh`), #2 (always after #1!), and #3 (`istage == 0` always!). **100% bit-identical!**
3. **Fix `diff6` & `smag2d` `_TPB = 128` 46% dead-thread geometry (`core/dycore.py:85, 1349, 3431`):**
   - `grid = ((nxs + 127) // 128, nys, nlev)` on `d02` (`nx=138`) spawns **2 blocks of 128 threads = 256 threads per row**, leaving **118 threads (46.1%) completely idle** (3 of 4 warps in `blockIdx.x==1` are dead)! On `d01` (`nx=146`), **43.0% wasted**. Switching to `(32, 4, 1)` 2-D tiles or 1-D flat `256`-thread grid across `nlev*nys*nxs` doubles active thread efficiency across `12 diff6 + 12 smag_hd = 24` full 3-D launches/step.
4. **Stop zeroing full 4.4 MB buffers on `d02` nested LBCs (`ingest/lateral_bc.py:3025-3043`, `core/moist.py:1076-1080, 1206-1210`):**
   - `lateral_bc.py:3030` executes `held[...] = 0` (**full 4.4 MB memset**) for 5 dry fields × 3 RK stages = **15 memsets (66 MB/step)** just so `state_specified_relaxation` can write the 5-cell ring (13% of columns) and immediately add `held` to `tendency`! Cache the 5 held dry relax rings once on `istage == 0` (just like `d01` does!) or fuse directly into `tendency` in 1 ring-only kernel: eliminates **15 full memsets + 15 launches/step**.
   - Similarly, on stage 3 PD (`moist.py:1077, 1207`), zeroing `tend` *twice* per species wastes **8 × 4.4 MB = 35 MB/step**; only the 5-cell perimeter needs clearing (or `_pd_fold_sources` reads a ring-only buffer).
5. **Convert `finalize_state_field` from full-volume to perimeter-only (`ingest/lateral_bc.py:3113-3129`):**
   - Unlike `state_specified_relaxation` (`nz * frame_count`, `L1671`), `finalize_state_field` launches over **`nz * ny * nx`** (`1.1M` threads) for all **13 fields** on `d02` even though it only modifies `spec_zone = 1` (**2.67%** of columns)! Changing the grid to `nz * frame_count` removes **97.3%** of launched threads on 13 kernels/step.
6. **Fuse `_exclude_specified_ring_advection` (`32 → 0` launches, `core/moist.py:601-635`):** 4 tiny slice zeros × 8 species inside stage 3 PD can be folded directly into `launch_pd_renorm_apply` (1 `if` guard on `i, j` inside `pd_advection.cu`) — removes 32 launches/step!
7. **Fuse `pii` & gate `thompson_effective_radius` to `radiation_due` (`core/microphysics.py:746, 924`):**
   - `thompson_effective_radius` (`thompson.cu:370`) reads `qc, qi, qs` (13.2 MB) and writes `effc, effi, effs` (13.2 MB) = **26.4 MB/step** on *every* 1.67 s step, even though **only RTE+RRTMGP reads `effc/effi/effs` once every 12 min (`432 d02 steps` / `144 d01 steps`)!** Gating it to `next_step_radiation_due` (and history steps if written) saves 99.7% of those calls (**100% forecast-identical!**).
   - Check `micro_columns[col] == 0` at entry to `thompson_frozen_vapor_cloud_network` (`thompson.cu:7257`) and `thompson_warm_frozen_source_network` (`L3723`) to skip dry columns immediately before `rsif`/`rslf` and multi-array reads (**100% exact** in non-saturated columns!).
   - Replace FP64 `pow(x, 3.0)` → `x*x*x`, `pow(x, 4.0)` → `(x*x)*(x*x)`, `pow(x, 2.0)` → `x*x`, `pow(x, -5.0)` → `1.f/(x*x*x*x*x)`, precompute constant `log(last/first)` / `exp(...)` bin bounds, and add a `WOOF_THOMPSON_FAST_FP32=1` rewrite converting remaining `double`/`exp`/`pow`/`log` → `float`/`expf`/`powf`/`logf` + FP32 lookup tables (`388 MB → 194 MB`). Also widen `_warm_network_threads` (`core/thompson.py:32`) from `64` to `256` on `sm_89` (`major >= 8`).
8. **Fold YSU's `exch_h`/`exch_m` direct write + skip `rthraten` add when radiation didn't update (`core/physics.py:5786, 5824-5825`):** Cache `self._rthraten_total = lw + sw` when `_run_radiation` runs (once every 12 min instead of every 1.67 s! Saves 431/432 3-D adds + 4.4 MB allocs), and write YSU's `exch_h`/`exch_m` directly into `f["exch_h"]`/`f["exch_m"]` (saves 17.6 MB D2D copies/step).
9. **Remove `PhysicsTendencies.add_to_slow` 3 separate CuPy `+=` ops (`physics.py:1598-1600`):** Batch with `add_fixed_dry_tendencies` (`prepare_add_arrays`, `dycore.py:3045`) and `add_held_heating` into **1 fused launch per RK stage** (saves 12 launches + ~79 MB DRAM/step).
10. **Batch `on_force(d02 ← d01)` (`83.96 s` untimed, `core/nest.py:987-1004`):** Currently calls `_coupled_parent_field` (coupling the **entire** `d01` domain, not just the `d02` footprint box `[51:97, 51:105]` = **11% of `d01`**!) for each of 14 fields (`u,v,w,t,ph,mu,qv,qc,qr,qi,qs,qg,nr,ni`). Restricting parent coupling to the `d02` boundary donor ring cuts `on_force` DRAM traffic by **~15×** (`84 s → ~6 s`!).

---

## 5. Algorithmic & Physics-Cadence Levers (EXACT vs APPROXIMATE vs TRADEOFF)

### 5A. Timestepping: `--clock adaptive` vs Larger Fixed `dt` & `time_step_sound`

- **Exact WRF adaptive defaults (`core/adaptive_clock.py:114-129`, `config.py:927-942`):**
  - `starting_time_step = NINT(4·dx_km)`, `max_time_step = NINT(8·dx_km)`, `min_time_step = NINT(3·dx_km)`:
    - `d01` (`1.0 km`): `start = 4 s`, `max = 8 s`, `min = 3 s` (`5 s` is inside `3..8 s`).
    - `d02` (`0.333 km`): `start = 1 s`, `max = 3 s`, `min = 1 s` (`1.667 s` is inside `1..3 s`).
  - `target_cfl = 1.2`, `max_step_increase_pct = 5`, `step_to_output_time = True`, `adaptation_domain = 1`.
  - **Why `--clock auto` fell back to fixed on Santa Fe (`domain_wizard.py:2748-2760`):** `terrain_clock.py:17` measured map covers `500 m..12 km`, so `333 m` lies outside the measured range. Explicit `use_adaptive_time_step = true` (or `--clock adaptive`) **is accepted**!
  - **Child decoupling (`adaptive_clock.py:251-295`):** `d02` **cannot** freely decouple — `nest_ticks_from_parent` forces `d02`'s step in integer hundredth-second ticks (`PRECISION_TICKS = 100`, `L111`) to *exactly divide* `parent_ticks` (taking the smallest divisor `≥ ceil(parent_ticks / own_ticks)`). Set `adaptive_nest_lattice = true` (`L578`) to avoid prime-factor blowup. Note `d02` **can** take ratio `2` instead of `3` when `d02` CFL permits (e.g. `d01 = 6 s`, `d02 = 3 s` → **33% fewer `d02` steps**!).
  - **Adaptive CFL sync (`core/dycore.py:4467-4479`, `model.py:2780`):** `take_wrf_cfl` does a blocking `cp.asnumpy(device_buf[slot])` once per domain per **root period** (2 syncs per `d01` step). Querying CFL every `K = 4..8` parent steps (keeping a slight safety margin `target_cfl = 1.0`) amortizes the sync AND reduces graph cache misses!
- **Acoustic substep count (`time_step_sound`) & larger fixed `dt` (`APPROXIMATE` — test stability!):**
  - Odd `time_step_sound` (like `3`) is **hard-refused** (`core/dycore.py:4911-4917`, `ValueError: time_step_sound must be even`).
  - `time_step_sound = 2` at `dt = 5 s` (`d01`) gives `dtau = 2.5 s` → 2-D acoustic Courant `Cr_ac = 340·2.5/990 = 0.859 > 0.707` (**UNSTABLE!**).
  - **Instead, increase `dt` with `time_step_sound = 4` or `6`!** Using WRF's dynamic formula `max(2·(int(300·dt/(dx/max_msft) - 0.01) + 1), 4)` (`adaptive_clock.py:149-150`) and Santa Fe's measured terrain slopes (`d01 = 0.37`, `d02 = 0.53`, crest wind `26 m/s`, `go_b.log:54-55` — comfortably inside `acoustic_adaptation.py`'s `epssm=0.5` bounds of **0.70 on 4 substeps** and **0.85 on 6 substeps**!):

  | `d01 dt` | `d02 dt` (ratio 3) | `time_step_sound` | Acoustic subs / RK3 step (`1+n/2+n`) | `Cr_ac` (`c_s=340, msft=1.01`) | Step count factor vs `5 s` | Est. net speedup (incl. extra acoustic subs) | Category |
  |---:|---:|---:|---:|---:|---:|---:|---|
  | `5.0 s` | `1.67 s` | `4` | 7 | 0.429 | 1.00× | 1.00× (baseline) | Baseline |
  | **`6.0 s`** | **`2.00 s`** | **`4`** | **7** | **0.515** | **1.20×** | **1.20×** | **APPROXIMATE (very safe)** |
  | `6.5 s` | `2.17 s` | `4` | 7 | 0.558 | 1.30× | 1.30× | APPROXIMATE (safe in quiescent flow) |
  | **`8.0 s`** | **`2.67 s`** | **`6`** | **10** | **0.458** | **1.60×** | **~1.48×** | **APPROXIMATE (best sweet spot — same `Cr_ac`!)** |
  | `9.0 s` | `3.00 s` | `6` | 10 | 0.515 | 1.80× | ~1.65× | APPROXIMATE (test on windy case; advective CFL = `26·9/1000=0.23`!) |
  | `10.0 s` | `3.33 s` | `6` | 10 | 0.572 | 2.00× | ~1.82× | TRADEOFF (needs severe-wind wave test; vertical CFL check!) |
  | `12.0 s` | `4.00 s` | `8` | 13 | 0.515 | 2.40× | ~2.05× | TRADEOFF (test vertical CFL over `3800 m` crest) |

  *(With `u_max = 26 m/s`, horizontal advective CFL even at `dt = 10 s / 1 km` is only `0.26` vs RK3-5th limit `~1.4`! Vertical CFL in deep convective updrafts or mountain waves over the Sangre de Cristo ridge sets the real ceiling.)*

### 5B. `bldt` (Surface + Noah + YSU PBL Call Interval) — **`APPROXIMATE`**

- `sf_nest_b.toml:62` has `bldt = 0.0` (minutes) → calls **`sfclay` + `noah` + `ysu_480` on EVERY single 1.67 s step** (`32,400×` on `d02`)!
- Verified in `core/physics.py:738-743, 810-817, 2904-2905, 7756-7990`: setting `bldt > 0` sets `stepbl = max(nint(bldt*60/dt), 1)` and `bldt_seconds = stepbl * dt`, gating **`sfclay` (opt 91), `noah` (opt 2), `noah_ua_sfcdiags`, `cap_land_q2`, AND `ysu_480` TOGETHER** on `itimestep == 1 or itimestep % stepbl == 0` (matching WRF!). Held PBL tendencies (`self.pbl_tendencies`) are reused across skipped steps and Noah integrates with `dt = bldt_seconds` using accumulated `rainbl`.
- **Recommended values:**
  - `bldt = 0.25` (15 s): `stepbl = 3` (`d01`), `9` (`d02`) — cuts surface/LSM/PBL calls by **89%** on `d02` (67% on `d01`); negligible forecast difference (HRRR itself runs PBL at 15–20 s steps!).
  - `bldt = 0.5` (30 s): `stepbl = 6` (`d01`), `18` (`d02`) — cuts calls by **94%** on `d02` (standard WRF sub-km compromise; verify nocturnal stable boundary layer / `T2` / `WSPD10` in pilot!).
- **TWO CODE TRAPS to fix when setting `bldt > 0`:**
  1. `core/physics.py:7621` calls `_prepare_atmosphere(state)` **unconditionally on every step** (even when neither radiation nor surface/PBL nor cumulus is due!) solely to copy `p_hyd` (`L7634-7635`). Gate `_prepare_atmosphere` on `(radiation_due or surface_pbl_due or cumulus_due or history_due)` to actually save its 8–13 launches + ~120 MB DRAM on skipped steps!
  2. `core/physics_inventory.py:184-196` (`physics_retains_ysu_output`) returns `True` whenever `bldt > 0`, which **silently disables `WOOF_REGIONAL_YSU_REUSE`** (`physics.py:5766`) and causes 16 fresh `cp.empty` allocations on every due step!

### 5C. Microphysics Subcycling / Call Interval / Dry-Column Early-Out

- `core/thompson_substep.py` is **inner subcycling** (`thompson_inner_seconds > 0`) for *long global steps* (`360–720 s`), **not** outer skipping (`L4-8`).
- **Dry-column early-out (`EXACT`):** Pass `micro_columns` (already computed by `thompson_adapter_entry`, `microphysics.py:800`) into `thompson_frozen_vapor_cloud_network` and `thompson_warm_frozen_source_network` to skip clear-sky columns immediately. Even better: on dry winter days, skip all 5 sedimentation launches when zero columns have condensate (or gate per-column on `micro_columns` inside each kernel without host sync).
- **Outer MP call interval (`APPROXIMATE`, requires ~15-line patch in `_step_epilogue`):** Calling Thompson on `d02` every `k = 3` steps (`dt_mp = 5.0 s`, matching `d01`!) with held `h_diabatic` cuts **67%** of `d02`'s Thompson cost (`61` launches/step → `20.3` avg; keeps precipitation and `T2` very close in stratiform/clear winter cases, slight phase/intensity shift in strong convection).

### 5D. Microphysics Scheme Swap (`TRADEOFF`)

| Scheme | `mp_physics` | Prognostic species | Main launches / call | `FAST_LIBM` covered? | Speedup mechanism vs Thompson `mp8` | Accuracy tradeoff |
|---|---:|---:|---:|---|---|---|
| **Thompson** | `8` | **8** (`qv,qc,qr,qi,qs,qg,ni,nr`) | **19** (+2 ring +40 zero) | **NO** (`1,303 double`) | Baseline (1.0×) | Best mixed-phase/winter precip & snow PSD (`ni, nr` 2-moment). |
| **WSM6** | `6` | **6** (`qv,qc,qr,qi,qs,qg`) | **1** column kernel (`wsm6.py:106`, +2 ring +30 zero) | **YES** (`30 gfk, 15 glibc`) | **~25% fewer scalar advection/diff6/smag2d/LBC/nest calls** (`6` vs `8` species) + 18 fewer MP launches + no 388 MB FP64 table gathers! Est. **~1.35×–1.65×** whole-step speedup. | Single-moment (no `ni, nr`); tends to overproduce graupel/high-reflectivity cores in convection & slightly lower supercooled liquid skill in winter storms. |
| **Kessler** | `1` | **3** (`qv,qc,qr`) | **1** warm-rain kernel | NO (`7 gfk_*` missed) | ~62% less scalar transport; fastest (~2×). | **Unacceptable for Santa Fe** (no ice/snow/graupel!). |

### 5E. Mixed Precision (`float16` / `bfloat16`) — **NOT VIABLE FOR PROGNOSTICS (`TRADEOFF / BROKEN`)**

- Grep across all of `woof/core/*.py` finds **0** occurrences of `float16`, `bfloat16`, `__half`, or `nv_bfloat16`.
- Physics/numerics disqualifiers:
  - **FP16** (max `65,504`, min normal `6.1e-5`, 10-bit mantissa): surface pressure `p ≈ 78,000–101,325 Pa` and `ph ≈ 196,000 m²/s²` **overflow to `Inf` instantly**; hydrometeors (`qc, qi ~ 1e-6..1e-12 kg/kg`) **underflow to `0.0`**.
  - **BF16** (7-bit mantissa, `~0.8%` relative error): at `p = 80,000 Pa` ULP is **`512 Pa`**, annihilating `1–50 Pa` acoustic pressure-gradient perturbations; at `θ = 300 K` ULP is **`2 K`**, destroying buoyancy!
- **Only safe precision reduction:** Convert Thompson's **FP64 → FP32** math & lookup tables (`388 MB → 194 MB`, **64×** arithmetic throughput boost on L4!).

### 5F. Two-Stage Early-Stop Nest (Day-1 333 m + Day-2 1 km) — **`TRADEOFF` (Major 48 h Win!)**

- **Current WOOF 1.2.2 limitation (verified!):**
  - `[[domain]]` supports delayed **`start_time`** (`experiment.py:466, 1038, 1714`), **NOT `end_time`** (only 1 comment mention of `end_time` at `experiment.py:4101`, 0 in `core/clock.py`!).
  - **`woof resume` / `woof branch` cannot drop `d02` from a nested checkpoint:** `RESTART_TOLERATED_*` (`core/model.py:330-370`) only permits changing `run_seconds`, `restart_interval_s`, and `history_*` — changing domain count fails the fingerprint, and `io/restart.py:8106` refuses missing domain members.
- **How to run Day-1 `d01+d02` + Day-2 `d01` cleanly (`feedback = 0`!):**
  - **Zero-code option today:** Since `feedback = 0`, `d01` is 100% mathematically independent of `d02`! For a 48 h forecast: run 0–24 h nested (`d01+d02`), OR extract `d01` from the 24 h `.npz` restart archive (`gpuwmrst_d01_*.npz`) into a standalone 1-domain config (no, fingerprint checks header; better: **add a 15-line `stop_time`/`end_time` key on `[[domain]]`** checked by `at_stop(kid)` in `core/clock.py:1000-1019`!).
  - **Wall-time savings for a 48 h forecast:** Stopping `d02` after 24 h cuts **75% of day-2 compute** → **1.60× overall speedup** on 48 h cycles (exact for `d01` and for hours 0–24 of `d02`!).

### 5G. `WOOF_HEX-A` (`woof hex`) — 3-Line Assessment

`woof/hex` is a GPU CUDA port of **MPAS-Atmosphere v8.4.2** (unstructured hexagonal/Voronoi variable-resolution mesh, `hex/__init__.py:1-9`), **not** a WRF-ARW drop-in. It lacks package-wide numerical-equivalence / production WRF parity (`hex/__init__.py:6-7`) and uses completely different mesh generation, static inputs, dynamics, and `mpasphys` wrappers (`hex/mpasphys/`). Irrelevant for drop-in WRF nested parity today, though its `cuda_subcycle_graphs.py` informed §3.

### 5H. Concurrent Cycle Batching (`ensemble/batch_*`) vs `CUDA MPS`

- `woof/ensemble/batch_forecast.py` (`PreparedRealEnsemble`, `L21-22`) is hard-gated to **`len(inputs.domains) == 1`** (`ValueError: this retained real executor owns one root domain and at least two members`). `batch_nesting.py` provides only the member-indexed `FORCE`/feedback edge kernel (`L4-7`), with no multi-domain scheduler or physics driver.
- **Far simpler winner — `B` independent OS processes + `CUDA MPS`:** Peak forecast VRAM is only **`3.48 GiB` / `21.34 GiB`** (`go_b.log:6`), and each process is CPU launch-bound on 1 of 12 vCPUs! Running `B = 3–4` cycles concurrently (e.g., 4 hindcast dates or 4 ensemble members) via `nvidia-cuda-mps-control -d` uses `~14 GiB` VRAM and **4 vCPUs**, yielding **~2.5×–3.5× aggregate throughput** with **zero code changes** (note: `CUDA MPS` improves *throughput*, not single-cycle latency).

### 5I. I/O, Restart & Diagnostics Overhead (`118.1 s` = `4.3%` today; **`35%+`** after compute speedup!)

- **`restart_interval_s = 3600.0` (`55.23 s`, `15 × 3.68 s`):** `experiment.py:3522-3527` allows `0.0` (disable) or `14400.0`/`21600.0` (every 4–6 h). Setting `0` saves **55.2 s** (`EXACT`); `21600` saves **47.9 s**.
- **`wrfout` NetCDF-4 deflate compression (`62.86 s`, `77` frames):** `io/wrfout.py:117-147` defaults to `GPUWM_HISTORY_COMPRESSION=deflate`, level `4`, `threads=0` (single-threaded!). Setting **`GPUWM_HISTORY_COMPRESSION=none`** (classic CDF-2, or **`GPUWM_HISTORY_COMPRESSION_LEVEL=1` + `GPUWM_HISTORY_COMPRESSION_THREADS=4`**) saves **~40–52 s** (`EXACT`, lossless!).
- **`nwp_diagnostics = 1` (`sf_nest_b.toml:63`):** Runs `nwp_prepare_resident`, `sample_helicity` (`uh_columns` + `uh_smooth_max`), `update_up_heli_max`, `nwp_window_resident`, and FP64 `nwp_hail` (`37 double`) on every step (7 launches/step). Disabling (`0`) if hail/UH max windows aren't required saves ~3–5% (`TRADEOFF`).
- **Per-step stdout flushing (`progress_log.py:1246,1252`):** Use quieter progress mode (`--progress` interval / disable per-step line flush) once steps hit `5–10 ms`, where 43,200 flushes cost `2–4 s`.

---

## 6. Concrete Ranked Implementation Blueprint (Colab L4)

Ranked by **`Score = (Expected Speedup × P(works cleanly)) / Engineering Risk`**. Separate **exact/near-exact** wins from **approximate/tradeoff** wins.

| Rank | Optimization | Category | File(s) & Lines | Est. Standalone Speedup (step or total) | P(works) | Risk | Effort |
|---:|---|---|---|---:|---:|---|---|
| **1** | Enable **`GPUWM_FWD_SPEED=1`** (fast libm for YSU/sfclay/Noah/acoustic + `WOOF_STAGE_FACE_FLUX` + `WOOF_ACOUSTIC_GRAPH` + `PHY_PREP_REUSE` + `YSU_REUSE`) | **NEAR-EXACT** (fast FP32 IEEE libm, 1–few ULP) | Env var (`core/regional_speed.py:45`) | **1.45×–1.90×** | 0.98 | Very Low | 1 min |
| **2** | Fix **I/O env/config**: `restart_interval_s = 0` (or `21600`) + `GPUWM_HISTORY_COMPRESSION=none` (or `LEVEL=1, THREADS=4`) + `WOOF_VERIFY_VISUALS=0` | **EXACT** (lossless) | `sf_nest_b.toml:19`, `io/wrfout.py:117-147` | Saves **~100 s** (1.04× now → **1.5×–2.0×** once step is fast!) | 0.99 | Very Low | 1 min |
| **3** | Set **`bldt = 0.25`** (15 s: `stepbl = 3 / 9`) or **`0.5`** (30 s) **+ fix the 2 `bldt > 0` traps** (gate `_prepare_atmosphere` to due steps + keep `YSU_REUSE` on!) | **APPROXIMATE** (standard WRF cadence; verify `T2`/`WSPD10`) | `sf_nest_b.toml:62`, `core/physics.py:7621,5766`, `physics_inventory.py:196` | **1.25×–1.55×** | 0.95 | Low | 15 min |
| **4** | Remove per-step blocking **`step_ledger.drain()`** + reuse 1 pinned 256 B buffer in `HealthLedger.poll()` | **EXACT** (defers *sick-run* abort to history/ckpt) | `core/model.py:2396-2399`, `core/health_ledger.py:142` | **1.15×–1.40×** *(+ unlocks CUDA Graphs!)* | 0.95 | Low | 10 min |
| **5** | Increase timestep: **`dt = 6/2 s` (`time_step_sound=4`)** or **`dt = 8/2.67 s` (`time_step_sound=6`)** (or `9–10 s` tested on windy day) | **APPROXIMATE** (same `Cr_ac ≈ 0.46–0.52`) | `sf_nest_b.toml:48,114` | **1.20×** (`6 s`) / **1.48×** (`8 s`) / **1.65×** (`9 s`) | 0.90 | Low–Med | 5 min + stability test |
| **6** | **Low-hanging exact kernel/launch cleanups** bundle: add `"noah_ua_sfcdiags"` to `FAST_LIBM_MODULES`; skip 3 redundant `update_diagnostics` (`7→4`); gate `thompson_effective_radius` to `radiation_due`; cache `rthraten` sum; fuse `microphysics_zero_out` (`40→1` launch); fold `_exclude_specified_ring_advection` (`32→0`); fix `diff6`/`smag2d` `_TPB=128` 46% thread waste | **EXACT** (100% forecast-identical except 1 ULP on `TH2`) | `regional_speed.py:170`, `dycore.py:4975,5087,5142,3431`, `microphysics.py:924,2018`, `moist.py:631`, `physics.py:5786` | **1.25×–1.45×** | 0.92 | Low | 1–2 h |
| **7** | **Full-step `d01` graph + 3-substep `d02` mega-graph** (static `state.scratch` for ~20 temps + `RegionalStepParams` device box for `d01` `dtbc`; `d02` needs **no** `dtbc` edit!) | **EXACT** (bit-identical to eager!) | `core/model.py`, `core/physics.py:2238`, `core/ysu.py:108`, `ingest/lateral_bc.py:1701` | **1.80×–2.80×** *(eliminates ~2,359→2 Python launches/period!)* | 0.80 | Med | 0.5–1 day |
| **8** | **Thompson `mp8` FP64→FP32 + dry-column early-out + `sm_89` block width 256 + FP32 tables** (`1,303 double`, `275 dmath` → FP32, `micro_columns` check before `rsif`/`rslf`) | **NEAR-EXACT** (dry skip exact; FP32 ~1e-6 rel diff) | `core/kernels/thompson.cu`, `core/thompson.py:32`, `core/thompson_runtime.py:202` | **1.25×–1.60×** *(higher on cloudy/stormy days!)* | 0.85 | Med | 3–4 h |
| **9** | **Window `on_force(d02←d01)`** to `d02` perimeter donor box + cache `d02` dry LBC `held` rings + perimeter-only `finalize_state_field` | **EXACT** | `core/nest.py:514,993`, `ingest/lateral_bc.py:3025-3043,3113` | Saves **~75 s** `on_force` + **~3 ms/step** on `d02` | 0.88 | Low–Med | 2–3 h |
| **10** | *(Optional tradeoff)* **Swap `mp_physics = 6` (WSM6)** or **48 h early-stop `d02` at 24 h** (`end_time` in `clock.py`) | **TRADEOFF** | `sf_nest_b.toml:73` / `experiment.py` + `core/clock.py:1000` | **1.35×–1.65×** (WSM6) / **1.60×** (48 h early-stop) | 0.95 | Low | 1 min / 1 h |
| **11** | *(Multi-cycle throughput)* **`CUDA MPS` with `B = 3–4` concurrent processes** | **EXACT** | Shell (`nvidia-cuda-mps-control -d`) | **2.5×–3.5×** *batch throughput* | 0.95 | Very Low | 5 min |

### Cumulative Wall-Time Trajectory on Colab L4 (15 h Nested Forecast)

*(Estimated ranges assume L4 sustained `240 GB/s`; benchmark with `nsys` / per-phase CUDA events after Step 1 to pin exact physics vs dycore fractions!)*

| Stage | Cumulative Changes | Est. `d01` ms/step | Est. `d02` ms/step | Non-step (s) | Steps (`d01+d02`) | Est. Total (s / min) | Total Speedup |
|---|---|---:|---:|---:|---:|---:|---:|
| **Baseline** | Measured `launch_b.log` (`dt=5/1.67 s`, `bldt=0`, `FWD_SPEED=0`) | 58.6 | 59.8 | 202 | 43,200 | **2,772 s (46.2 min)** | **1.0×** |
| **Tier 0 (Tonight, 2 min)** | Ranks 1 + 2 (`GPUWM_FWD_SPEED=1`, `restart=0`, `COMPRESSION=none`) | ~35 | ~37 | ~100 | 43,200 | **~1,670 s (27.8 min)** | **~1.7×** |
| **Tier 1 (Tonight, 20 min)** | + Ranks 3 + 4 + 5 (`bldt=0.25`+fixes, no per-step `drain()`, `dt=8/2.67 s`, `nsound=6`) | ~22 | ~21 | ~75 | 27,000 | **~650 s (10.8 min)** | **~4.3×** |
| **Tier 2 (1 day, exact Thompson)** | + Ranks 6 + 8 + 9 (fused `mp_zero_out`, 4 EOS, `effr` gate, `diff6` grid, Thompson FP32 + dry skip, windowed `on_force`) | ~14 | ~13 | ~25 | 27,000 | **~385 s (6.4 min)** | **~7.2×** |
| **Tier 3 (Full CUDA Graphs)** | + Rank 7 (`d01` step graph + `d02` 3-substep mega-graph, zero launch overhead!) | **~6.5** | **~6.0** | **~22** | 27,000 | **~188 s (3.1 min)** | **~14.7×** |
| **Tier 4 (+ `dt=10 s` or WSM6)** | + `dt=10/3.33 s` (`nsound=6`, `bldt=0.5`) and/or `mp_physics=6` | **~5.0** | **~4.5** | **~20** | 21,600 | **~120 s (2.0 min)** | **~23×** |

---

### Ready-to-Apply Patch Snippets (Ranks 1–6)

#### Snippet A — Zero-code Colab launch command (Ranks 1 + 2, run tonight!)
```bash
export GPUWM_FWD_SPEED=1
export GPUWM_HISTORY_COMPRESSION=none        # or deflate + LEVEL=1 + THREADS=4
export WOOF_VERIFY_VISUALS=0                 # skips post-run CPU verification process
# In sf_nest_b.toml:
#   restart_interval_s = 0.0                 # (or 21600.0 for 6-hourly safety)
#   bldt = 0.25                              # 15 s (after Snippet C below!)
#   time_step = 6  (time_step_sound = 4)     # then test time_step = 8 (time_step_sound = 6)
```

#### Snippet B — Fix per-step blocking `step_ledger.drain()` + pinned buffer churn (Rank 4)
```python
# woof/core/model.py (around line 2396)
-            if step_ledger is not None:
-                step_ledger.drain()
+            # Drain only at history/restart/final boundaries (lines 2612, 2634, 2873)
+            # matching HealthLedger's documented policy; line 2474 polls asynchronously.
+            if step_ledger is not None and os.environ.get("WOOF_SYNC_HEALTH_EVERY_STEP", "0") == "1":
+                step_ledger.drain()

# woof/core/health_ledger.py (__init__ L123 + poll L142): reuse 1 pinned buffer
# In __init__:
self._pinned_mem = cp.cuda.alloc_pinned_memory(self._slots.nbytes)
self._pinned_host = np.frombuffer(self._pinned_mem, dtype=np.uint32, count=self._slots.size)
# In poll(): replace alloc_pinned_memory + frombuffer with `host = self._pinned_host`
```

#### Snippet C — Fix the 2 `bldt > 0` traps + add `noah_ua_sfcdiags` to `FAST_LIBM_MODULES` (Ranks 3 + 6)
```python
# 1. woof/core/regional_speed.py (line 175, inside FAST_LIBM_MODULES):
    "noah_fractional",
    "noah_ua_sfcdiags",   # fixes missed gfk_pow in noah_ua_sfcdiags.cu:9

# 2. woof/core/physics.py (line 5766, inside _run_ysu): allow YSU scratch reuse when bldt > 0
-                and not physics_retains_ysu_output(cfg)
+                and (not physics_retains_ysu_output(cfg)
+                     or os.environ.get("WOOF_REGIONAL_YSU_REUSE_BLDT", "1") == "1")
#    (and leave `self.last_ysu = None` at L5842 when reused_out is active)

# 3. woof/core/physics.py (line 7621, inside PhysicsDriver.compute): lazy _prepare_atmosphere
#    Move `atmosphere = None` at L7621; compute `radiation_due`, `surface_pbl_due`, `cumulus_due`
#    first, and only call `atmosphere = _prepare_atmosphere(state)` when any consumer runs
#    (note L7685, 7693, 7719, 7761, 7996, 8003, 8053, 8059, 8080, 8085 ALREADY check `if atmosphere is None:`!).
```

#### Snippet D — Fuse `microphysics_zero_out` from 40 launches → 1 launch (Rank 6)
```cuda
// Drop into a cached cp.RawKernel called once per step in core/microphysics.py:2018
extern "C" __global__ void gpuwm_mp_zero_out_batch8(
    float* __restrict__ q0, float* __restrict__ q1,
    float* __restrict__ q2, float* __restrict__ q3,
    float* __restrict__ q4, float* __restrict__ q5,
    float* __restrict__ q6, float* __restrict__ q7,
    unsigned int floor_only_mask,  // bit=1 for qv (mode==2) and first scalar (ni)
    float thresh, int sz, int nz, int ny, int nx)
{
    const size_t tid = (size_t)blockIdx.x * blockDim.x + threadIdx.x;
    const size_t total = (size_t)nz * ny * nx;
    if (tid >= total) return;
    const int rem = (int)(tid % ((size_t)ny * nx));
    const int j = rem / nx, i = rem - j * nx;
    const bool outer = (j == 0 || j == ny - 1 || i == 0 || i == nx - 1);
    const bool inner = (j >= sz && j < ny - sz && i >= sz && i < nx - sz);
    if (!outer && !inner) return;
    float* ptrs[8] = {q0, q1, q2, q3, q4, q5, q6, q7};
    #pragma unroll
    for (int s = 0; s < 8; ++s) {
        float* p = ptrs[s];
        if (!p) continue;
        float v = p[tid];
        const float lim = (outer || ((floor_only_mask >> s) & 1u)) ? 0.0f : thresh;
        if (v < lim) p[tid] = 0.0f;   // write-on-change skips ~99% of DRAM stores!
    }
}
```

#### Snippet E — Skip 3 redundant EOS (`update_diagnostics`) calls + gate `thompson_effective_radius` (Rank 6)
```python
# woof/core/dycore.py:
#  - Set `state._eos_fresh = True` after update_diagnostics at L5478 (clear after any external state mutation).
#  - L4974: if not _wrf_reuse_diagnostics(state) and not getattr(state, "_eos_fresh", False):
#  - L5086: skip (physics.compute does NOT alter thp, php, mup, qv!).
#  - L5141: if istage > 0: update_diagnostics(...)  (stage 0 reads identical time-t state!).

# woof/core/microphysics.py (line 924): only compute effc/effi/effs when next step runs radiation
#   if effr_due:
#       launch_effective_radius(...)
```

#### Snippet F — Thompson `mp8` `sm_89` block width + cold-network dry-column early-out (Rank 8)
```python
# woof/core/thompson.py (line 32):
-    return 256 if major in (9, 10) else 64
+    return 256 if major >= 8 else 64
```
```cuda
// woof/core/kernels/thompson.cu (inside thompson_frozen_vapor_cloud_network, L7257):
// Pass `const float* __restrict__ micro_columns, int ncol` (already produced by thompson_adapter_entry):
const int col = idx % ncol;
if (micro_columns && micro_columns[col] == 0.0f) return;
// Skips thompson_rsif/thompson_rslf Horner polynomials & 5 hydrometeor loads in clear-sky columns!
```

### Recommended First-Night Profiling Command (Before Writing Big Patches)
Before writing Tier 2–3 patches, run a **2-minute (`run_seconds = 120`)** Colab L4 profile comparing baseline vs `GPUWM_FWD_SPEED=1` under `nsys profile --trace=cuda,nvtx` (or wrap `physics.compute`, `prepare_fixed_tendencies`, `rk3`, `advance_scalars_stage`, `apply_microphysics`, `on_force`, `drain` with `cp.cuda.Event` timings). That immediately splits the `59.2 ms/step` into exact ms buckets for: (a) CPU launch gaps, (b) `drain()` sync stall, (c) `ysu`/`sfclay`/`noah`, (d) `thompson.cu`, (e) scalar advection + PD, (f) acoustic substeps, and (g) `smag2d` + `diff6` — validating which of Ranks 6–9 yields the biggest next win on real Santa Fe winter vs convective clouds.
