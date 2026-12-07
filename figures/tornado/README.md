# Santa Fe tornado, 24 Oct 2026: figures

The reports are `/home/christopherren/santa_fe_woof/docs/TORNADO_20261024_HRRR.md` (HRRR, radar) and
`/home/christopherren/santa_fe_woof/docs/TORNADO_20261024_WOOF.md` (the WOOF runs). Each PNG has a `_qa.json` from the
text-fit gate. Earlier renders are kept in `previous/`, with timestamps.

## Start here: which forecasts saw the storm?

`summary_which_runs.png` (house colours; no colour scale with an NWS convention is used).

**Caption:** Each row is one forecast, started at the time shown, and the dot on the left says whether it put a
spinning thunderstorm near Santa Fe between 6 and 8 pm on 24 Oct. The middle column shows how close that spinning storm
came to the tornado's path, and the right column shows when, compared with the 7:00 pm tornado. Only HRRR's 4 pm run had
a spinning storm near the city in the right hour; HRRR's 5 and 6 pm runs brought it an hour or more late; both WOOF
runs put it 2–3 km from the path within about 10 minutes of the tornado.

**Notes on the summary:**
- **"Spin"** is the forecast's mid-level storm rotation (2–5 km updraft helicity, compared on a 3 km grid). "Yes" means
  at least 25 m²/s² within 25 km of the path; "weak" means 10–25.
- **Timing resolution:** HRRR's timing is only known to the hour, so it is drawn as a bar.
- **WOOF rows** use the 333 m grid. The 1 km grid gives 1–3 km, 12 minutes early (3 pm run) to 16 minutes late (5 pm
  run).

## Two colour versions where a convention exists: the NWS colours are the primary version

| Figure | NWS colours (primary) | House colours |
|---|---|---|
| HRRR reflectivity at 7 pm by run, against MRMS | `reflectivity_7pm_nws.png` | `reflectivity_7pm.png` |
| MRMS rotation tracks and reflectivity | `mrms_rotation_nws.png` (only the reflectivity panel and its key change) | `mrms_rotation.png` |
| WOOF reflectivity at 7 pm against MRMS and HRRR | `woof_refl_7pm_nws.png` | `woof_refl_7pm.png` |
| WOOF 3 pm run, reflectivity at 7 pm | `woof_refl_7pm_tor21_nws.png` | `woof_refl_7pm_tor21.png` |
| Reflectivity animation, 5–9 pm: radar, WOOF 5 pm run, WOOF 3 pm run | `woof_refl_anim_nws.mp4` (still: `woof_refl_anim_nws_7pm.png`) | `woof_refl_anim.mp4` (still: `woof_refl_anim_7pm.png`) |

**About the animations.** They run at 30 frames per second, one frame every 18 seconds of storm time, and hold the
7:00 pm frame for one second.
- **Real outputs:** the radar every ~2 minutes (its native scan cadence), the WOOF 333 m grid every 5 minutes and the
  1 km grid every 15 minutes.
- **Every frame in between is estimated from storm motion.** I computed optical flow between consecutive real outputs,
  moved both neighbours along it to the in-between time, and blended them by time. These are not cross-fades
  (`scripts/tornado/flow_interp.py`).
- **Banded echoes south of the city** in the WOOF panels are in the model output itself; the interpolation does not
  make them.
- The earlier 4 fps versions are in `previous/`.

- **The NWS reflectivity scale** was taken from the legend of the official NWS Radar (RIDGE) image
  https://radar.weather.gov/ridge/standard/KABX_0.gif (page: https://radar.weather.gov/), retrieved 6 Dec 2026. A copy
  is saved at `/home/christopherren/santa_fe_woof/data/raw/tornado/nws/ridge_KABX_0.gif`.
- **The table:** each 1 dBZ bin takes the legend's colour at that dBZ. The legend's tick labels give a linear pixel
  scale, and the GIF's colours are exact palette entries. The table, its extraction and a check against the saved GIF
  are in `/home/christopherren/santa_fe_woof/scripts/tornado/nws_reflectivity.py`.
- **Display floor:** both versions hide values under 20 dBZ, so they differ only in colour.

## House colours only

- `uh_by_cycle.png`: updraft helicity.
- `environment_by_cycle.png`: CAPE, CIN, helicity, shear and LCL.
- The azimuthal-shear (rotation) panels of `mrms_rotation*.png`.
- `woof_uh_swath.png`: WOOF updraft helicity, as modelled and at 3 km.
- `woof_track.png` and `woof_track_tor21.png`: storm tracks and the time–distance chart.
- `woof_uh_swath_tor21.png`: the 3 pm run's updraft helicity.

None of these quantities has an NWS colour convention, so there is no NWS version.

## Scripts

All are in `/home/christopherren/santa_fe_woof/scripts/tornado/`:

- `fig_summary.py` (the summary), and `fig_uh_cycles.py`, `fig_mrms.py`, `fig_env.py` and `fig_refl_7pm.py`, one per
  figure. `fig_mrms.py` and
  `fig_refl_7pm.py` make both colour versions by default; pass `house` or `nws` to make one.
- `tornado_common.py`: shared map, relief, TIGER and scale-bar helpers.
- `nws_reflectivity.py`: the NWS reflectivity table.

Run them with `/home/christopherren/sw_rain_2026/.venv/bin/python -I`.
