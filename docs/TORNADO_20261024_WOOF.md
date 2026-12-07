# Santa Fe EF1 tornado, 24 Oct 2026: did WOOF show the storm?

Written 6 Dec 2026. All times are MDT (UTC−6 on 24 Oct). It is the companion to `TORNADO_20261024_HRRR.md`, whose
observed storm, track and HRRR scores are used here.

**The run checked here** started at 5 pm from the HRRR 5 pm cycle [23 UTC], with physics B:
- **1 km grid:** 244 × 252 km, 34.56–36.86 N, 107.28–104.50 W. Its 100 km buffer puts the storm inside the grid at the
  start. Output every 15 minutes.
- **333 m grid:** the nest box, 35.47–35.96 N, 106.15–105.63 W. Output every 5 minutes.

**The 3 pm run** [HRRR 21 UTC start, physics B]:
- **1 km grid:** the 50 km parent, 35.01–36.41 N, 106.71–105.07 W, so the real storm is outside it until about
  4:55 pm.
- **333 m grid:** the same nest box.

It finished at 12:32 pm MST on 6 Dec and is covered in its own section below and in the `_tor21` figures.

## Short answers

**1. Is there a rotating storm near the path around 7 pm?** Yes, on both grids, and it is the real storm. It is a
long-lived cell with a persistent mesocyclone: 2–5 km updraft helicity (UH), updrafts of 13–17 m/s between 1 and 6 km,
and a 55–62 dBZ core.

- **333 m grid:**
  - At 7:00 pm the main mesocyclone is 4.9 km south of the path start (UH 390 m²/s², as modelled).
  - It crosses the path start's latitude at 7:07 pm, 1.8 km west of the start point. That is its closest approach:
    7 minutes after touchdown.
- **1 km grid:**
  - At 7:00 pm the mesocyclone is 6 km south of the path start (UH 111 m²/s²).
  - It crosses at 7:12 pm, 1.0 km west, 12 minutes after touchdown; its closest approach is 0.9 km, at 7:16 pm.
- **The storm itself:** on both grids the WOOF storm's 45 dBZ cell crosses the path start's latitude at 7:02 pm, within
  0.6 km of the start point. The observed cell crossed at 6:56 pm, so it is 6 minutes late.
- **Compared at 3 km** (the same diagnostic as HRRR's, see How the comparison was made):
  - 6–7 pm: the WOOF storm has UH of 56 m²/s² 5 km SSW of the path (1 km grid) and 53 m²/s² 14 km S (333 m grid);
  - 7–8 pm: 52 and 44 m²/s².
  - HRRR's best runs had 46 m²/s² 13 km east (4 pm run) and 35 m²/s² 21 km SSW (5 pm run).
  - So WOOF counts as a hit and sits closer than either.
- **Your quick look checks out:**
  - updrafts of 15–25 m/s between 1 and 6 km within 25 km of the path from about 5:30 pm (12.8 m/s at 5:25, 14.8 at
    5:30, 16.3 at 5:40, 24.4 at 6:00);
  - UH of 390 m²/s² 6.0 km SSW of the start at 7:00 pm, and 469 m²/s² 8.8 km SSE at 7:15 pm;
  - 61 dBZ within 10 km at 7:00 pm.
  - One correction: the updrafts before about 6:30 pm belong to other cells over and west of Santa Fe. The main storm
    was still 47 km south at 6 pm.

**2. How does the WOOF track compare?** It follows the observed storm, starting behind and catching up.

- **Where it starts:** the storm is already there 15 minutes into the run. WOOF's first reflectivity output (5 pm),
  taken from HRRR's 5 pm analysis, has echo over the observed cell. At 5:15 pm the 1 km mesocyclone (UH 231 m²/s²) is
  at 34.99 N, 106.20 W, about 17 km behind the observed cell.
- **How it moves:** toward about 15° (NNE) at about 38 km/h, over 5:15–7:15 pm. The observed storm moved toward 19° at
  33 km/h.
- **The gap:** it is 17–20 km behind (about 35 minutes) from 5:15 to 6:15 pm, then closes to 9 km by 7:00 pm.
- **Sideways:** the 1 km mesocyclone runs 4–10 km east of the observed cell track south of the city (5:15–6:30 pm),
  closing to 2–3 km by 7:00 pm. The 333 m mesocyclone closes from 6 km east at 6:35 pm to 1.4 km at 7:00 and about
  0 by 7:15 (Figure W3).
- **Track match:** the share of observed track positions with 3 km UH of at least 25 m²/s² within 15 km in the
  matching hour:

  | Model | Positions matched | Share |
  |---|---|---|
  | WOOF 1 km grid | 34 of 34 (5–8 pm) | 100% |
  | WOOF 333 m grid | 22 of 23 (inside the nest) | 96% |
  | HRRR 5 pm run | 23 of 34 | 68% |
  | HRRR 4 pm run | 21 of 46 | 46% |

- **Against its own parent:** HRRR's own 5 pm run, from the same starting data, brought its storm to the path about an
  hour late. WOOF, starting from that same state, brought it within about 10 minutes.
- **The end of the storm:** WOOF weakens it too early.
  - On the 1 km grid the 45 dBZ core is gone by 7:15 pm, with weak UH continuing to 7:45.
  - On the 333 m grid the mesocyclone is tracked to 7:25 pm and the 45 dBZ cell to 7:40.
  - The observed storm was still going at 7:44, when the tracking stopped.
- **One storm or several?** Near the path it is one storm. On the 1 km grid one mesocyclone is tracked from 5:15 to
  7:45 pm. On the 333 m grid the same storm holds two or more rotating updrafts at once: the strongest on its south
  flank, and a weaker one on its east flank, 3 km east of the path at 7:00 pm. The rest of the domain has more:
  - **False cells over Santa Fe, 5:30–6:15 pm.** WOOF made strong cells over and northwest of the city. The northern
    nest had 147–179 km² of 45 dBZ or more from 5:45 to 6:15 pm, against 2–13 km² on radar. The 333 m UH there reached
    763 m²/s² at 6 pm, 8 km WNW of the path.
  - **A false southern supercell, from about 6 pm.** It follows the real storm to the south, tracks NE and passes SE of
    the city after 8 pm. It is WOOF's strongest rotation of the evening: 285 m²/s² at 3 km, near 35.04 N, 106.10 W.
    Radar there shows at most 40 dBZ at 7 pm and 0–2 km rotation of 0.008 s⁻¹ or less, so it has no observed
    counterpart.
  - **Count:** between 6 and 8 pm the 1 km grid had 1–5 rotating cells (median 3) inside the 1 km parent box of the
    earlier setup.

**3. Did the 333 m grid add anything over the 1 km grid?** A little low-level rotation and some storm structure, but
not a better position or a stronger mesocyclone.

- **Position and timing:** much the same. The 333 m mesocyclone crosses the path's latitude 5 minutes earlier (7:07
  against 7:12 pm), 1.8 km against 1.0 km west of the start. The reflectivity cells cross at the same time, 7:02 pm.
- **Mid-level rotation:** about the same once the grids are compared fairly.
  - As modelled, the 333 m UH is 4–5 times the 1 km UH: 809 against 173 m²/s² within 25 km over 6–7 pm.
  - Averaged to 3 km they match: 53 against 56 m²/s² in 6–7 pm, and 44 against 52 in 7–8 pm.
  - So the larger number comes from the finer grid, not a stronger storm.
- **Near-ground rotation:** stronger on the 333 m grid, even after averaging.
  - Within 5 km of the path start at 6:50–7:15 pm, vertical vorticity at the lowest level (about 9 m) is 0.005–0.008 s⁻¹
    on the 333 m grid.
  - Averaged to 1 km that is 0.003–0.006 s⁻¹, against 0.001–0.003 s⁻¹ on the 1 km grid: about twice as strong.
- **Reflectivity structure (Figure W2):**
  - The 333 m storm has a compact, curved core with a trailing appendage to the south and sharper edges. The 1 km storm
    is a broader blob.
  - The observed core is elongated SW–NE with 60+ dBZ west of the path. WOOF puts 56–62 dBZ near the path.
  - Neither grid shows a clear hook echo at this scale.
- **Lifetime:** the 333 m grid keeps the storm about 25 minutes longer, closer to what was observed.

**4. Rotation near the ground at tornado time.**
- Lowest model level, 7:00–7:10 pm, within 5 km of the path start:
  - 333 m grid: 0.0062, 0.0053 and 0.0074 s⁻¹;
  - 1 km grid: 0.001–0.003 s⁻¹.
- The strongest near-ground vorticity within 10 km on the 333 m grid is 0.024 s⁻¹ at 7:10 pm, 9.4 km south of the
  start, under the main mesocyclone.
- Radar's 0–2 km azimuthal shear near the path was 0.013–0.017 s⁻¹. For a symmetric vortex, vertical vorticity is
  about twice the azimuthal shear, so roughly 0.03 s⁻¹ at radar scale, about 1 km up. Those are different heights and
  scales, so this is context, not a score.
- **To be plain: neither WOOF grid can resolve this tornado.**
  - A 333 m grid resolves features of roughly 2 km at best (about six to seven grid lengths).
  - The tornado was at most 100 yd (90 m) wide, about a quarter of one grid cell.
  - WOOF's near-ground vorticity shows the parent circulation at most.
  - Simulating the tornado itself needs grid spacing of tens of metres.

## The 3 pm run [21 UTC]

**It also shows the storm, even though HRRR's own 3 pm run did not.** In `TORNADO_20261024_HRRR.md` I said a WOOF run
from this cycle was unlikely to show the storm. That expectation was wrong.

- **Where the storm comes from:** a cell appears near the south edge of the 1 km grid (35.0–35.3 N) at about
  4:30–4:45 pm, close to where and when the real storm crossed into that area (4:54 pm). These outputs cannot tell
  whether WOOF formed it inside the grid or the boundary fed it.
- **How closely it follows the real storm:** from 5:15 pm its 1 km mesocyclone stays within 2–5 km of the observed cell
  until 6:50 pm. North–south, it keeps almost exactly the observed timing (Figure W3, `woof_track_tor21.png`), but it
  runs 4–7 km west of the observed track.
- **It is early, not late:**
  - The 1 km mesocyclone crosses the path start's latitude at 6:44 pm, 4.1 km west: 15 minutes before the tornado.
  - The 333 m mesocyclone crosses at 6:50 pm, 4.4 km west: 10 minutes before.
  - Its 45 dBZ cell crosses at 6:37 pm, 6.8 km west: 19 minutes ahead of the observed cell.
- **Closest approach to the path:** 2.6 km at 6:59 pm on the 333 m grid, and 3.0 km at 6:48 pm on the 1 km grid.
- **Rotation at 3 km:**
  - 6–7 pm: 69 m²/s² 6 km north of the path (1 km grid) and 59 m²/s² 20 km SSW (333 m grid).
  - 7–8 pm: 5 and 34 m²/s². It weakens after 7 pm.
- **Track match:**
  - 1 km grid: 26 of 43 positions (60%). It counts from 4 pm, before the storm was in the grid.
  - 333 m grid: 20 of 23 positions (87%).
- **Near-ground vorticity:** stronger than in the 5 pm run.
  - Within 5 km of the path start, at the lowest level: 0.021 s⁻¹ at 6:45 pm and 0.014 s⁻¹ at 7:00 pm.
  - Along the 333 m mesocyclone: 0.011–0.035 s⁻¹.
  - This is still a mesocyclone-scale circulation, not a tornado (see question 4).
- **False alarms:** early cells over the northern nest. At 4:30 pm there are 225 km² of 45 dBZ or more against 0 on
  radar, and at 5:00 pm 143 against 38 km², with 333 m UH up to 684 m²/s².
- **Lifetime:** like the 5 pm run, it ends the storm early. The 1 km mesocyclone is lost after 7:15 pm.
- **Both runs at 7 pm:** both show banded echoes just south of the city, on both grids, so the bands are in the model
  output itself.

## The numbers

| | WOOF 333 m | WOOF 1 km | Observed |
|---|---|---|---|
| Main mesocyclone tracked | 6:35–7:25 pm (inside the nest) | 5:15–7:45 pm | — |
| Crosses the path start's latitude | 7:07 pm, 1.8 km W | 7:12 pm, 1.0 km W | tornado 7:00–7:08 pm |
| Timing, against the tornado start | +7 min | +12 min | — |
| 45 dBZ cell crosses that latitude | 7:02 pm, 0.4 km E | 7:02 pm, 0.6 km W | 6:56 pm |
| Closest approach of the mesocyclone | 1.8 km at 7:07 pm | 0.9 km at 7:16 pm | — |
| UH within 25 km, as modelled (6–7 / 7–8 pm), m²/s² | 809 / 469 | 173 / 121 | — |
| UH within 25 km at 3 km (6–7 / 7–8 pm), m²/s² | 53 / 44 | 56 / 52 | HRRR best: 46 (4 pm run), 35 (5 pm run) |
| Track match at 3 km | 22 of 23 (96%) | 34 of 34 (100%) | HRRR 5 pm 68%, 4 pm 46% |
| Composite reflectivity within 10 km at 7 pm | 61 dBZ | 60 dBZ | 63 dBZ within 5 km |
| Near-ground vorticity within 5 km, 7:00–7:15 pm | 0.005–0.008 s⁻¹ | 0.001–0.003 s⁻¹ | — |

## Figures

The reflectivity figures and the animation use NWS radar colours as the primary version, with the scale taken from
https://radar.weather.gov/ridge/standard/KABX_0.gif (see `scripts/tornado/nws_reflectivity.py`). House-colour versions
are kept beside them. Updraft helicity, vorticity, vertical velocity, the track figure and the summary are house only:
they have no NWS colour convention.

The summary `figures/tornado/summary_which_runs.png` places both WOOF runs beside every HRRR run.

- **W1, `figures/tornado/woof_uh_swath.png`:** UH swath over 6–8 pm, with the observed storm track (hourly dots), the
  path and the nest. Left column: as modelled, on the 1 km grid (Figure 1's frame) and the 333 m grid (the nest).
  Right column: the same after averaging to 3 km, on Figure 1's HRRR scale.
- **W2, `figures/tornado/woof_refl_7pm.png` and `woof_refl_7pm_nws.png`:** composite reflectivity at 7:00 pm.
  - Top row, Figure 1's frame: MRMS, WOOF 1 km, and HRRR's own 5 pm run.
  - Bottom row, the nest: MRMS, WOOF 1 km and WOOF 333 m.
- **W3, `figures/tornado/woof_track.png`:**
  - Map: the observed 45 dBZ cell track over the observed 0–2 km rotation track (2–8 pm, grey), the WOOF main
    mesocyclone tracks on both grids, and the outlines of HRRR's 4 pm and 5 pm runs' UH of 25 or more over 5–8 pm.
  - Chart: distance north of the path start against time, with the observed low-level rotation near the path.
- **The 3 pm run's figures:** `woof_uh_swath_tor21.png`, `woof_refl_7pm_tor21.png`, `woof_refl_7pm_tor21_nws.png` and
  `woof_track_tor21.png`. Outside that run's 1 km grid is shaded grey.
- **Animation, `figures/tornado/woof_refl_anim.mp4` (house) and `woof_refl_anim_nws.mp4` (NWS):** three panels from
  5 to 9 pm: radar, the WOOF 5 pm run and the WOOF 3 pm run.
  - It plays at 30 frames per second, one frame every 18 seconds of storm time, 27.7 s in all, with the 7:00 pm frame
    held for 1 s.
  - The real outputs are the radar every ~2 minutes (its native scan cadence), the WOOF 333 m grid every 5 minutes and
    the 1 km grid every 15 minutes.
  - **Every frame between real outputs is estimated from storm motion, and the video says so.** I computed optical flow
    between consecutive real outputs (OpenCV Farneback, both directions), moved each neighbour along the flow to the
    in-between time, and blended the two by time.
  - These are not cross-fades. Each source is interpolated on its own grid and at its own cadence
    (`scripts/tornado/flow_interp.py`).
  - Checks: consecutive in-between frames around 6:37 pm show smooth motion, with no tearing at storm edges or the nest
    edge. Where a storm crosses the nest edge, the visible step is the change from the 1 km to the 333 m grid.
  - The 7 pm stills are `woof_refl_anim_7pm.png` and `woof_refl_anim_nws_7pm.png`. The earlier 4 fps versions are in
    `previous/`.

![WOOF UH swath](../figures/tornado/woof_uh_swath.png)

![WOOF reflectivity at 7 pm](../figures/tornado/woof_refl_7pm_nws.png)

![WOOF track](../figures/tornado/woof_track.png)

## How the comparison was made

**Extraction.** `scripts/tornado/woof_check.py extract` reads every 1 km and 333 m output file, read only, with 8
worker processes. It keeps 2D fields per output time in `data/tornado/woof_tor23_d0N.npz`:
- WRF's interval maxima: UP_HELI_MAX (2–5 km), UP_HELI_MAX03 and W_UP_MAX;
- composite reflectivity, the column maximum of REFL_10CM;
- the largest vertical velocity between 1 and 6 km above ground;
- vertical vorticity at the lowest level, and its maximum below 1 km.

**3 km UH.** UH grows with resolution, so the as-modelled values can't be held against HRRR's 3 km thresholds. For a
fair comparison:
- u, v, w and the level heights are averaged in 3 km blocks (9 × 9 cells at 333 m, 3 × 3 at 1 km);
- vertical vorticity is computed on that 3 km grid;
- UH is summed as w × vorticity × dz from 2 to 5 km above ground, counting only layers where both are positive;
- the maximum is taken over each hour's outputs.

**Limits of the 3 km UH:**
- WOOF's UH is a snapshot every 5 or 15 minutes, where HRRR's is a maximum over every model step in the hour. If
  anything, the WOOF 3 km values read low against HRRR's.
- My own snapshot sum at full resolution does not exactly reproduce the model's UP_HELI_MAX. It exceeds it at 19% of
  cells where UP_HELI_MAX is above 50 (the largest values are 1,040 against 763 at 6 pm). WOOF's interval maximum is
  probably sampled on fewer steps.
- So UP_HELI_MAX is used only as modelled (tracking, the left-hand swaths), and all comparisons with HRRR use the 3 km
  snapshot sum computed the same way on both grids.

**Tracking.**
- **Mesocyclone:** the UH objects are UP_HELI_MAX of at least 50 m²/s² on the 1 km grid and 150 on the 333 m grid. The
  track starts from the strongest object within 12 km (1 km grid) or 6 km (333 m grid) of the path start at 7:00 pm.
  It then steps to the strongest object within that distance of the predicted position. The prediction starts from the
  observed storm's motion and is updated as the mean of the last two steps.
- **Reflectivity cells:** these use the same rule as for MRMS: smoothed composite reflectivity of 45 dBZ or more, taking
  the object that holds the mesocyclone.
- **Track match:** the same rule as for HRRR, using the 3 km UH.
- **Crossing time:** the time at which a track crosses the path start's latitude (35.6339 N), by linear interpolation.

**Other checks.**
- The interval-maximum fields reset at every output, so they cover only that interval: 8% of cells fall between
  consecutive outputs.
- The lowest model level is 8.7 m above ground (median).

## Files

All paths are absolute.

### Scripts

Run them with `/home/christopherren/sw_rain_2026/.venv/bin/python -I`.

- **`/home/christopherren/santa_fe_woof/scripts/tornado/woof_check.py`:** `extract <run_dir> <tag> <out_dir>` and
  `analyze <out_dir> <tag>...`.
- **One script per figure:**
  - `/home/christopherren/santa_fe_woof/scripts/tornado/fig_woof_swath.py` (takes `[tag]`)
  - `/home/christopherren/santa_fe_woof/scripts/tornado/fig_woof_refl.py` (takes `[house] [nws] [--tag tag]`)
  - `/home/christopherren/santa_fe_woof/scripts/tornado/fig_woof_track.py` (takes `[tag]`)
  - `/home/christopherren/santa_fe_woof/scripts/tornado/fig_woof_anim.py` (takes `<work_dir> [house] [nws]`)
- **Optical-flow interpolation:** `/home/christopherren/santa_fe_woof/scripts/tornado/flow_interp.py`. It runs in
  `/home/christopherren/santa_fe_woof/.venv_flow`, which holds OpenCV and is 228 MB.
- **Shared helpers:** `/home/christopherren/santa_fe_woof/scripts/tornado/tornado_common.py` and
  `/home/christopherren/santa_fe_woof/scripts/tornado/nws_reflectivity.py`.

### Data

- `/home/christopherren/santa_fe_woof/data/tornado/woof_tor23_d01.npz`, `woof_tor23_d02.npz`, `woof_tor21_d01.npz`
  and `woof_tor21_d02.npz`.
- `/home/christopherren/santa_fe_woof/data/tornado/mrms_refl_native.npz`: every radar scan, 4:50–9:10 pm (130 scans,
  2 minutes apart). The 155 MB of downloads are in `data/raw/tornado/mrms/`.
- `/home/christopherren/santa_fe_woof/data/tornado/woof_analysis.json`: every number in this note.

### Figures

All are in `/home/christopherren/santa_fe_woof/figures/tornado/`. Earlier renders are in `previous/`.

- `woof_uh_swath.png`
- `woof_refl_7pm.png`, `woof_refl_7pm_nws.png`
- `woof_track.png`
- `woof_refl_anim.mp4`, `woof_refl_anim_nws.mp4`, with the stills `woof_refl_anim_7pm.png` and
  `woof_refl_anim_nws_7pm.png`
- `woof_uh_swath_tor21.png`, `woof_refl_7pm_tor21.png`, `woof_refl_7pm_tor21_nws.png`, `woof_track_tor21.png`

### QA

- **Render rounds:** each still figure had at least two render-and-inspect rounds, most had three, with full-resolution
  crops of the keys. The animations had one round, and I inspected the 6 pm and 7 pm frames in both colour versions.
- **Text-fit gate:** it passed on every still and on the first and 7 pm frame of each animation.
- **Fixes made between rounds:**
  - Key labels that ran off the canvas.
  - Scale bars sitting on data.
  - A legend for the hourly dots.
  - The dashed parent box removed. It was the earlier 50 km setup; this run's 1 km grid lies beyond every frame.
  - In the animation, the 1 km field hidden under the 333 m one inside the nest.
