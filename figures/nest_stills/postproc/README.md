# Post-processing the 7 am cold blocks (333 m nest, Santa Fe)

Two simple, established post-processing fixes tested on the calm-air cold blocks in the WOOF 333 m forecast at
**7 am MST Sun 6 Dec 2026** (14 UTC, output 56, the coldest frame). The run, grid, projection and base map are those of
`/home/christopherren/santa_fe_woof/figures/nest_stills/README.md`.

**These are forecasts. The station check at 7 am could not be run:** this was made at 06:57 UTC on 6 Dec, seven hours
before the valid time. The script contains the fetch and comparison; how to run it afterwards is given under "Station
check" below. A plumbing test at 11 pm MST (the latest hour with observations) is reported; it is not evidence.

- **Script:** `/home/christopherren/santa_fe_woof/scripts/nest_stills/make_postproc.py`. It is one headless script. Run it with
  `/home/christopherren/sw_rain_2026/.venv/bin/python -I`; `--strict` makes any text-gate failure fatal.
  - Every number in the figures and in this file comes from `numbers.json`, which the script writes from the source
    files at render time.
  - The tables below are pasted from `tables.md`, which the script also writes.
- **Shared helpers:** the grid fit, hillshade, place markers, key, scale bar, north arrow and save-with-text-gate are
  **copied** from `make_stills.py` (sha256 `c4656d95…`, 06:30 6 Dec), not imported. Another agent was editing that file,
  and it has since changed (now `bb3864c6…`). The copies are generalised to any map extent.

## Files

All in `/home/christopherren/santa_fe_woof/figures/nest_stills/postproc/`:

| File | What it shows |
|---|---|
| `before_after.png` (2400 px), `before_after_phone.png` (1080 px) | Raw 333 m, height-aware smoothing and terrain regression, whole domain, 7 am |
| `zoom_basin.png` | The same three, 12 × 12 km around Ski Santa Fe, Lake Peak and Santa Fe Baldy; native cells |
| `removed.png` | Method minus raw for both methods, °F, diverging at 0 |
| `downscaled_30m.png`, `downscaled_30m_phone.png` | Terrain regression evaluated on the 30 m DEM, hero layout |
| `metrics.png` | Dot plot of the four headline diagnostics (pairs with the table below) |
| `stations.png` | Station plumbing test, 11 pm MST Sat (pairs with the station table) |
| `numbers.json`, `tables.md` | Every number used here |
| `qa_round1.json` … `qa_round3.json` | Text-gate results for each render round |
| `previous/` | Earlier renders, `<stem>_r<round>.png` |
| `obs/` | Raw downloads (one folder per source), `station_meta.json`, and the fetch time |

## The artefact, reproduced

These are the brief's numbers, recomputed from `nest_b_d02_sfc.npz`:

- **Residual:** 7 am T2 minus a linear fit on model height over the 6,489 cells above 2,500 m.
  - Its standard deviation is **3.56 °F** at 7 am, 1.71 °F at 7 pm and 1.11 °F at 1 am.
  - It correlates with 10 m wind speed at **r = 0.68** (calm cells are cold).
  - The 370 mountain cells with wind below 1.5 m/s average −3.89 °F; cells at 3 m/s or more average +1.11 °F.
- **Jumps:** the largest difference between 4-neighbour cells above 2,500 m whose heights differ by less than 50 m is
  **14.6 °F**. This is the "near-identical terrain" test used throughout.
- **Edge phase:** the mean jump by position relative to the 1 km parent cells is 1.15 / 1.30 / 1.26 °F west to east and
  1.17 / 1.17 / 1.10 °F south to north. There is no parent-cell alignment.
- **Through the run:** the artefact appears twice. It is strong at 00:30–01 UTC, which is spin-up, and again from
  10:30 UTC to 14:30 UTC (s.d. 2.4–3.6 °F). In between, the residual s.d. is 0.7–1.7 °F. These through-the-run values
  come from an exploration run and are not in `numbers.json`.

## The two methods

Both work on the 333 m grid at the 7 am frame, in °F.

### M1, height-aware smoothing

1. **Local trend.** In a moving 15 × 15-cell window (5.0 km in projection, 5.09 km on the ground), fit T2 = a + b·z by
   ordinary least squares, where z is the model terrain height (HGT). This is a geographically weighted regression
   with a box kernel. Windows are truncated at the domain edge. The trend at each cell is a + b·z, evaluated at that
   cell's own height.
2. **Smooth only the residual.** Apply a Gaussian with σ = 3 cells (1.0 km) to T2 − trend.
3. **Add the trend back:** output = trend + smoothed residual.

The smoothing keeps 10 % of the residual's variance over the mountain cells. Typical local lapse rate, b: median
−1.12 °F per 100 m above 2,500 m (interquartile range −1.47 to −0.74).

### M2, terrain regression (PRISM / MicroMet style)

1. **Fit.** In the same moving 5 km window, fit T2 = a + b·z + c·TPI by ordinary least squares.
   - TPI (topographic position index; Weiss 2001, Guisan et al. 1999) is computed from the 30 m DEM. It is the
     cell-scale height minus the mean DEM height within a disc of radius R.
   - The cell-scale height is the 11 × 11-pixel (330 m) mean of the DEM. This keeps the index on the scale at which it
     is fitted.
   - It is sampled at the 333 m cell centres.
2. **Output.** The output is the fitted field. The unexplained residual is dropped.
3. **Choice of R.** R is chosen from 1, 1.5 and 2 km (the brief's range) by the highest median window R² above
   2,500 m: 0.364, 0.369 and 0.374. **R = 2 km** wins narrowly, and the choice barely matters (see the sensitivity
   table).
4. **On the 30 m DEM.** The a, b and c maps are interpolated bilinearly onto the 30 m grid and evaluated with the DEM
   height and the 30 m TPI.

This is in the spirit of PRISM (Daly et al. 2008) and of MicroMet (Liston and Elder 2006): local regression on
elevation, plus a terrain index for cold-air pooling. It is not either system. There are no station weights, no
facets, no inversion-layer model and no fixed lapse rates. The model cells play the role of the stations.

**Wind exposure was not added.** The artefact is itself tied to wind (r = 0.68 with the residual). A terrain index that
tracks shelter from the wind would partly learn the calm-cold pattern back into the "explained" field. TPI already
correlates with model wind at r = 0.35 over the mountain cells.

**Typical coefficients and variance explained (M2, R = 2 km):**

| | Above 2,500 m (median, IQR) | Whole domain (median, IQR) |
|---|---|---|
| b, height (°F per 100 m) | −1.27 (−1.73 to −0.66) | −0.89 (−1.55 to +0.02) |
| c, TPI (°F per 100 m of TPI) | +0.31 (−0.30 to +0.90); positive in 65 % of cells | +0.38 (−0.54 to +1.20); positive in 63 % |
| Window R², height + TPI | 0.374 | 0.281 |
| Window R², height only (M1's trend) | 0.337 | 0.222 |
| Share of T2 variance in the fitted field | 79 % | 92 % |
| s.d. of the dropped residual | 2.65 °F | 1.67 °F |

- **Reading the table:** c > 0 means ridges are warmer than hollows at the same height.
- **Window R²:** inside a 5 km window, terrain explains only about a third of the 7 am variance. TPI adds 0.04 to the
  median R² over height alone. Most of the within-window variance is what M2 drops.
- **Collinearity:** height and TPI are correlated inside a window (median r = 0.67 above 2,500 m). The individual b and
  c values are therefore noisy (note how wide the IQRs are), even though the fitted field is stable.

### Why a 5 km window, a 1 km Gaussian, and 2 km TPI

- **The residual's autocorrelation** (raw, mountain cells): 0.48 at 1 km, 0.24 at 2 km, 0.06 at 3.3 km and 0.02 at
  4 km.
  - The cold patches are about 1–3 km across (1/e distance about 1.4 km).
  - A 5 km window therefore holds several independent patches, so no single block steers the fit.
  - A 3 km window does not: with it, the M2 largest jump is 5.5 °F, against 3.2 °F at 5 km.
- **Height spread inside a 5 km window:** the median s.d. of model height is 147 m above 2,500 m (5th percentile
  85 m), so the slope is well determined. At 3 km it is 108 m (5th percentile 55 m).
- **Not wider:** a wider window mixes the plains inversion with the mountain lapse rate. At 10 km, M1 keeps only
  −0.78 of the −1.41 °F valley-floor contrast.
- **σ = 1 km (3 cells)** was the brief's value. It sits just under the patches' 1/e scale.
  - Halving it leaves a jump of 3.3 °F.
  - Increasing it to 1.5 km gains little (2.2 °F) and smooths more real structure.

## Results at 7 am

![metrics](metrics.png)

| | Raw 333 m | Height-aware smoothing | Terrain regression |
|---|---|---|---|
| Residual s.d. above 2,500 m (°F) | 3.56 | 2.36 | 1.96 |
| Residual vs 10 m wind, r | 0.68 | 0.55 | 0.47 |
| Largest jump, flat neighbours (°F) | 14.6 | 2.3 | 3.2 |
| 99th pct jump, flat neighbours (°F) | 9.9 | 1.5 | 1.8 |
| Ski base (°F) | 2.7 | 11.3 | 8.5 |
| Lake Peak (°F) | 5.1 | 6.1 | 8.3 |
| Ski base − Lake Peak (°F) | −2.4 | 5.2 | 0.3 |
| Ski base and 4 neighbours − Lake Peak (°F) | 5.6 | 4.9 | 0.6 |
| Valley floors − ridges at equal height (°F) | −1.41 | −1.04 | −1.36 |
| Domain-mean change (°F) | 0 | 0.003 | 0.003 |
| Mean change above 2,500 m (°F) | 0 | −0.014 | 0.070 |
| Change, 1st to 99th pct (°F) | | −3.8 to 5.3 | −4.0 to 6.4 |
| Change, min to max (°F) | | −9.4 to 9.7 | −9.4 to 11.4 |
| Domain min to max (°F) | −4.5 to 30.8 | 2.2 to 29.2 | 1.7 to 29.0 |

**Definitions.**
- **Residual s.d.:** the brief's diagnostic, re-fitted for each field.
- **Jump:** 4-neighbour pairs above 2,500 m with |Δz| < 50 m (8,657 pairs).
- **Floors − ridges:** defined exactly as in `make_stills.py`. Over cells above 2,300 m, take the residual from a
  linear height fit. Average it on valley floors (TPI < −40 m against the 7 × 7-cell, 2.3 km mean) and on ridges
  (TPI > +40 m), and subtract.
- **Ski base and Lake Peak:** the cells nearest OSM Ski Santa Fe (3,169 m) and the DEM-snapped Lake Peak summit
  (3,655 m). This is the brief's measure.

**What the numbers say.**
- **Blocks:** both methods remove them. The largest flat-neighbour jump drops from 14.6 °F to 2.3 °F (M1) and 3.2 °F
  (M2). The residual s.d. drops from 3.56 °F to 2.36 °F (M1) and 1.96 °F (M2). For comparison, raw 7 pm is 1.71 °F.
- **Domain mean:** unchanged (+0.003 °F for both).
- **Large calm-cold patterns survive:** the residual still correlates with wind (r = 0.55 for M1, 0.47 for M2). Patterns
  wider than the 5 km window go into the window's intercept, and neither method touches them.
- **Terrain cold pooling:** valley floors are 1.41 °F colder than ridges at equal height in the raw field. M2 keeps
  **96 %** of that contrast (−1.36 °F). M1 keeps **74 %** (−1.04 °F), because a 1 km Gaussian cannot tell a 1 km hollow
  from a 1 km block.
- **The brief's ski-basin test fails for both methods:** base minus Lake Peak goes from −2.4 °F to +5.2 °F (M1) and
  +0.3 °F (M2). The next section explains why no terrain method could pass it in this run.

### The ski-base "cold pool" is a single cell

The cold at the ski base in the raw field is confined to the base cell and one neighbour. The base cell compared with
its four neighbours:

| | Base cell | Mean of 4 neighbours |
|---|---|---|
| T2 (°F) | 2.7 | 12.7 |
| Model height (m) | 3,169 | 3,196 |
| Land use (MODIS 20-class) | 8, woody savanna | 1, 1, 1, 1: evergreen needleleaf forest |
| Snow-cover fraction | 0.98 | 0.80 |
| Skin temperature (K) | 249.9 | 259.3 |
| 10 m wind (m/s) | 5.3 | 6.2 |
| TPI, 2 km (m) | −72 | |

- **Not a basin-scale pool:** the five-cell patch (about 1 km across) is **5.6 °F warmer** than Lake Peak in the raw
  field. At 7 pm and 1 am the base cell itself is 6.5 °F and 6.3 °F warmer than Lake Peak. A cold pool filling the
  bowl would span several cells and would show in the patch mean.
- **Not calm air:** the base cell has 5.3 m/s of wind.
- **Not terrain:** its TPI is only −72 m, while its neighbours at the same height are 10 °F warmer.
- **Not land cover as a class either:** over the domain, the 391 non-forest mountain cells with snow cover ≥ 0.95
  average −0.48 °F against the height trend.
  - Adding an open-land term to M2 still gives base minus Lake Peak of +0.6 °F.
  - That variant's numbers are in `numbers.json` under `variant_m2_plus_open_land`.
- **Interpretation (not established):** the cell's skin is 9 K colder than its forested neighbours, despite the wind. A
  smooth, fully snow-covered surface whose skin has cooled far below its surroundings is consistent with the surface
  layer decoupling over that one cell. That would be the same artefact, triggered by surface type rather than by calm
  air. A real open, snowy clearing is also colder than forest at night, though. There is no station at the base, so this
  run cannot settle it.
- **Either way,** the 2.7 °F is not a terrain-explained pool. A method built on terrain cannot keep it, and smoothing
  spreads it out. The terrain-explained pooling that does exist across the domain is the floors-minus-ridges contrast,
  and M2 keeps it.

### The downscaled 30 m field (`downscaled_30m.png`)

- **Domain mean:** 21.67 °F, which is +0.036 °F against raw 333 m. The range is −0.4 to 29.3 °F.
- **Ski base and Lake Peak:** the ski base (DEM 3,152 m) is 8.8 °F. Lake Peak, at the DEM summit (3,783 m, 128 m
  above its model cell), is 7.2 °F. Base minus Lake Peak is +1.7 °F.
- **Where the 30 m detail comes from:** almost all of it is the local lapse rate b applied to the DEM's sub-cell height
  (s.d. 25 m about the cell height). TPI uses the 330 m cell-scale height, so it adds no sub-cell detail.
- **What it is not:** this is lapse-rate downscaling of the M2 field. It is not new physics at 30 m. It extrapolates the
  333 m relationship to sub-cell heights.

## Where the methods change things (`removed.png`)

- **Scale:** the key spans ±8 °F, symmetric about 0, and both ends saturate. The 99.5th percentile of |change| is
  6.4 °F (M1) and 7.5 °F (M2); the maxima are 9.7 °F and 11.4 °F.
- **Largest warmings:** these are the cold blocks.
  - M1: +9.7 °F at a cell 1.3 km north of Santa Fe Baldy (raw −1.4 °F, 3,543 m).
  - M2: +11.4 °F 0.7 km north-northwest of Lake Peak (raw −3.6 °F).
- **Largest coolings:** −9.4 °F for both, at windy cells (5–7 m/s) near the north edge, about 13–15 km northeast of
  Baldy. They are only 1.8–1.9 °F warm for their height, but they sit beside the large north-eastern cold blocks.
  - The fits pull them down toward their cold neighbourhood.
  - M2's cell is on the domain's north boundary row, inside the nest's relaxation zone.
- **The blocks' cold is spread, not removed.** Both methods keep the mean: +0.003 °F over the domain, and −0.014 °F
  (M1) and +0.070 °F (M2) above 2,500 m. So they spread the blocks' cold over their neighbourhood. If the blocks are
  spuriously cold, the correct mountain mean would be warmer than either method gives.
- **Below 2,500 m:** the mean change is about zero (+0.009 °F M1, −0.024 °F M2). The s.d. of the change is 0.84 °F (M1)
  and 1.03 °F (M2).
- **Urban cells (487 cells, MODIS class 13):** M1 cools them by 0.43 °F on average and M2 by 0.65 °F. Both remove part
  of the city's warmth, M2 more.
- **The warm strip south of Pecos:** raw reaches 29.0 °F there. M2 cools it by up to 5.9 °F and M1 by up to 3.9 °F. The
  regression says valley floors should be cold, so a valley that is warm for another reason gets cooled. Whether that
  warmth is real is unknown.

## Sensitivity (one parameter changed at a time)

| Setting | Method | Residual s.d. (°F) | Largest jump (°F) | Floors − ridges (°F) | Ski base − Lake Peak (°F) | Mean change (°F) |
|---|---|---|---|---|---|---|
| window 9 cells (3.0 km) | M1 | 2.59 | 2.8 | −1.08 | 5.7 | 0.002 |
| window 9 cells (3.0 km) | M2 | 2.39 | 5.5 | −1.33 | 4.3 | −0.004 |
| window 15 cells (5.0 km) | M1 | 2.36 | 2.3 | −1.04 | 5.2 | 0.003 |
| window 15 cells (5.0 km) | M2 | 1.96 | 3.2 | −1.36 | 0.2 | 0.003 |
| window 21 cells (7.0 km) | M1 | 2.22 | 2.0 | −0.93 | 5.8 | 0.003 |
| window 21 cells (7.0 km) | M2 | 1.67 | 2.8 | −1.32 | 1.2 | 0.005 |
| window 31 cells (10.3 km) | M1 | 2.13 | 1.7 | −0.78 | 6.5 | 0.004 |
| window 31 cells (10.3 km) | M2 | 1.40 | 1.4 | −1.27 | 3.0 | 0.002 |
| M1 sigma 1.5 cells (0.5 km) | M1 | 2.72 | 3.3 | −1.15 | 6.3 | 0.001 |
| M1 sigma 3 cells (1.0 km) | M1 | 2.36 | 2.3 | −1.04 | 5.2 | 0.003 |
| M1 sigma 4.5 cells (1.5 km) | M1 | 2.17 | 2.2 | −0.99 | 3.8 | 0.006 |
| M2 TPI radius 1 km | M2 | 1.93 | 3.6 | −1.25 | 0.9 | 0.001 |
| M2 TPI radius 1.5 km | M2 | 1.94 | 3.3 | −1.31 | 0.4 | 0.002 |
| M2 TPI radius 2 km | M2 | 1.96 | 3.2 | −1.36 | 0.2 | 0.003 |

- **A wider M2 window lowers the residual s.d. further:** 1.40 °F at 10 km, because a stiffer fit drops more.
- **Lower residual s.d. is not the goal.** A lower s.d. or a smoother field is not automatically better; nothing here
  says how much of the remaining variance is real.
- **No parameter setting keeps the ski-base cold spot.**

## Other frames, where the artefact is weak

| Frame | Field | Residual s.d. (°F) | Largest jump (°F) | Floors − ridges (°F) | Ski base − Lake Peak (°F) | Mean change (°F) |
|---|---|---|---|---|---|---|
| 7 pm MST, Sat 5 Dec | Raw | 1.71 | 11.7 | −0.27 | 6.5 | 0.000 |
| 7 pm MST, Sat 5 Dec | M1 | 1.05 | 1.6 | 0.12 | 6.9 | −0.001 |
| 7 pm MST, Sat 5 Dec | M2 | 0.88 | 2.0 | −0.19 | 6.8 | −0.013 |
| 1 am MST, Sun 6 Dec | Raw | 1.11 | 8.4 | 0.10 | 6.3 | 0.000 |
| 1 am MST, Sun 6 Dec | M1 | 0.74 | 1.5 | 0.25 | 6.3 | −0.001 |
| 1 am MST, Sun 6 Dec | M2 | 0.65 | 1.6 | 0.15 | 6.4 | −0.021 |

- **The methods change these frames too.** Both still roughly halve the residual s.d. when the blocks are mostly absent,
  so they also smooth whatever real fine structure the model has. A product would apply them every hour.
- **The terrain contrast is a 7 am feature.** It is −0.27 °F at 7 pm and +0.10 °F at 1 am, and it reaches −1.41 °F only
  at 7 am, together with the blocks. Some of the 7 am terrain contrast that M2 keeps may itself be the artefact:
  sheltered hollows are calmer, and TPI correlates with wind at r = 0.35.

## Station check

### What exists in the 333 m domain

Box 35.48–35.95 N, 106.14–105.64 W. All four stations below fall inside the model grid.

| Station | Source | Elevation (m) | Nearest cell height (m) | Cell − site |
|---|---|---|---|---|
| Santa Fe airport (KSAF, ASOS) | IEM `asos.py`, routine METAR `tmpf` | 1,934 | 1,920 | −14 m |
| Santa Fe SNOTEL (922) | NRCS AWDB hourly `TOBS`; IEM SHEF `SFSN5` as fallback | 3,499 | 3,409 | −90 m |
| Elk Cabin SNOTEL (921) | NRCS AWDB hourly `TOBS`; IEM SHEF `ELCN5` as fallback | 2,505 | 2,555 | +50 m |
| Santa Fe Watershed RAWS | IEM SHEF `SFWN5` (network `NM_DCP`), `TAIRGZZ` | 2,600 | 2,640 | +40 m |

- **Matching:** each station takes the observation nearest the valid time within ±30 min.
- **Coordinates:** SNOTEL coordinates and elevations are NRCS metadata (`docs/nm_sntl.json`). KSAF and the RAWS come from
  IEM's station tables (`obs/station_meta.json`).
- **AWDB times:** AWDB hourly times are PST. This was checked: the AWDB series matches IEM's UTC SHEF series exactly at
  +8 h, over 14 hours for each SNOTEL. The script converts them.
- **Excluded:**
  - The NMDOT road-weather sensors (RWIS) inside the box: I-25 at Rowe, NM 599 at I-25, US 285 at Tesuque and NM 502
    at Pojoaque. They are roadside sensors with irregular reports.
  - The other `NM_DCP` sites in the box, which report no air temperature.
  - COOP stations, which give daily extremes only.
- **No personal information was sent.** Requests used a generic user agent.

### 7 am MST (14 UTC): pending

Model values at the nearest cell (°F). The observations were not yet available when this ran.

| Station | Raw | M1 | M2 | M2 30 m |
|---|---|---|---|---|
| Santa Fe airport | 23.7 | 24.3 | 24.4 | 24.4 |
| Santa Fe SNOTEL | 10.9 | 11.4 | 10.3 | 9.5 |
| Elk Cabin SNOTEL | 17.5 | 18.0 | 18.2 | 19.4 |
| Santa Fe Watershed RAWS | 20.4 | 19.6 | 18.9 | 18.7 |

**To complete the check:**
- **When to run:**
  - After about 15 UTC 6 Dec for KSAF and AWDB.
  - IEM's SHEF copy of the SNOTEL data runs about 10 h late. AWDB is used first.
  - The RAWS SHEF feed was about 1–7 h late on 5–6 Dec.
- **Command:**
  `cd /home/christopherren/santa_fe_woof && /home/christopherren/sw_rain_2026/.venv/bin/python -I scripts/nest_stills/make_postproc.py --fetch-obs --round 4 --only numbers,stations`.
- **What it updates:** `tables.md`, `numbers.json` and `stations.png`. `stations.png` gains a 7 am block, and the
  previous version moves to `previous/`.

### Plumbing test: 11 pm MST Sat 5 Dec (06 UTC)

This is the latest on-hour frame with observations at all four stations.

![stations](stations.png)

| Station | Elev. (m) | Model cell (m) | Obs (°F) | Obs time, source | Raw | M1 | M2 | M2 30 m |
|---|---|---|---|---|---|---|---|---|
| Santa Fe airport | 1934 | 1920 | 23.0 | 2026-12-06T05:53Z (−7 min), IEM ASOS METAR | 26.7 | 27.1 | 27.6 | 27.6 |
| Santa Fe SNOTEL | 3499 | 3409 | 10.2 | 2026-12-06T06:00Z (+0 min), NRCS AWDB TOBS | 10.3 | 10.3 | 10.3 | 9.0 |
| Elk Cabin SNOTEL | 2505 | 2555 | 24.4 | 2026-12-06T06:00Z (+0 min), NRCS AWDB TOBS | 21.9 | 20.5 | 20.3 | 21.0 |
| Santa Fe Watershed RAWS | 2600 | 2640 | 25.0 | 2026-12-06T05:53Z (−7 min), IEM SHEF TAIRGZZ | 21.3 | 21.4 | 21.0 | 21.0 |

- **The artefact is weak at this hour:** residual s.d. 1.30 °F.
- **What the methods did:** they moved the station values by at most 1.6 °F, mostly away from the observations.
  - Elk Cabin: from 2.5 °F too cold to 3.4–4.1 °F too cold.
  - KSAF: from 3.7 °F too warm to 4.1–4.6 °F too warm.
  - SNOTEL 922: unchanged at 333 m; the 30 m value is 1.2 °F too cold.
  - The RAWS: within 0.4 °F of raw.
- **This is not evidence about the 7 am fix.** It has four stations, one hour, and no blocks to remove. It shows only
  that the fetch, matching and comparison work end to end.
- **The 7 am check will be no stronger:** 2–4 stations on one morning is an illustration, not validation. What the
  stations can test at 7 am:
  - **Elk Cabin** is the one station in block-affected air. Its cell is calm (0.8 m/s) and 2.6 °F cold for its height.
    The methods warm it by 0.5 °F (M1), 0.7 °F (M2) and 1.9 °F (M2 at 30 m), so its observation is the most direct test
    available.
  - **Santa Fe SNOTEL** is inside the zoom, 3 km from the ski base. Its cell is windy (7.9 m/s) and 4.2 °F warm for its
    height.
  - **The ski base** has no station.

## QA rounds

All rounds were rendered headlessly. Every PNG was opened at full size, with full-resolution crops of small text. The
scale bar is asserted geodesically (to within 0.2 %) at the centre of each view, and the north arrow is asserted to
within 1° of the map's vertical; both passed on every render. Colour limits are shared within each figure:
- before/after: −5 to 31 °F, fitted to all three fields;
- zoom: −5 to 24 °F, fitted to the zoom area plus 1 km on all three fields;
- 30 m map: −5 to 31 °F, the same limits as raw;
- removed: ±8 °F, symmetric, both ends saturating.

1. **Round 1.** The text gate failed on `metrics` (the "5.2" label ran off the canvas) and on `stations` (the RAWS name
   collided with its height difference; the header collided with the time label). Inspection also found:
   - On the zoom, the solid place marker sat exactly on the ski-base cell and hid the one-cell cold spot the figure is
     about. With bilinear display the single cell was hard to read at all.
   - The zoom locator had no label and no scale bar of its own.
   - The metrics value labels crowded the neighbouring panels.
   - The stations chart lacked a °F unit and had spare white space.
2. **Round 2.** Fixes:
   - The zoom now shows native 333 m cells (nearest cell; each square is one model cell) with hollow markers, and the
     locator gained a label and its own 10 km bar.
   - The metrics panels now reserve space for the labels.
   - The stations chart has a separate height column, a °F unit and less white space.
   - Pecos was added to `removed.png` so the cooled valley can be found.
   - Text gate passed on all eight renders. A crop confirmed the base cell shows through the hollow diamond. The
     locator crop is legible.
3. **Round 3.** The stations column header now reads "Cell − site height". Rendered with `--strict`; the text gate
   passed on all eight. Crops of the 30 m labels near the peaks, the stations header and the phone key were checked.

## Limits of both methods

- **M1 cannot tell a real 1 km hollow from an artefact.** The 1 km Gaussian treats both alike. Here it cut the domain's
  floors-minus-ridges contrast by a quarter. It also spreads any one-cell feature, real or not, over about 1 km.
- **M2 assumes terrain explains the real structure.** Everything that height and 2 km TPI cannot explain inside 5 km is
  dropped. That includes land-cover contrasts (the ski-base cell), urban warmth (−0.65 °F on urban cells), snow edges,
  and valleys that are warm or cold for non-terrain reasons (the strip south of Pecos, cooled by up to 5.9 °F). At
  7 am, terrain explains only about a third of the within-window variance. If some of the dropped two-thirds is real,
  M2 removes it.
- **Neither method touches calm-cold structure wider than about 5 km.** Its residual still correlates with wind
  (r = 0.55 and 0.47).
- **Both are statistical cosmetics on one forecast frame.** They make the field look like what terrain predicts. They
  do not make it more accurate, and nothing here shows that they do. The nest is also in the boundary-layer gray zone
  (see the run's toml), so sub-kilometre structure is "indicative rather than quantitative" before any
  post-processing.

## References

- Daly, C., M. Halbleib, J. I. Smith, W. P. Gibson, M. K. Doggett, G. H. Taylor, J. Curtis and P. P. Pasteris, 2008:
  Physiographically sensitive mapping of climatological temperature and precipitation across the conterminous United
  States. *Int. J. Climatol.*, 28, 2031–2064.
- Daly, C., D. R. Conklin and M. H. Unsworth, 2010: Local atmospheric decoupling in complex topography alters
  climate change impacts. *Int. J. Climatol.*, 30, 1857–1864.
- Liston, G. E. and K. Elder, 2006: A meteorological distribution system for high-resolution terrestrial modeling
  (MicroMet). *J. Hydrometeor.*, 7, 217–234.
- Weiss, A., 2001: Topographic position and landforms analysis. Poster, ESRI User Conference, San Diego.
- Guisan, A., S. B. Weiss and A. D. Weiss, 1999: GLM versus CCA spatial modeling of plant species distribution.
  *Plant Ecology*, 143, 107–122.
