<!-- DRAFT for https://github.com/recastsystems/woof/issues — not sent. Review, then post the text below the line. Written 13 Dec 2026. -->

---

**Title:** HRRR prepared-cache builder omits `land_state` on `d01`, so `SNODAS` snow runs on `d02` but is silently skipped on `d01`

## Summary

In `recast-woof` `1.2.2` through `1.2.4` (`main`), nested HRRR runs built through `tools/prepare_hrrr_wrf.py` (`tools/hrrr_single_domain_benchmark.py`) + `woof.hrrr_hierarchy_direct` apply NOAA `SNODAS` observed snow analysis to child domain `d02`, while silently skipping `SNODAS` on root domain `d01` and keeping HRRR's coarse forcing snow there.

Inside `woof/ingest/hrrr_physics.py`, `resolve_prepared_noah_surface()` accepts `land_state` and forwards it to `preprocess_land_surface_soil()` -> `apply_snow_analysis()`:

- **Child `d02` (`woof/ingest/nest_init.py:1548`):** passes `land_state=land_state_context(grid, getattr(horizontal, "valid_time", None))`, so `d02` gets `SNODAS`:
  `note: snow: snodas-conus 2026-12-13 06Z on 22354 of 22354 land cell(s); mean SWE 3.4 -> 5.9 kg/m2`
- **Root `d01` (`tools/hrrr_single_domain_benchmark.py`):** all three prepared-cache call sites call `resolve_prepared_noah_surface()` **without passing `land_state`**:
  - `_write_chained_head` (`L3750`): `resolve_prepared_noah_surface(root_met, dc.run, static, soil_mesh=soil_mesh)`
  - `_write_posted_head` (`L4097`): `resolve_prepared_noah_surface(root_met, dc.run, static, soil_mesh=soil_mesh, surface=reused_surface)`
  - One-shot prepared-cache writer (`L5772`): `resolve_prepared_noah_surface(root_met, dc.run, static, soil_mesh=soil_mesh)`

Because `land_state` defaults to `None`, `woof/ingest/snow_analysis.py:266-267` exits early (`"none: this route passed no domain context"`), and `d01`'s raw HRRR snow is sealed into `prepared-cache`. Later, when the forecast restores `d01`, `surface` is already populated, so `initialize_hrrr_physics()` (`woof/ingest/hrrr_physics.py:554`) also passes `land_state=None` (`None if surface is not None else ...`), and `SNODAS` never runs on `d01`.

Stock `woof go` exhibits the exact same behavior because it invokes the same `prepare_hrrr_wrf` -> `hrrr_single_domain_benchmark.py` prepared-cache pipeline.

## Measured impact (Santa Fe `1 km` / `333 m` nested HRRR run)

Cycle `2026-12-13T12Z`, Thompson MP8 + YSU + classic MM5 + Noah-MP, comparing `d01` (`1 km`, HRRR snow) vs `d02` (`333 m`, `SNODAS` `2026-12-13 06Z` snow) over the overlapping `d02` footprint (`138 x 162` grid):

At start (`t = 0`, `12Z` / `5:00 AM MST`):

| Elevation band inside `d02` | `d01` (`1 km`, HRRR snow) | `d02` (`333 m`, `SNODAS` snow) |
|---|---|---|
| `5,500–6,500 ft` | `1.06 in` mean (`44%` snow-covered) | `0.00 in` (`0%` snow-covered) |
| `6,500–7,500 ft` | `1.80 in` mean (`84%` snow-covered) | `0.00 in` (`0%` snow-covered) |
| `9,500–11,000 ft` | `1.70 in` mean | `6.99 in` mean |
| `11,000–13,000 ft` | `1.66 in` mean | `10.06 in` mean (`12.5 in` max) |

Resulting physical divergence under clear skies (`sky = 0`):

- On clear nights where `d01` has forcing snow (`>= 0.5 in`) while `d02` has bare ground per `SNODAS`, `d02` stays **`+8.3 to +8.6 °F` warmer** on `T2` (`+40 h` and `+45 h` leads), with single-cell jumps up to **`18.3 °F`** (`T2`) directly across the one-way `d02` nest rim.
- Across the `d02` perimeter rim on clear nights, **`79%–97%`** of large (`>= 6 °F`) wind chill discontinuities lie on grid cells where `d01` and `d02` disagree on snow depth.

## Environment

- `recast-woof==1.2.2` (`main` up through `v1.2.4` still omits `land_state` at the same three lines in `tools/hrrr_single_domain_benchmark.py`)
- Route: `tools.prepare_hrrr_wrf --skip-stock-wrf-export` -> `woof.hrrr_hierarchy_direct --no-stock-wrf-export` -> `woof sim` (also reproduces via `woof go`)

## Suggested fix

Import `land_state_context` from `woof.ingest.land_state` in `tools/hrrr_single_domain_benchmark.py` and pass it into all three prepared-cache calls:

- Line `3750` (`_write_chained_head`) and line `5772` (one-shot `prepared-cache` writer):
  `land_state=land_state_context(grid, initial_snapshot.valid_time)`
- Line `4097` (`_write_posted_head`):
  `land_state=(None if reused_surface is not None else land_state_context(grid, initial_snapshot.valid_time))`

(Optionally, inside `woof/ingest/hrrr_physics.py:resolve_prepared_noah_surface`, also forward `landmask=static.get("LANDMASK")` if present, though `root_met.fields["LANDSEA"]` already carries `target_landmask`.)
