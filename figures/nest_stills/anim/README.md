# Night animations: 333 m temperature, and heat from the sky and clouds (v2)

**These animations show a forecast.** One night of it has been compared with stations (`docs/OVERNIGHT_RESULTS.md`):
from 7 pm to 8 am it ran about 3 °F too warm at 16 citizen weather stations and 3.4 °F too warm at the Santa Fe
airport, and was within 1 °F at Santa Fe SNOTEL 922. All times are MST (UTC − 7).

The run: WOOF-ArWen 1.2.2, a 1 km parent with a 333 m nest, started from the HRRR 00Z cycle of 6 Dec 2026
(5 pm MST Sat 5 Dec), 15 h long. See `../README.md` for the run and `../oblique/README.md` for the 3D views. The
first version of this README (v1, before the band, sky and camera move) is kept as `previous/README_v1.md`.

## Files

All in `/home/christopherren/santa_fe_woof/figures/nest_stills/anim/` unless stated otherwise.

| File | What it is |
|---|---|
| `night_sw.mp4` | temperature, 1920 × 1080 px, H.264 High, yuv420p, 30 fps, 5 pm Sat to 8 am Sun (v3: no band) |
| `night_sw_web.mp4` | the same at 1280 × 720, CRF 22 (on `web/v2/nest.html`) |
| `night_sw_nws.mp4`, `night_sw_nws_web.mp4` | the temperature video in NWS NDFD temperature classes (same frames, layout and camera) |
| `sky_heat_sw.mp4`, `sky_heat_sw_web.mp4` | heat from the sky and clouds, same format, 5:15 pm Sat to 8 am Sun (house colours only) |
| `key_<time>.png` | temperature key frames, 2400 × 1350 px: 6 pm, 9 pm, 1 am, 3:30 am, 4 am, 6 am, 7 am, 7:30 am |
| `key_<time>_nws.png` | NWS-colour temperature key frames at the same times |
| `key_sky_<time>.png` | sky-heat key frames at the same times (the version used) |
| `night_sw_poster.png`, `sky_heat_sw_poster.png` (+ `_web.jpg`) | posters: the 7 am frame of each video |
| `frames_v2_info.json`, `encode_v2_info.json`, `check_v2_info.json` | render timings, encoder streams, video spot-check |
| `qa_v2_round7.json`, `qa_v2_round8.json` | key-frame QA (text gate for every overlay and band, timings, sun position) |
| `anim_numbers.json` | region means through the night and the cold-block onset (from v1, unchanged) |
| `check/` | frames pulled back out of the finished mp4s |
| `previous/` | earlier rounds: v1 videos (with and without the headline), key frames r1–r6, raw-vs-relative sky-heat key frames |

Frames: `/home/christopherren/santa_fe_woof/data/anim_frames/night_sw/` (481 PNGs), `.../night_sw_nws/` (481) and
`/home/christopherren/santa_fe_woof/data/anim_frames/sky_heat_sw/` (473 PNGs).

Script: `/home/christopherren/santa_fe_woof/scripts/nest_stills/make_anim.py`, run with
`/home/christopherren/sw_rain_2026/.venv/bin/python -I`. v2 stages: `--v2keys`, `--v2frames` (measures first and
refuses to start if the estimate exceeds 60 min), `--v2encode`, `--v2check`; `--glw-mode rel` picks the sky-heat
version. It imports `make_stills.py` and `make_obliques.py` and edits neither.

## v3 (latest): the temperature videos without the band

At the user's request the sun-height, sun-direction and radiation band is gone from both temperature videos
(`night_sw`, `night_sw_nws`); the sky-heat video keeps it.
- **Layout:** the scene takes the whole 1920 × 1080 frame under the key band. It is framed to the block's height, so
  the block is about 1.25× larger than in v2 and its two side corners (the far west and east plains) run a little off
  the edges.
- **Kept:** the sky that follows the sun, the clock, the snow edge, the key, labels, scale bar and north arrow.
- **Camera move:** the same turn, approach and tilt (looking 40° → 48°, 110 → 88 km, 13.3° → 15.5°), but the framing
  no longer pushes in: in this taller frame the block's own height (near corner to summit) is the limit, so pushing in
  would cut the summit or the scale bar.
- **Render:** 481 frames of both videos in 281 s on 12 workers (5.7 s per frame for both, one process); text gate
  0 failures. Sizes: `night_sw` 9.12 MB (web 2.71), `night_sw_nws` 10.92 MB (web 3.31), 18.03 s each. Frames pulled
  back from the mp4s match the PNGs (mean difference 1.24–1.67 of 255).
- **Key frames** (`key_<time>.png`, `key_<time>_nws.png`, 2400 × 1350) are the v3 layout; the v2 ones with the band
  are in `previous/` (`*_r11`), as are the v2 videos (`night_sw_r6.mp4`, `night_sw_nws_r1.mp4`).
- **QA:** round 11 showed the framing pulling out at dawn (the push-in target only adds height in this layout);
  round 12 fixed the framing to the block's height and kept the camera move.

## What changed from v1 (v2)

- **No headline.** "Temperature" is gone; the unit sits beside the colour bar and the note ("one scale all night ·
  times MST · heights ×2") sits under the ticks. The clock moved into the white key band, top left, so it stays
  readable over the night sky.
- **The dark dash above the scale bar is gone.** It was OSM "Synergia Ranch", a 0.75 × 0.69 km area tagged
  `building=no` (a conference-centre site outline). The shared Overpass query matched every way with a `building`
  key, so 125 `building=no` areas (campus and site outlines; others include the Santa Fe Institute campus and the
  Department of Public Safety) were filled as buildings in the drape. The animation's drape is rebuilt without them
  (`data/nest_stills/fabric_wide_30_m_no_building_no.npz`); it is identical to the shared drape everywhere else
  (1,270 of the texels under `building=no` areas change, none outside them). **The existing stills in `../` and
  `../oblique/` still carry these areas**; that is not changed here.
- **1920 × 1080** with a band under the scene: sun height, sun direction and radiation at the ground.
- **A sky behind the block** that follows the real sun elevation.
- **A slow camera move** across the night.
- **The edge of the snow cover** as a thin white dashed line.

## Method

- **Field:** the raw 333 m 2 m temperature (`T2`, 61 outputs every 15 min, 5 pm Sat to 8 am Sun), bilinear onto the
  30 m terrain. One viridis scale for the whole night, 0–35 °F: the 0.5th and 99.5th percentiles over all 61 outputs
  × 22,356 cells are 4.88 and 32.69 °F, rounded outward to 5 °F. End arrows mark what lies beyond (1,320 of 1,363,716
  cell-outputs below 0 °F, lowest −4.98 °F; 5 above 35 °F, highest 35.39 °F). The 32 °F mark is on the key.
- **Time:** the field (never the image) is interpolated linearly between the 15-minute outputs, 8 frames per output;
  the first and last frames are held for 1 s. The clock shows the nearest 15-minute output, in fixed character
  slots so the colon never moves.
- **Rendering:** `make_anim.geometry()` replays `make_obliques.render()` step for step and keeps, for every 2×
  supersampled pixel, the terrain sample it sees; a frame is then a recolouring of that geometry. With the camera
  moving, the geometry is rebuilt for every frame (once per frame for both videos). At a fixed camera the recolouring
  matches `render()` itself to within 1 grey level of 255 (`--verify`: mean difference 0.0001, identical coverage).

### Camera move

- From view (a) at 5 pm (looking 40°, 110 km out, 13.3° down) to looking 48°, 88 km out, 15.5° down at 8 am, eased
  (slow at both ends).
- The framing blends from the whole block toward a box around Santa Fe, the ski basin, Santa Fe Baldy, Lake Peak,
  the block's highest ground and its near corner. Keeping the near corner keeps the scale bar in the picture, so the
  push-in is gentle (about 1.15×).
- Labels keep the side they had in the first frame, and the scale bar keeps its edge, so nothing hops as the camera
  turns. The north arrow and the sun-direction dial follow the camera.

### Sky behind the block

- Colours follow the sun's elevation at the Plaza (NOAA solar position): a warm horizon glow at sunset (5 pm,
  −2.6°), dark slate from about −14° (by 6 pm), dawn glow returning from about −8° (6:25 am), pale day sky once the
  sun is up (7:04 am geometric sunrise).
- The sky is only the backdrop: it fills the pixels where no terrain or wall is drawn, and fades to white toward the
  block's near corner. The block, its colours and the haze are exactly as before.
- **Lighting:** the scene keeps the maps' cartographic hillshade (sun at azimuth 315°, 42° up) all night. That is a
  map convention, not the model's sun: the model ignores slopes and shadows entirely (below).

### Snow edge

- A thin white dashed line traces the edge of the model's snow cover (SNOWC = 0.5, 333 m cells lightly smoothed,
  loops under 1 km dropped). Snow covers about 10 % of cells, all above about 2,750 m, and barely changes through the
  night.
- Why a line and not a sheen or stipple: a sheen lifts cells toward white, and in viridis lighter reads as warmer;
  a stipple at the 30 m texture is about one pixel and would crawl under the moving camera (a judgement, not tested).
  The line leaves every cell's colour untouched.

### Sun and radiation band

- **Sun height:** NOAA solar elevation at the Plaza for 5 pm to 8 am, horizon at 0°, the part below the horizon
  muted grey, above it in the house orange; a cursor and dot move with the clock.
- **Sun direction:** the ground circle at the block centre as the scene's camera sees it, so every compass direction
  on it (north included) points as in the scene. The dot is the sun's azimuth (hollow below the horizon, orange
  above): it sets behind the viewer's left and rises off to the right.
- **At the ground:** area means of SWDOWN ("Sunlight") and GLW ("Heat from sky and clouds"), W/m², from the 333 m
  output (`pilot/overnight/t1-bref/t1-bref_d02_sfc.npz`, checked bit-identical to `nest_b` for T2 and SWDOWN).
  - The 5 pm output is the model's placeholder before its first radiation call (GLW a constant 300 W/m² in every
    cell, SWDOWN and OLR 0); the script checks this and the curves start at 5:15 pm.
  - Radiation is recomputed every 12 min (RRTMG, `ra_sw_physics = ra_lw_physics = 4`, `radt = 12`), so the
    15-minute outputs show values held from the latest 12-minute step.

### Numbers verified (sun and radiation)

| Check | Result |
|---|---|
| Sunset at the Plaza, Sat 5 Dec | 4:45:30 pm MST geometric (0°), 4:50:30 pm apparent (−0.833°), azimuth 242° |
| Sun at 5 pm | −2.6° |
| Lowest sun | −76.8° at 11:55 pm |
| Sunrise, Sun 6 Dec | 7:00:00 am apparent (−0.833°), 7:04:30 am geometric; azimuth 117.5–118.2° (ESE) |
| Sun at 8 am | +9.6° (azimuth 126.8°) |
| First sunlight in the model | the **7:15 am** output, in all 22,356 cells at once (area mean 27.0 W/m²); the 7 am output is 0 everywhere. Then 62.0, 100.0 and 139.0 W/m² at 7:30, 7:45 and 8 am |
| Consistent with one radiation step? | Yes. Steps fall at 6:48, 7:00 and 7:12 am; the sun is −2.9°, −0.75° and +1.4° then. The 7:15 output carries the 7:12 step, the first with the sun above the horizon |
| Terrain and sunlight | `slope_rad = 0`, `topo_shading = 0` (stage-binding.json, public-wrapper-result.json; absent from namelist.input, whose defaults are off) |
| Aspect check, 8 am (sun 9.6° up, from 127°) | slopes over 15° facing the sun (within 45°): 146.4 W/m² (287 cells); facing away: 145.1 W/m² (404 cells); flat: 136.2. Facing the sun should give about 2.5× the direct beam of facing away if slopes counted; it gives 1.01×. SWDOWN follows height instead (r = 0.86): higher cells get more |
| GLW, area mean | 214 at 5:30 pm, 208 at 6 pm, peaks 237 at 8:30 pm, 213–216 from 10 pm to 2 am, 209 at 3 am, 194 at 4 am, 190–193 after |
| Where the 3–4 am drop happens | above 3,000 m GLW falls from 246 to 160 W/m²; over the city it stays at 203 |

The fall in sky heat over the mountains between 3 and 4 am coincides in time and place with the cold blocks in lighter-wind cells
(caveats). This is a coincidence shown by the numbers, not a demonstrated cause.

## Heat from the sky and clouds (`sky_heat_sw.mp4`)

- **Field:** GLW, the downward longwave radiation at the ground: the heat the sky and clouds radiate down. Under
  cloud it is high; under clear sky low.
- **Elevation check (done before rendering):** with a clear sky, GLW falls with height because there is less air
  above.
  - From 4 to 8 am the sky is clear everywhere and height explains 98–99 % of GLW: −36.3 W/m² per km (one line fitted
    to every cell of the 5–8 am outputs), about 80 W/m² from the plains to the peaks, with a residual s.d. of about
    2 W/m².
  - Before 3:30 am height explains only 3–48 % (with a positive slope on some frames: cloud over the mountains) and
    the residuals run about −60 to +75 W/m². Cloud adds up to +119 W/m² above the clear-sky line.
  - Both versions were rendered as key frames (`previous/` and `qa_v2_round7.json`). The raw field shows the cloud in
    the evening, but in the clear hours it turns into an elevation map (plains pale, mountains dark) that reads as
    "cloud over the plains". **The version used is relative:** GLW minus the clear-sky value at each cell's height
    (the fitted line), labelled "above clear sky at that height". In the clear hours it is near 0 everywhere, as it
    should be.
- **Scale:** one for the whole night, −20 to +120 W/m² (0.5th and 99.5th percentiles −4.0 and +115.7, rounded
  outward to 20; nothing falls outside).
- **Colour:** a ramp from dark slate (clear) to pale grey (cloud), linear in CIELAB, so lightness rises evenly; it
  reads without colour vision. The house guidance asks for viridis for sequential values, but the temperature video
  beside it already uses viridis, and two different quantities on one ramp invite reading one as the other. The
  showpiece register already uses semantic ramps (the water-blue rain ramp), so this follows that precedent; flag it
  if viridis is wanted.

**What the sky-heat video shows** (from the frames, with area means of the relative field):
- **5:15–6 pm, during the nest's spin-up:** pale patches over the south-west plains near La Cienega, which come
  and go from one output to the next. Treat them with the spin-up caution.
- **About 6:15–9 pm:** cloud builds over the mountains (above 3,000 m: +83 W/m² at 6:15 pm, +105 by 7:45 pm). Long
  west–east streaks lie across the plains east of the city and toward Eldorado (eastern plain: +44 W/m² at
  8:15–8:45 pm). By 8:15 pm the cloud over the mountains reaches down the western slopes toward Tesuque. The streaks
  grow, change shape and fade largely in place; in these frames they do not clearly travel, so no drift is claimed.
- **About 9:30 pm to 2:30 am:** the plains are clear (eastern plain under +10 W/m² from 9:45 pm), and a steady cap of
  cloud sits over the high mountains (+107 to +114 W/m² above 3,000 m).
- **About 2:45–4:15 am:** the cap shrinks inward toward the crest around Santa Fe Baldy and Lake Peak (+97 at 2:45,
  +61 at 3:15, +13 at 3:45 am) and is gone by 4:15 am. After that the whole area is near 0: clear sky.
- The clearing over the mountains falls in the same hour, and over the same ground, as the cold blocks (in lighter-wind cells) in
  the temperature video. Clear skies let the ground cool faster, so the timing is suggestive, but these runs do not
  show that one causes the other.

## Timings (this workstation, CPU only, shared with other jobs)

| Step | Time |
|---|---|
| Geometry for one frame at 1920 px (camera moving, so once per frame) | about 2.3 s |
| One frame of both videos (geometry once, two recolours, two overlays, two bands), one process | 4.6–6.0 s |
| One key time at 2400 px, three videos (temperature, sky raw, sky relative) | 6.4–8.9 s |
| Temperature + sky heat, 481 + 473 frames, 12 workers (`frames_v2_info.json`) | 277 s wall (6.75 s per frame per worker; machine shared with another agent's 12 workers) |
| NWS temperature video, 481 frames, 12 workers (`frames_v2_nws_info.json`) | 254 s wall |
| Encoding, each video: full / web | 3.9–4.6 s / 2.5–2.8 s |

The script measures one frame first and refuses to start if the estimate exceeds 60 min; the estimate was 4.0 min,
so the camera move was kept.

| Video | Full (1920 × 1080, CRF 18) | Web (1280 × 720, CRF 22) | Length |
|---|---|---|---|
| `night_sw` | 7.09 MB | 2.15 MB | 18.03 s (481 frames + 1 s holds) |
| `night_sw_nws` | 8.38 MB | 2.55 MB | 18.03 s |
| `sky_heat_sw` | 5.15 MB | 1.61 MB | 17.77 s (473 frames + 1 s holds) |

## Colours: house and NWS (the standing rule)

- **Temperature:** both. `night_sw_nws` uses the NWS NDFD temperature table in `web/v2/nws_colors.json` through
  `make_stills.temp_scale(kind="nws")`, the reference implementation of `../hero_nws.png`. The classes cover every value
  of the night (−5 to 40 °F); the key is stepped, with no 32 °F mark. The layout, camera, sky, band and labels are
  identical: the crop and the label sides are always taken from the house video.
- **Sky heat:** house colours only. The NWS has no colour convention for downward longwave radiation at the ground.
  The GOES infrared enhancement is a scale for satellite brightness temperature, a different quantity, so it is not
  used.

## What the temperature video shows (numbers from `anim_numbers.json`)

| MST | City | Plains < 2,300 m, west half | Plains < 2,300 m, east half | Above 3,000 m | 2 km round Pojoaque | 2 km round Eldorado |
|---|---|---|---|---|---|---|
| 5 pm | 29.9 | 31.0 | 29.0 | 15.7 | 32.9 | 28.8 |
| 8 pm | 28.5 | 29.3 | 27.3 | 13.8 | 28.9 | 28.7 |
| 11 pm | 28.6 | 29.0 | 25.8 | 12.7 | 32.1 | 27.1 |
| 2 am | 28.1 | 27.9 | 24.4 | 12.1 | 31.5 | 25.3 |
| 4 am | 27.4 | 27.4 | 23.5 | 9.0 | 30.5 | 24.7 |
| 7 am | 25.6 | 25.5 | 22.7 | 8.8 | 28.6 | 22.1 |
| 8 am | 27.7 | 28.6 | 27.5 | 12.9 | 31.8 | 27.2 |

- The plains cool from yellow to green through the night. The eastern plain, toward Eldorado and the right of the
  block, cools first and most: 6.3 °F from 5 pm to 7 am, already 3.2 °F colder than the western plain by 11 pm.
- The city and the Pojoaque side stay the warmest ground. The city cools 4.3 °F; around Pojoaque the air warms again
  by 3.2 °F between 8 and 11 pm and stays near 30–32 °F until 4 am.
- The mountain cools slowly through the evening, then drops 2.4 °F above 3,000 m between 3 and 4 am, when the
  cold blocks in lighter-wind cells switch on.
- After sunrise, 7 to 8 am, every area warms by 2–5 °F.
- Not claimed: the frames do not show cold air pooling in individual canyons.

## Caveats

- **Cold blocks in lighter-wind cells, 3–4 am onward, left in.** Purple, hard-edged patches appear around the ski basin and Lake
  Peak between 3 and 4 am and last until sunrise. The spread of temperature about a height trend above 2,500 m jumps
  from 1.6 °F at 3 am to 3.1 °F at 4 am and is back to 1.4 °F at 8 am. `docs/OVERNIGHT_RESULTS.md` shows they come from
  the 2 m diagnostic where the wind drops (the 8 m air stays smooth): model behaviour, not terrain cold pools. The
  blocks form in lighter-wind cells (median 6–7 mph against 11–12 mph elsewhere; only about 7 % are below 2 mph, per
  the wind agent's numbers in `README_wind.md`), so "calm" overstates it.
- **Spin-up:** the same spread is also high from 5:30 to 6:30 pm (2.6 °F) while the nest starts up.
- **Warm north edge:** the outer five rows along the north edge are about 1.8 °F warm at 7 am (nest boundary blend).
- **The model has no terrain sunlight:** with `slope_rad` and `topo_shading` off, every cell is lit as if flat, with
  no ridge shadows; first sunlight arrives everywhere at once.
- **Interpolated frames:** motion between two 15-minute outputs is a straight-line blend.

## QA (rounds actually done)

v1 (rounds 1–4, before the band): see `previous/README_v1.md`.

- **Round 5 (two fixes):** headline removed, unit and note moved into the key; the dash traced to the `building=no`
  area and the drape rebuilt; checked side by side with r4 at full resolution (the dash is gone, nothing else moved).
- **Round 6 (band):** text gate failures fixed in turn: y-tick labels past the left edge (offset given in axes
  fraction, not inches), the sky-heat label running into the panel label, "Sunlight" against "above 3,000 m". The
  faint above-3,000 m sky-heat line was then dropped as clutter (the coordinator allowed this).
- **Round 7 (v2: sky, camera, snow edge, both sky-heat versions):** the gate caught the clock's two "0" boxes
  overlapping by 2 px at "5:00" (slots widened from 1.12× to 1.22× the widest digit), and the relative note running
  off the right edge (shortened). Raw against relative compared at 9 pm, 3:30 am and 6 am.
- **Round 8:** at 7:30 am the summit ridge was cut by the top edge (the framing now includes the block's highest
  ground), and the scale bar had switched edges as the camera turned (now fixed to its first edge). All 16 key frames
  pass the strict text gate.

- **Round 9–10 (NWS):** the first NWS key frames had a taller band (312 against 256 px) because the crop was taken from
  the NWS key's ink, which has no 32 °F label at the top; the crop now always comes from the house video. All 8 NWS key
  frames pass the strict text gate.
- **Full videos:** a first full render was reviewed (the dawn frame at 6:30 am and the sky-heat frames). The cursor
  ran through the static labels "horizon", "Heat from sky and clouds" and "Sunlight", so the labels got white halos and
  sit above the cursor, and both videos were rendered again (the first versions are in `previous/`).
- **Video spot-checks:** frames pulled from each mp4 at the opening hold, 8 pm, 1 am, 3:45 am, 6:30 am and 7:45 am
  match their PNG frames: mean difference 1.05–1.24 (temperature), 0.89–1.04 (sky heat) and 1.20–1.38 (NWS) of 255,
  as expected for H.264 at CRF 18 (`check_v2_info.json`, `check/`). Every overlay passed the text gate in the full
  runs (0 failures).
- **Contact sheets:** hourly sky-heat frames (5:15 pm to 1 am), 15-minute crops of the eastern cloud streaks (7:00 to
  8:15 pm) and of the clearing (2:15 to 4:15 am) were inspected for the description above.
