# Explainers: resolution ladder, physics dial, calm-cell decoupling

6 December 2026. Case: the WOOF-ArWen 1.2.2 Santa Fe nest (1 km outer grid, 333 m inner grid). It was driven by the HRRR
00 UTC 6 Dec cycle and ran from 5 pm MST Sat 5 Dec to 8 am MST Sun 6 Dec. Every number comes from `pilot/overnight/`
at render time and is checked against `figures/overnight/numbers.json` by asserts in the scripts. All times are MST.

Other agents own `xsec/` and `xsec_fable/` in this folder. These notes do not cover them.

## Files

| Output | Script |
|---|---|
| `ladder.mp4` (1920 × 1080, 30 fps, 20 s) and key frames `ladder_k1_3km.png`, `ladder_k2_1km.png`, `ladder_k3_333m.png`, `ladder_k4_30m.png` (2400 × 1350) | `scripts/explainers/ladder.py` |
| `web/v2/physics.html` (new page) and its maps in `web/v2/physics/` (10 temperature maps, 4 difference maps, `page_data.json`); screenshots in `physics_shots/` | `scripts/explainers/physics_page.py` |
| `decouple.mp4` (1920 × 1080, 30 fps, 20.9 s), key frames `decouple_k1_2am.png`, `decouple_k2_415am.png`, `decouple_k3_7am.png` (2400 px wide), and `decouple_numbers.json` | `scripts/explainers/decouple.py` |
| The wide HRRR terrain: the raw GRIB2 record in `data/raw/hrrr_hgt/`, decoded crop in `data/explainers/hrrr_hgt_nm.npz` | `scripts/explainers/fetch_hrrr_hgt.py` |

Run each script from the repository root:

```
/home/christopherren/sw_rain_2026/.venv_grib/bin/python -I scripts/explainers/fetch_hrrr_hgt.py
/home/christopherren/sw_rain_2026/.venv/bin/python -I scripts/explainers/ladder.py --round N [--keys-only]
/home/christopherren/sw_rain_2026/.venv/bin/python -I scripts/explainers/decouple.py --round N [--keys-only]
/home/christopherren/sw_rain_2026/.venv/bin/python -I scripts/explainers/physics_page.py build --round N
/home/christopherren/last-street/.venv/bin/python -I scripts/explainers/physics_page.py shoot --round N
```

- **Workers:** the videos are rendered with at most 8 worker processes and piped straight into ffmpeg (from
  `.venv_video`).
- **Earlier rounds:** kept in `previous/`. The physics page's earlier assets are in `previous/physics/`, outside the
  web folder.

## Colour modes (standing rule: house and NWS versions)

- **Physics page:** has a "colours: NWS · house" switch, with NWS as the default (the site's colours).
  - NWS mode shows the NDFD 5 °F classes from `web/v2/nws_colors.json`, with a stepped key.
  - House mode shows viridis.
  - Both modes share one scale for all five tests, −5 to 35 °F.
  - The difference maps use the house diverging ramp in both modes, because NWS has no convention for differences. A
    note under their key says so.
- **Ladder:** shows terrain only, so there is one version, in house colours (the project's warm relief). No
  `ladder_nws.mp4` was made.
- **Decoupling:** made of line plots with no colour map, so there is one version.

## 1. Resolution ladder

**The zoom, in four steps:**

| Time | View | What happens |
|---|---|---|
| 0–5 s | Northern New Mexico on HRRR's 3 km grid (a 533 × 300 km view) | The 1 km domain's outline is drawn, then the view zooms into it. |
| 5–6 s | The 1 km domain | The 1 km grid cross-fades in. The 333 m outline is drawn and the view zooms in. |
| 11 s | The 333 m domain | The 333 m grid cross-fades in. |
| 12–17 s | A 5 × 5 km (ground) box | The box is drawn, the view zooms in, and the 30 m terrain cross-fades in, inside the box only. |

**How it is drawn:**
- **Smooth zoom:** a scaling about a fixed point, eased.
- **Outside the domain in focus:** the other grids sit under a white veil.
- **Labels:** "3 km", "1 km", "333 m", "30 m terrain" and "Santa Fe", plus a geodesic scale bar and a north arrow.
  - The grid labels fade one after the other.
  - The Santa Fe label steps aside while the 5 km box is drawn, so that it never lies across the box outline.
- **The 5 km box:** placed by hand to keep the Plaza inside it, with the foothills to the east. It spans x −5.17 to
  −0.26 and y −6.07 to −1.16 km on the model projection, with relief of about 2,100–2,500 m.

**Cells:**
- Each grid's own terrain is flat-shaded: one facet per cell, lit by that cell's height gradient on its own grid.
- Colours are `plot_domain.relief_rgb`, as in `figures/domain_relief.png`.
- White cell edges fade in once a cell is wider than about 10 px.
- Shading exaggeration rises with cell size: ×4.5 for HRRR, ×3.2 for 1 km, ×2.4 for 333 m and ×1.6 for 30 m. This is a
  cartographic choice; it does not move any cell.

**HRRR:**
- The HRRR terrain is HGT:surface from `hrrr.t00z.wrfsfcf00` on AWS (noaa-hrrr-bdp-pds). Only that record was fetched,
  by its `.idx` byte range, with a generic user agent.
- The crop matches `data/hrrr/hrrr_2026120600_sfc.npz` exactly where they overlap (asserted).
- HRRR cells are drawn on HRRR's own grid, which sits 5.2° rotated against the WOOF grid. The mapping from the WOOF
  projection is a cubic fit, accurate to 0.04 m.

## 2. Physics dial page

**What each setting shows:**
- **Eight buttons:** the five finished runs, the two HRRR-physics runs and the urban canopy.
  - The two HRRR-physics runs are marked "crashed at 7:02:50 pm MST", which comes from `health` in numbers.json.
  - The urban canopy is marked "not runnable in WOOF 1.2.2".
  - The three runs with no output show the sentence and status only, with no maps.
- **Each finished run shows:**
  - the 7 am map on native 333 m cells;
  - its difference from the reference, on a shared limit of ±10 °F (2 × ceil(p99 / 2), as `analyse.py` (b));
  - three numbers;
  - one plain sentence on what the setting changes.
- **Map furniture:** place labels, scale bar and N mark are HTML (IBM Plex Mono with halos, as in Plain).
- **Table:** an "all settings" table repeats the three numbers for every run.

**Screenshots and checks:**
- Five rounds were taken at 375 and 1440 px, for the reference, MYJ (NWS and house) and a crashed run.
- In the final round there was no sideways overflow at either width, no console errors, and IBM Plex Mono loaded. See
  `physics_shots/report_round5.json`.
- Fixes made along the way:
  - the readout moved above the maps;
  - the NWS key is labelled every 10 °F;
  - the empty reference-difference box, which had labels over its message, became a one-line note;
  - crashed runs hide the maps.
- **Chromium was missing for the screenshots** (`~/.cache/ms-playwright` did not exist). It was installed with
  `playwright install --only-shell chromium` from the last-street venv: 267 MB in `~/.cache/ms-playwright`, free.

## 3. Why calm cells go cold

**Both cells are chosen by rule** (full rules in the `decouple.py` docstring):

**Calm cell: (110, 96)** on the 333 m grid, 3,331 m, 1.6 km NE of the Ski Santa Fe base.
- **Rule:**
  - above 2,500 m and at least 10 cells (3.3 km) from the grid edge;
  - 10 m wind below 1 m/s at 7 am in both YSU and MYJ;
  - in YSU, T2 within 2 °F of the 8 m air from 5 pm to 3 am;
  - then a block (T2 at least 4 °F below the 8 m air) that starts after 3 am and holds for at least 2 h to 7 am;
  - of those, the most negative 7 am T2 residual. It is −8.25 °F; 3 cells qualified out of 64 calm in both runs.
- **Rejected candidates:**
  - two cells near the north edge (row 155), excluded by the edge rule;
  - (134, 110), whose block lasts only from 6 to 7 am.

**Windy ridge: (100, 101)**, 3,477 m, 2.4 km S of Lake Peak, 3.7 km from the calm cell.
- **Rule:**
  - 10 m wind of at least 3 m/s in every frame from 3 to 7 am, in both runs;
  - at least 20 m above its 7 × 7-cell mean;
  - within 150 m of the calm cell's height and within 5 km of it;
  - of those, the windiest: mean 10 m wind 12.8 m/s from 3 to 7 am.
- **Why not the nearest windy ridge:** the first rule picked the nearest qualifying cell, (109, 96), one row south of
  the calm cell. It sits inside the same YSU cold patch (T2 11.7 °F below the 8 m air at 7 am), despite 3 m/s wind.
  - The windiest cell is the clearer example.
  - The nearest cell is not typical: only 2 of the 104 candidates (1.9 %) had a block at 7 am.
  - **These are selected examples, not a sample.**

**Drawing:**
- **Profiles:** temperature at the lowest five model levels (θ × (P / 1000 hPa)^(287/1004.5)) against height above
  ground (Z − HGT: 8, 26, 47, 72 and 101 m). T2 is marked at 2 m and the skin temperature (TSK) at 0 m.
- **Strips:** under each panel, the 2 m minus 8 m air difference through the night, with a moving cursor.
- **Readouts:** the 10 m wind in mph.
- **Time:** values between the 15-minute frames are filled in by monotone cubic (PCHIP) interpolation. The clock steps
  in 15-minute frames.

## Verified numbers (recomputed from the run files)

| 7 am MST | Reference (YSU) | MYNN | MYJ | Standard land | NLCD land |
|---|---|---|---|---|---|
| T2 residual s.d., cells above 2,500 m (°F) | 3.56 | 3.34 | 1.43 | 3.50 | 3.55 |
| r with 10 m wind | 0.68 | 0.65 | 0.46 | 0.71 | 0.69 |
| 8 m air residual s.d. (°F) | 1.07 | 1.02 | 1.10 | 1.06 | 1.06 |
| Calm cells: T2 minus 8 m air (°F, number of cells) | −6.30 (182) | −7.01 (194) | −1.46 (330) | −6.56 (170) | −6.35 (157) |
| Citizen stations, 7 pm–8 am, bias (°F, 95 % interval) | +3.0 (2.3 to 3.7) | +3.2 (2.5 to 3.9) | +2.7 (2.1 to 3.4) | +2.7 (2.2 to 3.3) | +3.0 (2.2 to 3.8) |

- **Calm and windy:** calm cells have a 10 m wind below 1 m/s, judged on each run's own wind. Windy cells
  (≥ 3 m/s) sit at −2.02 °F (YSU) and −0.91 °F (MYJ).
- **Onset:** the reference residual s.d. is 1.57 °F at 3 am and 3.11 °F at 4 am, so the blocks appear between 3 and
  4 am. MYJ is 0.71 and 1.13 °F at the same times.
- **The two cells at 7 am:**

| 7 am | YSU calm | MYJ calm | YSU ridge | MYJ ridge |
|---|---|---|---|---|
| T2 (°F) | −0.3 | 7.4 | 10.3 | 9.7 |
| 8 m air (°F) | 11.2 | 11.4 | 10.7 | 10.2 |
| T2 minus 8 m air (°F) | −11.5 | −4.0 | −0.5 | −0.5 |
| Skin (°F) | −12.9 | −20.3 | 6.1 | 5.8 |
| 10 m wind (mph) | 1.8 | 1.4 | 26.0 | 24.3 |

- **What the calm cell shows:**
  - In YSU, its T2 falls 9 °F in 15 minutes, from 3:45 to 4 am, as the 10 m wind drops to 0.7 m/s. Its 8 m air stays
    at 9.7–11.2 °F all through 3 to 7 am.
  - In MYJ, the skin in the same cell is colder still, but T2 stays within 4 °F of the 8 m air.
- **What the ridge shows:** in both runs its T2 stays between −0.5 and +0.9 °F of the 8 m air all night. All values in this table
  are in `decouple_numbers.json` (`cell_numbers`).

## QA

- **Ladder (4 rounds):**
  - r1 key frames were too pale; r2 switched to the project relief colours and fixed the Santa Fe label crossing the
    5 km box;
  - the full video went through r3 and r4. r4 sequences the grid-label fades (r3 overlapped them) and hides the Santa
    Fe label before the box outline reaches it.
  - Frames were inspected at 1920 px, in top-left crops at fades.
  - The custom text gate (inside the frame, no overlaps) passed on every frame.
- **Decouple (5 rounds):**
  - r2 changed the ridge rule;
  - r3 moved the inset map, which overlapped the wind table, added map markers to the key, gave the strip a label and
    put the strip's ticks 4 h apart;
  - r4 was the full video;
  - r5 steps the clock in 15-minute frames (r4 showed odd minutes such as 3:47).
  - `figstyle.text_gate` passed on the key frames and on 13 frames across the night.
- **Physics page (5 rounds):** described under section 2; round 5 corrected one sentence.

## Dropped or not done

- **The 3D tilt at the end of the ladder:** optional, not made.
- **The 7 am temperature on the ladder:** not drawn; it shows terrain only, so there is no NWS version.
- **A 32 °F mark on the physics page:** neither the house nor the NWS key has one, and the maps have no 32 °F
  isoline, matching `figures/overnight/a_t2.png`.
- **Commits:** none.
