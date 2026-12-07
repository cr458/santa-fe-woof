# Oblique 3D stills: WOOF 333 m nest over Santa Fe

**These maps show a forecast that has not been checked against observations.** They come from WOOF-ArWen 1.2.2,
started from the HRRR run at 00 UTC on 6 Dec 2026. All times are MST (UTC − 7). The run and its odd features are
described in `../README.md`.

Script: `/home/christopherren/santa_fe_woof/scripts/nest_stills/make_obliques.py`.
- It runs headless with the `sw_rain_2026` virtual environment (`python -I`); add `--strict` to fail on any text-gate
  problem.
- It reuses `make_stills.py` (terrain model, grids, places, keys, save) and `osm_city.py` (the OpenStreetMap cache).
- `obliques_numbers.json` records every number below.
- Running the script again with `--strict` into a scratch folder reproduced all 12 renders pixel for pixel.
- Earlier rounds are kept in `previous/`.

## Files

All files are in `/home/christopherren/santa_fe_woof/figures/nest_stills/oblique/`.

| File | What it shows |
|---|---|
| `a_sw.png` | (a) 7 am temperature from the southwest, looking northeast (the reference view) |
| `b_west.png` | (b) from the west, looking east: the city in front of the Sangre de Cristo crest, heights ×2.5 (chosen) |
| `b_west_ve15.png`, `b_west_ve20.png` | (b) exaggeration tests, ×1.5 and ×2 |
| `c_south.png` | (c) from the south: Eldorado, then the city, then the crest |
| `d_nw.png` | (d) from the northwest: Pojoaque and Tesuque toward the crest |
| `e_basin.png` | (e) close view of the ski basin, Lake Peak and Santa Fe Baldy, with a draped 5 °F line |
| `f_height.png` | (f) 7 am temperature relative to height (diverging scale, centred at 0) |
| `g_night.png` | (g) night sequence at 8 pm, 1 am and 7 am, from the southwest, on one colour scale |
| `h_wind.png` | (h) 7 am 10 m wind over the foothills and canyons: speed, with flow streaks |
| `city_w.png`, `city_nw.png` | close views of the city, about 13 × 12 km around the Plaza, from the west and the northwest |
| `overview.png` | contact sheet of all of the above |

## Captions and rules

**Common to every view**
- **Terrain:** Terrarium elevation tiles.
  - Wide views use zoom-13 tiles sampled at 30 m.
  - The city close-ups use zoom-14 tiles sampled at 7.5 m.
  - The ski-basin view uses the 30 m grid.
- **Rendering:** the terrain is drawn as a block cut at the domain edge (or the close-up box), with flat neutral walls.
- **Colour:** the field is drawn at 88 % over warm land and lit from the maps' sun (azimuth 315°, altitude 42°) on the
  exaggerated surface. Shading on the flats is softened.
- **Labels:**
  - A place is labelled only if its own surface point is visible, so terrain can hide it. From the south (c) and the
    northwest (d), Ski Santa Fe is hidden behind ridges and is not labelled.
  - The north arrow shows the on-screen direction of true north at the block centre.
  - The scale bar runs along the block's nearest bottom edge and is true at that spot.
  - Bar length is computed geodesically along that edge. This matters because the model's Lambert projection is
    defined on WRF's sphere, so north–south and east–west scales differ by about 0.5 % on the WGS84 ellipsoid. Every
    bar was checked to within 0.2 %, and each measures exactly its stated length.
- **Exaggeration:** heights are ×2 unless the key says otherwise.

**(a)–(d) Viewpoints.**
- Each shows the 7 am MST Sun 6 Dec 333 m 2 m temperature (the coldest frame, chosen by rule in `../README.md`).
- The key is the domain's fitted range, −5 to 31 °F.

| View | Looking toward (deg) | Distance | Pitch | Heights |
|---|---|---|---|---|
| a | 40 | 110 km | 13.3° | ×2 |
| b | 90 | 110 km | 13° | ×2.5 |
| c | 0 | 115 km | 13° | ×2 |
| d | 135 | 110 km | 13° | ×2 |

**(b) exaggeration test.** ×1.5 flattens the crest to a thin band and ×2 is only slightly better. In this view the crest
is on the far side of a 46 km block, so ×2.5 is the first value at which it reads as a mountain front behind the city.
So (b) uses ×2.5; the other views keep ×2.

**(e) Ski basin.**
- **Box and camera:** a 12.5 × 13.5 km box around Lake Peak, seen from the southwest. Camera: looking 35°, 30 km
  away, 30° down, heights ×1.6.
- **Key:** fitted to the cells in the box (−5 to 23 °F), so it is not the same scale as (a)–(d).
- **5 °F line:** draped in ink. It is traced on the 333 m field after light smoothing, and loops shorter than 0.6 km are
  dropped.
- **What the line encloses:**
  - The high bowl between the ski area and Lake Peak, which holds the domain's coldest cell (−4.5 °F at 3,579 m model
    height, 0.4 km northwest of Lake Peak).
  - Cold cells in the canyon southeast of Lake Peak.
- **Not a true inversion:**
  - The "strongest local inversion" southeast of Lake Peak pairs a 15.3 °F cell at 3,289 m with a 0.8 °F cell 114 m
    lower.
  - The warm cell has 18 mph of 10 m wind and a 218 m mixed layer; the cold cell has 5 mph and a 36 m mixed layer.
  - So the contrast is the calm-cell decoupling described below, not a resolved thermal belt.

**(f) Temperature relative to height.**
- **Fit:** "height alone predicts" means the median 7 am 2 m temperature of all 333 m cells in the same 100 m band of
  model terrain height.
  - Only bands with at least 30 cells are used; there are 21, from 1,650 to 3,650 m.
  - Values are interpolated linearly between band centres and held flat beyond the ends.
- **Field:** each cell's temperature minus that prediction, in °F.
- **Scale:** the house diverging ramp, centred exactly at 0 (blue colder, orange warmer). Limits are symmetric at
  ±9 °F, the 98th percentile of the size of the difference.
- **Range:** the field runs from −12.8 to +5.4 °F (s.d. 2.5 °F). The key's arrow marks the values below −9 °F.
- **What it shows:**
  - Cells inside the Santa Fe city limits average +1.1 °F, and urban land-use cells +2.4 °F. The rest of the land
    below 2,300 m averages −0.3 °F.
  - Eldorado and La Cienega are −1.7 °F; the Plaza is +1.9 °F; the Ski Santa Fe base is −9.0 °F.
- **City warmth:** this comes only through the land-use class. Urban physics is off in this run
  (`sf_urban_physics = 0`).
- **Mountains:** above 2,300 m the difference tracks wind speed (r = 0.54), so the speckle there is partly the
  calm-cell effect.

**(g) Night sequence.**
- **Frames:** 8 pm Sat, 1 am Sun and 7 am Sun MST, on one fitted scale (−5 to 34 °F; the 32 °F mark is on the key).
- **Spin-up:** nothing before 7 pm is used, to stay clear of the model's start-up.
- **How the night cools:**

| Area | 8 pm | 7 am | Change |
|---|---|---|---|
| Land below 2,300 m | 28.8 °F | 24.9 °F | −3.9 °F |
| City | 28.5 °F | 25.6 °F | −3.0 °F |
| Above 3,000 m | 13.8 °F | 8.8 °F | −5.0 °F |

  - The domain minimum falls from 4.7 °F to −4.5 °F.

**(h) Wind.**
- **Box and camera:** the foothills and canyons from Tesuque and the city up to the crest, a 23 × 22 km box seen from
  the west-southwest. Camera: looking 60°, 62 km away, 20° down.
- **Fill:** 7 am instantaneous 10 m wind speed in mph. The scale runs 0–25 mph; the maximum is 27.9 mph, and the arrow
  marks the higher values.
- **Streaks:**
  - 829 short traces. Each starts from a jittered 0.75 km grid and is followed for 200 s of travel through the
    earth-relative 10 m wind, rotated into the map frame.
  - The winds are smoothed with σ = 1.5 cells, for the lines only.
  - There are no traces where the air is under 1 m/s.
  - Each trace fades in toward its arrowhead.
- **What it shows:** calm, purple canyon floors drain toward the city, under windier ridges.

**City close-ups.**
- **Box:** about 13 × 12 km around the Plaza (model x −10.5 to 2.5 km, y −9 to 3 km). It covers the Santa Fe River,
  the arroyos, Sun Mountain, Atalaya Mountain and the start of the foothills.
- **Cameras:** looking 80° from the west and 135° from the northwest; 34 km away, 17° down, heights ×2.
- **Key:** fitted to the box, 16–29 °F, so it is not the domain scale.
- **City detail:**
  - Building footprints and streets are draped as low-opacity ink in the surface texture.
  - The OpenStreetMap waterways (Santa Fe River and arroyos) are drawn in blue.
  - Main roads are draped in the texture, and the city limits are drawn as a dashed line.
- **Labels:**
  - Road labels come from OpenStreetMap names: I-25, St Francis Dr, Cerrillos Rd, St Michael's Dr and Paseo de Peralta.
    A label is placed only where a visible stretch has room.
  - Sun Mountain and Atalaya Mountain are OpenStreetMap summit nodes.
- **What it shows:**
  - The south-west part of the city, around Cerrillos Rd and St Michael's Dr, is warmest: 26–28 °F, median 27.2 °F.
  - The Santa Fe River canyon and the foothills toward Atalaya are 17–24 °F, median 21.2 °F.
  - The Atalaya Mountain cell is 17.3 °F and the Sun Mountain cell 22.4 °F.

## City context: sources and what was not done

- **OpenStreetMap:**
  - Fetched through the public Overpass API with `scripts/nest_stills/osm_city.py` and cached as JSON in
    `/home/christopherren/santa_fe_woof/data/nest_stills/osm/`.
  - The data are © OpenStreetMap contributors, under the ODbL licence.
  - Downloaded for the whole domain:

| Layer | Features |
|---|---|
| Building footprints | 55,018 |
| Streets (tertiary, residential, unclassified, living street) | 7,757 |
| Major roads | 1,203 |
| Waterways | 2,179 |
| Peak nodes (city box only) | 17 |

- **City limits:** Census TIGER 2024 (the same source as the maps).
- **Draping, wide views:** building coverage and streets are rasterised at 7.5 m, averaged to the 30 m texture and
  drawn as ink at 45 % and 26 % opacity. The rasters are cached as `data/nest_stills/fabric_*.npz`.
  - The fabric covers the whole domain, so it does not stop at an arbitrary box.
  - Main roads are thin depth-tested lines at 34 % opacity; other major roads are at 16 %.
- **Draping, close views:** rasterised at 2.5 m and averaged to the 7.5 m texture.
- **No building heights:**
  - Only 5,426 of the 55,018 footprints (9.9 %) carry `building:levels`, and 185 carry `height`.
  - Extruding a tenth of the city would misrepresent it, so footprints are draped flat and no heights are invented.
- **Zoom-14 terrain:** downloaded for the city box only (100 tiles, cached in `data/raw/terrarium_z14`). It differs from
  zoom 13 by just 0.22 m RMS (99th percentile 0.87 m), against 2.05 m of fine relief in zoom 13 itself. It is used, but
  it adds little real detail; the source underneath is probably about 10 m.

## Caveats

- **Unverified forecast:** nothing here has been checked against observations.
- **Calm-cell cold blocks:**
  - At 7 am, neighbouring 333 m cells on the mountain differ by up to 14.6 °F, with the same snow cover and land use.
  - Calm cells drop away from the air above and turn cold. This is model behaviour at this grid spacing; the run's
    own configuration warns that structure below 1 km in the boundary layer is indicative only.
  - In (e) and (f) these cells show as hard-edged cold patches, and the southeast "inversion" is one of them.
- **Warm north edge:** the outer five rows along the domain's north edge are about 1.8 °F warm at 7 am, from the blend
  with the 1 km parent. They lie at the back of (a), (b), (f) and (g).
- **Different keys:** the close-ups (e and the city) use keys fitted to their own boxes, so their colours do not match
  (a)–(d). Each key is printed on its figure.
- **Interpolated temperature:** temperature is the 333 m field bilinear-interpolated onto the finer terrain. The city
  close-ups show the 333 m field on 7.5 m terrain; the field itself has no 7.5 m detail.

## QA (rounds actually done)

Each round meant viewing the PNGs at full size plus crops, then fixing.

**Round 1 (all views):**
- Main roads were too dark, and the rotated scale-bar label collided with its middle tick.
- A geodesic check failed on north–south edges, which led to per-edge scale.
- Short road stubs appeared at the block edge.
- Close-ups were washed out on the domain scale, and the city's near wall was a heavy slab.
- The wind streaks were too dense to read.
- In (f), "warmer" overlapped the north arrow.

**Round 2 (all views):**
- Block floors raised; (b) moved to ×2.5.
- Local keys for the close-ups; lighter fabric and city limits.
- Sparser streaks with arrowheads; the (f) key moved.
- New problems found: the local keys had too few ticks, the ski-basin cold pool was not legible, and the wind view was
  too far out to show canyon drainage.

**Round 3 (e, f, h, city views):**
- A 2 °F tick step on local keys.
- (e): a steeper camera and a draped 5 °F line.
- (h): a closer foothills box.
- (f): limits from the 98th percentile.
- Wide views re-inspected with full-resolution label crops; no change was needed.
- Contact sheet rebuilt.

**Checks after the final round:**
- text_gate passes on all 13 PNGs (Inter for every text, no overflow, no overlaps).
- A strict rerun reproduced all 12 views exactly.
- The original stills in `../` are pixel-identical after the small, backward-compatible additions to `make_stills.py`
  (an optional colour map on `Scale`, and tick-format and low-end saturation options on `key_bar`).

## Downtown with lidar building heights (`downtown_lidar.png`)

**Files:** `downtown_lidar.png` (house colours), `downtown_lidar_nws.png` (NWS NDFD classes), `downtown_lidar_vs_osm.png`
(agreement plot), `downtown_numbers.json`.

**What it shows:** downtown Santa Fe, a 2.0 × 2.0 km box around 35.6860 N, 105.9430 W (it holds the Plaza, the State
Capitol and the Railyard). OpenStreetMap footprints are raised to their lidar heights at true scale (heights ×1), on
ground coloured by the 7 am MST Sun 6 Dec 333 m 2 m temperature. The faint grid is the edges of the 333 m model cells:
6 × 6 of them touch the box (it is 5.9 cells across). The forecast has no street-scale detail here; the colour across the box changes by only 1.7 °F (25.1 to 26.8 °F).

Scripts: `/home/christopherren/santa_fe_woof/scripts/nest_stills/make_downtown.py` (render, agreement, plot;
`sw_rain_2026` venv) and `/home/christopherren/santa_fe_woof/scripts/nest_stills/lidar_heights.py` (lidar grids and
footprint heights; run by `make_downtown.py --lidar` in `/home/christopherren/santa_fe_woof/.venv_lidar` with
`python -I` and every path as an argument). Numbers: `downtown_numbers.json` in this folder;
`/home/christopherren/santa_fe_woof/data/nest_stills/downtown_lidar_buildings.json` has every footprint's heights.

**Sources**
- **Lidar:** USGS 3DEP, "USGS Lidar Point Cloud Santa_Fe_County_QL2_Lidar" (project NM_SantaFeCo_2014), public
  domain. Found with the TNM products API; tiles pc17251700, pc17251705, pc17301700 and pc17301705 (39–72 MB each),
  downloaded from rockyweb.usgs.gov to `/home/christopherren/santa_fe_woof/data/raw/lidar_3dep/` with a generic user
  agent (the server first answered HTTP 429; the download was retried with back-off).
  - **Flown in 2014, not 2023:** ScienceBase gives 12 Mar – 11 Aug 2014; 3 May 2023 is the TNM publication date.
    The tiles' GPS times put this area on 18 April – 4 May 2014 (they are adjusted standard GPS time: the header
    flag is not set, but values near 8 × 10⁷ s cannot be GPS-week time).
  - **CRS and units:** NAD83(HARN) / New Mexico Central (US survey feet) + NAVD88 heights (US survey feet); converted
    to metres. LAS 1.4, point format 6, written by PDAL 1.1.0.
- **Buildings, streets, landmark names:** © OpenStreetMap contributors, ODbL. The cached building ways
  (`data/nest_stills/osm/buildings.json`) plus building relations for the box fetched for this figure
  (`data/nest_stills/osm/buildings_rel_downtown.json`, 55 relations; the State Capitol is one). Ways tagged
  `building=no` (areas that are not buildings) are left out.

**Method (the standard one)**
1. **Ground model:** class-2 points, mean per 1 m cell; gaps (under buildings and trees) filled by linear
   interpolation on a Delaunay triangulation (a TIN), the edges by nearest.
2. **Surface model:** the highest first return per 1 m cell (noise classes 7 and 18 dropped), small gaps filled the
   same way.
3. **Height above ground** = surface − ground.
4. **Footprint height:** the 90th percentile of the 1 m height cells whose centres lie inside the footprint, after
   shrinking it 0.5 m so wall and ground hits at its edge do not count (unshrunk when shrinking would remove more
   than half).
- **No class 6:** the tiles classify only 1 (unclassified: 19.4 million points in the box), 2 (ground: 14.6 million), 10 (rail: 125,570), 17 (bridge
  deck: 14,965) and 18 (high noise: 979); buildings are in class 1 with trees, so a tree over a roof counts.
  Sensitivity check: the same percentile from single returns only (trees mostly give several returns).
- **Rendering:** the 1 m ground model is resampled to a 1 m grid in the model's Lambert projection. Each footprint
  becomes a flat roof at (median ground under it + its height), rasterised at 0.25 m and blended by coverage, so
  diagonal walls do not staircase. Light: the maps' sun (azimuth 315°, 42° up), crisp, with wall normals taken from
  a 1 m-smoothed surface within 2 m of walls. Buildings are one warm light tone; streets (OSM) are faint ink on the
  ground. Footprints where the lidar median is under 1 m (no building there in 2014) are drawn flat in a paler tone.
  The ground colour is the 7 am field bilinear from the 333 m cells, on the city close-ups' key (16–29 °F). The cell
  edges are draped on the ground and hidden behind buildings. Camera: from the south-southwest, looking 32°, 4.6 km out, 31° down.
- **Heights ×1:** the projection's 1.8 % scale factor is not corrected, so buildings stand 1.8 % taller relative to
  their width than in reality.

**Lidar numbers (inside the box)**

| | |
|---|---|
| Points in the processed area (4.47 km², the box plus a margin) | 34,060,331: 7.6 per m², 5.2 first returns per m² |
| 1 m cells with a ground point / a first return | 71.5 % / 99.85 % (the rest TIN-filled) |
| Footprints with their centre in the box | 4,117 |
| Built in 2014 (lidar median ≥ 1 m) | 4,074; height median 5.5 m, 95th percentile 13.0 m, highest 31.7 m |
| Heights 0–3 / 3–6 / 6–9 / 9–12 / 12–15 / 15–20 / 20–30 / over 30 m | 228 / 1,988 / 1,021 / 525 / 236 / 68 / 7 / 1 |
| Tallest named | Eldorado Hotel and Spa 20.5 m, Cathedral Basilica 20.4 m, Drury Plaza Hotel 20.1 m |
| Landmarks | State Capitol (OSM relation) 15.5 m; Santa Fe Depot 6.6 m |
| Single-return check | 1,269 of 4,047 footprints (31 %) differ by more than 2 m, all with the standard estimate higher: trees over roofs |

The highest footprint (an unnamed OSM way, 703276191, 31.7 m; 99th percentile 37.3 m) was not checked; it may hold
trees or a tower.

**Agreement with OSM tags (built footprints, lidar median ≥ 1 m)**

The box holds 13 footprints tagged `height` (185 in the whole domain) and 316 tagged `building:levels` (5,426 in the
domain); 12 and 307 of them have a building in the 2014 lidar. Plot: `downtown_lidar_vs_osm.png`.

| OSM tag | Buildings | Lidar − OSM, mean | Median | Mean absolute | r | Within 2 m | Within 3 m | Single-return mean absolute |
|---|---|---|---|---|---|---|---|---|
| `height` | 12 | +1.9 m | +2.8 m | 6.0 m | 0.47 | 2 | 3 | 5.3 m |
| `building:levels` × 3 m | 307 | +2.7 m | +2.2 m | 3.2 m | 0.58 | 145 (47 %) | 184 (60 %) | 2.3 m |

- The lidar heights run 2–3 m above the OSM values. Likely reasons: parapets and roof structures above the top
  floor, trees over roofs (the tiles have no building class), and 3 m per level being a rough rule.
- The single-return heights agree better with the level counts (2.3 against 3.2 m mean absolute). They would be a
  reasonable replacement for class 6; the figure keeps the standard method asked for.
- Twelve `height` tags are too few to say more.

**Footprints with no lidar building**

- Every footprint in the box has lidar points inside it (0 of 4,117 without).
- 43 footprints have a lidar median under 1 m: no building there in 2014 (built since, or a low structure). Named
  ones: El Chile Toreado, NMSA Dorms, Railyard Flats, Sky Cinema. They are drawn flat in a paler tone, not raised.
- 125 OSM ways tagged `building=no` in the domain (site outlines) are left out; the box's 55 building relations are
  added.

**QA (rounds actually done)**

- **Test strip (west tiles only, before the last tiles arrived):** walls on diagonal footprints showed vertical stripes
  (staircase facets on the 1 m raster, lit differently). Fixed by rasterising footprints at 0.25 m with coverage
  blending, and taking wall normals from a 1 m-smoothed surface within 2 m of walls. A full-resolution crop confirmed
  clean walls.
- **Round 1 (full box):** a "Downtown" headline had been carried over from the oblique band; replaced by the key-only
  band (unit beside the bar, the time and notes under it). Crops of labels, walls and the key: the solid cell-edge
  lines read as straight streets.
- **Round 2:** cell edges dashed and the note says so. The agreement plot's two "0" ticks collided at the origin;
  the x axis now starts its ticks at 5. Both pass the strict text gate.
- **NWS version (`downtown_lidar_nws.png`):** NDFD classes over the same cells as the city key (15–30 °F, no 32 °F
  mark); its note overflowed the right edge twice and was shortened. In NWS colours the whole box is one class
  (25–30 °F).
- **Timings:** lidar processing 8 min 24 s (its footprint loop scans every point once per footprint; a spatial index
  would cut this); each render 60–90 s (height field 59 s, render 18 s); the whole box has 9,632 depth steps.

## City views with lidar buildings (`tornado_buildings*.png`, `city_buildings*.png`)

Script: `/home/christopherren/santa_fe_woof/scripts/nest_stills/make_buildings.py` (built on `make_downtown.py`; lidar
by `lidar_heights.py --mode grid` in `/home/christopherren/santa_fe_woof/.venv_lidar`, `python -I`, paths as
arguments). Numbers: `buildings_numbers.json` in this folder; per-footprint heights in
`/home/christopherren/santa_fe_woof/data/nest_stills/tornado_lidar_buildings.json` and `city_lidar_buildings.json`.
Each view comes in NWS colours (`_nws`, made first) and house colours. Same method as the downtown still: 1 m (city:
2 m) ground model from class 2 TIN-filled, first-return surface, footprint height = 90th percentile of the height
cells inside the footprint, flat roofs at (median ground + that height), true heights (×1), the maps' sun, the 333 m
model cells as dashes on the ground.

**Grid mode (new in `lidar_heights.py`):** the downtown run checked footprints against every point and took 8.5 min
for 4 tiles. The new `--mode grid` accumulates the same quantities into cell grids tile by tile (ground mean, highest
first return, highest single return, first-return count) and takes footprint statistics from the cells; the tornado
box took 2 min. The downtown still keeps the original point mode (`--mode points`, the default), so it reproduces.

**Lidar tiles added:** 13 more Santa_Fe_County_QL2 tiles (pc1715–pc1730 × 1685–1705), found with the TNM API and
downloaded from rockyweb.usgs.gov in three streams with back-off (several HTTP 429 answers, all retried successfully),
generic user agent. Raw lidar now totals 731 MB in 17 tiles in `/home/christopherren/santa_fe_woof/data/raw/lidar_3dep/`.
All are the 2014 flight (GPS times 18 Apr – 4 May 2014), classes 1, 2, 10, 17, 18; no class 6.

### (a) The tornado neighbourhood, 7 pm MDT Sat 24 Oct 2026

- **Path:** the surveyed path as given, 35.6339 N 105.9786 W to 35.6552 N 105.9758 W, moving north, about 100 yd
  (91 m) wide: a straight corridor between the two points, drawn on the ground as two dark lines with a light tint
  (hidden behind buildings). It runs along Rancho Siringo Road and Camino Chueco into midtown by the former College of
  Santa Fe (Greer Garson Theatre, the OSM name used as the landmark). Only the two end points are known here, so the
  corridor is straight; the real track may bend.
- **Ground colour:** the WOOF 333 m reflectivity at the lowest model level (`REFL_10CM`, level 0) at 7 pm MDT
  (01 UTC 25 Oct), from the run started at 5 pm MDT (`pilot/tornado/tor23/…wrfout_d02_2026-10-25_01_00_00.nc`, read
  only). Its 333 m grid is the same as `nest_b`'s (checked: coordinates agree to 1e-4°), bilinear onto the 1 m ground.
  - NWS version: the NWS radar (RIDGE) reflectivity colours from `scripts/tornado/nws_reflectivity.py`, 1 dBZ bins,
    5–60 dBZ. House version: the blue water ramp, same range. Below 5 dBZ the ground keeps the land tone.
  - In the box the field runs from 13.5 to 51.9 dBZ; the model's strongest echoes (over 50 dBZ) lie over the north end
    of the path and midtown, falling to the 20s–30s at the south end.
- **Box:** 105.9822–105.9662 W, 35.6315–35.6615 N (about 1.4 × 3.3 km); 4 × 10 model cells. Camera from the
  west-southwest (looking 70°, 6 km out, 30° down), so the north–south path runs across the picture (north at left).
- **Lidar:** 3 tiles, 26.0 million points, 2,764 footprints in the processed area; 2,406 raised in the picture (median
  height 4.0 m, 95th percentile 7.6 m), 94 drawn flat because the 2014 lidar shows no building there. 194 footprints
  have no lidar points: 188 of them lie in the strip west of the tiles' coverage (outside the picture), 2 inside the
  box.
- **Honesty:** the model grid is 333 m, so the colour has no street-scale detail: the whole 91 m path sits inside a
  column of single model cells, and nothing here says the model put a tornado there. The 2014 lidar predates some
  buildings (those are drawn flat).
- **QA:** round 1 was portrait (2400 × 2684) from the south-southwest and its note ran off the edge; round 2 turned the
  camera to the west-southwest (landscape) and shortened the notes; round 3 moved the path label beside the corridor
  (it had floated above the theatre label) and the theatre label off the corridor's end. Strict text gate passes for
  both versions. Render 44–45 s each (height field 32 s).

### (b) The central city

- **Box:** 105.998–105.932 W, 35.6455–35.6985 N, about 5.9 × 5.9 km on the ground, from the Plaza and the Railyard
  (north-east) to Siringo Road (south). The Siringo Road / Cerrillos Road intersection itself (about 106.001 W)
  lies about 250 m west of the box: the box stops at the edge of the 16th tile, to keep the download to 16 tiles.
- **Lidar:** 16 tiles (12 new), 213.3 million points over the 37.3 km² processed area, gridded at **2 m** (at this
  scale a 2 m cell is about one picture pixel; 1 m would be four times the cells). 20,207 footprints; 19,207 raised in
  the picture (median height 4.7 m, 95th percentile 11.2 m, highest 32.6 m), 519 drawn flat (no building in 2014),
  150 without lidar points (not traced further). Tallest named: Eldorado Hotel and Spa 21.3 m, Toney Anaya Building
  20.9 m, Cathedral Basilica 20.7 m (20.4 m at 1 m cells downtown).
- **Ground colour:** the 7 am MST Sun 6 Dec 333 m 2 m temperature, bilinear onto the 2 m ground; 24.7–28.4 °F inside
  the box.
  - NWS version: NDFD classes over the same cells as the city close-up's key (15–30 °F, no 32 °F mark). Almost the
    whole box is one class (25–30 °F); only the east edge drops into 20–25 °F.
  - House version: the city close-ups' viridis key (16–29 °F): the south-west city around Cerrillos Road and Siringo
    Road is warmest (yellow), the west mesa edge and the north-east foothills cooler.
- **Camera:** from the south-west (looking 38°, 10 km out, 28° down), heights ×1. The 333 m cells (17.6 across the
  box) are drawn as lighter, thinner dashes than in the smaller views.
- **Labels (OSM names):** the Plaza, State Capitol, Santa Fe Depot; roads Cerrillos Rd, St Michael's Dr and Siringo
  Rd (St Francis Dr found no clear spot and is left off).
- **Honesty:** the same as above. The colour is the 333 m model field, so street-scale variation is not in it, and
  the 2014 lidar misses newer buildings (drawn flat where OSM has them).
- **QA:** round 1 had the NWS note running off the edge, an 18 × 18 lattice of dark dashes that dominated the picture,
  and buildings small at a 13 km camera distance; round 2 shortened the note, lightened the dashes and brought the
  camera to 10 km. Crops of the labels, the fabric and the key were then inspected (no further change). Strict text
  gate passes for both. Timings: lidar 3 min 52 s; each render about 2 min 50 s (height field 152 s, render 13–16 s).


### (c) The central city under the 24 Oct storm (`city_buildings_storm*.png`)

- **What:** the same box, camera and buildings as (b), with the ground coloured as in (a): the WOOF 333 m
  lowest-level reflectivity at 7 pm MDT Sat 24 Oct 2026 from the 5 pm run (tor23), NWS radar colours (`_nws`) and the
  house blue water ramp; below 5 dBZ the ground stays uncoloured. 1.6–51.9 dBZ inside the box; the 50+ dBZ core lies
  over the south-central city between St Michael's Dr and Siringo Rd. The north half of the surveyed path (its south
  end is outside the box) is drawn as two ink lines, labelled "Tornado path" just east of them.
- **Command:** `make_buildings.py --render city --field storm` (6 Dec 2026, the user asked for both central-city
  versions: storm rain in NWS colours and 7 am temperature in house colours).
- **QA:** round 1 had the key note running off the edge and the path label sitting on the path lines; round 2
  shortened the notes and moved the label east of the path. Strict text gate passes for both.
- **On the night page** (web/v2/nest.html): the 7 am central city in house colours only, under Downtown (the box is one
  or two NWS classes); this view and the tornado neighbourhood in a new "storm" section, NWS by default.
