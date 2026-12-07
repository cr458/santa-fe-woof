# Stage A: NBM against HRRR, and what a local adjustment gains

6 December 2026. No GPU was used. Scripts are in scripts/stage_a/:
- `extract_models.py`: HRRR and NBM point values;
- `fetch_obs.py`: observations;
- `score.py`: scoring;
- `figures.py`: figures.

Data are in data/stage_a/; scores are in results/stage_a/scores.csv. The figures are
figures/stage_a/mae_by_station.png and figures/stage_a/headroom.png.

## Finding

1. **A local regression that combines HRRR and NBM beats raw NBM.** Mean absolute error of 2 m temperature falls
   from 2.45 °F to 2.20 °F.
   - That is 0.25 °F better, 95% interval 0.18-0.37 °F, about 10% less error.
   - The gain holds at the airports (+0.24 °F, 0.12-0.41) and at the SNOTEL mountain sites (+0.25 °F, 0.17-0.40),
     and in every 6-hour lead block (+0.19 to +0.31 °F).
2. **Raw NBM beats raw HRRR by 0.45 °F** (0.34-0.59). HRRR runs about 1 °F warm at these stations.
3. **Neither model gains much from correcting it alone.**
   - Adjusted HRRR is no better than raw NBM (−0.03 °F, −0.12 to +0.10).
   - Adjusted NBM gains +0.04 °F (−0.00 to +0.11).
   - So the headroom comes from combining the two models locally, not from removing either one's bias.
4. **Most headroom:**
   - Santa Fe SNOTEL by the ski area (+0.52 °F, 25% less error);
   - Quemazon in the Jemez (+0.45 °F, 20%);
   - Angel Fire airport (+0.42 °F, with a wide interval);
   - Los Alamos airport (+0.32 °F, 16%).
5. **Least headroom:**
   - Santa Fe airport (+0.07 °F, 3%), where NBM is already well tuned;
   - Tres Ritos (+0.05 °F, interval includes zero).
6. **Wind, secondary (airports only, raw):** NBM 3.70 mph against HRRR 3.92 mph mean absolute error. NBM is better by
   0.22 mph (0.08-0.41).

## Frozen protocol (fixed before any result; copied from the brief)

- **Period:** 12Z cycles, 1 Dec 2025 to 28 Feb 2026 (90 days); leads 1-24 h, hourly.
- **Models:** HRRR (`hrrr.t12z.wrfsfcfFF`: TMP 2 m, UGRD/VGRD 10 m) and NBM (`blend.t12z.core.fFFF.co`: deterministic
  TMP 2 m and WIND 10 m), from the AWS open-data buckets by .idx byte range. Decoded with eccodes, interpolated
  bilinearly to each station; nearest-point values kept too.
- **Stations:**
  - airports KSAF, KLAM, KLVS, KAXX (IEM, routine and special METARs, the report nearest the hour within ±30 min);
  - SNOTEL 921, 922, 854, 708, 1254, 1083, 1173, 491 (hourly air temperature).
- **QC:** temperature −40 to 110 °F; a SNOTEL hour jumping more than 25 °F from both neighbours is dropped (none were);
  never QC on forecast error.
- **Metrics:** 2 m temperature mean absolute error and bias, by station, station type and lead block (1-6, 7-12,
  13-18, 19-24 h); wind speed mean absolute error at the airports, secondary.
- **Adjustments:** per station and lead block, least squares of observed on (i) HRRR, (ii) NBM, or (iii) HRRR + NBM,
  each with sin/cos of hour of day. Leave-one-week-out cross-validation (13 weeks), so every adjusted value comes
  from a model that never saw its week.
- **Uncertainty:** paired MAE differences with a moving-block bootstrap over days (7-day blocks, 2,000 resamples, the
  same days for every station), 95% percentile interval.
- **Comparisons:** primary is raw NBM against adjustment (iii); secondary are raw HRRR, adjusted HRRR (i) and adjusted
  NBM (ii), each against raw NBM.
- **Sample:** hours where observation, HRRR and NBM all exist.

## Departures and fixes, all found before any result was reported

1. **SNOTEL source:** the protocol named NRCS AWDB first. AWDB timed out on 6 Dec (it returned 502/504 on 5 Dec), so
   the protocol's fallback was used: IEM's SHEF archive of the same SNOTEL transmissions.
   - Network NM_DCP, UTC times, column TAIRMZZ.
   - Ids matched by position (all within 0.6 km): 921 ELCN5, 922 SFSN5, 854 WSSN5, 708 QMZN5, 1254 SBAN5, 1083 TREN5,
     1173 GAPN5, 491 GLGN5.
   - IEM's times are UTC, so the PST conversion needed for AWDB does not apply.
2. **SNOTEL 08 UTC:**
   - What's wrong: at 08 UTC (midnight PST, the SNOTEL daily summary time) IEM's TAIRMZZ carries the daily mean, not
     the hourly reading. Example: 7.2, 6.6, then 15.03 °F at 08Z. 247 of the 08Z values were visibly fractional means;
     the rest cannot be told apart.
   - Fix: every SNOTEL 08 UTC value (735) is dropped. That removes lead 20 at the SNOTEL sites.
   - This is a data-integrity rule, not QC on forecast error.
3. **NBM row order:**
   - What's wrong: NBM's grid is stored boustrophedonically (alternativeRowScanning = 1), so every second row runs the
     other way. eccodes returns the values in storage order but the latitudes/longitudes in regular order. The first
     extraction therefore sampled stations on odd rows from a mirrored location hundreds of km away; Tres Ritos read
     58-73 °F on 19 Feb against 10-23 °F observed.
   - Fix: odd rows are flipped in decode(). After the fix the fields are smooth and station values agree with HRRR and
     observations. HRRR has alternativeRowScanning = 0.
   - The buggy extract and scores are kept in data/stage_a/previous/ and results/stage_a/previous/.
4. **Wind:** scored raw only, as the protocol says. The adjustments are temperature only.

## Counts

- 25,146 station-hours have the observation, HRRR and NBM (2 m temperature).
  - Airports: 8,612 (2,151-2,157 each).
  - SNOTEL: 16,534 (2,065-2,069 each).
- Missing hours: airports 3-9 each, SNOTEL 91-95 each, almost all the dropped 08 UTC hour.
- Wind: 8,594 airport station-hours.
- All 90 init days and all 4,320 model files were extracted, with no download failures.

## Mean absolute error of 2 m temperature (°F)

| Station | Raw HRRR | Raw NBM | HRRR + NBM, adjusted | Gain over NBM (95% CI) |
|---|---|---|---|---|
| Santa Fe SNOTEL (922), 11,480 ft | 1.73 | 2.12 | 1.59 | +0.52 (0.30-0.89) |
| Quemazon (708), 9,500 ft | 2.25 | 2.29 | 1.84 | +0.45 (0.31-0.69) |
| Angel Fire airport, 8,379 ft | 5.51 | 5.00 | 4.58 | +0.42 (0.01-1.00) |
| Los Alamos airport, 7,149 ft | 2.84 | 1.94 | 1.63 | +0.32 (0.19-0.44) |
| Garita Peak (1173), 10,100 ft | 1.61 | 1.70 | 1.43 | +0.26 (0.15-0.47) |
| Rio Santa Barbara (1254), 10,640 ft | 2.87 | 1.80 | 1.58 | +0.22 (0.13-0.39) |
| Elk Cabin (921), 8,220 ft | 4.95 | 3.46 | 3.27 | +0.19 (0.01-0.38) |
| Wesner Springs (854), 11,110 ft | 1.91 | 1.60 | 1.44 | +0.16 (0.08-0.25) |
| Las Vegas airport, 6,873 ft | 2.77 | 2.63 | 2.48 | +0.15 (0.01-0.31) |
| Gallegos Peak (491), 9,460 ft | 2.05 | 1.42 | 1.29 | +0.13 (0.06-0.25) |
| Santa Fe airport, 6,345 ft | 2.64 | 2.38 | 2.31 | +0.07 (0.01-0.15) |
| Tres Ritos (1083), 8,740 ft | 3.53 | 2.92 | 2.87 | +0.05 (−0.05 to 0.20) |
| **All stations** | **2.89** | **2.45** | **2.20** | **+0.25 (0.18-0.37)** |

**HRRR ground height** at each station, real elevation minus HRRR's 3 km terrain (m):

| Station | Offset (m) |
|---|---|
| Santa Fe SNOTEL | +143 |
| Rio Santa Barbara | +255 |
| Wesner Springs | +124 |
| Elk Cabin | −241 |
| Tres Ritos | −150 |
| Airports and the rest | within ±60 |

Elk Cabin and Tres Ritos sit in valleys that 3 km smooths away. They are also where raw HRRR is worst (4.95 and
3.53 °F). This is where a 1 km model should help, and it is a question for Stage B, not this test.

## Caveats

- **Scope:** one winter, 12Z only, leads to 24 h, twelve stations. Stations near each other share weather, so they
  are not independent; the day-block bootstrap accounts for shared days, not for the small number of sites.
- **Out-of-sample means weeks, not stations:** the adjustment is fitted per station, so it is out of sample in time
  only. It says nothing about places without a station; spreading it across the map needs the terrain-based step in
  HINDCAST_PLAN.md.
- **SNOTEL sensors:** SNOTEL air temperature sensors have known quirks (shields, snow burial, a documented sensor-change
  bias in older records). The adjustment learns each station's quirks along with the model's, so part of the gain may
  be fitting the sensor rather than the weather.
- **Angel Fire:** both models miss by about 5 °F there, likely a cold-pooling valley site. Its interval is wide.
- **Raw NBM is the public NBM grid** interpolated to the station. It is not NBM's station-specific text guidance,
  which may already be tuned at airports like KSAF.
- **What this shows and doesn't:** this is a deterministic temperature check. It says nothing about precipitation,
  snow or probabilities.

## QA

- Figures: three render-inspect rounds.
  1. Text overflow at the right edge; then overlapping tick labels.
  2. Changes made:
     - the pale green failed contrast on white, so the raw models became neutral grey (house rule for baselines) with
       the adjustment in the deep accent;
     - value labels crossed the zero line, so they moved to the open side;
     - the key dots touched their text;
     - "Santa Fe" was ambiguous next to the airport, so it now reads "Santa Fe, by the ski area".
  3. Full-resolution crops of the key and the smallest labels; no change needed.
- The text gate passes on both: Inter resolved, no overflow, no overlaps, 2400 px. Earlier renders are in
  figures/stage_a/previous/.
- Every number on the figures is read from results/stage_a/scores.csv at render time.
