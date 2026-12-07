# Forecast map templates (Santa Fe 1 km)

Four treatments of the same forecast fields, drawn to the house cartography guidance:

- `/home/christopherren/figure_and_cartography_guidelines.md`
- `~/.agents/rules/figure-and-cartography.md`
- `~/.agents/skills/figure-and-cartography/SKILL.md`

The guidance in short:
- white canvas, Inter, no headline or source line;
- the blue water ramp for snow and viridis for levels, with 32 °F as one ink isoline;
- differences on the diverging ramp centred at 0;
- warm pale hillshade, a scale bar and north arrow, and computed label placement.

The point is to choose a treatment, not a costume.

Script: `/home/christopherren/santa_fe_woof/scripts/forecast_maps/make_maps.py`. It runs headless with the sw_rain
`.venv`, using `python -I`. Every value is computed from the source files at render time.

| Code | Treatment | Base | Field |
|---|---|---|---|
| A | Showpiece | warm pale hillshade (#b5b0a4 → #f2efe9, LightSource az 315°, alt 45°, ×2.5, 85 % strength) | continuous, 88 % opacity |
| B | Stepped | the same hillshade | round-number classes from the same ramps, 88 % opacity, unboxed chip key |
| C | Document | flat pale land #f2efe9, no hillshade | continuous, opaque |
| D | Isolines | the same hillshade | labelled isolines only |

Files are `{A,B,C,D}_{snow,temperature,wind,diff}.png` (2400 px wide) and `*_phone.png` (1080 px, 5 in). The overview
sheet is `overview.png`: rows A–D, columns snow, temperature and wind. Earlier rounds are in `previous/`.

## Captions

- **New snow, 24 h:** HRRR 3 km new snow (its own snowfall field) in the 24 h to 8 pm MST Sat 14 Nov 2026, from the
  18 UTC 13 Nov run.
  - This is the largest 24 h snow-water gain at SNOTEL 922/854/1254 this season; see
    `data/map_styles/event.json`.
  - It is drawn by bilinear interpolation from the 3 km grid, which adds no detail.
  - HRRR is the stand-in for WOOF snow: the WOOF pilot night was dry.
- **Temperature:** WOOF-ArWen 1 km 2 m temperature at 7 pm MST Sat 5 Dec 2026 (02 UTC 6 Dec). It is forecast hour 6
  of the Colab pilot run initialised 20 UTC 5 Dec from HRRR (`pilot/sf6h_sfc.npz`). 32 °F is the ink line.
- **Max wind, past hour:** WOOF 1 km `WSPD10MAX`, the strongest 10 m wind in the hour to 7 pm MST Sat 5 Dec, in mph.
  WOOF's output has no gust field, so this is not a gust.
- **WOOF minus HRRR:** WOOF 1 km 2 m temperature minus HRRR 3 km 2 m temperature at the same valid time.
  - Both come from the 20 UTC 5 Dec cycle: WOOF f006, and HRRR f006 `TMP:2 m` from
    `s3://noaa-hrrr-bdp-pds/hrrr.20261205/conus/hrrr.t20z.wrfsfcf06.grib2`.
  - The HRRR field was decoded with eccodes and bilinearly interpolated to WOOF's cell centres.
  - Much of the difference is terrain: WOOF's 1 km ground is higher on the peaks and lower in the valleys than HRRR's
    3 km ground. This is a model-to-model difference, not an error against observations.
  - It uses the guidance's blue-orange ramp, because it never sits beside a blue snow panel.

Contour lines (the 32 °F line and the D isolines) are traced on the field after light Gaussian smoothing (σ = 1 km),
and rings shorter than 6–8 km are dropped. This is display generalisation only; the fills keep every value.

Context:
- rivers: Natural Earth 10 m centre lines, thin blue;
- city limits: Census TIGER/Line 2024 places, thin grey strokes;
- peaks: OpenStreetMap, snapped to the DEM high point within 400 m. Deception and Lake Peak share one high point on
  the 100 m DEM;
- terrain: Terrarium tiles at 100 m (`data/map_styles/dem_100m.npz`).

Frame: the decided 1 km domain, 35.31–36.39 N and 107.00–105.07 W, in the domain's Lambert projection. WOOF's
176 × 122 grid and the HRRR subset both cover all of it, so the frame has no coverage edge.

Classes for B (Stepped):
- snow: 0.1 / 1 / 2 / 4 / 6 / 8 / 12 / 18 in;
- temperature: 5 °F classes from 5 to 45 °F;
- wind: 5 mph classes from 0 to 40 mph. The brief asked for 10 mph, but 10 mph classes left the map as two flat
  blobs;
- difference: 2 °F classes over ±6 °F. The data run past +6 °F, so the key's end arrow marks saturation.

The zero line of the difference is drawn only on the isoline map, where there is no fill to show the sign.

## QA (rounds actually done)

1. **Round 1: A_temperature and A_snow, document and phone.**
   - The key's tick labels overflowed the canvas, so the key band was tightened.
   - Española's label hid Chimayó's dot, so labels now avoid every other marker.
   - The 32 °F line was jagged, with many small rings.
   - The gap under the panel label was too large.
2. **Round 2: the full set (32 maps and the overview).**
   - Santa Fe Baldy's label was lost on D_temperature, so town and peak labels are now placed before contour labels.
   - Contour lines are traced on a σ = 1 km smoothed field, with small rings dropped.
   - The difference's zero line cluttered A/B/C, so it was removed there.
   - The 1 in and 2 in snow isolines were too pale.
   - "−" now uses the proper minus sign.
   - The 10 mph wind classes were crude.
   - The overview's row labels were oversized.
3. **Round 3: the full set re-rendered.**
   - Full-resolution crops of four keys (A temperature, B wind, D snow, B difference) and of the label-dense Sangre
     crest (D temperature, B snow phone) were inspected.
   - All 32 maps and the overview pass `figstyle.text_gate`: Inter resolved, no canvas overflow, no overlapping
     text. Widths are 2400 px for documents and 1080 px for phones. No labels were dropped (`qa_round3.json`).

Earlier renders are kept as `previous/*_r1.png` and `*_r2.png`.
