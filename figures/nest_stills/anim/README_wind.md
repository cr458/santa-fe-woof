# Wind: 333 m nest animation, peak-wind map, resolution comparison

**These are forecasts.** The 10 m wind has not been checked against observations. All times are MST (UTC − 7).

The run is WOOF-ArWen 1.2.2 (`pilot/overnight/t1-bref`), a 1 km parent with a 333 m nest, started from the HRRR 00Z
cycle of 6 Dec 2026 and valid from 5 pm Sat 5 Dec to 8 am Sun 6 Dec. Its U10, V10, WSPD10MAX and T2 are bit-identical to
`pilot/nest_b`, which the other stills load; the script asserts this. The run, its spin-up and its calm-cell cold
blocks are described in `../README.md`, `../oblique/README.md` and `README.md` (the temperature animation).

Script: `/home/christopherren/santa_fe_woof/scripts/nest_stills/make_wind.py`, run with
`/home/christopherren/sw_rain_2026/.venv/bin/python -I`.
- **Stages:** `--notes`, `--verify`, `--keyframes --cam sw,foothills`, `--frames --cam foothills`, `--encode`, `--check`,
  `--peak` and `--resolution`. Add `--strict` to fail on any text-gate problem.
- **Reuse:** it imports `make_stills.py` and `make_obliques.py` and edits neither. The frame machinery (geometry cached
  once, recolour per frame, field interpolated in time, the fixed-slot clock, ffmpeg from `sw_rain_2026/.venv_video`)
  is copied from `make_anim.py`, which it does not import.
- **HRRR 10 m wind:** fetched by `/home/christopherren/santa_fe_woof/scripts/nest_stills/fetch_hrrr_wind.py`, run with
  `sw_rain_2026/.venv_grib`, `python -I`.
  - Raw download: `/home/christopherren/santa_fe_woof/data/raw/hrrr_wind/` holds the `.idx` and the two GRIB2 messages.
  - Decoded crop: `/home/christopherren/santa_fe_woof/data/nest_stills/hrrr_wind10m_2026120600_f14.npz`.
- **Numbers:** `wind_numbers.json` records every number below.

## Files

All files are in `/home/christopherren/santa_fe_woof/figures/nest_stills/anim/` unless a path says otherwise.

| File | What it is |
|---|---|
| `wind_foothills.mp4` | 1920 × 1324 px, H.264 High, yuv420p, 30 fps, 18.03 s, CRF 18, 29.8 MB, `+faststart` |
| `wind_foothills_web.mp4` | 1280 × 882 px, the same frames, CRF 26, 6.2 MB |
| `wind_foothills_key_6pm_sat.png`, `_1am_sun.png`, `_7am_sun.png` | key frames, 2400 × 1650 px, same pipeline |
| `wind_foothills_poster.png`, `wind_foothills_poster_web.jpg` | poster: the 1 am frame of the video (1920 px), and a 1280 px JPEG |
| `wind_sw_key_6pm_sat.png`, `_1am_sun.png`, `_7am_sun.png` | camera test: the same three frames from view (a), 2400 px (round 1) |
| `wind_foothills_frames_info.json`, `_encode_info.json`, `_check_info.json` | render timings, encoder streams, video spot-check |
| `wind_qa_round1.json` … `wind_qa_round3.json` | key-frame QA per round: text gate, timings, labels shown |
| `check/wind_foothills_mp4_*.png` | frames pulled back out of the finished mp4 |
| `/home/christopherren/santa_fe_woof/figures/nest_stills/peak_wind.png` | peak-wind map, 2400 × 2195 px |
| `/home/christopherren/santa_fe_woof/figures/nest_stills/wind_resolution.png` | HRRR 3 km, WOOF 1 km and WOOF 333 m at 7 am, 2400 × 1037 px |

- **Frames:** `/home/christopherren/santa_fe_woof/data/anim_frames/wind/foothills/00000.png` … `00480.png` (481 PNGs,
  767 MB).
- **Earlier rounds:** kept in `previous/` here (key frames r1 and r2, and the first video and web copy) and in
  `../previous/` for the stills (`peak_wind_r1`, `_r2`, `wind_resolution_r1`, `_r2`).

## Camera: the foothills (h_wind) camera, not view (a)

Key frames were rendered at 6 pm, 1 am and 7 am from both cameras, with the same particles and scale:
- **View (a):** from the southwest, looking 40°, 110 km out, 13.3° down, the whole domain.
- **h_wind:** looking 60° from the west-southwest, 62 km out, 20° down, over the 23 × 22 km foothills and canyons box.

The foothills camera reads better, for three reasons:
- **Scale:** at 1920 px it shows 59 px per km of ground at the block centre, against 26 px per km for view (a). There,
  a streak is long enough to show which way it points.
- **Hatching in view (a):** the far plains compress the streaks into a dense white hatching that shows no direction,
  and the mountain is a small part of the frame.
- **Contrasts:** the foothills box holds the contrasts that matter. The crest is purple with strong wind and the
  canyon floors are pale and calm. The low ground around Tesuque and the city has a wind that backs and veers through
  the night, and from 4 am most steep slopes blow downslope.

What the foothills view gives up is the southern plains (Eldorado, La Cienega) and Pojoaque. View (a)'s key frames are
kept for comparison.

## Animation method

- **Field (fill):** WOOF 333 m 10 m wind speed in mph, √(U10² + V10²); rotating the wind does not change the speed.
  - **Drape:** bilinear onto the 30 m terrain, as in the stills. Heights are ×2, with the same OSM drape (building=no
    areas left out, as in `make_anim.py`), main roads and city limits.
  - **Time:** speed is interpolated linearly between the 15-min outputs, 8 frames per output, 481 frames. ffmpeg holds
    the first and last frames 1 s each: 541 frames, 18.03 s at 30 fps.
- **Colour:** one scale all night, 0–35 mph. That is the 99.5th percentile of every cell at every output (31.89 mph),
  rounded up to 5.
  - The key's arrow marks the 3,085 of 1,363,716 cell-outputs (0.23 %) above 35 mph; the highest is 51.4 mph.
  - The ramp is matplotlib magma, reversed and cut to 0.96 → 0.16: pale is calm, deep plum is strong. It is not
    viridis, which is temperature in this set; the h_wind still used viridis, so its ramp was not reused.
- **Winds for the particles:**
  - **Rotation to earth:** grid-relative U10, V10 are made earth-relative with the run's COSALPHA/SINALPHA:
    u_e = U cos − V sin, v_e = V cos + U sin.
  - **Rotation to the map frame:** then they are rotated into the map frame with the model projection's own north.
  - **Check:** the model grid is in that projection, so the map-frame wind equals the grid-relative wind to within
    10⁻⁵ m/s. α spans ±0.15° in this domain.
- **Particles:**
  - **Seeding:** 2,600 particles in the 23 × 22 km box, about 5 per km², each at a uniform random spot (fixed seed).
  - **Advection:** midpoint (RK2) steps through the wind, which is bilinear between 333 m cell centres and linear in
    time between outputs. The wind is not smoothed.
  - **Life:** each particle lives 45–100 frames (1.5–3.3 s), fades in and out over 6 frames, and is reborn at a random
    spot when its life ends or it leaves the box.
  - **Calm air:** opacity is 0 below 0.5 m/s and full above 1.5 m/s, so still air shows no direction (the stills' rule
    is 1 m/s).
  - **Warm-up:** the first 50 frames are run before the video starts, so trails exist from the first frame.
- **Particle speed is not clock speed.** Each video frame moves the particles by 8.4 s of flow, while the clock moves on
  112.5 s.
  - So the motion is proportional to the wind, but runs at 7.5 % of real time against the clock.
  - The 8.4 s was set so a 10 m/s particle moves 5 px per frame at the block centre at 1920 px.
  - A 10-frame trail is 84 s of travel.
- **Drawing on the terrain:**
  - **Ride surface:** particles ride 10 m above a surface that is the 30 m DEM smoothed at σ 150 m, but never below the
    DEM. This keeps a streak from zigzagging into every 30 m gully on the ×2 terrain while it still clears every crest.
  - **Projection and hiding:** points go through the same camera and are hidden behind nearer ridges by the depth
    test of `make_obliques.visible`. A segment is drawn only if both of its ends are visible.
  - **Trails:** white, 10 frames long, with opacity tapering toward the tail, over a faint dark edge (34 % of the
    streak's opacity, 1 px wider) so they also show on pale, calm ground.
  - **Anti-aliasing:** lines are drawn at 2× and anti-aliased by the Lanczos downsample, so they sit under the labels.
- **Check of the copied renderer (`--verify`):** at 1200 px, recolouring the 7 am field with the copied geometry
  reproduces `make_obliques.render()` for both cameras.
  - The maximum difference is 1 grey level and the mean 0.0002–0.0003 of 255.
  - No pixel is off by more than 1, and the coverage is identical.
- **Clock:** "h:mm am/pm Day", the nearest 15-min output, with the fixed digit slots of `make_anim.py`.
- **Furniture:** the key note reads "streaks follow the 10 m wind · one scale all night · times MST · heights ×2".
  - Labels: the 5 h_wind places, all visible.
  - Scale bar: 2 km, measuring 2.000 km geodesically along the near edge.
  - North arrow: the screen direction of true north at the block centre.
- **Bottom strip:** the domain median and maximum of the instantaneous 10 m speed over all 22,356 cells at each 15-min
  output, joined by lines. A cursor and two dots move with the clock, interpolated linearly between outputs.
- **Encoding:** libx264, `-preset slow`, yuv420p, `+faststart`, CRF 18. The web copy is Lanczos-scaled to 1280 px at
  CRF 26.
  - CRF 22, 26, 28 and 30 gave 9.4, 5.4, 4.0 and 2.9 MB for the round-2 frames.
  - At 28 and 30 the thinner streaks were lost; 26 kept them.

## Render timings (this workstation, CPU only, 12 workers)

| Step | Time |
|---|---|
| Geometry + layout + particle setup, 1920 px | 8.4 s (geometry 4 s; particle simulation 0.6 s) |
| One 1920 px frame, one process (recolour, particles, composite, strip, PNG) | 1.1 s |
| All 481 frames, 12 processes | 58 s (1.4 s per frame per process) |
| Encoding: full / web | 7.8 s / 4.3 s |
| Key frames, 2400 px | setup 14.6 s, then 1.5–2.7 s per frame |
| `--verify`, both cameras at 1200 px | 1.2–1.3 s geometry each |
| Peak and resolution stills together | 17–22 s |

## Verified numbers (`wind_numbers.json`)

| MST | Median | p90 | Max | Calm < 2 mph |
|---|---|---|---|---|
| 6 pm Sat | 10.19 mph | 19.77 | 51.44 | 2.83 % |
| 12 am Sun | 9.45 | 17.53 | 38.66 | 4.35 % |
| 7 am Sun | 7.91 | 12.77 | 27.92 | 7.66 % |

The table covers all 22,356 cells of the 333 m domain, using instantaneous 10 m speed at the output. It matches the
facts handed over (10.2/19.8/51.4/3 %, 9.5/17.5/38.7/4 %, 7.9/12.8/27.9/8 %).

**WSPD10MAX in this run.** It is the maximum 10 m wind over the model steps since the previous output, so on the
333 m grid it is a 15-min maximum. It is not a gust and not a running maximum. The data show this:
- It is 0 everywhere at the first output.
- It is never below the instantaneous speed at its own output (100 % of cell-outputs).
- It is within 1 mph of, or above, the instantaneous speed at the previous output at 100 % of cell-outputs, and above
  it at 79 %.
- It falls from one output to the next at 54 % of cell-steps.
- Its median is 1.04 × the instantaneous speed.

`web/v2/live/manifest.json` describes the 1 km field the same way, as the past hour.

**The peak.**
- **Value and place:** 53.6 mph (shown as 54) at d02 cell (93, 104), 3,261 m model height, 4.9 km SSE of Lake Peak on
  the crest.
- **But it is spin-up:** the peak comes in the 5:15 pm output, so it happened between 5:00 and 5:15 pm, in the nest's
  first 15 minutes.
  - The instantaneous speed there at 5:15 pm was 37.9 mph, and the domain maximum of the instantaneous wind at 5 pm was
    29.4 mph.
  - From 7 pm on, the strongest WSPD10MAX is 51.0 mph, at 8:45 pm, 1.0 km E of Lake Peak at 3,631 m.

**Calm cells and the cold blocks: a qualified yes.**
- **Method:** cells above 2,500 m, with temperature measured against a linear fit on height at each output (the
  measure in `make_anim.py`).
- **After 3 am the cold blocks sit in the lighter-wind cells:**
  - Cells more than 5 °F below the fit grow from 2.9 % at 3 am to 9.8 % at 4 am and 12.8 % at 7 am.
  - The fit residual correlates 0.60–0.68 with 10 m speed from 4 to 7 am, against 0.1–0.2 from 10 pm to 2 am.
  - Calm cells (< 2 mph) average 2.9–4.0 °F below the fit from 4 to 7 am.
- **But most cold-block cells are not calm by the 2 mph rule:**
  - Only 6.5–7 % of them are below 2 mph, and 30–34 % are below 5 mph.
  - Their median speed is 6.4–6.8 mph, against 10.7–12.5 mph for the other cells.
- **The accurate wording:** "the cold blocks form in the lighter-wind cells", not "in the calm cells".

**Peak-wind field:**
- **Range:** 6.7 to 53.6 mph, median 17.3 mph.
- **Strong cells:** 8.4 % of cells exceed 30 mph and 346 cells exceed 40 mph.
- **Spin-up share:** 42.8 % of cells set their overnight maximum in the first hour (19.0 % in the first 15 minutes).

**Resolution comparison (7 am, foothills box):**

| Panel | Range | Median | p90 | s.d. | Cells in the box |
|---|---|---|---|---|---|
| HRRR 3 km | 0.4–19.3 mph | 7.7 | 12.0 | 3.22 | 75 (partial cells included) |
| WOOF 1 km | 0.4–22.5 | 9.7 | 14.6 | 4.13 | 506 |
| WOOF 333 m | 0.1–26.2 | 8.7 | 15.5 | 4.67 | 4,554 |

## Captions

**Animation (`wind_foothills.mp4`).**
- **Shows:** WOOF 333 m 10 m wind speed (mph, one scale, 0–35) on the foothills and canyons from the west-southwest,
  from 5 pm Sat to 8 am Sun MST, heights ×2.
- **Streaks:** they follow the 10 m wind, slowed relative to the clock.
- **Strip:** the domain median and maximum speed.
- **What it shows** (numbers from `foothills_box` and `series` in `wind_numbers.json`; the box is the one shown):
  - **Evening crest:** at 6 pm, ground above 3,000 m in the box has a median of 23.5 mph, a 90th percentile of
    37.3 mph and a maximum of 51.4 mph.
  - **Slackening:** by 7 am those are 16.0, 21.0 and 26.2 mph. Over the whole domain, the maximum falls from 51.4 mph
    at 6 pm to 20.1 mph at 8 am, and the median from 10.2 to 6.0 mph.
  - **Low ground below 2,200 m:** the mean wind is from 344–347° (NNW) in the evening. It turns to come from 22–31°
    (NNE) between 1 and 4 am, then back to 349° by 7 am, when its median has dropped from 11.9 mph (4 am) to 6.8 mph.
  - **Downslope flow:** on slopes over 8° the share of cells blowing downslope rises from 0.37–0.43 in the evening to
    0.60 at 4 am and 0.62 at 7 am.

**Peak wind (`../peak_wind.png`).**
- **Field:** the strongest 10 m wind each 333 m cell saw from 5 pm Sat to 8 am Sun MST, the maximum of WSPD10MAX over
  outputs 1–60, in mph.
- **Drawing:** bilinear between cell centres for display, as in the hero map, over the same warm hillshade, with 30 %
  relief and the city limits.
- **Colour:** the same magma ramp, fitted 0–55 mph.
- **Labels:** the ring marks the peak cell, "54 mph, 5–5:15 pm". The crest places (Santa Fe Baldy, Lake Peak, Ski
  Santa Fe), Santa Fe and four towns (Tesuque, Pojoaque, Eldorado, Glorieta) are labelled.
- **Furniture:** a 5 km bar and a north arrow, as in the hero.

**Resolution (`../wind_resolution.png`).**
- **Panels:** the 7 am MST 10 m wind in HRRR 3 km (00Z f14), WOOF 1 km (d01 output 14) and WOOF 333 m (d02 output 56),
  over the h_wind foothills box (model x −9 to 14 km, y −8 to 14 km).
- **Fill:** each pixel takes the speed of the native cell that contains it (nearest cell, no smoothing). HRRR cells are
  squares in HRRR's own projection, so they appear slightly rotated.
- **Colour:** one scale, 0–30 mph, fitted to all three panels.
- **Streaks:**
  - The same 342 seeds (jittered 1.2 km grid) in every panel. Each is traced for 4 min of travel through that model's
    own cells: the wind anywhere is the wind of the cell containing the point, so nothing is interpolated below any
    model's grid.
  - Streaks stop in air under 1 m/s.
- **HRRR rotation:** HRRR's winds are grid-relative (`uvRelativeToGrid = 1`). They were rotated with the angle between
  HRRR's grid north and true north (4.5–6.1° here), and the result matches the NCEP Lambert formula,
  α = sin 38.5° × (λ − λ₀), to better than 10⁻³ m/s.

## Caveats

- **Spin-up:** the first two hours are the nest starting up (`../README.md`).
  - The 5 pm frame is the smooth field handed down from the 1 km parent.
  - The strongest winds in the animation (6 pm) and the map's peak (5–5:15 pm) both fall in that window, and 43 % of
    cells reach their overnight maximum in the first hour.
  - So the peak-wind map partly shows spin-up, not the night.
- **Interpolated frames:** in-between frames are interpolated in time, and particle motion is slowed relative to the
  clock (above).
- **Cut-off box:** the foothills box cuts the domain. The domain median and maximum in the strip are for the whole
  333 m domain, not only the box shown.
- **Raw winds:** particles follow the raw 333 m winds, so they gather where the model's flow converges; short lives
  limit the clumping. The h_wind still's lines used winds smoothed at σ 1.5 cells; the animation does not.
- **Gray zone:** structure below 1 km in the boundary layer is "indicative rather than quantitative", the run's own
  warning (`../README.md`).

## QA (rounds actually done)

Each round meant viewing the full PNG and full-resolution crops (streaks on pale and dark ground, labels, clock, key,
strip), then fixing.

**Animation**
- **Round 1:** both cameras.
  - The strip failed the text gate twice: the end labels ran off the canvas, then "40" overlapped "mph" and the two end
    labels overlapped. The labels were nudged at least 17 mph apart and "mph" was put on the 40 tick.
  - The streaks vanished on pale, calm ground and zigzagged on the ×2 gullies.
  - View (a) turned the plains into hatching, which settled the camera.
- **Round 2 (foothills):** a dark edge under the streaks, and the smoothed ride surface; both fixes confirmed in crops.
  - The first full video showed continuous motion over consecutive frames and the night's story in an hourly contact
    sheet.
  - At 1280 px the 1.5 px streaks were faint, and 9.4 MB was heavy for the web.
- **Round 3:** streaks 2 px at 1920 and web CRF 26. Key frames, the full render and the encode were redone.
- **Video spot-check:** frames pulled from `wind_foothills.mp4` at the opening hold and at 6 pm, 9 pm, 1 am, 4 am, 7 am
  and 8 am match their PNGs (mean 0.85–1.50 of 255, 99th percentile 8–16). Each matches better than both neighbouring
  frames (1.27–1.97), so the frame order and the 1 s holds are right.
- **Text gate:** passes on the overlay (with the widest clock, "12:45 pm Sun", in place) and on the strip: Inter for all
  text, no overflow, no overlaps.

**Peak wind**
- **Round 1:** the label gave no time for a peak that is spin-up.
- **Round 2:** a second line, "5–5:15 pm".
- **Round 3:** checked again; no change.

**Resolution**
- **Round 1:** streaks a little dense.
- **Round 2:** 1.2 km seeds and smaller heads. "Ski Santa Fe" ran to the canvas edge in the 333 m panel.
- **Round 3:** labels in the right third of a panel try the left side first.

**Both stills:** `--strict` text gate passes, and a rerun reproduced both PNGs pixel for pixel (maximum difference 0).

## Not done

- **Full video from view (a):** only its key frames were rendered.
- **Unused input:** the lowest-5-level file (`t1-bref_d02_low.npz`) is not used.
- **No phone variants.**
- **`../README.md` is not edited.** This file holds the wind section, because the temperature animation's README was
  being edited at the same time.

## NWS colour versions

The standing rule is two versions of every product: house colours and NWS colours. The NWS versions use the same
frames, streaks, labels and layout. Only the speed colours change, plus the key note and, in the animation, the
streaks' dark edge.

- **Script:** run `make_wind.py` with `--palette nws`; the house outputs keep their names and were not re-rendered.
- **Colour table:** `/home/christopherren/santa_fe_woof/web/v2/nws_colors.json`, table `wspd`. These are the NDFD
  graphical wind-speed classes in 5 mph steps, from #c5adbb at 0–5 mph through pink, purple, blue, cyan, green and
  orange to #d01018 at 50–55 mph.
  - Each product uses the classes from 0 up to the class that holds its maximum, so no value lies beyond the key.
  - The key is stepped, as in `../hero_nws.png`.
- **`wspd`, not `gust`:** WSPD10MAX is the strongest sustained 10 m wind over the model steps between 15-min outputs.
  It is not a gust; WOOF writes no gust field. So the peak map uses the `wspd` table, not `gust`.

| File | Classes | Notes |
|---|---|---|
| `wind_foothills_nws.mp4` | 0–55 mph (11) | 1920 × 1324, 18.03 s, CRF 18, 31.2 MB |
| `wind_foothills_nws_web.mp4` | 0–55 mph | 1280 × 882, CRF 26, 6.4 MB |
| `wind_foothills_nws_key_6pm_sat.png`, `_1am_sun.png`, `_7am_sun.png` | 0–55 mph | 2400 × 1650 |
| `wind_foothills_nws_poster.png`, `wind_foothills_nws_poster_web.jpg` | 0–55 mph | the 1 am frame |
| `/home/christopherren/santa_fe_woof/figures/nest_stills/peak_wind_nws.png` | 0–55 mph (11) | 2400 × 2195 |
| `/home/christopherren/santa_fe_woof/figures/nest_stills/wind_resolution_nws.png` | 0–30 mph (6) | 2400 × 1037 |

- **Frames:** `/home/christopherren/santa_fe_woof/data/anim_frames/wind/foothills_nws/` (481 PNGs, 750 MB).
- **QA and info files:** `wind_nws_qa_round1.json`, `wind_nws_qa_round2.json`, and `wind_foothills_nws_frames_info.json`,
  `_encode_info.json`, `_check_info.json`.
- **Peak spin-up:** the peak map keeps the house version's treatment. The peak cell is labelled "54 mph, 5–5:15 pm",
  so it reads as the nest's first 15 minutes, and the README's spin-up caveat applies to both versions. Nothing is
  excluded in either.
- **Streak edge (animation only):** white streaks faded on the light classes (0–5 mph #c5adbb, 5–10 mph #f198ee) and on
  the cyan and yellow-green crest classes. So the NWS animation raises the streaks' dark edge from 34 % to 50 % of the
  streak's opacity. The streaks themselves (positions, width, length, white) are unchanged.
- **Timings:** frames 86 s on 12 workers (1.1 s per frame in one process, 2.1 s per frame per worker on the shared
  machine); encoding 10.9 s full and 6.5 s web.
- **Video check:** frames pulled from `wind_foothills_nws.mp4` match their PNGs (mean 0.85–1.67 of 255). Each matches
  better than both neighbours (1.31–2.53).

**QA (rounds actually done).**
- **Animation round 1 (key frames):**
  - The streaks faded on the light pink and mauve plains and on the cyan crest.
  - Text gate passes; the 11-class key ticks every 10 mph without overlap.
- **Animation round 2:** a 50 % edge; crops confirm the streaks read on every class. Then the full render, plus checks
  of the 4 am frame pulled from the mp4 and a 1 am frame from the web copy.
- **Peak and resolution stills, one round each:**
  - Full images and crops of the stepped keys, the peak label and the HRRR panel's streaks on pink.
  - Strict text gate passes.
  - No change was needed: the resolution streaks have no edge and still read on the pink classes.
