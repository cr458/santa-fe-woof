# Overnight physics tests: analysis brief (for the morning report)

Eight WOOF-ArWen 1.2.2 runs of the same case: the Santa Fe 1 km + 333 m nest, HRRR 00 UTC 6 Dec 2026, 15 h, which is
5 pm Sat 5 Dec to 8 am Sun 6 Dec MST. Each run changes one thing against t1.

| Tag | Change against t1 | Question |
|---|---|---|
| t1-bref | none: physics B (thompson-mp8, YSU, MM5 surface layer, Noah, RTE-RRTMGP) | reference; must reproduce pilot/nest_b exactly |
| t2-bmynn | MYNN boundary layer + MYNN surface layer | do the calm-cell cold blocks shrink? |
| t3-bmyj | MYJ boundary layer + Eta surface layer | the same, with a TKE scheme |
| t4-hrrrstd | HRRR suite (mp28, MYNN-GSD, RUC, RRTMG) + standard 30-arc-second land cover/soil on all grids | does RUC run without the 100 m land data? how does the HRRR suite look? |
| t5-crash | HRRR suite + 100 m land data, 3 h, all checkpoints, then `woof resume --health-debug` | which cell, class and field make RUC fail |
| t6-bstd | B + standard land cover/soil (30 m terrain kept) | what does the 100 m land cover change? |
| t7-burban | NOT RUN: any urban canopy (SLUCM, BEP) is refused on the nested HRRR route in WOOF 1.2.2 (attempts in t7-burban/attempt1-3) | — |
| t8-bnlcd | B + Annual NLCD 30 m land cover (no urban canopy, no mosaic) | does US 30 m land cover change the city and the basins, vs t1 (100 m CGLC) and t6 (standard 30") |

## Inputs
- **Results:** `/home/christopherren/santa_fe_woof/pilot/overnight/<tag>/`. Each folder has:
  - logs and config: run.log, go.log, launch.log, check.log, domain.log, and the toml;
  - fields: `<tag>_dNN_sfc.npz` (2-D fields every output time), `<tag>_dNN_low.npz` (lowest 5 model levels: potential
    temperature T, QVAPOR, U, V, height Z, pressure P) and `<tag>_dNN_static.npz`;
  - `<tag>_extract.json`, which says which fields WOOF did not write.
  - t5 also has resume_health.log, resume_health_hits.txt and checkpoints.txt.
- **Status:** `pilot/overnight/status.json` and `status_t8-bnlcd.json`. Some tests may have failed. Report that
  plainly, with the log lines.
- **Earlier B run with no diagnostics:** `/home/christopherren/santa_fe_woof/pilot/nest_b/` (t1 should match it).
- **HRRR 3 km, same cycle:** `/home/christopherren/santa_fe_woof/data/hrrr/hrrr_2026120600_sfc.npz`.
- **Grid facts:** d02 is the 333 m grid, 15-min frames; d01 is 1 km, hourly. Winds are grid-relative; rotate with
  COSALPHA/SINALPHA (u_e = U·cos − V·sin, v_e = V·cos + U·sin). 7 am MST = wrfout_d02_2026-12-06_14_00_00.

## Measures (compute everything from the files)
1. **Run health:** finished or not and where it failed; setup, prep and forecast wall time; s/step per domain; GPU;
   cost (status json).
2. **Blockiness, hourly from 7 pm to 8 am**, on the mountain (HGT > 2500 m):
   - SD of T2 after removing a linear height trend;
   - correlation of that residual with 10 m speed;
   - 95th percentile of the neighbour-cell |ΔT2|.
   The reference has SD 3.6 °F and r = 0.68 at 7 am.
3. **Decoupling diagnostics** where fields exist: T2 minus lowest-level air temperature (convert θ to T with P),
   TSK − T2, UST and HFX in calm vs windy cells. Compare t1/t2/t3.
4. **Named points,** with coordinates from the stills code (`scripts/nest_stills/make_stills.py`):
   - Santa Fe Plaza, Eldorado, La Cienega, Tesuque, Ski Santa Fe base, Lake Peak, Santa Fe Baldy;
   - a T2 time series for every test.
5. **City and land:**
   - maps of where land class / urban fraction changed (t6, t7, t8 vs t1);
   - the 7 am T2 difference;
   - mean change over urban cells and over basin floors.
6. **Observations, 7 pm to 8 am MST:**
   - Sources, with a generic user agent and no personal details:
     - KSAF from IEM;
     - SNOTEL 922 Santa Fe and any other SNOTEL/RAWS inside the 333 m box, from IEM or NRCS AWDB;
     - citizen stations (CWOP/APRSWXNET) in and around Santa Fe from MADIS public files, if reachable.
   - Use WOOF's scoreboard height adjustment (6.5 K/km, 500 m cap).
   - Report bias and MAE per test and per station, plus HRRR 3 km.
   - Small n and one night: an illustration, not a verdict.
   - Observation timing and sources, learned 6 Dec:
     - NRCS AWDB SNOTEL hourly times are in PST (UTC−8). IEM's SNOTEL copy lags about 10 h, so use AWDB first.
     - In-domain stations: KSAF, SNOTEL 922 Santa Fe, SNOTEL 921 Elk Cabin, the Santa Fe Watershed RAWS.
     - Fetch code already exists in `scripts/nest_stills/make_postproc.py` (`--fetch-obs`). Reuse it.
     - Elk Cabin is the one useful calm-cell test point.
   - Also rerun that script's station check for the post-processing methods, now that 7 am has happened:
     `cd /home/christopherren/santa_fe_woof && /home/christopherren/sw_rain_2026/.venv/bin/python -I scripts/nest_stills/make_postproc.py --fetch-obs --round 4 --only numbers,stations`
     Add its result to the report: raw against height-aware smoothing against terrain regression at the stations.
7. **Crash (t5):** what health-debug points at.
   - Crash times so far:
     - Colab L4 (physics A): 01:55:41 UTC.
     - Colab L4 (first chain-default suite): 01:55.
     - t5 attempt 1 on an A40: 02:02:50 UTC. Its `woof resume` was the wrong command; its fields up to the crash are
       in t5-crash/attempt1/.
     - The rerun replays from the newest checkpoint with `woof go --restart … --health-debug`.
   - KEY FINDING from the overnight check (1 am MST):
     - t4 (HRRR suite + STANDARD land on the 333 m grid) crashed at exactly the same step (5,893) and time (02:02:50
       UTC) as t5 (HRRR suite + 100 m land). The patch did apply: d02 land classes differ in 64% of cells, soil in 40%;
       d01 is identical.
     - So the crash is almost certainly on the 1 km parent (d01), NOT caused by the 100 m land data. Confirm it from
       the fields and say so.
     - The 48 h single-domain 1 km pilot with the same HRRR suite (18 UTC 5 Dec start, adaptive time step) did not
       crash. Compare what differs: nested route, 5 s pinned time step, domain extent, start time.
   - `woof go --restart … --health-debug` is refused on this route ("controls WRF-input execution … add --wrfinput
     DIR"), so health-debug was not obtained; rely on the saved fields.
   - Report whether the RUC path differs between GPUs (physics B repeated exactly on L4 vs 3090).
   - Use the fields up to the crash (soil TSLB/SMOIS/SH2O, snow, LU_INDEX/ISLTYP) to look for the bad column even
     if health-debug doesn't name it. Give the cell, its land-use/soil class and the offending values, if
   present.

## Figures (house rules)
Read first:
- /home/christopherren/figure_and_cartography_guidelines.md
- ~/.agents/rules/figure-and-cartography.md
- ~/.agents/skills/figure-and-cartography/SKILL.md

The rules:
- Inter, PNG 2400 px, no headline or source line;
- viridis for levels, with the same limits across tests;
- differences on the diverging ramp centred at 0, with symmetric shared limits;
- warm pale hillshade, scale bar and N arrow, three render-inspect rounds, text_gate, previous/ kept.

Reuse the hero-map helpers in `scripts/nest_stills/make_stills.py` (import; don't edit). Write your script to
`scripts/overnight/analyse.py` and figures to `figures/overnight/`.
- (a) 7 am T2 small multiples, one per finished test.
- (b) 7 am difference vs t1 per test.
- (c) blockiness through the night, one line per test.
- (d) station errors as a dot plot per test.
- (e) named-point time series.
- (f) land-change + temperature-change maps for t6/t7/t8.

## Report
`docs/OVERNIGHT_RESULTS.md`, with the figures and times in MST. Contents:
- a table of what ran;
- the blockiness and decoupling numbers;
- the city findings;
- the station table with caveats;
- the crash diagnosis;
- a recommendation for production physics/land settings and the next tests.

Distinguish forecast from observation, and one night from evidence.

## Urban canopy: why t7 could not run
- SLUCM was refused because the canopy (10.2 m for the commercial class) reaches the 8.9 m first model level.
- BEP passed the plan, but the native hierarchy stage refused it: "native hierarchy namelist is outside the certified raw runtime contract: &physics/sf_urban_physics expected [0, 0], got [2, 2]" (t7-burban/attempt3/launch.log).
- Report this. Options for the city, listed for the user:
  - a single-domain run on a non-HRRR route;
  - WOOF's WRF-input route (`--wrfinput`);
  - asking the WOOF developers.
