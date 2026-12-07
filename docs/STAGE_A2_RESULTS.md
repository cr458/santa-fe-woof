# Stage A2: can one terrain-aware correction be trusted between stations?

6 December 2026.
- **Scripts:** scripts/stage_a2/ (terrain.py, model.py, fetch_map_day.py, figures.py).
- **Results:** results/stage_a2/scores.csv and summary.json.
- **Figures:** figures/stage_a2/.

## Finding

One correction shared by all stations, using terrain, makes 2 m temperature slightly better than raw NBM at stations it
never saw: **2.41 against 2.45 °F mean absolute error, a gain of 0.04 °F (95% interval 0.00 to 0.07)**. That is about
one sixth of what a station's own correction gains at that station (0.25 °F, Stage A).

- **Terrain adds a little over the same correction without it,** 0.02 °F (0.00 to 0.03).
- **The cold-pool term behaves as the literature says.** On clear, calm nights, sites low in their surroundings run
  colder than NBM, by 1.2 °F per 100 m below the surrounding mean (0.84 to 1.47).
- **It doesn't yet transfer reliably.** It helps the valley sites relative to the no-terrain version (+0.14 °F,
  0.07 to 0.22), but at those sites it is no better than raw NBM (+0.02, −0.07 to +0.08). It also hurts two high
  stations (Rio Santa Barbara, and Santa Fe by the ski area).

**In short:** with 12 stations, a terrain correction can be trusted in sign and shape, but not yet in size away from
stations. More stations and a better cold-pool measure are what would change that.

## Basis in the literature

All three references were checked on Crossref before citing.

| Choice | Source |
|---|---|
| Fit one regression across stations on predictors known everywhere, then apply it at every grid point, rather than spreading each station's correction by distance | Glahn, B., K. Gilbert, R. Cosgrove, D. P. Ruth and K. Sheets, 2009: The gridding of MOS. *Weather and Forecasting*, 24, 520-529, doi:10.1175/2008WAF2007080.1 |
| Topographic position (a site's height relative to its surroundings) as the predictor of cold-air pooling | Lundquist, J. D., N. Pepin and C. Rochford, 2008: Automated algorithm for mapping regions of cold-air pooling in complex terrain. *J. Geophys. Res.*, 113, doi:10.1029/2008JD009879 |
| Let the cold-pool term act only when the valley air decouples from the flow above (night and light wind) | Daly, C., D. R. Conklin and M. H. Unsworth, 2010: Local atmospheric decoupling in complex topography alters climate change impacts. *Int. J. Climatol.*, 30, 1857-1864, doi:10.1002/joc.2007 |

Lundquist et al. use slope, curvature and elevation percentile at more than one scale. Here only one, simpler measure
(TPI at 2.5 km) was used, fixed in advance.

## Frozen protocol (fixed before any result)

- **Data:** Stage A's matched points, unchanged: 12Z cycles, 1 Dec 2025 to 28 Feb 2026, leads 1-24 h, 12 stations,
  Stage A's QC and matching. 25,146 station-hours.
- **Target:** observation minus raw NBM 2 m temperature (°F).
- **Model C:** one ordinary-least-squares model across all stations and leads, an intercept plus 6 predictors:
  1. HRRR minus NBM (°F);
  2. station elevation minus the mean DEM within 1.25 km, the NBM 2.5 km cell footprint (per 100 m);
  3. TPI: station elevation minus the mean DEM within 2.5 km (per 100 m);
  4. night-and-calm × TPI, where night means the sun is below the horizon at the station and calm means NBM 10 m
     wind is under 2.5 m/s;
  5-6. sin and cos of the local hour (MST).
- **Model B:** the same without terrain (predictors 1, 5 and 6). **A:** raw NBM.
- **At-station reference:** Stage A's per-station model (iii). It needs a station's own history, so it can't be used
  where there is no station.
- **DEM:** AWS Terrain Tiles (Terrarium), zoom 10, resampled to 125 m. Station DEM heights agree with reported
  elevations within 20 m.
- **Cross-validation:** each prediction comes from a model fitted without that station's cluster AND without that
  week. Clusters join stations closer than 10 km, giving 10 clusters:
  - Elk Cabin with Santa Fe SNOTEL (921 + 922);
  - Tres Ritos with Gallegos Peak (1083 + 491);
  - every other station alone.
- **Uncertainty:** moving-block bootstrap over days (7-day blocks, 2,000 resamples), 95% intervals, for paired MAE
  differences and for the coefficients.
- **Primary comparison:** C against A at held-out stations, all stations pooled.

## Results

### Mean absolute error at held-out stations (°F)

| Group | Raw NBM (A) | Shared, no terrain (B) | Shared, terrain (C) | Own-station model (at-station only) |
|---|---|---|---|---|
| All stations | 2.45 | 2.42 | **2.41** | 2.20 |
| Airports | 2.99 | 3.00 | 2.97 | 2.75 |
| SNOTEL | 2.16 | 2.13 | 2.11 | 1.91 |
| Valley sites (Angel Fire, Elk Cabin, Tres Ritos) | 3.81 | 3.93 | 3.79 | 3.59 |
| Other sites | 1.99 | 1.92 | 1.95 | 1.74 |

### Paired gains (positive = less error), 95% intervals

| Comparison | All | Valley sites | Other sites |
|---|---|---|---|
| **C vs raw NBM (primary)** | **+0.04 (0.00 to 0.07)** | +0.02 (−0.07 to 0.08) | +0.05 (0.01 to 0.09) |
| B vs raw NBM | +0.02 (−0.02 to 0.05) | −0.12 (−0.24 to −0.04) | +0.07 (0.04 to 0.10) |
| C vs B (terrain's own value) | +0.02 (0.00 to 0.03) | +0.14 (0.07 to 0.22) | −0.02 (−0.04 to −0.01) |
| Own-station model vs raw NBM | +0.25 (0.18 to 0.37) | +0.22 (0.08 to 0.45) | +0.25 (0.19 to 0.37) |

### By station, C against raw NBM

- **Helped clearly:** Garita Peak +0.14, Quemazon +0.14, Gallegos Peak +0.09, Los Alamos +0.06, Wesner Springs +0.05.
- **Not distinguishable from zero:** Elk Cabin +0.08, Tres Ritos +0.06, Las Vegas +0.04, Santa Fe airport +0.03,
  Santa Fe by the ski area 0.00.
- **Hurt:** Angel Fire −0.07 (wide interval), Rio Santa Barbara −0.14 (−0.29 to 0.00).
- Full intervals are in results/stage_a2/scores.csv.

### Model C coefficients, fitted on all stations (95% intervals)

| Predictor | Coefficient |
|---|---|
| HRRR minus NBM | +0.20 per °F (0.10 to 0.26) |
| Elevation minus NBM footprint mean | +0.07 °F per 100 m (−0.52 to 0.60), not resolved |
| TPI | −0.17 °F per 100 m (−0.61 to 0.51), not resolved |
| **Night-and-calm × TPI** | **+1.20 °F per 100 m (0.84 to 1.47)**, the cold-pool sign |
| sin, cos of local hour | −0.01 (−0.26 to 0.15); +0.27 (−0.03 to 0.53) |

- Night-and-calm held in 22% of station-hours overall. The share varied by station:
  - almost never at Santa Fe SNOTEL (0.3%) or Wesner Springs (1.6%);
  - 36% at Angel Fire and 42% at Los Alamos.

## Plain-language findings

1. **One shared correction transfers, but only a little:** about 0.04 °F, against 0.25 °F for a station's own
   correction. Away from stations, most of what local correction can gain is still out of reach with 12 stations.
2. **The cold-pool physics shows up clearly and with the right sign.** On clear, calm nights, sites below their
   surroundings are colder than NBM. This is the term to build on.
3. **The static terrain terms can't be pinned down from 12 stations.** They harm the two high, exposed SNOTEL sites,
   where NBM wind is rarely calm and only the static terms act.
4. **Angel Fire sits in a broad valley** (the Moreno Valley). Its TPI at 2.5 km is only −13 m, so this measure doesn't
   see it as a cold pool, although it has the largest errors of all. A multi-scale measure (Lundquist et al.) or valley
   depth would.

## Exploratory map (not part of the frozen protocol)

figures/stage_a2/correction_map.png shows what model C, fitted on all stations, adds to NBM at 6 am MST on Saturday
10 January 2026.
- **How the day was chosen:** by a rule fixed before looking. Of the days with calm NBM wind at 7 or more of the 12
  stations at 13 UTC (35 days), it has the coldest NBM frame-mean 2 m temperature (12.0 °F).
- **What it shows:** valleys colder (blue) and ridges and slopes warmer (orange), mostly within ±2 °F. The size is
  not verified between stations (finding 1).
- **Straight edges** come from the night-and-calm switch, which is on or off by NBM's wind on its 2.5 km grid.
- Terrain predictors come from the same 125 m DEM as the stations. NBM and HRRR are interpolated linearly from their
  native grids.

## Caveats

- 12 stations (10 clusters), one winter, 12Z runs only, temperature only.
- Ordinary least squares with 6 predictors, TPI at one scale, and a hard night-and-calm switch.
- With so few stations, the static terrain coefficients rest on about ten distinct terrain values.
- The SNOTEL temperature sensors have their own known quirks (Stage A).
- What would most improve trust between stations:
  - **More stations:** RAWS, LANL towers, quality-controlled home weather stations through MADIS or Synoptic.
  - **A multi-scale cold-pool measure:** Lundquist et al.'s method, or valley depth.
- Both would be new, pre-registered analyses.
