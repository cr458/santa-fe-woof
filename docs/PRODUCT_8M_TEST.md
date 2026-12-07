# Product test: the model's 8 m air as the public 2 m temperature

Written 7 Dec 2026 (MST), **before** any number below was computed. Item 3 of the next tests in
`docs/OVERNIGHT_RESULTS.md` §9. No new model runs: it uses the saved fields of the 5–6 Dec overnight tests.

## Why

Physics B's 2 m temperature (T2) has blocky cold patches in calm cells. The air at the lowest model level (about 8 m
above ground) is smooth in every run (`OVERNIGHT_RESULTS.md`, blockiness). If the 8 m air scores as well as T2 at the
stations, it could be the public map field instead of T2.

## What is compared (fixed now)

| Product | Field |
|---|---|
| B T2 | physics B (t1-bref) 2 m temperature, as scored on 6 Dec |
| MYJ T2 | MYJ boundary layer (t3-bmyj) 2 m temperature, as scored on 6 Dec |
| **B 8 m → 2 m** | physics B lowest-level air temperature, moved down to 2 m with a fixed 6.5 K/km lapse rate (about +0.04 K) |
| HRRR 3 km | context only, as scored on 6 Dec |

- **Stations, hours and method:** exactly as `analyse.py stations()`:
  - 7 pm to 8 am MST (02–15 UTC), hourly;
  - model value bilinear at the station, moved to the station's height at 6.5 K/km;
  - stations whose model ground is more than 500 m off are dropped.
- **Groups:**
  - the 16 citizen (CWOP) stations, as one group: the mean of per-station errors, with a bootstrap over stations;
  - the named stations: Santa Fe airport (KSAF), Santa Fe SNOTEL, Elk Cabin SNOTEL. The Watershed RAWS is reported but
    kept out of headline scores (its location is unsettled).

## Scores and decision rule (fixed now)

- **Primary score:** citizen-group mean absolute error (MAE), 7 pm to 8 am.
- **Secondary:** MAE at KSAF and at the two SNOTEL sites; bias everywhere; the 7 am error.
- **Decision:**
  - The 8 m product **can replace T2 on public maps** only if:
    - its citizen-group MAE is no more than 0.3 °F worse than B T2's;
    - and its KSAF MAE is no more than 0.5 °F worse.
  - Otherwise keep T2: B's T2, or MYJ's T2 if the multi-night test (item 2) chooses MYJ.
- **Provisional:** this is one night. Whatever it shows has to hold in the multi-night test before it changes the
  product.

## Expectation, stated before computing

On a clear night the air at 8 m is usually warmer than at 2 m, because the ground cools the air from below. B's T2 is
already about 3 °F too warm at the citizen stations. So I expect the 8 m product to be **warmer and worse** than B T2,
probably failing the rule. If it is, the smooth look of the 8 m field comes at a cost in accuracy.

## Result

Computed 7 Dec 2026 with `scripts/overnight/score_8m.py --fig` (numbers: `figures/overnight/product_8m.json`;
figure: `figures/overnight/h_product_8m.png`). The B T2, MYJ T2 and HRRR rows reproduce the 6 Dec scoreboard exactly
(asserted in the script).

![8 m product test](../figures/overnight/h_product_8m.png)

**It fails the rule, as expected. Keep T2.**

| Mean absolute error, 7 pm–8 am (°F) | B T2 | MYJ T2 | B 8 m air | MYJ 8 m air | HRRR 3 km |
|---|---|---|---|---|---|
| Citizen stations (16), 95 % interval | 3.19 (2.57–3.87) | 2.85 (2.28–3.50) | **3.69** (3.06–4.39) | 3.08 (2.52–3.72) | 2.38 (1.55–3.35) |
| Santa Fe airport (KSAF) | 3.40 | 3.74 | **4.96** | 4.57 | 6.73 |
| Santa Fe SNOTEL | 0.81 | 0.51 | 1.05 | 0.74 | 0.92 |
| Elk Cabin SNOTEL | 3.00 | 2.70 | 2.86 | 2.58 | 3.13 |
| Watershed RAWS (not in headline) | 3.44 | 3.76 | 3.33 | 3.61 | 3.45 |

- **Decision rule:**
  - citizen MAE +0.50 °F against B T2 (limit +0.3);
  - KSAF +1.56 °F (limit +0.5).
  - Fails on both.
- **Paired, station by station:**
  - the 8 m air is worse than B's T2 at 13 of the 16 citizen stations;
  - mean +0.50 °F, 95 % interval +0.27 to +0.76 (bootstrap over stations).
- **Why:**
  - The lowest model level is 8.2 m above ground (median).
  - Over the 333 m grid its air is warmer than T2 all night: +0.4 to +0.8 °F in the evening, rising to +2.2 °F at 7 am.
  - The model's T2 is already too warm, so the 8 m air adds to the error.
  - It does slightly better (about 0.1 °F) only at Elk Cabin and the Watershed RAWS, where T2 is not too warm all
    night: cold at the RAWS, warm and cold by turns at Elk Cabin.
- **What it means for the maps:**
  - The 8 m field is smooth but about half a degree worse at the stations tonight.
  - The smooth-map options remain:
    - MYJ's T2, which was smooth and scored best of the WOOF runs at the citizen stations (not at KSAF);
    - or post-processing B's T2.
  - The multi-night MYJ-against-B test (item 2) decides between them.
