# 333 m nest stills, Santa Fe (first set)

Showpiece stills from the WOOF 333 m nest over Santa Fe. They are drawn to the house cartography guidance:
`/home/christopherren/figure_and_cartography_guidelines.md`, `~/.agents/rules/figure-and-cartography.md`,
`~/.agents/skills/figure-and-cartography/SKILL.md`, and the approved "A showpiece" treatment in
`scripts/forecast_maps/make_maps.py`.

**These are forecasts and have not been verified against observations.** All times are MST (UTC − 7).

Script: `/home/christopherren/santa_fe_woof/scripts/nest_stills/make_stills.py`. It is one headless script; run it
with `/home/christopherren/sw_rain_2026/.venv/bin/python -I`, adding `--strict` to fail on any text-gate problem.
- Every number is computed from the source files at render time.
- `numbers.json` records them.
- `qa_round*.json` holds the text-gate result for each render.

A full `--strict` rerun into a scratch directory reproduced all 11 PNGs pixel for pixel (max difference 0).

## Files

| Figure | Desktop (2400 px) | Phone (1080 px, 5 in) |
|---|---|---|
| Hero temperature, viridis | `hero.png` | `hero_phone.png` |
| Hero, 5 °F viridis classes | `hero_stepped.png` | `hero_stepped_phone.png` |
| Hero, NWS NDFD classes | `hero_nws.png` | `hero_nws_phone.png` |
| Resolution comparison | `resolution.png` | `resolution_phone.png` |
| Wind, two frames | `wind.png` | `wind_phone.png` |
| Oblique view (exploratory) | `oblique.png` | none |

All files are in `/home/christopherren/santa_fe_woof/figures/nest_stills/`. Earlier rounds are in `previous/`, named
`<stem>_r<round>.png`.

## The run

- **Model:** WOOF-ArWen (GPU WRF-ARW) 1.2.2, started from HRRR 00 UTC 6 Dec 2026, 15 h long. That covers 5 pm Sat 5 Dec
  to 8 am Sun 6 Dec MST.
- **Nesting:** a one-way nest. The 1 km parent is 146 × 154 cells and writes hourly. The 333 m child is 138 × 162 cells
  and writes every 15 min. The child covers Santa Fe city, the south side, Eldorado, the foothills, the Santa Fe River
  canyon and the ski basin up to Santa Fe Baldy.
- **Physics:** `thompson-mp8-ysu-mm5-noah-rte-rrtmgp-v1`.
- **Surface data on the 333 m grid:** 100 m CGLC-MODIS-LCZ land cover, SoilGrids soil and 30 m Copernicus terrain.
- **Configuration:** `pilot/nest_b/sf_nest_b.toml`. Its gray-zone warning applies here: sub-kilometre boundary-layer
  structure is "indicative rather than quantitative".
- **Projection:** the model's own Lambert projection from the toml (true latitudes 25.72° and 45.72°, centred on
  35.715° N, −105.89°, sphere radius 6,370 km). Both WOOF grids are regular in it to within 0.34 m.
- **Grid size on the ground:** the map scale factor here is 0.9824, so a "333 m" cell is 339 m on the ground. The
  child domain is 46.0 × 54.0 km in projection units, or 46.8 × 55.0 km on the ground.

## Frames chosen (rules fixed before looking at the maps)

- **Coldest frame:** the 15-minute output with the lowest domain-mean 333 m 2 m temperature.
  - Result: **7:00 am MST Sun 6 Dec** (14 UTC, output 56 of 0–60), with a domain mean of 21.63 °F.
  - The next coldest frames are 6:45 am (21.75 °F) and 6:30 am (21.87 °F).
  - The domain mean then rises 3.8 °F by 8 am, after sunrise.
- **Resolution hour:** the valid time on the hour nearest the coldest frame, **7 am MST** (14 UTC). That is HRRR f14,
  1 km output 14 and 333 m output 56.
- **Windiest frame:** the frame with the highest domain 95th percentile of 10 m wind speed (√(U10² + V10²)).
  - Result: **6:15 pm MST Sat 5 Dec** (01:15 UTC), with p95 = 25.10 mph.
  - It is effectively tied with 6:30 pm (25.08 mph); 6 pm is 24.77 mph.
  - See the odd findings: this is 1¼ h into the nest's run.

These are deliberately chosen frames, not representative ones.

## Captions

**Hero: Temperature (`hero*.png`).**
- **Field:** WOOF 333 m 2 m temperature (°F) at 7 am MST Sun 6 Dec. It is a forecast from the 00 UTC 6 Dec HRRR start,
  at hour 14 of 15.
- **Colour:** viridis, with limits fitted to the data and rounded out to whole degrees (−5 to 31 °F). The domain runs
  from −4.5 to 30.8 °F.
- **No 32 °F line:** no cell reaches 32 °F, so the freezing line the house style asks for does not exist on this map.
  The key stops at 31 °F.
- **25 °F line:** the thin grey line is 25 °F. It was chosen because it separates the warmer city and mesas from the
  colder basins around Eldorado, La Cienega and Tesuque.
- **Isoline drawing:** lines are traced on the field after Gaussian smoothing (σ 250 m), and rings shorter than 3 km are
  dropped. This is display generalisation; the fill keeps every value.
- **Fill:** the field is bilinear between 333 m cell centres. That is display interpolation only, and it adds no detail.

**Hero, stepped.** The same field in 5 °F classes, each drawn in the viridis colour of its class middle (−5 to 35 °F).

**Hero, NWS.**
- The same field in the NWS NDFD temperature classes from `web/v2/nws_colors.json`. Each 5 °F band takes the NDFD
  colour of its middle 1 °F class.
- It is included so the map can be compared with the site's colours.
- The 32 °F mark is left off its key, because 32 °F falls inside the NDFD 30–35 class.

**Resolution comparison (`resolution*.png`).**
- **Panels:** "HRRR 3 km", "WOOF 1 km" and "WOOF 333 m", all at 7 am MST Sun 6 Dec.
- **HRRR source:** f14 `TMP:2 m` from `s3://noaa-hrrr-bdp-pds` (`data/hrrr/hrrr_2026120600_sfc.npz`).
- **Drawing:**
  - Each pixel takes the value of the native model cell that contains it: nearest cell, with no smoothing.
  - HRRR cells are squares in HRRR's own Lambert projection, so they appear slightly rotated here.
  - All three panels share the extent (the 333 m domain), the projection, the hillshade and the colour limits. The limits
    are fitted to all three panels together: −5 to 32 °F.
- **Ranges inside the frame:**

| Panel | Range | 1st–99th percentile | s.d. |
|---|---|---|---|
| HRRR 3 km | 2.6 to 31.7 °F | 8.6–31.4 °F | 5.58 °F |
| WOOF 1 km | 0.2 to 29.0 °F | 4.6–28.1 °F | 5.14 °F |
| WOOF 333 m | −4.5 to 30.8 °F | 1.7–28.9 °F | 5.84 °F |

**Wind (`wind*.png`).**
- **Field:** WOOF 333 m instantaneous 10 m wind speed (mph, viridis, 0–35 mph). The key's end arrow marks the speeds
  above 35 mph, which reach 51 mph.
- **Panels:** the windiest frame (6:15 pm Sat) and the coldest frame (7 am Sun).
- **Streamlines:**
  - **Winds used:** earth-relative. Grid-relative U10/V10 are rotated with WRF's COSALPHA/SINALPHA, then rotated into
    the map's frame using the map projection's own north. The round trip matches the grid-relative winds to better than
    10⁻⁴ m/s, as it should in the model's own projection.
  - **Smoothing:** lines are traced on winds smoothed with σ of 1.5 cells, and stop where the smoothed wind is below
    1 m/s (2.2 mph), where direction is ill-defined. The fill is raw.
  - **Gust field:** the run has no gust field. `WSPD10MAX` is the 15-minute maximum and is reported in `numbers.json`,
    not drawn.

**Oblique (`oblique.png`, exploratory).**
- **View:** the 30 m Terrarium DEM at 2× vertical exaggeration, seen from the southwest. The camera looks toward 40°
  from 110 km out.
- **Colour:** the 7 am 333 m temperature draped on the surface, with the same 88 % blend over warm land as the maps. It
  is lit by Lambert shading from the maps' sun (azimuth 315°, altitude 42°) on the exaggerated surface. The flats get
  softened normals.
- **Haze:** a light distance haze, up to 22 %.
- **Renderer:** written in numpy. It scan-converts the heightfield front to back, column by column, with a shift-lens
  perspective camera, renders at 2× and downsamples with Lanczos. There is no matplotlib 3-D surface.
- **Block walls:** the domain is cut as a block, with flat neutral west and south walls.
- **Labels:** a label is drawn only if the rendered surface at that pixel is the place itself; all 7 passed.
- **Orientation and scale:** the arrow is the screen direction of true north at the domain centre. There is no scale bar,
  because the scale varies with depth in a perspective view.
- **Skyline apex:** the pointed high point on the skyline is the frame's highest DEM point, 3,949 m on the domain's north
  edge. It is 0.15 km from OSM Truchas Peak, which lies just outside the domain, so it is high ground cut by the domain
  edge and is not labelled.

**Base map and context (all maps).**
- **Hillshade:** the warm pale hillshade (#b5b0a4 → #f2efe9) from Terrarium tiles. These are zoom-13 tiles (about 15 m
  pixels here), sampled at 30 m in the model projection.
  - Sun: azimuth 315°, altitude 42°, heights ×1.6.
  - It is crisp where the local relief s.d. (1 km window) exceeds 60 m and softened toward a 90 m-smoothed shade below
    12 m.
- **Field over the base:**
  - The field sits at 88 % opacity, as in the approved "A".
  - In addition, 30 % terrain shading is multiplied into the field. Flat ground is normalised to 1, so a flat cell keeps
    its key colour, and the shading is symmetric about flat.
  - Keys are drawn in the colour a flat cell shows on the map. A check on the stepped map found a median 3.4 RGB-unit
    difference between map fill and key chip, against 21 for the raw class colour.
- **Places:**
  - Santa Fe is plotted at OSM "The Santa Fe Plaza".
  - Tesuque, Pojoaque, La Cienega, Eldorado (TIGER "Eldorado at Santa Fe"), Glorieta and Pecos use TIGER 2024 interior
    points.
  - Ski Santa Fe uses the OSM sports centre (the base area).
  - Santa Fe Baldy and Lake Peak are OSM summits snapped to the 30 m DEM high point; the snap moved them 16 m and 40 m.
  - The thin outline is the TIGER 2024 Santa Fe city limit.
  - Labels are placed by computed offsets of at most 10 pt from their marker, clear of all other text and markers.
- **Furniture:**
  - Every bar is drawn as ground length × map factor and checked geodesically. The 5 km bar measures 4.9998–5.0001 km
    anywhere in the frame, and the 10 km bar 9.9996–10.0002 km.
  - The north arrow is checked to be within 1° of up; the projection is centred on the domain.
- **Fonts:** Inter (bundled, from the aeromancy fonts folder). text_gate confirmed the Inter file for every text artist,
  with no overflow and no overlaps.

## What the maps show (numbers from `numbers.json`)

- **Coldest frame (7 am):**
  - The domain runs from −4.5 °F, 0.4 km NW of Lake Peak at 3,579 m model height, to 30.8 °F, 2.6 km WSW of Pojoaque at
    1,766 m.
  - Above 2,300 m, temperature falls 4.4 °F per 1,000 ft.
- **Inversions on the plains:**

| Place | Temperature | Model height |
|---|---|---|
| Santa Fe Plaza | 26.1 °F | 2,138 m |
| Eldorado | 23.5 °F | 2,043 m |
| La Cienega | 24.5 °F | 1,869 m |
| Tesuque | 23.0 °F | 2,117 m |

  - Eldorado and La Cienega are lower than the Plaza but colder; Tesuque is about the same height and 3 °F colder.
  - The 25 °F line outlines the warm city and mesa.
- **Ski basin cold pool:** the Ski Santa Fe base is 2.7 °F at 3,169 m. That is colder than Lake Peak (5.1 °F, 3,655 m)
  and Santa Fe Baldy (5.8 °F, 3,727 m), which are 500 m higher.
- **Strongest local inversion:**
  - 15.3 °F at 3,289 m (4.3 km SSE of Lake Peak), against 0.8 °F at 3,175 m only 1.2 km away: 14.5 °F warmer, 114 m
    higher.
  - Canyon floors are only 1.4 °F colder than ridges at the same height on average.
- **Windiest frame (6:15 pm Sat):**
  - Westerly to north-westerly flow (domain-mean wind from 306°).
  - Bands of 35–51 mph along the crest; the maximum is 51.0 mph at 3,373 m, 3.8 km SSE of Lake Peak.
  - On slopes over 8°, 43 % of cells blow downslope.
- **Coldest frame (7 am Sun):**
  - Northerly flow (from 354°) runs south through Santa Fe toward Eldorado.
  - 66 % of cells on slopes over 8° blow downslope, at a mean of 1.2 m/s downslope.
  - The maximum is 27.9 mph on high ground 10.3 km NE of Baldy.

## Odd things in the data

1. **Cell-scale cold patches.**
   - At 7 am, neighbouring 333 m cells differ by up to 14.6 °F, with the same snow cover, the same land use and nearly
     the same height.
   - Above 2,300 m, the temperature left after removing the elevation trend correlates 0.64 with 10 m wind speed. Calm
     cells average 6 mph and are cold; windy cells average 15 mph and are warmer.
   - This looks like calm cells decoupling from the air above under the YSU/MM5 surface layer. It is model behaviour,
     not terrain, and it gives the purple patches their blocky edges.
2. **The windiest frame is in spin-up.**
   - It falls 1¼ h after the nest starts.
   - In the first 15 minutes the domain minimum drops from 10.6 to 2.5 °F.
   - `WSPD10MAX` is 0 at the first output and 53.6 mph at the second.
   - The rule picked an evening frame from the run's first two hours, so treat it with caution.
3. **Warm north edge.** At 7 am the outer five rows along the north edge average 1.8 °F warmer than the next five in,
   over near-constant terrain. This is the nest boundary blend.
4. **Nothing reaches freezing** at the coldest frame (the maximum is 30.8 °F), so there is no 32 °F line.
5. **Terrain heights:** the highest point in the frame is 3,644 m in HRRR, 3,667 m on the 1 km grid, 3,744 m on the
   333 m grid and 3,949 m on the 30 m DEM.

## QA (rounds actually done)

Each round meant viewing the full PNG and full-resolution crops of small text, then fixing.

- **Hero:**
  - Round 1:
    - The map read flat: relief is nearly invisible under 88 % opacity.
    - The staircase edges were investigated and found to be real cell-to-cell jumps, not interpolation.
    - The city stroke was too heavy, and the side column was half empty.
    - On the phone, the −5 tick overflowed the canvas.
  - Relief test in scratch: 0.3 against 0.5. At 0.5, sunlit slopes shift colour too much.
  - Round 2: 30 % relief; wider map; scale bar and north arrow under the key; lighter city stroke; phone overflow fixed.
  - Coordinator critique, with scratch tests of 25 °F and 20 °F lines and the stepped variant.
  - Round 3: fitted limits; light 25 °F line; upright peak labels (the italic read fuzzy); softer lowland hillshade.
  - Round 4: keys in on-map colours.
- **NWS:**
  - Round 1: a 32 °F mark was drawn by mistake.
  - Round 2: removed.
  - Round 3: labels and lowland shade, as for the hero.
  - Round 4: on-map key colours.
- **Stepped:**
  - A scratch round.
  - Round 3: desktop and phone.
  - Round 4: a crop of the class edges and key found the key brighter than the map, so the keys were fixed for every
    figure.
- **Resolution:**
  - Round 1: the 5 km bar was too short for 3.85 in panels.
  - Round 2: changed to 10 km.
  - Round 3: shared fitted limits, upright labels.
  - Round 4: on-map key colours.
- **Wind:**
  - Round 1: white lines were weak over yellow; stubs and loops.
  - Round 2: more opaque lines, 10 km bar, longer minimum length.
  - Round 3: following the critique, lines made thinner and sparser, which was too sparse.
  - Round 4: lines traced on smoothed winds, a calm mask and restored density; no stubs or curls remain.
  - Round 5: on-map key colours.
- **Oblique:**
  - Round 1: the camera was too high and the plains neon.
  - Round 2: lower, longer camera; 88 % land blend; softened flats.
  - Round 3: longer lens, 2.0× heights, compact key band, smaller labels; crops of the crest labels and the wall edges
    checked.
  - Round 4: on-map key colours.
- **Data checks:**
  - No NaNs in T2, U10, V10 or HGT; T2 runs 252.6–275.0 K.
  - Static fields are constant in time; the time stamps are a regular 15-minute series from 00 to 15 UTC.
  - HRRR is the 00 UTC 6 Dec cycle.
