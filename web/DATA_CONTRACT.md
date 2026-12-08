# Santa Fe forecast site: data contract (v2)

Every page reads the same files:
- the data, from a `data/` folder beside the page;
- every data colour, from one palette module, `palette.js`, also beside the page.

The forecast pipeline (a WOOF-ArWen run, then post-processing) only has to write the data files. The page never sees
`wrfout`.

The sample set in `web/v2/data/` is made by `scripts/make_sample.py`: real terrain with a made-up storm. **It is not a
forecast.**

v2 (5 Dec 2026) changes:
- The grid moves to the decided 1 km domain.
- Basemap images are gone. Pages draw contours and hachures themselves from `dem_region.png`.
- Rivers and town outlines are added.
- Colours move into `palette.js`.

v1 (the 140 km square, `web/templates/data/`) is retired.

## v2.1: the live run (6 Dec 2026)

- **Plain reads the real pilot run** from `web/v2/live/`, made by `scripts/woof_to_site.py`:
  - WOOF-ArWen 1 km, init 18Z 5 Dec, f00-f48 from `pilot/sf48h_sfc.npz`;
  - the same cycle's HRRR from `scripts/fetch_hrrr_cycle.py` into `data/hrrr/`.
- **Almanac and Survey still read the sample** in `web/v2/data/`.
- **Hourly frames.** `frame_hours` and `series_hours` are both 0-48 hourly. The page opens on the hour nearest
  now.
- **`sample: false` runs carry** `note`, `model`, `driver` and `source`. Each field may carry `short` (its name in
  lists) and `note`.
- **`not_available`** maps a field to the reason it is left out: `snowlvl` and point `sky` here. A left-out field has
  no sprite; pages skip it and say "not in this run". Point series hold `null` for it.
- **`gust` on a real run** carries WOOF's WSPD10MAX, the strongest 10 m wind in the past hour, not a gust, labelled
  "Max wind, past hour". It is missing (255, or `null`) at hour 0. HRRR's matching field is its hourly-max 10 m WIND.
- **`snow`** is WOOF SNOWFALLAC, run-total snowfall depth. HRRR's is ASNOW.
- **`dt2`** subtracts HRRR after moving HRRR to WOOF's ground at 6.5 K/km, so the map shows weather, not the two
  models' terrain.
- **Named places** move both models from their own ground to the place's real ground at 6.5 K/km. Points also carry
  `model_ground_ft` and `hrrr_ground_ft`.
- **`elev.png`** is WOOF's own model ground, regridded.
- **Regridding** is linear on a Delaunay triangulation of each model's own grid points, onto the 174 x 120 lattice.
- **`verify.json`** has no rows until the forecast runs daily, and the page says so.

## Files

| File | What it holds |
| --- | --- |
| `manifest.json` | Run metadata, grid, field encodings, pointers to the other files |
| `f_<field>.png` | One field for every map frame, as a value-encoded greyscale sprite sheet |
| `elev.png` | Model terrain on the 1 km grid: the "model ground" |
| `dem_region.png` | Real-ground elevation at 250 m over the whole grid, lightly smoothed; pages draw contours and hachures from it and use it for the readout's real ground |
| `dem_crest.png` | Real ground at about 70 m around the ski basin (30 km box), the finer readout source there |
| `points.json` | Hourly series at named places, adjusted to each place's real elevation |
| `places.json` | Search list: named places plus trailheads, neighbourhoods and two towns outside the grid, with `#slug` links |
| `rivers.json` | Rio Grande and Pecos centrelines (Natural Earth 10m, public domain), clipped to the grid |
| `towns.json` | Town limits, simplified (US Census TIGER/Line 2024 places, New Mexico) |
| `verify.json` | Scoreboard rows: station, this model's and HRRR's error with intervals (sample numbers) |
| `../palette.js` | Every data colour scale (below) |

## manifest.json

```json
{
  "schema": "sfwx.manifest/v1", "sample": true, "note": "Sample data, not a forecast",
  "init": "2026-12-06T12:00:00Z", "tz": {"name": "MST", "offset_hours": -7},
  "frame_hours": [0, 3, 6, "...", 48], "series_hours": [0, 1, 2, "...", 48], "default_frame": 8,
  "grid": {"nx": 174, "ny": 120, "lat0": 35.31, "lat1": 36.39, "lon0": -107.0, "lon1": -105.07,
           "dlat": 0.009, "dlon": 0.011092, "dx_km": 1.0, "row0": "north", "cell": "centre"},
  "fields": {"t2": {"label": "Temperature", "units": "°F", "file": "f_t2.png", "offset": -40, "scale": 0.5,
                    "missing": 255, "interp": "linear", "min": -6.1, "max": 52.4, "frame0_sum": 123456}},
  "dem": {"region": {"file": "dem_region.png", "bbox": [-107.0, 35.31, -105.07, 36.39], "w": 696, "h": 480},
          "crest": {"file": "dem_crest.png", "bbox": ["..."], "w": 420, "h": 420},
          "encoding": "feet = R*256 + G", "lapse_f_per_1000ft": 3.566},
  "points": "points.json", "places": "places.json", "rivers": "rivers.json", "towns": "towns.json", "verify": "verify.json"
}
```

### Grid

- The grid is a regular latitude/longitude lattice whose cells are 1 km square at 35.85°N. It covers
  35.31–36.39°N and 105.07–107.00°W, 174 × 120 cells.
- The pipeline reprojects WOOF's Lambert output to this lattice once per run.
- Row 0 is north, and values are at cell centres.
- Readouts interpolate bilinearly between centres. Fields marked `"interp": "nearest"` (wind direction) take the
  nearest cell instead.
- Maps draw each field after a light Gaussian smoothing (σ = 0.8 cell) so class edges don't stair-step. This is for
  display only; readouts use the raw grid.

### Field encoding

- `f_<field>.png` is an 8-bit greyscale PNG, `nx` wide and `ny × frames` tall. Frame `i` is rows `i·ny … (i+1)·ny − 1`.
- Value = `offset + scale × byte`, and byte `255` means missing.
- Pages decode it with `createImageBitmap(blob, {colorSpaceConversion: "none", premultiplyAlpha: "none"})`. They
  check the frame-0 byte sum (`frame0_sum`) to catch a browser that altered the bytes.

| Field | Meaning | Units | offset | scale |
| --- | --- | --- | --- | --- |
| `t2` | 2 m temperature | °F | −40 | 0.5 |
| `wspd` | 10 m wind speed | mph | 0 | 0.5 |
| `gust` | 10 m gust | mph | 0 | 0.5 |
| `wdir` | wind direction, from | degrees | 0 | 2 |
| `snow` | new snow since run start | in | 0 | 0.2 |
| `precip` | water since run start | in | 0 | 0.01 |
| `snowd` | snow on the ground (WOOF `SNOWH`) | in | 0 | 0.5 |
| `snowlvl` | snow level | ft | 3000 | 50 |
| `rh` | 2 m relative humidity | % | 0 | 0.5 |
| `wchill` | wind chill (NWS 2001) | °F | −60 | 0.5 |
| `dt2` | temperature, this model minus HRRR | °F | −15 | 0.12 |
| `dsnow` | new snow, this model minus HRRR | in | −15 | 0.12 |

US units are deliberate. The site is US-facing, and the pipeline converts from SI once, so every page avoids
conversion code.

## Colours: `palette.js`

Path: `web/v2/palette.js`. It is published beside the pages and loaded with `<script src="palette.js">` before each
page's own script.

- It defines one global object, `SF_PALETTE`, with one entry per field.
- The maps (stepped fill and the emphasised isoline), the keys and the charts all read from it.
- To swap a colour scheme, edit or replace this one file. The pages are not rebuilt.

```js
var SF_PALETTE = {
  id: 'house-v1', name: 'House scales (placeholder)',
  t2:     { bounds: [-16, -12, ..., 60, 64], under: '#0f2547', colors: [/* one per bound */], emphasis: { value: 32, label: '32 °F' } },
  wchill: /* same object as t2 */,
  snow:   { bounds: [0.1, 1, 2, 3, 4, 6, 8, 12, 18, 24], colors: [/* 10 */] },
  precip: { bounds: [0.01, 0.1, 0.25, 0.5, 1, 1.5, 2, 3], colors: [/* 8 */] },
  wspd:   { bounds: [0, 5, 10, 15, 20, 25, 30, 40, 50, 60], colors: [/* 10 */] },
  gust:   { /* as wspd */ },
  snowlvl: { ... }, rh: { ... },
  dt2:    { bounds: [-4, -2, -1, 1, 2, 4], under: '#1d4e89', colors: [/* 6 */], emphasis: { value: 0, label: 'no difference' } },
  dsnow:  { bounds: [-3, -1, -0.25, 0.25, 1, 3], under: '#1d4e89', colors: [/* 6 */], emphasis: { value: 0, label: 'no difference' } },
  chart:  { snowBars: '#4f8fc6' }
};
```

**Class rules:**
- Class `i` covers `[bounds[i], bounds[i+1])`. The last class is open above.
- `colors` has one entry per bound.
- `under`, if present, colours values below `bounds[0]`; without it those values get no fill. Snow under 0.1 in and
  water under 0.01 in are unfilled.
- `emphasis` is an isoline the maps draw heavier: 32 °F for temperature and wind chill, 0 for the differences.

**Keys** list every class the run's data can reach, with every bound labelled. When the key is narrow, the labels
alternate above and below the swatches.

**Current scheme: placeholder house scales.**
- Snow and water: blues.
- Temperature: diverging at exactly 32 °F, in 4 °F bands so that 32 is a class bound.
- Wind and gusts: stepped viridis, light for calm.
- Differences: diverging at 0.

The lightest classes were made stronger than the old ramps so they read on terrain.

**NWS tables, tried and dropped (5 Dec 2026).**
- `scripts/nws_colors.py` extracted the classic NWS tables from their published sources and recorded each source
  URL:
  - NDFD temperature map-service legend;
  - NOHRSC National Snowfall Analysis legend;
  - WPC QPF legend;
  - NDFD graphical wind and gust legend bars.
- The user found them ugly, so the pages no longer read them.
- The script stays as a record and as a possible input to the palette templates.

## points.json

```json
{"schema": "sfwx.points/v1", "points": [
  {"id": "deception", "name": "Deception Peak", "short": "DECEPTION", "kind": "peak",
   "lat": 35.79428, "lon": -105.7731, "elev_ft": 12330,
   "series": {"t": [], "td": [], "rh": [], "wspd": [], "gust": [], "wdir": [], "sky": [],
              "snow_hr": [], "snow_acc": [], "snow_depth": [], "precip_acc": [], "snowlvl": [], "wchill": [], "wx": [],
              "hrrr_t": [], "hrrr_gust": [], "hrrr_snow_acc": []}}]}
```

- Each series has one value for every `series_hours` entry.
- `kind` is one of `town`, `base`, `peak`, `snotel` and `valley`.
- `sky` is cloud fraction from 0 to 1, and `wx` is `SN`, `RA` or `--`.
- `snow_depth` is snow on the ground in inches (WOOF `SNOWH`), at the model cell, not adjusted.
- Temperatures are adjusted from the model cell to `elev_ft` at 6.5 K/km (3.566 °F per 1,000 ft), the convention of
  WOOF's scoreboard.
- The HRRR fields are the same cycle's HRRR at the same point, under the same adjustment.
- The Almanac page writes its day-by-day prose from these series (`SF.prose` in `web/v2/src/core.js`).

## places.json

```json
{"schema": "sfwx.places/v1", "places": [
  {"slug": "deception-peak", "name": "Deception Peak", "kind": "peak", "lat": 35.79428, "lon": -105.7731,
   "elev_ft": 12330, "point": "deception", "aliases": []}]}
```

- `point` links a place to its `points.json` series. Places without one read the grid.
- `slug` is the shareable `#name` link. It may contain only letters, digits and hyphens.
- Search runs locally over `name` and `aliases` and ignores accents. Typed coordinates (`35.7, -105.9`) work too.
- Taos and Albuquerque are listed although outside the grid. Choosing them shows the "outside" state, which links to
  `https://forecast.weather.gov/MapClick.php?lat=…&lon=…`.

## Real ground and the readout

The readout reports both the model ground and the real ground:

- **Model ground** is `elev.png`, the 1 km cell.
- **Real ground** comes from the finest DEM that covers the spot (`dem_crest.png`, then `dem_region.png`).
- For tapped spots and search places, the temperature is shifted by `(model − real) × 3.566/1000` °F, and wind
  chill is recomputed.
- Named places already carry adjusted series.

## verify.json

```json
{"schema": "sfwx.verify/v1", "sample": true, "window": "last 30 days", "metric": "2 m temperature MAE", "units": "°F",
 "rows": [{"id": "KSAF", "name": "Santa Fe airport", "elev_ft": 6345, "woof": 2.6, "hrrr": 2.7,
           "woof_ci": [2.3, 2.9], "hrrr_ci": [2.4, 3.0]}]}
```

The real file will come from:
- WOOF's own scoreboard (`woof scoreboard`, HRRR baseline, same-cycle pairing);
- SNOTEL hourly data from the NRCS AWDB service.

The sample rows are invented to show the layout. Nothing has been scored.

## Sizes

The sample `data/` folder is about 1.8 MB: 17 frames × 11 fields on the 174 × 120 grid, plus the two DEMs. A live
run rewrites only the `f_*.png` sprites and the JSON files. The DEMs, rivers and towns change only when the grid
does.

## Pages

- Sources live in `web/v2/src/`: `core.js` (the shared engine), plus `plain.html`, `almanac.html`, `survey.html`
  and `index.html`.
- `python3 scripts/build_v2.py` inlines `core.js` and writes the pages to `web/v2/`.
- `scripts/shoot_v2.py` renders phone and laptop screenshots and reports console errors and sideways overflow.


## v2.2: Nested 333 m + Trails + Source Cooperative + Cloudflare Edge APIs (7 Dec 2026)

Produced by `ops/woof_to_site_nested.py` and published unattended `2×/day` by `.github/workflows/live_forecast.yml` (backward-compatible with v2.1 1 km readers):

- **Public base URL (`data_base_url`):** `https://data.source.coop/geovibes/aeromancy/forecasts/santa-fe-woof` (`CORS: *`, HTTP `206` byte-range, `CF-Cache-Status: DYNAMIC` so `live/latest.json` updates immediately).
- **Atomic pointer (`live/latest.json`, schema `sf-woof-latest-v1`):** written **last** after every sprite, JSON, and Icechunk commit completes under immutable `live/runs/<cycle>Z/`. Exact live shape:
  ```json
  {
    "schema": "sf-woof-latest-v1",
    "cycle": "2026-12-07T12Z",
    "init_utc": "2026-12-07T12:00:00Z",
    "init_mst": "2026-12-07 05:00 MST",
    "physics_profile": "thompson-mp8-ysu-mm5-noah-rte-rrtmgp-v1",
    "woof_version": "1.2.2",
    "hours": 48,
    "status": "live",
    "base_url": "https://data.source.coop/geovibes/aeromancy/forecasts/santa-fe-woof/live/runs/2026-12-07T12Z",
    "d01_manifest": "runs/2026-12-07T12Z/manifest.json",
    "d02_manifest": "runs/2026-12-07T12Z/nest/manifest.json",
    "icechunk_url": "https://data.source.coop/geovibes/aeromancy/forecasts/santa-fe-woof/store.icechunk",
    "bundle_bytes": 2230000,
    "updated_utc": "2026-12-07T15:20:00Z"
  }
  ```
- **333 m nest (`nest/`):** sibling folder referenced by `manifest.nest` (`dx_km: 0.333`, `bbox: [-106.13, 35.49, -105.65, 35.94]`, `132 × 150` regular lat/lon lattice, `nest/manifest.json`, `nest/elev.png`, `nest/f_<field>.png`). Named points strictly inside `d02` read from the 333 m grid and carry `"grid": "d02_333m"` (otherwise `"d01_1km"`).
- **Santa Fe Trails (`trails.json` + `trails.geojson`, schema `sfwx.trails/v1`):** built from open-licensed USFS National Forest System Trails (Public Domain) + OpenStreetMap (ODbL 1.0) in `config/sf_trails.geojson` (`scripts/build_trails_catalog.py`), referenced from `manifest.trails` and `manifest.trails_geojson`. Each trail carries:
  - `id`, `name`, `area`, `activities` (`["mtb", "hike", "ski", "snowshoe"]`), `distance_mi`, `elev_span_ft`, `dominant_aspect`, `grid` (`d02_333m` or `d01_1km`), `trailhead` & `high_point` (`{lat, lon, elev_ft, model_ground_ft}`).
  - `summary`: `condition` (`dry` | `wet` | `freeze-thaw-mud` | `snow-packed` | `windy-ridge`), `condition_note`, `th_temp_range_f`, `hi_temp_range_f`, `max_wind_mph`, `max_gust_mph`, `precip_total_in`, `snow_new_in`, `snow_depth_hi_in`, `best_window_hours`.
  - `series`: hourly `th_t`, `hi_t`, `hi_wchill`, `hi_wspd`, `hi_gust`, `hi_precip_hr`, `hi_snow_acc`, `hi_snow_depth`, `hi_rh` (lapse-adjusted at `6.5 K/km` to exact real DEM trailhead and high-point elevations).
- **Expanded Search & Trail Index (`web/v2/data/places.json`, built by `scripts/build_places_index.py`):** 132 entries (`32 KB` raw / `6.4 KB` gzipped, 100% backwards-compatible with original 20 slugs): Santa Fe neighborhoods, metro ZIP codes (`87501`–`87508`), weather stations (`KSAF`, `SFWN5`), villages, landmarks, Sangre de Cristo / Jemez peaks, and all 27 curated trails (`trail_id`, `high_point_ft`, `distance_mi`, `activities`). Every entry carries DEM-verified `elev_ft`, `in_d02`, and `in_d01` flags.
- **Shared browser data, search & click-to-forecast client (`web/v2/live_client.js`):** zero-dependency helper (`import { loadLiveForecast, EDGE_DATA_ROOT, searchLocations } from "./live_client.js"` or `window.SFWoofLive`):
  - **Progressive 2-stage loading:** `loadLiveForecast({ rootUrl: EDGE_DATA_ROOT, progressive: true })` fetches Stage 1 JSON metadata in 2 parallel RTTs (`latest.json` → `manifest.json`, `nest/manifest.json`, `points.json`, `trails.json`, `places.json`), then warms primary field sprites & DEMs quietly in the background (`requestIdleCallback`, deduplicated cache).
  - **Interactive click-to-forecast (`live.forecastAt(lat, lon)` & `live.sampleAtSync(...)`):** extracts a complete lapse-adjusted 48-hour hourly forecast at any clicked point in `<1 ms` client-side (zero backend calls), automatically choosing `333 m d02` inside Santa Fe/Sangres and `1 km d01` outside, with DEM real-ground elevation, instant local `"Near <place>"` reverse-label, and nearest 3 trails with live condition badges.
  - **Unified search & GPS:** `live.search(q)` (0 ms local neighborhoods/ZIPs/coords/DMS/trails), `live.searchAsync(q)` (adds debounced `/api/geocode` fallback only when local hits `< 3`), `live.locate()` (GPS + local reverse-label + nearest trails + `nws_url`), and `savedLocations` (`localStorage` persistence).
- **Cloudflare Pages Edge Functions (`functions/api/`):**
  - `GET /api/data/*` (`functions/api/data/[[path]].js`): strictly allow-listed read-only Cloudflare Edge cache in front of Source Cooperative (`live/latest.json` cached `60 s` + SWR `5 min`; immutable `live/runs/<cycle>/*` cached `1 year` `immutable` at edge + browser so repeat loads take `0 ms`).
  - `GET /api/geocode?q=...` (`schema: "sfwx.geocode/v1"`): street-address & POI fallback bounded to Northern NM (`-107.05,35.25,-105.00,36.45`), backed by OSM Photon with 24 h edge caching and `in_d02`/`in_d01` sorting.
  - `GET /api/alerts` (`schema: "sfwx.alerts/v1"`): active NWS alerts for Santa Fe (`35.687, -105.860`), 5-min edge cache.
  - `GET /api/obs` (`schema: "sfwx.obs/v1"`): latest official NWS API surface obs for `KSAF`, `SFWN5`, `KLAM`, `KLVS`, `KAXX`, 10-min edge cache.
- **Optional HRRR baseline:** if same-cycle HRRR lags, `dt2` and `dsnow` move into `not_available` rather than blocking publication.
- **Historical & arbitrary-point archive (`icechunk_url`):** `store.icechunk/` (Icechunk v2 + Zarr v3, CF SI units, pre-Zstd mantissa bitrounding for browser-native `icechunk-js` + `zarrita` reads). Contains `forecasts/{d01,d02}`, stitched hourly `analysis/{d01,d02}` (deep-time `8736 × 8 × 8` shards for instant multi-year point history), and `static/{d01,d02}`. Note Noah LSM emits `SNOWNC`/`SNOWH`/`SNOW`/`SNOWC` (while `SNOWFALLAC` is RUC-LSM-only).
- **Verified `SFWN5` RAWS location:** `35.68686°N, -105.86031°W, 2,361.9 m` (NWS API / MADIS; supersedes stale IEM `2,600 m` coord).
