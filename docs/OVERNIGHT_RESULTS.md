# Overnight physics tests: results

6 December 2026, written about 9:45 am MST. Case: the Santa Fe 1 km + 333 m nest, HRRR 00Z cycle (5 pm MST Sat 5 Dec),
15 h to 8 am MST Sun 6 Dec, WOOF-ArWen 1.2.2. Every number below comes from
`figures/overnight/numbers.json`, which `scripts/overnight/analyse.py` computes from the run folders in
`pilot/overnight/`. All clock times are MST. "Forecast" means model output; "observed" means station data.
This is one night and a few stations: treat it as an illustration, not a verdict.

## In short

1. **The RUC crash is on the 333 m grid, not on the 1 km parent.** This overturns the 1 am hypothesis. Both HRRR-suite
   runs (t4 and t5) blow up in the same column. It is a strip of 9 to 12 cells 7.4 km east of Lake Peak, about 2,950 m
   up, in evergreen forest on loam soil.
   - The column starts with 16–21 kg m⁻² of snow (SNODAS) on a top soil layer that is at −7.5 °C but holds no ice:
     all its water is liquid.
   - By 7 pm its skin temperature is 374 K (213 °F) and its sensible heat flux 5.8 kW m⁻². The model stops 2 min 50 s
     later with "transp must be finite".
   - The 100 m land data is not the cause. The 1 km grid stays physical.
2. **The blocky cold cells are a 2 m diagnostic effect.** The air at the lowest model level (8 m) is smooth in every
   run: its residual s.d. is 1.0–1.1 °F at 7 am, against 3.6 °F for T2. In calm cells, T2 is 6–7 °F colder than the
   8 m air (YSU and MYNN).
   - MYNN barely helps: s.d. 3.3 °F.
   - MYJ removes most of the blockiness: s.d. 1.4 °F, 95th-percentile neighbour jump 1.7 °F against 5.1 °F. Its 2 m
     value stays close to the 8 m air. It is not more accurate at the stations, though.
3. **Land cover changes the city by 1.5–2 °F and little else.**
   - Cells that become urban warm by +1.5 °F (standard land) and +2.1 °F (NLCD) at 7 am.
   - Cells that stop being urban cool by 1.1–2.3 °F.
   - Basin floors and the whole domain move by less than 0.15 °F on average.
4. **At the stations, the five finished runs are indistinguishable.** All are about 3 °F too warm at the 16 citizen
   stations. HRRR 3 km is closer there (+1.7 °F), but much worse at the airport (+6.7 against +3.4 °F).
   - Observed: two calm mountain sites, Elk Cabin SNOTEL and the Watershed RAWS, cooled 7–8 °F between 4 and 7 am.
   - Forecast: no run captured that drop at those points.
5. **No GPU dependence.** Physics B is bit-identical on an L4 (pilot/nest_b) and an A40 (t1). The HRRR suite is
   bit-identical on an A40 and an RTX 3090, up to the same failing step.

## 1. What ran

| Test | Change against t1 | Result | GPU | Setup | Start state + child init | Forecast wall | s/step d01 / d02 | Cost (final pod) |
|---|---|---|---|---|---|---|---|---|
| t1 Reference | none (physics B, 100 m CGLC land) | finished 15 h | A40 | 110 s | 338 + 563 s | 2,077 s | 0.0445 / 0.0445 | $0.54 |
| t2 MYNN | MYNN PBL + MYNN surface layer | finished | RTX 3090 | 131 s | 377 + 131 s | 2,598 s | 0.0539 / 0.0537 | $0.48 |
| t3 MYJ | MYJ PBL + Eta surface layer | finished | RTX 3090 | 122 s | 375 + 110 s | 2,365 s | 0.0519 / 0.0518 | $0.45 |
| t4 HRRR suite, standard land | mp28, MYNN-GSD, RUC, RRTMG + 30″ land/soil | **failed at 7:02:50 pm** (step 5,893) | RTX 3090 | 144 s | 391 + 22 s | 505 s | 0.0715 / 0.0710 | $0.18 |
| t5 HRRR suite, 100 m land | 3 h, every checkpoint | **failed at 7:02:50 pm** (step 5,893), twice | A40, then RTX 3090 | 128 s | 148 + 189 s | 463 s | 0.0712 / 0.0706 | $0.16 (+ $0.26 attempt 1) |
| t6 Standard land | 30″ MODIS land cover + soil | finished | RTX 3090 | 157 s | 269 + 19 s | 2,526 s | 0.0499 / 0.0499 | $0.46 |
| t7 Urban canopy | SLUCM / BEP | **not run** (refused, see §7) | — | — | — | — | — | $0.19 in 3 attempts |
| t8 NLCD land | Annual NLCD 30 m land cover | finished | A40 | 107 s | 177 + 28 s | 1,965 s | 0.0421 / 0.0427 | $0.43 |

- **Total spend:** $3.45 over 16 pods, from the orchestrator log (rate × age). The status files sum to $3.41; the
  difference is t8's first pod, which no status file lists.
- **Failed attempts:**
  - t4 and t6 attempt 1 stopped at `woof check`: "[static.highres] … missing required key(s) ['cache_root']".
  - t8 attempts 1–3 were urban variants, refused like t7.
- **Child init varies a lot** (19–563 s): t1 and t5 fetched data and compiled kernels cold.
- **t1 reproduces pilot/nest_b exactly.** All 15 shared fields are bit-identical in every frame, on both grids.
- **The failing runs end with:**

  ```
  d01 2026-12-06_02:02:50 woof: domain end, 1474 steps
  d02 2026-12-06_02:02:45 woof: domain end, 4419 steps
  woof: FAIL INCOMPLETE SIMULATION, 5893 steps, 504.7 wall seconds
  prepare: the forecast failed (ValueError: transp must be finite); stopping the preparation
  ```

  - In model time that is d01 at 7:02:50 pm and d02 at 7:02:45 pm.
  - The last timing line is d01's step 1,474. d02's next step (4,420) never reports, so the log puts the failure in
    d02's step too.
- **t6 and t8 are not pure land-cover changes.** The explicit `[static.highres]` block that the patch writes also
  resamples the 30 m terrain differently from the default.
  - The terrain differs from t1 in every cell of both grids. On d02 the mean is −2.7 m, the 1st–99th percentile
    −15.0 to +1.2 m, and the largest change 20.7 m. On d01 the largest change is 17.6 m.
  - t4 has the same terrain change against t5.
  - t8 (`fields = "all"`) also replaces land cover on the **1 km grid**: 51 % of d01 classes and 42 % of d01 soil
    classes change. t6 leaves d01 land unchanged.

## 2. Blockiness through the night

![Blockiness](../figures/overnight/c_block.png)

**How it is measured:**
- **Cells:** the 6,489 cells above 2,500 m on the 333 m grid; the mask is the same for every test.
- **s.d.:** T2 minus a linear fit on height.
- **r:** the correlation of that residual with 10 m wind speed.
- **Jump:** the 95th percentile of |ΔT2| between 4-neighbour cells that are both above 2,500 m and within 50 m of each
  other in height.
- **Dashed line:** the same three numbers for the reference's lowest-level air temperature (8.1 m above ground).

| Test | 7 am s.d. (°F) | 7 am r | 7 am jump p95 (°F) | 7 am largest jump (°F) | Mean 4–7 am s.d. | Mean 8 pm–3 am s.d. | 8 am s.d. |
|---|---|---|---|---|---|---|---|
| Reference | 3.56 | 0.68 | 5.06 | 14.6 | 3.26 | 1.12 | 1.35 |
| MYNN | 3.34 | 0.65 | 4.84 | 16.8 | 3.00 | 1.10 | 1.24 |
| MYJ | 1.43 | 0.46 | 1.68 | 5.6 | 1.29 | 0.71 | 1.11 |
| Standard land | 3.50 | 0.71 | 4.90 | 14.7 | 3.20 | 1.10 | 1.23 |
| NLCD land | 3.55 | 0.69 | 5.09 | 15.1 | 3.24 | 1.16 | 1.34 |
| Reference, 8 m air | 1.07 | 0.21 | 0.95 | | | | |

- **The reference matches the brief** (3.6 °F, r = 0.68 at 7 am).
- **When the blocks appear:** suddenly, between 3 and 4 am. They last until sunrise and are gone by 8 am.
- **HRRR-suite runs at 7 pm** (their last frame): t4 s.d. 1.24 °F, r −0.02; t5 1.08 °F, r 0.00. The reference at 7 pm
  is 1.71 °F, r 0.32. That is too early to say anything about dawn.

## 3. Decoupling: 7 am, mountain cells

The calm class is 10 m speed below 1 m/s; the windy class is 3 m/s or more. The lowest model level is 8.1 m above
the ground.

| Test | Calm cells | T2 − T(8 m), calm / windy (°F) | TSK − T2, calm / windy (°F) | UST, calm / windy (m/s) | HFX, calm / windy (W m⁻²) | 8 m air residual s.d. (°F) |
|---|---|---|---|---|---|---|
| Reference (YSU, MM5) | 182 (2.8 %) | −6.3 / −2.0 | −7.2 / −5.4 | 0.10 / 0.51 | −15 / −50 | 1.07 |
| MYNN | 194 (3.0 %) | −7.0 / −1.5 | −9.9 / −5.0 | 0.012 / 0.56 | −2 / −55 | 1.02 |
| MYJ (Eta) | 330 (5.1 %) | −1.5 / −0.9 | −13.0 / −4.0 | 0.04 / 0.60 | −5 / −61 | 1.10 |
| Standard land | 170 (2.6 %) | −6.6 / −1.9 | −7.5 / −5.2 | 0.10 / 0.53 | −15 / −50 | 1.06 |
| NLCD land | 157 (2.4 %) | −6.3 / −2.0 | −7.2 / −5.4 | 0.10 / 0.51 | −15 / −50 | 1.06 |

- **The air itself is not blocky.** The 8 m air has the same smooth structure in all five runs. The blocks come from
  how each surface layer turns the 8 m air and the skin into a 2 m temperature when the wind drops.
  - In YSU/MM5 and MYNN, T2 in calm cells sits 6–7 °F below the 8 m air.
  - In MYJ (Eta), the skin is even colder (TSK − T2 −13 °F in calm cells), but T2 stays within 1.5 °F of the 8 m
    air. That is why MYJ's T2 map is smooth.
- **Friction velocity:** MM5's u* in calm cells sits on 0.10 m/s, which looks like a floor. MYNN goes down to 0.012.
- **Night means (7 pm–8 am), T2 − T(8 m), calm / windy:** reference −2.6 / −0.5 °F; MYNN −3.5 / −0.3; MYJ −0.4 / −0.2.
- **Missing fields:** BR, REGIME, ZOL, MOL and ZNT were not written by WOOF. RMOL appears only in t2 (and t4/t5). So the
  stability itself cannot be compared directly.
- **Real decoupling also happened**, at two calm mountain sites (§6, observed):
  - Elk Cabin SNOTEL fell from 20.5 °F at 4 am to 12.9 °F at 7 am.
  - The Watershed RAWS fell from 22 to 15 °F as its observed wind dropped to 1 mph.
  - The forecast stayed 5–6 °F too warm at both. At Elk Cabin the model is calm at 7 am (0.4–1.5 m/s), but its 2 m
    air is only 2.6–2.8 °F below the 8 m air (0.3 °F in MYJ). At the RAWS the model wind is 5.5–8 m/s.
  - So the blocks are misplaced and cell-random, not simply too strong.

## 4. Named points

![Named points](../figures/overnight/e_points.png)

Model T2 is interpolated bilinearly at each place on the 333 m grid. HRRR 3 km is moved to the 333 m ground at
6.5 K/km. Every panel has the same vertical span.

| 7 am, °F | Reference | MYNN | MYJ | Standard land | NLCD land | HRRR 3 km |
|---|---|---|---|---|---|---|
| Santa Fe Plaza | 26.2 | 26.2 | 25.7 | 27.0 | 26.6 | 23.9 |
| Eldorado | 23.1 | 23.5 | 22.8 | 22.5 | 23.2 | 24.1 |
| La Cienega | 24.5 | 25.2 | 23.9 | 24.3 | 24.6 | 29.4 |
| Tesuque | 23.0 | 23.6 | 23.4 | 21.7 | 23.8 | 23.4 |
| Ski Santa Fe base | 4.7 | 6.6 | 9.4 | 12.8 | 12.6 | 11.7 |
| Lake Peak | 5.3 | 5.5 | 5.7 | 6.2 | 4.5 | 7.3 |
| Santa Fe Baldy | 5.9 | 5.7 | 5.5 | 5.9 | 5.8 | 5.8 |

- **The ski base is the calm-cell point.** A block switches on there before dawn:
  - the reference drops 8.2 °F in 15 minutes (3:45 to 4 am);
  - MYNN drops 6.0 °F (3:30 to 3:45 am);
  - MYJ drops 2.6 °F;
  - the two land-cover runs have no such drop and stay near 12 °F.
  - So the ski-base forecast swings by 8 °F on changes that do not touch the base's own physics.
- The same cell also dips to 4–7 °F around 5:45–6 pm in every run except MYJ (11 °F).

## 5. City and land cover

![Land and temperature change](../figures/overnight/f_land.png)

**t6 (standard 30″ land against the 100 m CGLC reference):**
- **Classes:** 64 % of 333 m cells change class (14,405); 40 % change soil class.
- **Urban cells:** 487 → 854.
  - 582 cells become urban and 215 stop being urban.
  - Mostly the 30″ product paints a solid urban block over the north and east of the city. The 100 m product puts
    urban along the southwest corridor instead.

**t8 (NLCD 30 m):**
- **Classes:** 45 % of cells change class (10,063); d02 soil is unchanged.
- **Urban cells:** 487 → 790. 336 cells become urban, mostly thin lines of roads and development, and only 33 stop being
  urban.

**Change in T2 against the reference (°F):**

| Cells | t6 7 am | t6 night mean | t8 7 am | t8 night mean |
|---|---|---|---|---|
| Became urban | +1.50 (582) | +0.97 | +2.13 (336) | +1.25 |
| No longer urban | −2.27 (215) | −2.15 | −1.09 (33) | −0.84 |
| Urban in both | +0.53 (272) | +0.18 | +0.19 (454) | +0.10 |
| Basin floors | −0.05 (1,378) | −0.06 | +0.13 (1,378) | +0.04 |
| Mountain (> 2,500 m) | +0.15 | | +0.17 | |
| Whole domain | −0.11 | −0.07 | +0.08 | |

- **Noise for scale:** MYNN changes no land, and its urban cells move −0.08 °F at 7 am. Cells whose class did not change
  in t6 move 0.00 °F on average, with an s.d. of 1.4 °F.
- **Basin floors** are cells below 2,300 m with slope under 3° and TPI under −10 m (7 × 7 cells, 2.3 km).
- **What it means:**
  - The urban class adds about 1.5–2 °F to a cell's night temperature, at least where it is new.
  - The basins and the mountain do not respond to the land-cover source beyond the chaotic calm-cell noise.
- **Urban fraction maps are not possible.** FRC_URB2D was not written, because there was no urban physics. The maps
  show class changes instead.

![7 am temperature, five runs](../figures/overnight/a_t2.png)

![7 am difference against the reference](../figures/overnight/b_diff.png)

- **The MYJ panel is the main departure.** It is several °F warmer in the high north-east and on the eastern
  mountains (+1.38 °F mean above 2,500 m).
- **One warm MYJ cell:** a single lake cell (class 21) reads 34.8 °F at 7 am. It sets the top of the shared scale.

## 6. Stations, 7 pm to 8 am

![Station errors](../figures/overnight/d_obs.png)

**Sources:**
- **KSAF** from IEM ASOS: routine METARs at :53, −7 min.
- **SNOTEL 922 and 921** from NRCS AWDB hourly TOBS. AWDB times are PST, converted with +8 h. The IEM SHEF copy agrees
  value for value once its times are read as UTC.
- **Santa Fe Watershed RAWS (SFWN5)** from IEM SHEF.
- **Citizen stations:** CWOP (APRSWXNET) from the MADIS public mesonet files. 15 hourly files, 6 pm to 8 am, gave 2,479
  records inside the 333 m frame. Rules:
  - keep MADIS QC flags V/S/C/G;
  - stations more than 1.7 km inside the frame edge;
  - published elevation within 100 m of the 30 m DEM;
  - at least 10 of the 14 hours.
  - This leaves 16 CWOP stations and 3 other MesoWest stations. Dropped: E7930 (no QC-passed data), NM015 and NM017 (5
    and 7 hours), NM018 (elevation 0).
- **Fetching:** generic user agent, no personal details. The KSAF, SNOTEL and RAWS files are the ones
  `make_postproc.py --fetch-obs` fetched at 9:09 am MST.

**Method:**
- **Pairing:** the observation nearest each hour, within ±30 min; 14 hours, 7 pm to 8 am.
- **Model value:** T2 and ground height interpolated bilinearly, then moved to the station's height at 6.5 K/km
  (WOOF's scoreboard rule). No station exceeded the 500 m cap. The largest gap was HRRR at Elk Cabin, +241 m.
- **Error bars:** single stations use a moving-block bootstrap over hours (3 h blocks). The citizen group is
  bootstrapped over stations.

**Bias / mean absolute error (°F; + is forecast too warm):**

| Station | Elev. (m) | Hours | Reference | MYNN | MYJ | Standard land | NLCD land | HRRR 3 km |
|---|---|---|---|---|---|---|---|---|
| Santa Fe airport (KSAF) | 1,934 | 14 | +3.4 / 3.4 | +3.7 / 3.7 | +3.7 / 3.7 | +3.4 / 3.4 | +4.6 / 4.6 | +6.7 / 6.7 |
| Santa Fe SNOTEL 922 | 3,499 | 14 | +0.3 / 0.8 | +0.2 / 0.7 | +0.3 / 0.5 | +0.3 / 0.8 | +0.3 / 0.8 | +0.3 / 0.9 |
| Elk Cabin SNOTEL 921 | 2,505 | 14 | +0.9 / 3.0 | +1.6 / 2.5 | +1.5 / 2.7 | +0.8 / 3.2 | +0.7 / 3.3 | +0.5 / 3.1 |
| Watershed RAWS SFWN5 | 2,600 | 14 | −1.2 / 3.4 | −1.0 / 3.4 | −1.7 / 3.8 | −1.2 / 3.4 | −1.2 / 3.5 | −2.5 / 3.5 |
| Citizen stations, mean of 16 | 1,710–2,346 | 10–14 each | +3.0 / 3.2 | +3.2 / 3.3 | +2.7 / 2.8 | +2.7 / 3.0 | +3.0 / 3.2 | +1.7 / 2.4 |
| MesoWest 09NMC | 2,081 | 14 | +0.9 / 1.2 | +1.0 / 1.5 | +0.5 / 1.3 | +0.2 / 1.1 | +0.9 / 1.3 | −0.6 / 1.4 |
| MesoWest NM012 | 2,068 | 14 | +0.7 / 3.2 | +0.7 / 3.0 | +0.7 / 3.1 | +1.3 / 3.0 | +2.0 / 3.2 | +0.7 / 3.3 |
| MesoWest NMC84 | 1,945 | 14 | +4.6 / 4.6 | +4.6 / 4.6 | +4.0 / 4.0 | +2.7 / 2.7 | +4.7 / 4.7 | +5.8 / 5.8 |

- **Citizen-group 95 % intervals for the bias:** reference 2.3–3.7 °F, MYJ 2.1–3.4, HRRR 0.7–2.9.
- **The five runs overlap everywhere.** No physics or land choice is separated from the others on this night.
- **HRRR is nearer the citizen stations,** which sit mostly in town and on the basin. It is far worse at the airport.
- **Citizen-station caveats:** sensors may be on houses and walls, which favours warm readings at night, and their
  heights are not standard.
- **The RAWS location is uncertain.**
  - IEM gives 35.6739 N, 105.8664 W, 2,600 m; the 30 m DEM there is 2,650 m.
  - MADIS gives 35.6869 N, 105.8603 W, 2,362 m, 1.5 km away; the DEM there is 2,358 m.
  - With MADIS's position, the RAWS bias flips from about −1.2 to +2.1 °F for the reference (HRRR +0.3).
  - The table uses IEM, as `make_postproc.py` does.
- **7 am, reference forecast against observation:**
  - KSAF: 23.7 against 22.0 °F.
  - SNOTEL 922: 10.0 against 8.4.
  - Elk Cabin: 18.1 against 12.9.
  - RAWS: 20.7 against 15.0.
  - HRRR is 28.1, 10.6, 18.8 and 16.9 °F.

**Post-processing station check** (`make_postproc.py --fetch-obs --round 4 --only numbers,stations`, raw cell values,
no height adjustment, 7 am, n = 4 stations):

| | Raw 333 m | Height-aware smoothing (M1) | Terrain regression (M2) | M2 on the 30 m DEM |
|---|---|---|---|---|
| KSAF (obs 22.0) | +1.7 | +2.3 | +2.4 | +2.4 |
| SNOTEL 922 (obs 8.4) | +2.5 | +3.0 | +1.9 | +1.1 |
| Elk Cabin (obs 12.9) | +4.6 | +5.1 | +5.3 | +6.5 |
| Watershed RAWS (obs 15.0) | +5.4 | +4.6 | +3.9 | +3.7 |
| Mean absolute error | 3.55 | 3.75 | 3.37 | 3.42 |

- **Neither method changes the station picture.** Both remove the cell-to-cell blocks (residual s.d. 3.56 → 2.36 /
  1.96 °F), but all versions are 2–6 °F too warm where it got coldest. Four stations at one hour cannot rank them.
- **Outputs:** `figures/nest_stills/postproc/tables.md` and `figures/nest_stills/postproc/stations.png`. The previous
  round was kept as `previous/stations_r3.png`.

## 7. The RUC crash

![RUC failure](../figures/overnight/g_crash.png)

### Where it failed

**Every failing cell is on the 333 m grid.**
- **Last saved frame (7 pm):**
  - t5: 9 cells with skin temperature above 290 K. The worst is cell (row 104, col 122), 373.9 K.
  - t4: 12 cells. The worst is cell (105, 122), 373.5 K.
- **Worst cell in t5:**
  - 35.786 N, 105.689 W, model height 2,946 m, 7.4 km east of Lake Peak;
  - land class 1 (evergreen needleleaf forest), soil class 6 (loam), vegetation 60 %, LAI 0.89.
- **The failing strip:** rows 103–110, columns 121–123, a north–south line about 2.7 km long.
- **The 1 km grid stays physical in both runs.** Its warmest skin is 286.3 K, at a water cell.

### Fields in the worst cell (t5)

| | 5:00 | 6:00 | 6:15 | 6:30 | 6:45 | 7:00 pm |
|---|---|---|---|---|---|---|
| Skin temperature (K) | 265.5 | 261.8 | 264.9 | 264.9 | 273.5 | **373.9** |
| Sensible heat (W m⁻²) | 0 | −10 | −30 | −28 | +215 | **+5,306** |
| Latent heat (W m⁻²) | 0 | −1 | +7 | +7 | +57 | **+15,487** |
| Ground heat (W m⁻²) | 0 | +18 | +57 | +8 | −251 | **−3,639** |
| Top soil temperature (K) | 265.7 | 268.0 | 265.0 | 267.4 | 273.7 | **339.2** |
| Downward longwave (W m⁻²) | 300 | 191 | 191 | 214 | 270 | 272 |

- **The onset:** the column starts to oscillate after 6 pm. It runs away between 6:45 and 7 pm, just as cloud arrives
  (downward longwave jumps from 214 to 270 W m⁻²).
- **The Noah reference is fine:** its skin in the same cells stays at 256–266 K.

### Why these cells

**The start state is inconsistent.**
- The top soil layer starts at 265.3–266.0 K (−7.5 °C) with no ice at all: SMFR3D = 0, liquid = total = 0.107–0.110.
- Snow sits on top: 16–21 kg m⁻² SWE, 9–11 cm deep, about 50 % cover.

**The combination of snow and ice-free frozen soil is what fails:**

| Start state (t5, 333 m land cells) | Cells | Failed by 7 pm |
|---|---|---|
| Top soil below 271 K and ice-free, snow ≥ 10 kg m⁻² | 15 | 8 |
| Same, snow 0–10 kg m⁻² | 171 | 0 |
| Same, no snow | 1,898 | 0 |
| Top soil with ice, snow ≥ 10 kg m⁻² | 2,549 | 1 (a neighbour of the strip) |
| Top soil with ice, snow < 10 kg m⁻² | 17,721 | 0 |

- **t4 gives the same picture:** 16 cells with snow on ice-free frozen soil, 10 of them failed; 2,548 with ice, 2
  failed.
- **The 1 km grid has the same ice-free frozen top soil** (974 cells, including the cells under the strip). But its snow
  there is only 1–1.6 kg m⁻², and it has no cell with 10 kg m⁻² or more on ice-free soil. That fits the 48 h
  single-domain 1 km pilot with the HRRR suite not failing. That pilot also started from a different cycle (18Z).

### Why t4 and t5 fail at the same step

- **The land data is not what they share.** The brief's premise that "d01 is identical" is false:
  - t4's terrain differs from t5's in all but one d01 cell (up to 17.6 m);
  - d01 T2 differs by up to 2.1 K by 7 pm.
  - Land class even differs at 4 of t4's 12 failing cells: class 5 (mixed forest) in t4, class 1 in t5.
- **What they share is the start state at the failing cells.** The snow (SNODAS) and the soil temperature, moisture and
  ice (HRRR) agree to within 0.11 K, 0 moisture and 0.0003 ice.
- **The runaway is local and fast,** so the small atmospheric differences do not move the failing step.

### Health-debug and GPUs

- **Health-debug was not obtained.** `woof go --restart … --health-debug` was refused on this route: "--health-debug
  controls WRF-input execution; this CONFIG route would not consume it. Add --wrfinput DIR". So the cell above comes from
  the saved fields, not from WOOF's own diagnosis.
- **Physics B: bit-identical across GPUs.** L4 (pilot/nest_b) and A40 (t1) agree over 15 h.
- **HRRR suite + 100 m land: bit-identical across GPUs.** A40 (t5 attempt 1) and RTX 3090 (t5) agree to 7 pm and fail
  at the same step, 5,893.
- **The earlier Colab L4 failure at 6:55:41 pm was a different suite:** Thompson mp8 + MYNN + RUC + RTE-RRTMGP. Its
  different time is therefore not a GPU effect.
- **The L4 physics-A time cannot be checked.** Physics A is the same HRRR suite and config as t5. Its launch log was not
  kept, and `pilot/nest_b/go_a.log` has no model time. If it really failed at 6:55 pm, the HRRR-suite path would differ
  between L4 and A40/3090 although physics B does not. A 3 h t5 rerun on an L4 (about 10 min) would settle it.

### Differences from the 48 h pilot that did not fail

- nested route against a single domain;
- 5 s pinned parent step (1.667 s on d02) against an adaptive one;
- 333 m SNODAS snow against 1 km;
- 00Z against 18Z start;
- domain extent.

The fields point at the 333 m snow on ice-free frozen soil. The time step is not ruled out as a contributor.

## 8. Urban canopy (t7): why it could not run

- **SLUCM** (attempt 1) was refused at planning. The commercial canopy (URBPARM class 3, ZDC + Z0C + 2 m = 10.2 m)
  reaches the first model level, which is 8.9 m above ground in the base state. WRF would stop at step 1
  (module_sf_urban.F:825).
- **BEP** (attempt 2) was refused because the HRRR route's emitted namelists (sf_urban_physics = 0) must match the TOML.
- **BEP with patched namelists** (attempt 3) passed the plan. The native hierarchy stage then refused it: "native
  hierarchy namelist is outside the certified raw runtime contract: &physics/sf_urban_physics expected [0, 0], got
  [2, 2]".
- **Options for the city:**
  1. a single-domain run on a non-HRRR route;
  2. WOOF's WRF-input route (`--wrfinput`), which is also the route where `--health-debug` works;
  3. asking the WOOF developers to certify sf_urban_physics = 2 on the nested HRRR route;
  4. deepening the first layer to 23 m or more for SLUCM (eta_levels[1] ≤ 0.9972). This costs vertical resolution
     near the ground, where the decoupling lives.

## 9. Recommendation

**Production settings for now:**
- **Physics:** keep physics B with the default 100 m land.
  - It is the only suite that finished on the nested route in every form tried.
  - Nothing tested was better at the stations.
  - Standard 30″ land and NLCD do not improve station errors (NLCD is +1.2 °F worse at KSAF). They mainly move the
    urban mask.
- **Do not use RUC (the HRRR suite) on the nested route** until the start-state problem is fixed.
- **The T2 blocks:** they are a 2 m diagnostic effect in calm cells, not structure in the air.
  - For the public maps, either use MYJ, which gives a smooth T2 with the same station skill tonight, or keep B and
    post-process.
  - On this night neither choice changes the station scores. Choose by a multi-night test, not by this one.

**Next tests, in order:**
1. **RUC start state** (cheap: 3 h runs, about $0.15 each):
   - rerun t5 with the SNODAS snow analysis off (HRRR's own snow);
   - then with initial soil ice made consistent with soil temperature, if WOOF exposes it.
   - If either runs past 7:03 pm, send the WOOF developers the cell, the start state and the 7 pm fields above.
   - Also rerun t5 once on an L4 to settle the physics-A time.
2. **MYJ against B on more nights,** scored against Elk Cabin, the Watershed RAWS and the citizen stations, with T2 and
   the 8 m temperature both kept:
   - two or three clear, calm nights from the hindcast list;
   - pre-register the score: night-minimum MAE at the calm sites.
3. **A product test:** score B's 8 m air temperature, moved to 2 m with a fixed lapse rate, against the same stations,
   next to B's T2 and MYJ's T2. It needs no new runs, only kept fields.
4. **Urban canopy** on the `--wrfinput` route, if the city matters to the product (it is +1.5–2 °F in new urban cells).
5. **Keep the Watershed RAWS out of headline scores** until its location is settled (IEM and MADIS disagree by 240 m in
   elevation).

## 10. Follow-up tests, 7 Dec 2026

### Item 3: the 8 m air as the public 2 m temperature (no new runs)

Fails its pre-registered rule; keep T2. Citizen-station MAE +0.50 °F against B's T2 (limit +0.3), KSAF +1.56 °F (limit
+0.5). The 8 m air is warmer than T2 all night, and T2 is already too warm. Full write-up: `docs/PRODUCT_8M_TEST.md`.

### Item 1, test 1: the HRRR suite with the SNODAS snow off (t5-nosnow)

![RUC with and without SNODAS](../figures/overnight/i_ruc_nosnow.png)

- **Run:**
  - t5 exactly (HRRR suite, 100 m land, 3 h from 5 pm MST), with `WOOF_SNOW_ANALYSIS=off` (WOOF's own opt-out), so the
    333 m nest starts from HRRR's snow.
  - RTX 3090, EU-CZ-1, 1,093 s for the forecast; pod deleted after 24 min, about $0.20.
  - All output kept, packed losslessly: `pilot/overnight/t5-nosnow/`, 1.3 GB.
- **It runs to 8 pm without failing.**
  - No 333 m cell's skin passes 290 K at any 15-minute frame. The warmest is 286.3 K, the same water cell as in every run.
  - The crash run's worst cell (104, 122) stays at 262.9–265.6 K: (a) above.
- **The switch did what it says:**
  - the 1 km parent's start is identical;
  - on the 333 m nest the start snow at the failing strip is 1.2–1.8 kg m⁻² instead of SNODAS's 6–21;
  - the start-state class that failed (ice-free frozen top soil under 10 kg m⁻² or more of snow) has 0 cells instead of
    15.
- **So the trigger is the SNODAS snow on those cells**, in the RUC land model. Two further points:
  - **HRRR's own snow is not a usable alternative.** On the 333 m nest it is a thin, nearly even layer (b):
    - 3.2 mm of water and 2.8 cm deep below 2,400 m, where Sentinel-2 on 1 Dec and SNODAS show bare ground;
    - only 6.2 mm above 3,200 m, against SNODAS's 46.6 mm.
    - It also cools the 2 m temperature: −0.8 to −1.7 °F on average below 2,500 m, 5:15–7 pm (the frames both runs
      have).
    - So "SNODAS off" diagnoses the crash; it does not fix it.
  - **This clears 7:03 pm, not the night.** The run is 3 h, the length of the crash test.
- **The soil-ice test (test 2) is not possible in WOOF 1.2.2** and was not run:
  - WOOF has no switch for the starting soil ice.
  - Its RUC cold start (`woof.core.ruc_runtime.ruc_cold_start`, WRF's `ruclsminit`) works out the soil ice and liquid
    water from soil temperature and moisture by RUC's freezing curve, and overwrites whatever the ingest supplied.
  - So "ice-free at −7.5 °C" in these dry cells (total moisture 0.107–0.110) may be RUC's own freezing curve rather
    than a bad input. The §7 wording "inconsistent start state" is therefore an inference, not shown.
- **What this means:**
  - Physics B (Noah) stays the production choice; it runs with SNODAS without trouble.
  - The HRRR suite on the nested route needs a fix in WOOF's RUC handling of deep start snow on cold, dry soil.
    That is for the WOOF developers.
  - Reproducer: the t5 and t5-nosnow configs, the cell, the start state, and this comparison.
- **Numbers:** `figures/overnight/ruc_nosnow.json`. **Script:** `scripts/overnight/compare_nosnow.py --fig`.

## Files, method and QA

- **Script:** `scripts/overnight/analyse.py`. Run it with `--madis-raw DIR` to re-extract MADIS. It imports the map
  helpers from `scripts/nest_stills/make_stills.py` without editing that file.
- **Numbers:** `figures/overnight/numbers.json`.
- **Observations:**
  - `figures/overnight/obs/madis_d02.csv` and `figures/overnight/obs/madis_files.json`;
  - KSAF, SNOTEL and RAWS in `figures/nest_stills/postproc/obs/`;
  - the raw MADIS .gz files were downloaded to a session scratch folder and not kept.
- **Figures** (2400 px PNG, Inter, no headline or source line):
  - (a) `figures/overnight/a_t2.png`
  - (b) `figures/overnight/b_diff.png`
  - (c) `figures/overnight/c_block.png`
  - (d) `figures/overnight/d_obs.png`
  - (e) `figures/overnight/e_points.png`
  - (f) `figures/overnight/f_land.png`
  - (g) `figures/overnight/g_crash.png`
- **Map conventions:**
  - Maps show native 333 m cells (nearest-cell sampling) over the warm pale hillshade, with 10 km scale bars and
    north arrows.
  - Differences use the diverging ramp centred at 0, with symmetric limits shared across panels: ±10 °F in (b), ±6 °F
    in (f). Triangles mark saturation.
  - Temperature levels use viridis with one scale across tests (a).
- **QA:**
  - Each figure went through three or more render–inspect–fix rounds (a–f: 3, g: 5).
  - Fixes included legend overflow, out-of-range tick labels tripping the text gate, 5 km scale bars too short to
    read, a too-loud "other class change" colour, and crash-figure labels lying on the lines.
  - All final renders pass `text_gate`.
  - Earlier renders are in `figures/overnight/previous/`. The first-round files of c, e and g were overwritten by a
    second render in round 2.
  - Small-text crops of (a) and (g) were inspected at full resolution.
- **Asserts in the script:**
  - one geometry for all tests;
  - t1 against nest_b;
  - the brief's 3.6 °F / r = 0.68 reference values;
  - the HRRR cycle.
