# 3D cross-section explainer templates

These are 3D explainers of how WOOF (a GPU version of WRF) lays its grid over Santa Fe, drawn from real model output.
**Both data sources are forecasts and have not been checked against observations:**
- HRRR 00 UTC 6 Dec 2026, at forecast hours 4 and 14;
- the WOOF t1-bref overnight run from the same HRRR cycle.

All times are Mountain Time: MST (UTC − 7) for 5–6 Dec, MDT (UTC − 6) for the 24 Oct tornado case.

Script: `/home/christopherren/santa_fe_woof/scripts/explainers/xsec.py`
- Run it headless with `/home/christopherren/sw_rain_2026/.venv/bin/python -I`.
- `--only t1,t2,t3,t4,t5,storm` picks templates.
- `--strict` makes any text-gate problem fatal.
- `--woof FILE ...` renders the storm curtain from given wrfout files.
- `--outdir DIR` is for checks only.

HRRR fetch: `/home/christopherren/santa_fe_woof/scripts/explainers/xsec_fetch_hrrr.py`, run with
`/home/christopherren/sw_rain_2026/.venv_grib/bin/python -I` (it needs eccodes). Every number below is in
`xsec_numbers.json`. Earlier renders are kept in `previous/` as `<stem>_r<round>.png`.

## Files

All files are in `/home/christopherren/santa_fe_woof/figures/explainers/xsec/`. Each `_nws` file is the same figure in
the NWS NDFD 5 °F temperature classes (`web/v2/nws_colors.json`, table `t2`).

| Template | House colours | NWS colours | Data |
|---|---|---|---|
| T1 curtain | `t1_curtain.png` | `t1_curtain_nws.png` | HRRR native levels, 9 pm MST Sat 5 Dec (f04) |
| T2 cut-away block | `t2_cutaway.png` | none: no temperature on it | WOOF 333 m levels, 7 am MST Sun 6 Dec |
| T3 fence | `t3_fence.png` | `t3_fence_nws.png` | HRRR native levels, 7 am MST Sun 6 Dec (f14) |
| T4 column anatomy | `t4_column.png` | `t4_column_nws.png` | WOOF 333 m column at the Plaza, 7 am; namelist |
| T5 nest, exploded | `t5_nest.png` | `t5_nest_nws.png` | WOOF 1 km and 333 m terrain and 2 m temperature, 7 am |
| Storm curtain | not rendered yet | none: vertical velocity has no NWS scale | WOOF tornado run (tor21), when it finishes |

## Data

- **HRRR native levels.** Public AWS bucket `noaa-hrrr-bdp-pds`, `hrrr.20261206/conus/hrrr.t00z.wrfnatfFF.grib2`.
  Only the needed records were downloaded, by `.idx` byte range.
  - f14 (valid 7 am MST): HGT, PRES and TMP on all 50 hybrid levels. UGRD, VGRD, VVEL, SPFH, CLMR, CIMIXR, RWMR, SNMR
    and GRLE on levels 1–35. Plus surface HGT and PRES. That is 467 records, 459 MB.
  - f04 (valid 9 pm MST): the same fields on levels 1–35 only. That is 422 records, 345 MB.
  - The raw total is 768 MB, in `data/raw/hrrr_nat/` as `*.subset.grib2`, with the `.idx` files kept.
  - The records were cropped to the WOOF 1 km domain plus about two HRRR cells. Crops are in
    `data/explainers/xsec/hrrr_nat_2026120600_fFF.npz`, 62 × 60 cells.
  - Level 35 is at about 13.5 km above sea level (11.4 km above ground, median), so 35 levels cover the 6 km walls.
- **Why 9 pm for T1.** Before choosing, I probed the cloud-water, cloud-ice and snow mixing ratios at f01–f04, f06, f08,
  f10 and f12 (domain cells with ≥ 0.01 g/kg). Cloud is widespread at f04 and nearly absent by 7 am, where f14 has 39 cells.
  - T1 uses 9 pm so that its cloud feature shows real cloud.
  - T3 uses 7 am, the coldest frame chosen by rule in `figures/nest_stills/README.md`.
  - These are selected examples, not representative ones.
- **HRRR conversions.**
  - Winds are rotated from HRRR grid-relative to earth-relative. The angle comes from the HRRR projection by finite
    difference, 4.6–5.9° here.
    - Check: against WOOF's own earth-relative wind near 100–150 m at 9 pm, the correlation is 0.90 for u and 0.90
      for v.
  - Vertical velocity is w = −ω / (ρ g), with ρ from pressure and virtual temperature (hydrostatic).
  - Cloud is CLMR + CIMIXR. Precipitation is RWMR + SNMR + GRLE.
  - HRRR gives heights at mass levels only. Layer interfaces are taken as the midpoints between mass levels, with the
    terrain as the bottom interface.
- **WOOF t1-bref levels.** Only the lowest 5 levels were saved, so the level geometry (used in T2 and T4) is rebuilt
  for every column.
  - Interface pressures come from the namelist's 50 eta levels, hybrid_opt 2, etac 0.2 and p_top 50 hPa, applied to
    the run's own surface pressure.
  - Heights come from hypsometric integration up from the model terrain. Layer temperature and humidity are WOOF's own
    for levels 1–5 and HRRR's (same time, interpolated in log pressure) above.
  - **Check:** at all 22,356 cells, the rebuilt mass-level heights of levels 1–5 match WOOF's saved heights to within
    0.29 m (RMS 0.13 m).
  - The lowest mass level is 8.1 m above ground (median at 7 am). The model top is about 20.5 km.
  - Above level 5, a layer's displayed temperature is the HRRR level nearest in log pressure, so no detail finer than
    HRRR's own levels is invented.
- **Terrain and context.**
  - 30 m DEM: make_obliques' Terrarium z13 cache.
  - City close-up (T4): Terrarium z14 at 7.5 m.
  - OpenStreetMap streets, buildings and waterways: make_obliques' fabric cache.
  - Places as in the nest stills (OSM The Santa Fe Plaza, OSM Ski Santa Fe base, OSM peaks snapped to the DEM).

## Method

**Renderer (option a, numpy, chosen after the first test).**
- The terrain block is `make_obliques.render()`: same camera, shifted-lens projection, sun, block walls, scale bar and
  north arrow.
- For T1–T3 the shaded relief is then mapped onto the approved warm pale hillshade ramp (#b5b0a4 in full shadow to
  #f2efe9 on lit flats). Terrain pixels are found by rendering a second time with a black texture, which leaves the
  block walls and the background unchanged.
- Walls, the column and the nest blocks are triangles rasterised in numpy at 2× resolution:
  - depth is perspective-correct (1/depth interpolated in screen space);
  - each triangle is z-tested against render()'s depth buffer, so terrain hides walls and walls hide terrain;
  - the result is downsampled with Lanczos, as in the obliques.
- Lines (isentropes, outlines, level surfaces, the DEM profile) are depth-tested with `make_obliques.visible` and drawn
  as vectors.
- When a wall rises above render()'s frame, the image is padded at the top and the camera offset shifted. Nothing is
  rescaled.
- T5 uses a camera built with render()'s exact formulas but framed on both blocks.
- PyVista/VTK was not tried. The numpy route reproduced the oblique look on the first test.

**Sections.**
- A wall samples the model only along its line, one cell per model grid spacing along each straight segment: 3 km for
  HRRR, 333 m for WOOF.
- Sampling is bilinear in the horizontal and keeps the model's own levels in the vertical.
- Each cell is one flat colour. Its corners follow the level interfaces, linear in distance between cell centres.
- **Honesty about the ground:**
  - The wall's base follows the model's own terrain (HRRR's for T1 and T3).
  - The wall continues as neutral "model ground" down to the block floor.
  - The 30 m DEM profile is drawn as a thin grey line on the wall. Where the real mountains stand higher than the
    model's, the terrain in front hides the bottom of the wall.

**Colours.**
- Temperature in °F:
  - house: viridis, limits fitted to the cells shown, with the 32 °F mark on the key;
  - NWS: NDFD 5 °F classes as stepped keys.
- Cells are drawn in exactly the key's colours: the field at 88 % over the pale land, as `key_bar` draws it.
- Cloud whitens a cell (opacity 0.42–0.70, growing with log mixing ratio, from 0.01 g/kg) and gets a white outline.
  Precipitation (≥ 0.01 g/kg) gets an ink dashed outline. Neither occurs on the T3 walls at 7 am.
- Vertical velocity (storm curtain) uses the house diverging ramp, centred at 0 with symmetric limits (the 99th
  percentile of |w| on the wall, rounded up), with saturation arrows.
- There is no NWS convention for vertical velocity or model levels, so T2 and the storm curtain are house only.

## What each template shows

**T1 curtain** (`t1_curtain.png`).
- **Path and wall:** a wall from the west edge of the 333 m block, due east to the Plaza, then to Ski Santa Fe (base
  area) and on to Lake Peak. It is 38.0 km long, 13 HRRR cells.
- **Field and lines:**
  - temperature at 9 pm MST;
  - potential temperature every 2 K (white);
  - cloud (white wash and outline: 32 cells on this wall, over the crest);
  - wind along the wall as arrows: one every 4 km, at 3, 4 and 5 km above sea level, length = along-wall wind and w
    over 150 s, with w also ×2.
- **Geometry:** the wall reaches 6 km above sea level. Heights ×2, as stated in the key. The camera looks toward 345°
  (north-northwest).
- **Place ticks:** dashed lines mark the Plaza, Ski Santa Fe and Lake Peak on the wall. All three lie on the path
  (within 3 m).

**T2 cut-away block** (`t2_cutaway.png`).
- **Block:** the 333 m domain north of a west–east cut through the Plaza, drawn from WOOF's own 333 m terrain.
- **Cut face:** a translucent pane of air from the model ground to 6 km, with every level surface drawn (every 5th in
  bold, numbered where the labels fit: 10, 15, 20). 25 of the 50 surfaces reach below 6 km here.
- **What it shows:**
  - The levels hug the ground: the lowest layer is 16 m deep (median along the cut).
  - The layers thicken and flatten with height: about 500 m deep near 6 km.
- **Air block:** its edges are dashed. The grey line on the face is the 30 m DEM along the cut.
- **No key:** this figure shows no temperature.

**T3 fence** (`t3_fence.png`).
- **Walls:** two full-width walls, west–east and south–north through the Plaza, on the 333 m block (15 and 18 HRRR
  cells).
- **Field:** temperature at 7 am MST with potential temperature every 2 K, one scale for both walls. The two walls
  occlude each other correctly through the depth buffer.

**T4 column anatomy** (`t4_column.png`).
- **The column:** the WOOF 333 m cell that contains the Plaza (row 71, column 56; model ground 2,138 m), at the corner
  of a 2.6 km close-up block of the city (7.5 m DEM, OSM streets, buildings and waterways).
- **Layers:** shown at true scale up to 665 m above ground (13 of 49 layers), coloured by temperature at 7 am.
  - Layers 1–5 are WOOF output (25.9 to 24.5 °F); above them, HRRR.
- **Soil:** the 4 soil layers below, depths ×100.
  - Layers 1–2 are coloured by WOOF's soil temperature (30.0 and 36.4 °F).
  - Layers 3–4 are neutral because t1-bref did not save them.
  - Soil depths are WRF's default Noah layers (10, 30, 60 and 100 cm), because no ZS/DZS was saved. `woof_source()`
    reads DZS and TSLB, so a full WOOF file draws the real ones.
- **Labels**, all from `pilot/overnight/t1-bref/namelist.input` and asserted at run time:
  - radiation every 12 min (ra_lw/ra_sw 4, radt 12);
  - clouds and precipitation (Thompson, mp_physics 8), every step of 1.7 s (5 s / parent_time_step_ratio 3);
  - boundary layer (YSU, bl_pbl_physics 1). Its bracket is WOOF's own PBLH at that cell, 86 m at 7 am;
  - surface layer (MM5, sf_sfclay_physics 91) on the lowest layer;
  - land surface (Noah, sf_surface_physics 2, num_soil_layers 4).
  - The radiation and microphysics leaders point at the column as a whole. Those schemes act on every layer.

**T5 nest, exploded** (`t5_nest.png`).
- **The two grids:**
  - the 1 km grid (146 × 154 cells, 5 s steps);
  - the 333 m grid (138 × 162 cells, 1.7 s steps), lifted 7.8 km (true) above its footprint.
- **Cells:** each grid is drawn cell by cell at its own model terrain height. Heights ×3.
  - Flat cell tops show the cells, with risers between neighbours.
  - Cell lines run on the outer walls.
  - Both grids are coloured by WOOF 2 m temperature at 7 am on one scale.
- **Arrows:**
  - indigo: HRRR 3 km → the 1 km edges, every hour (interval_seconds 3600);
  - green: the 1 km grid → the 333 m edges, every 333 m step;
  - one-way: feedback 0, so nothing flows back.
- **Footprint:** a dashed outline on the 1 km grid, with dotted guides up to the lifted block.

**Storm curtain** (not yet rendered).
- **Wall:** a west–east wall through the strongest updraft within 60 km of the Plaza (levels below 12 km). The source
  is the tor21 file and time nearest 7 pm MDT, 24 Oct (01 UTC 25 Oct), the d02 file when there is one.
- **Field:** vertical velocity on the diverging ramp, cloud (≥ 0.01 g/kg) in ink and precipitation (≥ 0.1 g/kg)
  dashed, on the WOOF model's own terrain. Heights ×1.5, top 15 km.
- **Status:** when this README was written (12:10 pm MST, 6 Dec), `pilot/tornado/status_tor21.json` still said
  "running", so there was nothing to render.

## How to swap in WOOF data

`Model3D` is the one interface: level interfaces `zw` and mass levels `z` (m above sea level), plus `T`, `theta`, `p`,
`ue`, `ve`, `w`, `qc` and `qp` on the model's own grid. Every template takes it.

- `woof_source(path, t=None, near_utc=None)` reads a full WOOF wrfout (netCDF4):
  - z = (PH + PHB)/9.81 at the interfaces, mass levels as their midpoints;
  - θ = T + 300; temperature from θ and P + PB;
  - U, V and W destaggered; U/V rotated to earth with COSALPHA/SINALPHA;
  - QCLOUD + QICE as cloud, QRAIN + QSNOW + QGRAUP as precipitation;
  - DZS/TSLB as soil, when present;
  - the grid fitted from XLAT/XLONG in the file's own Lambert projection, so a domain in another projection also works.
- **Swaps:**
  - T1 and T3: `t1_curtain(woof_source(f), kind, rnd, strict)` and `t3_fence(...)`.
  - T2 and T4: pass the same `Model3D` instead of the rebuilt `woof_levels(...)`.
- **Storm curtain:**
  - Once the status file says "done", `xsec.py --only storm` finds `pilot/tornado/tor21/full__*wrfout_d0*` itself.
  - Before that, give files with `--woof`.
  - The files are only read; nothing in `pilot/` is written.
- **Loader test.** Structure only: the loader was **not** tested on real tornado files, because none exist yet.
  - **Synthetic file:** a wrfout built in the scratchpad, with real WRF dimension and variable names, the t1-bref d02
    rebuilt levels, a 10 m/s grid-relative wind and a 12 m/s test updraft.
  - **Checks:** `woof_source` returned
    - the input heights to 0.1 m and the input temperatures to 0.05 K;
    - earth winds equal to 10·COSALPHA and 10·SINALPHA;
    - the time as 7 pm MDT, Sat 24 Oct.
  - **Render:** the storm curtain rendered from that file and from HRRR f04. Neither test image is a deliverable.

## QA performed

- **Rounds:** each template went through at least three render-and-inspect rounds (T1: 5, T2: 4, T3: 3, T4: 5, T5: 4),
  with earlier renders kept in `previous/`.
- **Inspection:** every final PNG was opened in full, and crops were checked at full resolution: the T1 cloud and
  labels, the T4 leaders and scale bar, the T5 labels, and the T2 level numbers.
- **Fixes made along the way:**
  - label collisions: Ski Santa Fe / Lake Peak; the T4 process labels; the T5 grid labels; the T2 level numbers;
  - keys overlapping subtitle lines (T4, and T1 NWS);
  - a T2 frame left blank by off-screen box lines;
  - a "−0" tick on the NWS key;
  - T4 leaders that started on a hidden face;
  - the T4 scale bar crossing a label.
- **Text gate:** `text_gate` (Inter only, no overflow, no overlapping text) passes on all nine final PNGs. Each is
  2,400 px wide.
- **Scale bars:** each is measured geodesically, within 0.2 %. 5 km on T1–T3, 0.5 km on T4, 20 km on T5.
