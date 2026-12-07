# Snow in the 333 m nest, and two checks against observations

Run: WOOF-ArWen 1.2.2, `t1-bref` (physics B: Thompson mp8, YSU, MM5 surface layer, Noah). It is the 1 km parent plus
the 333 m nest, started from HRRR 00 UTC 6 Dec 2026. Valid 5 pm MST Sat 5 Dec to 8 am MST Sun 6 Dec. **All times are
MST (UTC − 7).** The maps show model output (forecast); "observed" means SNOTEL or satellite.

- **Script:** `/home/christopherren/santa_fe_woof/scripts/nest_stills/make_snow.py`. Run it headless with
  `/home/christopherren/sw_rain_2026/.venv/bin/python -I`; `--strict` fails on any text-gate problem.
  - It imports `make_stills.py` and `make_obliques.py` and edits neither.
  - `--fetch-snotel` and `--fetch-nohrsc` re-download those inputs.
- **Satellite download:** `/home/christopherren/santa_fe_woof/scripts/nest_stills/fetch_s2.py`. It needs rasterio, so
  it runs under `/home/christopherren/seagrass-mapping/.venv/bin/python -I`, with every path passed as an argument.
- **Numbers:** `/home/christopherren/santa_fe_woof/figures/nest_stills/snow/numbers.json` holds every number below.
- **Raw downloads**, kept apart and treated as untrusted (read only as pixels or JSON):
  - `data/raw/satellite/` (Sentinel-2 windows: 962 MB);
  - `data/raw/satellite/gibs/`;
  - `data/raw/snotel_awdb/`;
  - `data/raw/nohrsc/`.

## Files

All files are in `/home/christopherren/santa_fe_woof/figures/nest_stills/snow/`.

| File | What it shows | Colours |
|---|---|---|
| `snow_3d.png` | Model snow water (mm) at 8 am Sun, draped on the 30 m terrain: ski basin, Lake Peak, Santa Fe Baldy | house |
| `snow_3d_depth.png` | The same view, snow depth (cm) | house |
| `snow_3d_nws.png` | The same view, snow depth in the NOHRSC snow-depth classes | NWS |
| `snow_map.png` | Snow water (mm), flat map of the whole 333 m domain | house |
| `snow_map_depth.png` | Snow depth (cm), flat map | house |
| `snow_map_nws.png` | Snow depth, flat map, NOHRSC classes | NWS |
| `snotel.png` | SNOTEL 922 Santa Fe and 921 Elk Cabin against the model cell at each site, 4–7 Dec | — |
| `snow_vs_satellite.png` | Sentinel-2 (1 Dec) true colour, satellite snow cover, model snow cover; agreement map; cover by height; outcome by height band | house |

**House and NWS versions** (the standing rule):
- **Snow water** has no NWS colour convention, so `snow_3d` and `snow_map` are house-only.
  - For the record, NOHRSC does publish a national SWE map with a legend.
- **Snow depth** gets both colourings: `*_depth.png` in the house ramp and `*_nws.png` in NOHRSC's own snow-depth
  classes.
  - NOHRSC publishes a depth legend, so the snowfall table in `web/v2/nws_colors.json` is not used for depth.
- **Satellite figure:** its model panel shows snow-cover fraction (%), not depth, so it has no `_nws` version. The true
  colour and the NDSI map stay as they are.

**NOHRSC depth classes.**
- **Source:** read at render time from the legend of the NOHRSC National Snow Analysis snow-depth map valid 06 UTC 6 Dec 2026 (11 pm MST Sat 5 Dec).
  - Image: `https://www.nohrsc.noaa.gov/snow_model/images/full/National/nsm_depth/202612/nsm_depth_2026120605_National.jpg`
  - Page: `https://www.nohrsc.noaa.gov/nsa/`
  - Saved as `data/raw/nohrsc/nsm_depth_2026120605_National.jpg`.
- **Classes:** the legend's printed bounds are 0, 1, 5, 10, 25, 50 … 2000 cm. Each colour is the median of a swatch face.
- **Colours used here:**

| Class | Colour |
|---|---|
| 0–1 cm | `#d4d4d4` |
| 1–5 cm | `#c2e6e2` |
| 5–10 cm | `#6ae6e1` |
| 10–25 cm | `#6abce1` |
| 25–50 cm | `#5b87e0` |

- **JPEG caveat:** the swatches are bevelled JPEG, so the colours are approximate to a few RGB units.
- **Key:** the chips are drawn at equal width, as NOHRSC draws them.

**Common to all snow maps.**
- **Bare land:** a cell is drawn bare (warm hillshade, key chip "none") where its snow water is under 1 mm. The edge is
  soft, between 0.5 and 1.5 mm.
- **Same footprint:** depth uses the same footprint, so all versions agree on where snow is.
- **Fill:** the fill is bilinear between 333 m cell centres. That is display interpolation; it adds no detail.

## The model's snow

**Source, confirmed from the run's own log** (`pilot/overnight/t1-bref/go.log`, also in `launch.log`):
`note: snow: snodas-conus 2026-12-05 06Z on 22354 of 22354 land cell(s); mean SWE 3.3 -> 4.4 kg/m2
(woof/data/snow/snow-analysis.v1.json)`.
- **Grid:** 22,354 is the 333 m grid's land-cell count (22,356 cells less 2 lake cells). The 1 km parent has 22,408.
  - The 333 m start mean SWE is 4.38 kg m⁻², matching "4.4".
  - So the SNODAS analysis replaced HRRR's snow on the **333 m nest only**.
- **The 1 km parent keeps the HRRR route's own snow:** start mean 1.01 kg m⁻². This is inferred from the counts, as the
  log has one snow note.
- **Valid time:** SNODAS valid 06 UTC 5 Dec is **11 pm MST Fri 4 Dec**, 18 h before the run starts.
- **Config:** the toml has no snow-analysis key (only `ruc_snow`), so the analysis is WOOF's default on this route.

**The 333 m snow is SNODAS's ~1 km grid.**
- The start SWE is whole millimetres (66 distinct values).
- It is constant inside the cells of the SNODAS 30 arc-second lattice (about 0.75 × 0.93 km here):
  - only 0.9 % of its variance lies inside lattice cells;
  - against 4.6 % for the same lattice shifted by half a cell.
- The blocks are visible on `snow_map*.png`.
- So the nest has no sub-kilometre snow structure (aspect, wind drift, forest gaps). Its 333 m terrain sits under a
  ~1 km snowpack.

**The facts handed over, checked against the fields:**
- **Fall:** SNOWNC max 0.152 mm. ✔
- **Maxima:** depth 0.315 m ✔, snow water 67.4 mm (67.0 at the start) ✔.
- **"Cover changed in only 25 cells":** ✔, with a correction. It is the number of cells whose cover crosses 50 %
  between **5:15 pm** (output 1) and 8 am.
  - At output 0 (5 pm) SNOWC is the start state, a binary flag: 1 exactly where SWE ≥ 10 mm.
  - Noah replaces it with a fractional cover in its first step. So output 0 and 8 am differ in 4,565 cells.
  - From 5:15 pm on, no cell's cover moves by more than 0.0103, and only one moves by more than 0.01.
- **The height-band table:** ✔, from 5:15 pm onward, not from the 5 pm start (whose cover is 0 / 0.7 / 61 / 100 / 100 %).
  - Depth and SWE are means over the band's land cells. They are effectively unchanged overnight.
- **The snowpack is fixed overnight.** SWE changes by −0.06 to +0.87 mm per cell (mean +0.04 mm).

## 3D still: camera

Three cameras were rendered at full size:
- (a) from the southwest;
- (b) from the west;
- (e) the ski-basin close-up.

They are kept as `previous/snow_3d_cand_{a,b,e}_r1.png`. **The chosen view is (e)**, a 12.5 × 13.5 km box around Lake
Peak, seen from the southwest. Camera: looking toward 35°, 30 km away, 30° down, heights ×1.6.

- The model's snow lies almost entirely above 2,800 m on the crest. In (a) and (b) it is a thin strip at the back of a
  46 km block; in (b) the crest is the far edge, with the city in front.
- (e) is the only view where the snowpack fills the frame. It shows the crest from Santa Fe Baldy to Lake Peak, the ski
  basin, and the Santa Fe SNOTEL site.
- The wide context is on `snow_map.png`.

## Model against SNOTEL (`snotel.png`)

- **Observations:**
  - NRCS AWDB hourly WTEQ and SNWD, fetched 6 Dec 2026. AWDB hourly times are PST and are shifted +1 h to MST.
  - Resolution is 0.1 in (2.5 mm) SWE and 1 in (2.5 cm) depth; the depth flickers by ±1 in hour to hour.
  - The last hour available is 10 am Sun 6 Dec.
- **Model:**
  - The line is the 333 m cell that contains the station.
  - The shaded band is the 3 × 3 cells around it (about 1 km).
  - The dashed grey line is the 1 km parent cell (the HRRR route's snow).
  - The open circle at 11 pm Fri is the start value at the SNODAS valid time.
- **Station positions and heights:** from AWDB station metadata, matching `docs/nm_sntl.json`.

| | Santa Fe SNOTEL (922) | Elk Cabin SNOTEL (921) |
|---|---|---|
| Station height | 3,499 m (11,480 ft) | 2,505 m (8,220 ft) |
| Model cell height (offset) | 3,409 m (−90 m), centre 0.16 km away | 2,555 m (+50 m), centre 0.02 km away |
| 3 × 3 cell heights | 3,246–3,509 m | 2,532–2,660 m |
| Observed SWE, 5 pm Sat / 8 am Sun | 63.5 / 63.5 mm | 7.6 / 7.6 mm |
| Model 333 m SWE | 57.0 / 57.4 mm (−6.5 / −6.1) | 0 / 0 mm (−7.6) |
| 3 × 3 range, 8 am | 49.4–57.4 mm | 0–3.1 mm |
| Observed depth, 5 pm / 8 am | 25.4 / 25.4 cm | 5.1 / 5.1 cm |
| Model 333 m depth | 27.1 / 27.2 cm (+1.7 / +1.8) | 0 / 0 cm |
| 1 km parent (HRRR snow), 8 am | 3.0 mm, 4.7 cm | 3.8 mm, 5.2 cm |
| Observed at SNODAS time (11 pm Fri) | 58.4 mm, 20.3 cm | 5.1 mm, 0 cm |

**Santa Fe SNOTEL.**
- **At the SNODAS valid time:** the start SWE (57 mm) is within 1.4 mm of the station (58.4 mm).
- **The 6 mm shortfall** is the snowfall of about 3–5 pm Sat 5 Dec. The station's SWE rose 2.3 → 2.5 in and its depth
  8 → 10 in during that time. This falls after the SNODAS analysis and is therefore not in the model's start state.
- **Depth:** the start depth (27 cm) was already 7 cm deeper than the station at the SNODAS time.
- **Same height nearby:** 20 cells within 2 km and ±50 m of the station's height average 52.7 mm.
- **The 1 km parent** has about 3 mm, a twentieth of the station.

**Elk Cabin.**
- The model cell and all 11 same-height cells within 2 km are bare.
- The station has a thin pack: 0.3 in SWE, 2 in of depth, most of it from 2 Dec and the Saturday-afternoon snow.
- The 1 km parent's 3.8 mm is closer here.

Overnight, neither station nor model changes, so the checks are of the start state, not of the forecast's snow physics.

## Model against satellite (`snow_vs_satellite.png`)

**Scene.**
- **Product:** Sentinel-2C L2A (collection 1, processing baseline 05.13) from the Element84 earth-search STAC API (AWS
  open data, no login).
- **Time:** 18:04 UTC = **11:04 am MST Tue 1 Dec 2026**.
- **Tiles:** 13SDV plus 13SCV for the western strip, from one datatake.
- **Sun:** 31° high.
- **Why this scene:** every L2A scene from 26 Nov to 3 Dec was screened over the domain with its SCL layer (window shares
  in `data/raw/satellite/s2/screen.json`). Within ±5 days of 6 Dec, the candidates were:
  - **1 Dec (used):** 89 % of the window imaged, 15 % of that cloud or shadow.
  - **3 Dec:** 79 % cloud or shadow.
  - No scene after 3 Dec existed when re-checked (11:51 am MST Sun 6 Dec).
- **Fallback checked by eye:** NASA GIBS daily true colour for 1–5 Dec (Aqua MODIS, NOAA-20 and NOAA-21 VIIRS).
  - The box is overcast on 2 and 4 Dec and mostly cloudy on 3 and 5 Dec.
  - The Terra MODIS and SNPP VIIRS layers returned blank images.
  - So no daily view closes the gap.

**Method.**
- **Reflectance:** L2A reflectance = DN × 10⁻⁴ − 0.1. B03 and B08 are averaged from 10 to 20 m.
- **Snow rule:** a 20 m pixel is snow if NDSI = (B03 − B11)/(B03 + B11) ≥ 0.4, B08 > 0.11 and B03 > 0.10. This is the
  SNOMAP rule: Hall, Riggs & Salomonson 1995, *Remote Sens. Environ.* 54, 127–140, doi:10.1016/0034-4257(95)00137-P.
- **Masks:**
  - **Cloud:** SCL classes 3, 8, 9 and 10.
  - **No data:** SCL classes 0 and 1.
  - **Topographic shadow:** SCL class 2 is kept. It is 1.7 % of domain pixels and 5–14 % of clear pixels above 3,200 m.
- **Aggregation to the model grid:**
  - Each 20 m pixel goes to the 333 m cell containing its centre (UTM 13N → WRF Lambert).
  - A cell is **scored** when at least half its pixels are clear.
  - Its satellite cover is the snow pixels divided by the clear pixels.
- **Model cover:** SNOWC at 8 am (identical to every output from 5:15 pm on).
- **Snow / no snow:** both sources call a cell snow at cover ≥ 50 %. Hits, misses (satellite only) and false alarms
  (model only) are counted by height band of the model terrain.
- **Snow line, computed two ways:**
  - the height where the 100 m band-mean cover first reaches 50 %;
  - the regional snowline elevation (Krajčí et al. 2014, *J. Hydrol.* 519, 1769–1778,
    doi:10.1016/j.jhydrol.2014.08.064). This is the height that minimises snow cells below it plus bare cells above it.
- **Matched cells:** the model's curve uses the same scored cells as the satellite's.

**Coverage of the domain's 22,354 land cells.**
- 77.4 % scored, 13.2 % cloud, 9.4 % outside the image (the swath edge on the east side; dashed line on the maps).
- Scored share by band: 79 % below 2,400 m, 68 %, 79 %, 90 % and 100 % above 3,600 m.

**Agreement (17,305 scored cells).**

| Band | Cells | Snow in both | Model only | Satellite only | Bare in both | Satellite cover | Model cover |
|---|---|---|---|---|---|---|---|
| below 2,400 m | 11,769 | 0 | 0 | 0 | 11,769 | 0.0 % | 0.0 % |
| 2,400–2,800 m | 2,728 | 0 | 5 | 2 | 2,721 | 0.8 % | 2.4 % |
| 2,800–3,200 m | 1,706 | 42 | 804 | 4 | 856 | 4.7 % | 46.9 % |
| 3,200–3,600 m | 1,028 | 119 | 909 | 0 | 0 | 15.6 % | 86.7 % |
| 3,600–4,000 m | 74 | 29 | 45 | 0 | 0 | 40.1 % | 93.8 % |
| all | 17,305 | 190 | 1,763 | 6 | 15,346 | 1.7 % | 10.5 % |

- **Overall scores:**
  - probability of detection: 0.97 (190 of 196 satellite snow cells);
  - false-alarm ratio: 0.90 (1,763 of 1,953 model snow cells);
  - critical success index: 0.10;
  - frequency bias: 10.0. The model has 10 times as many snow cells.
- **The model's start state** (binary, SWE ≥ 10 mm) does slightly worse: bias 11.5, CSI 0.08.

**Snow line.**

| Source | 50 % crossing | Regional snowline (RSLE) |
|---|---|---|
| Sentinel-2, 1 Dec | 3,680 m | 3,640 m |
| Model, 8 am 6 Dec | 2,990 m | 2,970 m |
| Model start state | 2,920 m | 2,930 m |

- **Native-resolution check:** from the satellite's own 20 m pixels against the 30 m DEM (no aggregation), the 50 %
  crossing is 3,720 m.
- **By aspect (RSLE, slopes over 5°):**

| Aspect | Satellite | Model |
|---|---|---|
| North-facing | 3,610 m | 2,960 m |
| South-facing | 3,640 m | 3,000 m |

**Forest.**
- 1,393 of the 1,763 false alarms are forest cells (MODIS classes 1–5).
- **In forest:** bias 50.5, CSI 0.015.
- **In open cells:** bias 3.2, CSI 0.31 (false-alarm ratio 0.69). The model still has 3 times the satellite's snow
  there.

**Sensitivity to the snow rule** (share of clear 20 m pixels called snow):

| Rule | Share |
|---|---|
| SNOMAP (used) | 1.75 % |
| NDSI ≥ 0.4 alone | 1.79 % |
| A looser NDSI > 0.15 with red > 0.04 | 4.37 % |
| Sen2Cor's own snow class (SCL 11) | 3.03 % |

- With SCL 11 instead of the NDSI rule, the bias is 4.6 and the CSI 0.21. The two rules agree on 98.4 % of cells.
- No reasonable rule brings the satellite near the model's cover.

### What this does and does not show (read before quoting)

1. **The satellite and the model are five days apart, with snowfall in between.** This is the main limitation.
   - **What changed at the stations:** Santa Fe SNOTEL went from 2.0 in SWE and 5 in of depth on 1 Dec, to 2.3 in and
     8 in on 2 Dec, to 2.5 in and 10 in on 5 Dec. Elk Cabin went from 0.1 to 0.3 in SWE.
   - **What the model reflects:** SNODAS (valid 11 pm Fri) includes the 2 Dec snow; the image does not.
   - **What 3 Dec shows**, the only later scene (S2B, 79 % cloud; 19 % of the domain scored):
     - It has no clear cells above 3,200 m.
     - At 2,400–2,800 m, 67 clear cells show 8.7 % satellite cover against 4.9 % for the model.
     - At 2,800–3,200 m, 41 clear cells show 35.5 % against 17.8 %.
     - Five cells clear on both dates went from 0 % on 1 Dec to 56 % on 3 Dec.
   - **So the 2 Dec snowfall whitened mid-elevations after the 1 Dec image.** The sample is tiny and sits in holes
     between clouds, where cloud edges can pass as snow. It is indicative only.
   - **Consequence:** part of the 1 Dec "false alarm" is real new snow, and the 690 m snow-line difference is an upper
     bound on model error.
2. **Optical satellites under-count snow under conifer canopy.**
   - Most of the domain above 2,800 m is evergreen forest, and 79 % of the false alarms are forest cells.
   - Noah's SNOWC is ground cover under the canopy, so the two are not the same quantity in forest.
   - The open-cell numbers (bias 3.2) are the fairer comparison.
3. **Low sun.** The sun was 31° high, so steep north faces are dark. Some shadowed snow can fail the reflectance tests.
   The looser rule shows that this moves the share from 1.8 % to 4.4 %, not to the model's 10 %.
4. **Clouds and swath edge.** The maps hatch the cloud and dash the swath edge.
   - 13 % of land cells are cloud, mostly thin streaks over the range west and south of the ski basin.
   - 9 % lie outside the swath. That is on the east side, mostly below 3,200 m.
   - The highest bands are almost fully scored.
5. **One scene, one night.** These are illustrations, not a verdict on SNODAS or on the nest.

**What survives the caveats:**
- The model's start snow is SNODAS at ~1 km, carried onto 333 m cells.
- It matches the Santa Fe SNOTEL pillow at the SNODAS valid time.
- It misses the Saturday-afternoon snowfall, by 6 mm SWE there.
- It is bare at Elk Cabin, where the station has a thin 2 in pack.
- Its snow line (about 2,970 m) is far lower than the 1 Dec satellite view (about 3,640 m). The available evidence says
  much of that gap is the 2 Dec snowfall and forest canopy, so it cannot be scored as model error from this scene.

## QA performed

- **text_gate** (bundled Inter font, no overflow, no overlaps) passes on every final PNG. The final satellite and depth
  renders were run with `--strict`. All PNGs are 2400 px wide.
- **Render rounds**, inspected at full size and in full-resolution crops:

| Figure | Rounds | Fixes |
|---|---|---|
| `snow_3d` | 3 | Round 1: bare land read as white, so the ramp starts at the house ramp's second stop and bare land uses the flat-map land tone. Round 2: added the "none" chip. Round 3: dropped the 0 tick. |
| `snow_map` | 3 | Round 3: dropped the 0 tick (the "no snow" chip covers bare land). |
| `snotel` | 3 | Round 1: labels overlapped the station sub-line; an end label sat on the tick labels; added the SNODAS start marker. Round 2: renamed "1 km grid". |
| `snow_vs_satellite` | 5 | Round 1: sub-line collisions; bars overflowed the right edge. Round 2: key overflow; the "no image" label was missing. Round 3: snow-line note moved. Round 4: snow lines rounded to 10 m. Round 5: strict re-render, identical. |
| depth and NWS versions | 2 | They reuse the iterated layouts; the strict round 2 is pixel-identical to round 1. |

- Earlier rounds are in `previous/`.
- **Asserted at render time:**
  - the t1-bref grids equal nest_b's;
  - the frame times;
  - the snow-note cell count;
  - the BOA offset and scale;
  - every model cell is covered by the satellite window;
  - the scale bars are geodesically true (`make_stills` / `make_obliques` helpers);
  - the NOHRSC legend separators.

## Not done / dropped

- **No HRRR-route (non-SNODAS) 333 m snow to compare.** Only the 1 km parent shows that route.
- **Not used:**
  - **Landsat:** requester-pays on AWS.
  - **HLS:** needs an Earthdata login.
- **GIBS daily snow cover:** fetched, not used. Cloud covered the box on every later day.
- **No 7 Dec observations:** they do not exist yet. The SNOTEL panel ends at the last hour available (10 am Sun 6 Dec).
- **The `snow_vs_satellite` model panel shows cover, not depth,** so it has no `_nws` version.
