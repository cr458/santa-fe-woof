# Santa Fe EF1 tornado, Saturday 24 Oct 2026: did HRRR forecast a rotating storm?

Written 6 Dec 2026. All times are Mountain Daylight Time (MDT, UTC−6 on 24 Oct). UTC appears only in brackets,
for file names. "Run" means the HRRR cycle that started at that time (the 3 pm run is `hrrr.t21z`).

The event (NWS Albuquerque survey): EF1, 110 mph, 1.48 mi, 100 yd wide, moving north. It ran from 7:00 pm at
35.6339 N, 105.9786 W to 7:08 pm at 35.6552 N, 105.9758 W.

**WOOF verification:** the 5 pm WOOF run (1 km and 333 m) is checked against these observations in
`TORNADO_20261024_WOOF.md`.

![Which forecasts saw the storm](../figures/tornado/summary_which_runs.png)

The summary above (`figures/tornado/summary_which_runs.png`) answers "which forecasts saw the storm?" in plain terms.
Its caption is in `figures/tornado/README.md`.

## Short answers

**1. Did HRRR forecast a rotating storm near the path?** Only the 4 pm and 5 pm runs did. No run from 9 am to 3 pm
had one within 25 km in the tornado's hour.

- **The 4 pm run [22 UTC] was best for the tornado hour.** In the 7–8 pm hour it had 2–5 km updraft helicity (UH)
  of 46 m²/s², 13 km east of the path. Its 0–3 km UH (48 m²/s²) and 0–1 km vorticity (0.0069 s⁻¹) were the highest of
  any run.
- **The 5 pm run [23 UTC] was best on the real storm's track.** From 5 to 7 pm its UH was 40–41 m²/s² within 10 km of
  the observed storm. Measured in the matching hour, 23 of 34 observed track points (68%, 5–8 pm) had UH of at least
  25 m²/s² within 15 km. The 4 pm run scored 21 of 46 (46%, 4–8 pm) and every other run 0–20%.
  - Its storm ran slow. Its peak rotation was 18–21 km SSW of the path from 6 to 8 pm. Rotation reached the path
    only in the 8–9 pm hour (41 m²/s², 2 km away), about an hour late.
- **The 6 pm run [00 UTC] was weak.** It peaked at 24 m²/s², 10 km SW, in the 6–7 pm hour. UH of at least 25 m²/s²
  reached the path only in the 8–9 pm hour, when its peak within 25 km was 52 m²/s².
- **Nothing reached the "significant" level.** No run reached the 75 m²/s² that ensemble guidance uses anywhere in the
  Figure 1 frame over 6–8 pm. The largest value there was 65 m²/s².

**2. Is the 3 pm run [21 UTC], the one WOOF is using, a reasonable choice?** Not for this storm.

- Its peak within 25 km in the 6–8 pm window was 3 m²/s², and it had no rotation on the observed storm's track in any
  hour (at most 5 m²/s² within 10 km).
- Its one rotating storm near Santa Fe was in the 4–5 pm hour, 24 km SW, at 50 m²/s². The observed storm was still
  70–96 km to the SSW then, so this was a different storm, 2–3 hours early.
- Its environment near Santa Fe was much like the good runs, so a WOOF run from it may well make rotating storms of
  its own. It has no reason to make this one.

**3. Should a second WOOF run start from another cycle?** Yes: the 5 pm run [23 UTC]. If the 1 km parent can be moved,
also extend it 40–50 km south (reasoning in the WOOF section below). The fallback is the 4 pm run [22 UTC], but only
with the parent extended about 60 km south.

**4. What was the environment near Santa Fe at 6–7 pm?**

- HRRR showed a low-CAPE, high-shear environment with low cloud bases. Medians over the 10 runs at 6 and 7 pm, within
  20 km of the path:
  - mixed-layer CAPE about 100 J/kg (0–400 across runs), most-unstable CAPE about 250 J/kg;
  - CIN small, about −20 J/kg;
  - 0–1 km storm-relative helicity (SRH) about 200 m²/s², 0–3 km about 240 m²/s²;
  - 0–6 km shear about 20 m/s (39 kt);
  - LCL about 500 m above ground.
- Compared with Albuquerque, HRRR put about twice the 0–1 km SRH near Santa Fe, and an LCL about 1 km lower.
- The Albuquerque sounding at 6 pm [00 UTC] had:
  - mixed-layer CAPE 424 J/kg; surface-based (and most-unstable) CAPE 846 J/kg;
  - CIN −16 J/kg;
  - 0–1 km SRH 107 m²/s² and 0–3 km 191 m²/s² with the Bunkers storm motion;
  - 0–6 km shear 17.7 m/s (34 kt);
  - LCL 1,590 m above ground.
- HRRR's own Albuquerque values match the sounding well for SRH, shear and LCL (except the 9 and 10 am runs' LCL).
  Its mixed-layer CAPE there was mostly too high: median 595 against 424 J/kg.

**5. What did radar observe?** One long-lived storm with low-level rotation, moving NNE.

- **Where it formed:** it first reached 45 dBZ at 2:54 pm, 118 km SSW of the path (34.62 N, 106.37 W), outside both
  WOOF domains.
- **Entry into the domains:** it crossed into the 1 km parent at about 4:55 pm and into the 333 m nest at about
  6:20 pm. It moved at 33 km/h toward 19°, i.e. it came from the SSW.
- **Rotation near the path:**
  - MRMS 0–2 km rotation (azimuthal shear) peaked at 0.021 s⁻¹, 5 km south of the path start, in the 6:30–7:00 pm
    window.
  - Within 5 km of the path, 0–2 km azimuthal shear rose from 0.005 s⁻¹ (6:40 pm) to 0.017 s⁻¹ (6:46 pm). It stayed at
    0.013–0.015 s⁻¹ while moving north along the path until 7:04 pm.
  - 3–6 km rotation reached only 0.009 s⁻¹.
- **Reflectivity at 7:00 pm:** 49 dBZ at the path start, 63 dBZ within 5 km.

**6. What did SPC have?**

- All four day-1 outlooks put Santa Fe in a Marginal risk with a 2% tornado probability. They were issued at 6:12 am,
  10:27 am, 1:52 pm and 7:07 pm.
- SPC's report list has 13 reports that day. Three are from Santa Fe:
  - the tornado (7:00 pm);
  - dime-to-quarter hail 1 SW Santa Fe (7:05 pm);
  - an uprooted tree 3 SW Santa Fe (7:10 pm).
- The rest are from southern New Mexico and El Paso, including a tornado report 3 NE Alto at 5:15 pm.

## The runs

The definitions used in the table:

- **Peak:** the largest hourly-maximum 2–5 km UH within 25 km of the surveyed path, over the 6–7 pm and 7–8 pm hours
  (the tornado is 7:00–7:08 pm, inside the 7–8 pm hour).
- **Hit:** peak of at least 25 m²/s². **Weak:** 10 to 25. **Miss:** under 10.
- **Track match:** the share of observed storm positions (5-minute scans) that had UH of at least 25 within 15 km, in
  the hourly window holding that time. The window runs 4–8 pm (46 positions) for the 9 am to 4 pm runs, 5–8 pm
  (34 positions) for the 5 pm run and 6–8 pm (22 positions) for the 6 pm run. A run has no hourly-maximum window
  before its own start.
- **0–3 km UH and 0–1 km vorticity:** the largest value within 25 km over 6–8 pm.
- **Timing:** the hour of the peak relative to the tornado's hour.

| Run (MDT) [cycle] | Peak, m²/s² | Where | Hour of peak (timing) | Nearest UH ≥ 25 | 0–3 km UH | 0–1 km vorticity, s⁻¹ | Track match | Verdict |
|---|---|---|---|---|---|---|---|---|
| 9 am [15z] | 20 | 11 km SSE | 6–7 pm (−1 h) | 108 km | 5 | 0.0042 | 0% | Weak |
| 10 am [16z] | 4 | 23 km SE | 7–8 pm | 104 km | 4 | 0.0039 | 0% | Miss |
| 11 am [17z] | 2 | 24 km E | 6–7 pm | 97 km | 2 | 0.0030 | 20% (9 of 46, 4–5 pm only) | Miss |
| Noon [18z] | 11 | 23 km SSW | 6–7 pm (−1 h) | 87 km | 9 | 0.0044 | 0% | Weak |
| 1 pm [19z] | 4 | 24 km ESE | 7–8 pm | 60 km | 2 | 0.0030 | 0% | Miss |
| 2 pm [20z] | 2 | 24 km SSW | 7–8 pm | 100 km | 2 | 0.0041 | 0% | Miss (25 at 20 km SSW, 4–5 pm) |
| **3 pm [21z]** | 3 | 23 km S | 7–8 pm | 79 km | 2 | 0.0047 | 0% | **Miss** (50 at 24 km SW, 4–5 pm: 2–3 h early, not this storm) |
| **4 pm [22z]** | **46** | 13 km E | 7–8 pm (0 h) | 10 km | **48** | **0.0069** | 46% (21 of 46) | **Hit**: right hour, 10–13 km east |
| **5 pm [23z]** | **35** | 21 km SSW | 6–7 pm (−1 h); 34 at 18 km SSW in 7–8 pm | 12 km | 30 | 0.0061 | **68% (23 of 34)** | **Hit**: on the real track 5–7 pm; over the path 8–9 pm (≈ 1 h late) |
| 6 pm [00z] | 24 | 10 km SW | 6–7 pm (−1 h) | 27 km | 30 | 0.0066 | 0% (of 22) | Weak; 52 near the path in 8–9 pm |

![HRRR 2–5 km updraft helicity by run](../figures/tornado/uh_by_cycle.png)

Figure 1 shows each run's largest hourly 2–5 km UH over 6–8 pm. The surveyed path is the ink dash and the dotted circle
is 25 km around it. The solid box is the 333 m nest and the dashed box the 1 km parent; the thin outline is the Santa Fe
city limits. A ring marks each run's peak within 25 km. In the 4 pm and 5 pm runs the rotating storm comes in from the
SSW through the south side of the 1 km parent, like the real storm.

![Composite reflectivity at 7 pm by run and observed](../figures/tornado/reflectivity_7pm_nws.png)

Figure 4 shows composite reflectivity at 7:00 pm in each run (3 km), with MRMS at the 7:00 pm scan (1 km), in NWS radar
colours, the primary version. The house version is `../figures/tornado/reflectivity_7pm.png`.

- Only the 4 pm run has a north–south band of storms through the city at 7 pm, with 46 dBZ at the path. Its stronger
  cores are to the south.
- The 9 am run has 48 dBZ over the path, but no rotating storm.
- The other runs have 34 dBZ or less at the path. Most have 45–55 dBZ cores elsewhere within 25 km.

## Environment near Santa Fe

![Environment by run](../figures/tornado/environment_by_cycle.png)

Figure 3 shows each run's environment within 20 km of the path at 6 pm and 7 pm: the dot is the median, the whisker the
10th–90th percentile. Grey rings are HRRR at Albuquerque at 6 pm. The dashed line is the Albuquerque sounding at 6 pm.

| Quantity | HRRR near Santa Fe, 6–7 pm: median (range over 10 runs) | HRRR at Albuquerque, 6 pm | Albuquerque sounding, 6 pm |
|---|---|---|---|
| Mixed-layer CAPE (90 hPa layer) | 95 J/kg (0–400) | 595 (110–750) | 424 (466 from the coarser IEM profile) |
| Most-unstable CAPE (lowest 255 hPa) | 245 J/kg (40–620) | 715 (180–1,730) | 846, surface parcel (IEM profile 762; Wyoming's own index 562) |
| Mixed-layer CIN | −22 J/kg (−40 to 0) | −20 (−44 to −9) | −16 (surface parcel 0) |
| 0–1 km SRH | 202 m²/s² (149–287) | 100 (80–142) | 107 with the Bunkers storm motion; 41 with the observed motion |
| 0–3 km SRH | 240 m²/s² (164–385) | 167 (150–204) | 191 with Bunkers; 125 with the observed motion |
| 0–6 km bulk shear | 20 m/s (16–24) | 17 (14–19) | 17.7 m/s (34 kt) |
| LCL, surface parcel | 490 m above ground (390–840) | 1,520 (1,000–1,650) | 1,590 (Wyoming's index 1,620) |

What the environment shows:

- **Near Santa Fe in the two hit runs at 6 pm:**
  - 4 pm run: mixed-layer CAPE 400 J/kg, most-unstable CAPE 580 J/kg, 0–1 km SRH 214 m²/s², shear 19 m/s, LCL
    390 m.
  - 5 pm run: mixed-layer CAPE 210 J/kg, 0–1 km SRH 281 m²/s², 0–3 km SRH 385 m²/s², shear 23 m/s, LCL 420 m.
- **The 3 pm run near Santa Fe at 6 pm** was similar: mixed-layer CAPE 190 J/kg, 0–1 km SRH 196 m²/s², shear
  19 m/s, LCL 420 m. So its miss was a miss in storm placement, not in environment.
- **The sounding:**
  - The noon special sounding [18 UTC] had mixed-layer CAPE 57 J/kg, 0–1 km SRH 51 m²/s² and 0–6 km shear 26 m/s.
    By 6 pm instability had built (mixed-layer CAPE 57 → 424) and low-level SRH had doubled, while deep shear eased.
  - The Bunkers right-mover motion from the 6 pm sounding is toward 36° at 58 km/h. The real storm moved toward 19°
    at 33 km/h, which cuts the sounding's 0–1 km SRH from 107 to 41 m²/s².
  - Albuquerque is 90 km SW of Santa Fe and 400 m lower, so the sounding is context, not truth for Santa Fe.

## What radar observed

![MRMS rotation and reflectivity](../figures/tornado/mrms_rotation_nws.png)

Figure 2 uses MRMS. Its reflectivity panel is in NWS colours, the primary version; the house version is
`../figures/tornado/mrms_rotation.png`.
The top row, on Figure 1's frame, shows the largest 0–2 km and 3–6 km azimuthal shear over 6–8 pm,
and composite reflectivity at 7:00 pm. The bottom-left panel shows the 45 dBZ storm tracked from 2:54 pm to 7:44 pm,
with hourly marks, over the 0–2 km rotation track for 2–8 pm.

- **The path of the storm:**
  - The storm moved NNE in a nearly straight line through Santa Fe.
  - 0–2 km rotation of at least 0.010 s⁻¹ lies within 5 km of the tracked cell from about 34.8 N northward. The cell was
    there at about 3:25 pm. The rotation strengthened to 0.014–0.017 s⁻¹ by 5:40–6:25 pm and to 0.021 s⁻¹ near Santa
    Fe.
  - The 6-hour rotation track carries no times, so these times come from the cell's position. Low-level rotation was
    therefore likely present for about 3.5 hours before the tornado.
  - Scans at 6–6:30 pm put the strongest 0–2 km rotation within 25 km 17 km south of the path (0.017 s⁻¹). By 6:30–7 pm
    it was 5 km south (0.021 s⁻¹), and by 7–7:30 pm 2 km past the north end of the path (0.013 s⁻¹).
- **When the domains first saw the storm:**

  | Time | Position of the 45 dBZ cell | Distance from the path |
  |---|---|---|
  | 2:54 pm (first 45 dBZ) | 34.62 N, 106.37 W | 118 km SSW |
  | 3:00 pm | 34.66 N, 106.36 W | 114 km |
  | 4:00 pm | 34.80 N, 106.26 W | 96 km |
  | ≈ 4:55 pm, enters the 1 km parent | 35.04 N, 106.26 W | 71 km |
  | 6:00 pm | 35.40 N, 106.09 W | 28 km |
  | ≈ 6:20 pm, enters the 333 m nest | 35.48 N, 106.04 W | 18 km |
  | 7:00 pm | 35.66 N, 106.00 W | 2 km |

- **The warning signature:**
  - The NWS said a developing signature appeared only a couple of minutes before the 7 pm warning. The MRMS merged
    0–2 km azimuthal shear within 5 km of the path jumped from 0.005 to 0.012–0.017 s⁻¹ at 6:44–6:46 pm, about 15
    minutes before touchdown.
  - This is a multi-radar gridded product. KABX is about 90 km away and its lowest beam is about 1 km above Santa Fe,
    so the values are coarse and conservative. It does not contradict what forecasters saw in the base data.

## What this means for the WOOF runs

The domains used here:

- **333 m nest:** `config/sf_nest333_box.geojson`, 35.48–35.95 N, 106.14–105.64 W.
- **1 km parent:** taken as the nest grown by 50 km, i.e. 35.03–36.40 N, 106.69–105.09 W. I did not open the running
  job's own configuration in `pilot/tornado/`, as instructed.

**Correction, 6 Dec, after both WOOF runs finished:** the expectation below was wrong. The WOOF 3 pm run did make a
rotating storm on the observed track, 10–15 minutes early and about 4 km west. The 5 pm run made it 7–12 minutes late,
within 2 km. See `TORNADO_20261024_WOOF.md`.

**The run from 3 pm [21 UTC], already running, is unlikely to show this storm.**

- At 3 pm the real storm was 114 km SSW, about 45 km south of the parent's edge. It could only come in through the
  lateral boundary, around 5 pm.
- That boundary is fed by HRRR's 3 pm forecast, which had no rotating storm on that track in any hour.
- Any rotating storm the run makes near Santa Fe will be its own. The environment it inherits is about right (0–1 km
  SRH ~200 m²/s², shear ~20 m/s, LCL ~430 m, modest CAPE), so a storm is possible, but not this one in this place.

**Recommendation for a second run (not launched): start from the 5 pm run [23 UTC].**

- The 5 pm HRRR run followed the real storm best, holding a rotating storm within 10 km of it from 5 to 7 pm.
- At 5 pm the real storm had just entered the 1 km parent. HRRR's 5 pm analysis, which assimilates radar, should
  therefore start the storm inside the domain rather than at the boundary.
- That leaves 2 hours to the tornado and about 1 h 20 min before the storm enters the 333 m nest.
- The weak point is the south edge. At 5 pm the storm was only about 4 km inside it, in or at the boundary relaxation
  zone (5 cells in the earlier `nest_b` setup). Moving the parent's south edge 40–50 km south, to about 34.6 N, would
  start the storm well inside. It would also cover the early track, which HRRR has as a rotating storm.
- Expect HRRR-sized errors even then: in HRRR's 5 pm run the storm reached the path about an hour late, 15–20 km
  behind the real one.
- **Fallback:** the 4 pm run [22 UTC] had the strongest rotation in the tornado's hour, but its storm would also have
  to cross the south boundary. Use it only with the parent extended about 60 km south.
- The 6 pm run [00 UTC] leaves 1 hour and had weaker rotation, so it is not recommended.

## Colour versions

Each figure that shows radar reflectivity comes in two versions:

- **house colours:** stepped viridis classes;
- **NWS colours:** the NWS radar reflectivity scale.

Both hide values under 20 dBZ, so they differ only in colour.

| Figure | House | NWS |
|---|---|---|
| Reflectivity at 7 pm by run, against MRMS | `figures/tornado/reflectivity_7pm.png` | `figures/tornado/reflectivity_7pm_nws.png` |
| MRMS rotation and reflectivity | `figures/tornado/mrms_rotation.png` | `figures/tornado/mrms_rotation_nws.png` (only the reflectivity panel and its key change) |

- **Where the NWS scale comes from:** the legend of the official NWS Radar (RIDGE) image
  https://radar.weather.gov/ridge/standard/KABX_0.gif (page https://radar.weather.gov/), retrieved 6 Dec 2026 and saved
  as `data/raw/tornado/nws/ridge_KABX_0.gif`. The legend is a near-continuous ramp from −30 to about 95 dBZ:
  - blue-grey below 10, then teal;
  - greens over 20–35, yellow over 35–45, orange to 50;
  - red over 50–60, pink to magenta over 60–70, purple over 70–80;
  - then cyan and blue.
- **How the table was made:** the legend's tick labels give a linear pixel scale. Each 1 dBZ bin takes the median
  legend colour at its centre.
- **Where the table lives:** with its extraction and a check against the saved GIF, in
  `scripts/tornado/nws_reflectivity.py`.
- **Sources that did not work:**
  - The NOAA map service `radar/radar_base_reflectivity` legend returns only RGB band swatches.
  - The NCEP GeoServer `conus_bref_qcd` style has no colour map.
  - www.weather.gov/jetstream/refl refused the automated request (HTTP 403).
- **House colours only:** updraft helicity (Figure 1), the environment figure (CAPE, CIN, helicity, shear, LCL) and
  the azimuthal-shear panels have no NWS colour convention.

## Methods and provenance

### Data

- **HRRR:** `wrfsfcf` GRIB2 from `noaa-hrrr-bdp-pds`, by byte range from each file's `.idx`. That is 624 records,
  533 MB, kept in `data/raw/tornado/hrrr/`. Fields fetched:
  - every run, for the hours ending 6, 7, 8 and 9 pm:
    - hourly-maximum 2–5 km, 0–3 km and 0–2 km UH (MXUPHL);
    - hourly-minimum 2–5 km UH;
    - hourly-maximum 0–1 km relative vorticity (RELV);
    - hourly-maximum upward vertical velocity (MAXUVV);
    - instantaneous composite reflectivity (REFC);
  - for the 4–5 pm hour, 2–5 km and 0–3 km UH only;
  - at 5, 6, 7 and 8 pm:
    - CAPE and CIN for the 90-0 mb, 255-0 mb and surface parcels;
    - 0–1 and 0–3 km SRH (HLCY, Bunkers motion);
  - at 6 and 7 pm only: 0–6 km shear (VUCSH/VVCSH) and LCL height.
- **Decoding:** with gribberish, cropped to 33.9–37.4 N, 107.8–104.0 W, into `data/tornado/hrrr_<cycle>.npz`.
- **Two GRIB surprises, checked against the data:**
  - VUCSH/VVCSH are labelled s⁻¹ but hold the 0–6 km wind difference in m/s (values around 20).
  - "HGT: level of adiabatic condensation from sfc" is already height above ground. It reads 161 m on the plains (ground
    1,553 m) and 1,503 m at Albuquerque (ground 1,593 m), which is impossible as height above sea level. The script
    asserts this.
- **MRMS:** from `noaa-mrms-pds`: 124 files, 116 MB, in `data/raw/tornado/mrms/`.
  - Composite reflectivity (QC) every 5 minutes, 2–9 pm.
  - 0–2 km and 3–6 km rotation tracks over 30, 60, 120, 240 and 360 minutes, ending 6:30, 7, 7:30 and 8 pm.
  - 0–2 km merged azimuthal shear every 2 minutes, 6:40–7:20 pm.
  - Units are 0.001 s⁻¹, packed in whole steps.
  - The decoded rotation fields have no missing-data flag, so 0 means either no rotation or no coverage.
  - Composite reflectivity of −99 is treated as no echo.
- **Soundings:** the Albuquerque (72365) 6 pm and noon soundings, from the University of Wyoming high-resolution (BUFR)
  list. The coarser IEM RAOB profile is a cross-check.
- **SPC:** the storm report CSV for 24 Oct, and the day-1 categorical and tornado outlook polygons (`.lyr.geojson`) for
  13, 1630 and 20 UTC on the 24th and 01 UTC on the 25th, tested at the path start.

### Sounding parameters

Computed in `hrrr_check.py` to match HRRR's layer definitions:

- virtual-temperature parcel CAPE and CIN, with the LCL from Bolton (1980) and an RK4 pseudo-adiabat;
- a 90 hPa mixed layer, and the most-unstable parcel searched every 6 hPa in the lowest 255 hPa;
- SRH with the Bunkers et al. (2000) right-mover, and again with the observed motion;
- surface-to-6 km bulk shear.

Wyoming's own indices differ for most-unstable CAPE (562 against 846 J/kg here; a non-virtual parcel gives 763). Its
LCL agrees: 1,619 against 1,592 m. Both are reported.

### Storm tracking

- Composite reflectivity is smoothed by 1 km and objects of 45 dBZ or more are picked out.
- The track starts at the object nearest the path at the 7:00 pm scan. It steps one scan at a time to the nearest
  object centroid within 12 km.
- The centroid jumps a few km where the cell splits (about 4–5 pm), which shows as a kink in Figure 2.
- Motion is a least-squares fit from 5:30 to 7:00 pm.

### Thresholds

- 25 and 75 m²/s² for 2–5 km UH are the usual screening values for 3 km models. In thin-CAPE mountain storms UH runs
  low, so the 25 m²/s² line is the useful one here.
- 0–3 km UH of 50 m²/s² and 0–1 km vorticity of 0.006 s⁻¹ were used as low-level checks.
- These are screening values, not calibrated probabilities.

### Limits

- Hourly-maximum fields cannot time an 8-minute tornado better than to the hour.
- "Near Santa Fe" is the median within 20 km of the path. It can include air cooled by the storms themselves.

## Files

### Scripts

Run them with `/home/christopherren/sw_rain_2026/.venv/bin/python -I`.

- **`/home/christopherren/santa_fe_woof/scripts/tornado/hrrr_check.py`:** `fetch-hrrr`, `fetch-mrms` and `fetch-obs`
  take `<raw_dir> <data_dir>`; `analyze` takes `<data_dir>`.
- **`/home/christopherren/santa_fe_woof/scripts/tornado/tornado_common.py`:** shared map, relief, TIGER and
  scale-bar helpers.
- **One script per figure:**
  - `/home/christopherren/santa_fe_woof/scripts/tornado/fig_uh_cycles.py`
  - `/home/christopherren/santa_fe_woof/scripts/tornado/fig_mrms.py`
  - `/home/christopherren/santa_fe_woof/scripts/tornado/fig_env.py`
  - `/home/christopherren/santa_fe_woof/scripts/tornado/fig_refl_7pm.py`

  `fig_mrms.py` and `fig_refl_7pm.py` make both colour versions by default; pass `house` or `nws` to make one.
- **`/home/christopherren/santa_fe_woof/scripts/tornado/nws_reflectivity.py`:** the NWS reflectivity table, with its
  source URL, its extraction and a check against the saved legend.

### Figures

Each figure has a `_qa.json` beside it. Earlier renders are in
`/home/christopherren/santa_fe_woof/figures/tornado/previous/`.

- `/home/christopherren/santa_fe_woof/figures/tornado/uh_by_cycle.png`
- `/home/christopherren/santa_fe_woof/figures/tornado/mrms_rotation.png`
- `/home/christopherren/santa_fe_woof/figures/tornado/environment_by_cycle.png`
- `/home/christopherren/santa_fe_woof/figures/tornado/reflectivity_7pm.png`
- `/home/christopherren/santa_fe_woof/figures/tornado/mrms_rotation_nws.png`
- `/home/christopherren/santa_fe_woof/figures/tornado/reflectivity_7pm_nws.png`
- `/home/christopherren/santa_fe_woof/figures/tornado/README.md`, which indexes the figures and cites the NWS source.

### Data

- **Derived:** in `/home/christopherren/santa_fe_woof/data/tornado/` (22 MB):
  - `analysis.json` holds every number in this report;
  - `hrrr_<cycle>.npz`, `mrms.npz`, and the fetch logs.
- **Raw downloads:** in `/home/christopherren/santa_fe_woof/data/raw/tornado/` (623 MB), split into `hrrr/`, `mrms/`,
  `raob/`, `spc/`, `terrarium_z9/` (relief tiles) and `nws/` (the NWS legend source and the failed source probes,
  632 KB).

### QA

- Each figure had at least three render-and-inspect rounds. I checked both the full images and full-resolution crops of
  the keys and labels.
- Fixes made between rounds:
  - The UH colour scale was cut to 10–60+, because nothing reaches 75.
  - Overlapping key labels were moved apart.
  - Peak rings now go on every coloured peak and have a white halo.
  - Scale bars and north arrows moved off the data into the keys. Each is checked against a geodesic length, and north
    is checked as up.
  - The 7 pm colour in Figure 3 was darkened, and y-ticks are now kept within the axis limits.
- The text-fit gate (Inter font, no overflow, no overlapping text) passed on every final render. That includes the two
  NWS-colour outputs, each inspected in full and with its key at full resolution. The house versions were re-rendered
  through the same code afterwards; earlier renders are in `previous/`.
- The peak values Figure 1 prints and the rotation numbers Figure 2 quotes are re-derived from the fields, and asserted
  against `analysis.json`.
- Figure 1's first two rounds were overwritten by the style module's save routine. Since then every round is kept with
  a timestamp.
