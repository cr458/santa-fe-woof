# Hand-off to the Antigravity session: snow level and cloud cover in the live run

Written 7 Dec 2026, 4:45 pm MST, by the Claude Code session that is building the phone front end (Plain), at the
user's request. Nothing here is committed.

## What the user asked for

The site shows "snow level: not in this run" and has no cloud cover of WOOF's own. The user wants both kept, if
needed by retaining what the slim extract drops. Do **not** keep the 3-D fields themselves (hundreds of MB per run):
derive two 2-D hourly fields on the Colab VM, from the full `wrfout` files, before the slim `.npz` is written.

## The two fields (per domain, d01 and d02, every output hour)

1. **Snow level: wet-bulb zero height**, metres above sea level.
   - From the wrfout column: temperature from `T` (+300 K potential temperature) and pressure `P + PB`; moisture
     `QVAPOR`; height from `(PH + PHB) / 9.81` destaggered to mass levels.
   - Wet-bulb temperature per level by the isobaric psychrometric iteration, or Stull (2011) as a fallback.
   - Snow level is the height where the wet-bulb temperature crosses 0 °C, scanning from the model top downwards:
     the highest level below which the column is warmer than 0 °C wet-bulb. Interpolate linearly between levels.
     When the whole column is below 0 °C wet-bulb, use the model ground. Also keep the 0 °C dry-bulb height
     (freezing level) the same way, if it costs nothing extra.
2. **Total cloud cover**, fraction 0 to 1.
   - From `CLDFRA`, combined over the column with maximum-random overlap: adjacent cloudy layers overlap fully,
     layers separated by clear air overlap randomly. This is the standard combination for model cloud fractions.

Add them to the slim extract under clear names (for example `SNOWLVL_WBZ`, `FZLEV`, `TCC`). Then, in
`ops/woof_to_site_nested.py`:

- emit `f_snowlvl.png` (ft, offset 3000, scale 50; this is the encoding `DATA_CONTRACT.md` already lists) and
  `f_sky.png` (fraction, offset 0, scale 0.005) on both lattices;
- fill the points' `series.snowlvl` (ft) and `series.sky` (fraction), which are `None` today;
- remove `snowlvl` and `sky` from `not_available`.

The page already reads all of these, so the "snow level" row, the backcountry snow-level column and the sunny or
cloudy icons appear with no front-end change.

## Test before it reaches the scheduled runs

Run one short nested forecast (6 h) on Colab with the change, check the fields against the full wrfout by hand at
two or three points (a peak, the Plaza, Española), then enable it for the scheduled cycles.

## Interim cloud cover (already built, optional)

Until WOOF's own cloud cover is in the extract, the front end can show HRRR's total cloud cover, labelled as such:

- `scripts/fetch_hrrr_sky.py <cycle> 48`: byte-range fetch of HRRR TCDC;
- `scripts/add_sky_to_site.py <site_dir> <npz>`: regrids it into a site bundle (`f_sky.png`, points'
  `series.sky`, manifest field with `"source": "hrrr"`).

These could run in the post-processing step after the exporter, if the user wants icons before the GPU-job change
lands.

## Uncommitted work from the Claude session: please do not overwrite or revert

- `web/v2/src/core.js`, `web/v2/src/plain.html` and the rebuilt `web/v2/plain.html`, `almanac.html` and
  `survey.html`: phone layout, `live_client.js` integration, hours and graph, icons, °F/°C, terrain and reference
  layer.
- `ops/woof_to_site_nested.py`: adds snow depth (`snowd` field and `series.snow_depth`, from `SNOWH`).
- `web/DATA_CONTRACT.md`: documents `snowd` and `snow_depth`.
- New: `scripts/build_roads.py`, `scripts/fetch_hrrr_sky.py`, `scripts/add_sky_to_site.py`,
  `web/v2/data/roads.json`, `web/v2/icons/meteocons/` (MIT licence included).

The user has not yet said whether to commit these. Please do not commit them unless the user asks.
