# 3D cross-section explainer templates (How it works)

Templates for explaining how WOOF forecasts Santa Fe, drawn from real model data. Nothing here has been checked
against observations. All times are MST (UTC − 7).

- Script: `/home/christopherren/santa_fe_woof/scripts/explainers/xsec_fable.py`
- Data fetch: `/home/christopherren/santa_fe_woof/scripts/explainers/xsec_fable_fetch.py`
- Numbers behind every figure: `/home/christopherren/santa_fe_woof/figures/explainers/xsec_fable/xsec_numbers.json`
- Earlier rounds: `/home/christopherren/santa_fe_woof/figures/explainers/xsec_fable/previous/`

```
/home/christopherren/sw_rain_2026/.venv_grib/bin/python -I scripts/explainers/xsec_fable_fetch.py 14 8 4
/home/christopherren/sw_rain_2026/.venv_grib/bin/python -I scripts/explainers/xsec_fable_fetch.py sfc 14 8 4
/home/christopherren/sw_rain_2026/.venv/bin/python -I scripts/explainers/xsec_fable.py --round 3 --strict
```

## Files

All in `/home/christopherren/santa_fe_woof/figures/explainers/xsec_fable/`, 2400 px wide.

| File | Template | Data |
|---|---|---|
| `t1_curtain.png`, `t1_curtain_nws.png` | T1: terrain block with one wall, Plaza to Lake Peak | HRRR 3 km, 7 am Sun 6 Dec |
| `t1_curtain_9pm.png`, `t1_curtain_9pm_nws.png` | T1 again at a frame with cloud on the crest | HRRR 3 km, 9 pm Sat 5 Dec |
| `t2_cutaway.png` | T2: block cut along a west–east line, the face shows the model levels | WOOF 333 m levels (rebuilt, see below) |
| `t2_cutaway_hrrr.png` | T2 with the other source | HRRR 3 km native levels |
| `t3_fence.png`, `t3_fence_nws.png` | T3: two crossing walls through the Plaza | HRRR 3 km, 7 am Sun 6 Dec |
| `t4_column.png`, `t4_column_nws.png` | T4: one column at the Plaza, 50 levels and 4 soil layers | WOOF 333 m levels; temperature see below |
| `t5_nest.png` | T5: exploded stack, HRRR 3 km, WOOF 1 km, WOOF 333 m | each model's own terrain |
| `t6_updraft_hrrr.png` | Storm-curtain template: vertical velocity, cloud and precipitation outlines | HRRR 3 km, 9 pm Sat 5 Dec |

**Colour versions.** Every temperature figure has a house version (viridis) and an NWS version (`_nws`, the NDFD 5 °F
classes from `web/v2/nws_colors.json`, stepped key). T2 (level lines), T5 (terrain only) and T6 (vertical velocity)
have no NWS convention, so they are house only. In `t4_column_nws.png` everything colder than −30 °F takes the coldest
NWS class; the key's arrow marks that.

## Rendering approach

Approach (a): the existing oblique camera plus a small numpy wall rasteriser. No new environment was made.

- The terrain block is `make_obliques.render()` (imported unchanged), with the same hillshade, city fabric, roads,
  place labels, scale bar and north arrow as `figures/nest_stills/oblique/`.
- A wall is first drawn flat with matplotlib, in distance along the line against height. It is then ray-cast: each
  screen column meets the vertical plane at one distance along the line, and each pixel row gives the height. Pixels
  are depth-tested against the terrain depth buffer, so terrain in front hides the wall and the wall hides terrain
  behind it. Two walls are blended far-first per screen column.
- Height marks are placed in screen space at the wall's own edge. Wall tops are 6 km above sea level in T1 and T3.

## What each template shows

**T1 curtain.** The line runs through the Plaza and Lake Peak (bearing 51°, 58 km inside the 333 m block). The Ski
Santa Fe base is 1.6 km off the line. Fill is air temperature; thin lines are potential temperature every 2 K; arrows
are the wind along the wall, one per model column and at most one per 500 m of height, drawn at model levels. Arrow
length is 0.16 km per m/s. Vertical motion is included, so arrows tilt with the same ×2 exaggeration as the terrain.
At 7 am the lowest air drains downslope toward the west under westerly flow aloft. There is no cloud on the line at
7 am; the 9 pm version has cloud over the crest, drawn as translucent white with a white outline (cloud water plus
ice above 0.001 g/kg).

**T2 cut-away.** The block is cut west–east through Lake Peak and the part behind is removed; the cut face rises to
the model top. This differs from the brief's "front slab removed": with the camera in the south, a face at the front
would hide the whole block, so the face stands at the back. Every level is drawn, every 10th heavy. Heights are ×1.5.

**T3 fence.** West–east and south–north walls through the Plaza, same contents as T1.

**T4 column.** Left: the whole column on a linear height scale. Right: its lowest 1 km magnified, and the four soil
layers (10, 30, 60 and 100 cm thick) on their own scale. The small block shows where the column stands. Labels come
from the namelist: radiation every 12 min (`radt`), Thompson microphysics (`mp_physics = 8`), YSU boundary layer
(`bl_pbl_physics = 1`), MM5 surface layer (`sf_sfclay_physics = 91`), Noah land surface with 4 layers, time step 5 s
and 5/3 s. The lowest level is 8.1 m above ground at the Plaza in the saved output (the brief said about 8.9 m).

**T5 nest.** Three blocks at one scale and one camera, each lifted above its footprint on the block below. Each block
is the model's own terrain as flat-topped cells; cell edges are drawn on the 3 km and 1 km blocks. The HRRR block is
the 1 km domain plus 4 km; its cells look turned by about 5° because HRRR's projection has a different central
meridian. Arrows mark the one-way feed: HRRR to the 1 km edges every hour, 1 km to the 333 m edges every 5 s step.

**T6 updraft curtain.** A flat curtain, diverging ramp centred at 0 (blue sinking, orange rising), limits from the
99.5th percentile and symmetric. Solid outline is cloud, dashed is rain, snow or graupel above 0.1 g/kg. The HRRR
example shows the mountain wave over the crest. Vertical exaggeration is chosen to fill the frame and is printed.

## Data

- **HRRR native levels:** `noaa-hrrr-bdp-pds`, `hrrr.20261206/conus/hrrr.t00z.wrfnatf{04,08,14}.grib2` (9 pm, 1 am,
  7 am MST). Byte ranges from the `.idx` for PRES, HGT, TMP, SPFH, UGRD, VGRD, VVEL, CLMR, CIMIXR, RWMR, SNMR, GRLE
  on all 50 hybrid levels, plus surface HGT, surface PRES and 2 m TMP. Each message is decoded in memory and cropped
  to the 1 km domain plus 3 cells (62 × 60 columns); the CONUS messages are not kept. About 0.5 GB was transferred
  per hour; `data/raw/hrrr_nat_fable/` holds 6 MB. The 1 am frame is fetched but not used in a figure.
- **Derived HRRR fields:** vertical velocity from omega, w = −ω / (ρ g). Winds are turned from HRRR's grid into the
  figure's projection before the along-wall component is taken.
- **WOOF:** `pilot/overnight/t1-bref/` static, surface and lowest-5-level files, and the eta levels in
  `sf_t1-bref.toml`.

## Honesty notes

- **Each wall stands on its model's own ground.** The grey fill and ink line are the model terrain; the thin white
  line is the 30 m DEM along the same line. On the T1 line HRRR's ground is between 298 m below and 231 m above the
  DEM, so near Lake Peak the real mountains hide the foot of the wall.
- **Interpolation:** bilinear between model columns along the line, on each model level. Nothing is interpolated in
  the vertical; fills and contours are drawn on the model's own level heights.
- **WOOF levels are rebuilt, not read.** The overnight run saved only its lowest 5 levels. For T2 and T4 the level
  pressures come from the namelist eta levels through WRF's hybrid coordinate (`hybrid_opt = 2`, `etac = 0.2`) with
  WOOF's own surface pressure, and heights from the hypsometric equation on WOOF's own terrain. Against the 5 saved
  levels the rebuilt heights are within 0.44 m (saved 8.1, 25.7, 46.5, 70.9, 99.7 m; rebuilt 8.0, 25.6, 46.3, 70.7,
  99.4 m) and pressures within 75 Pa.
- **T4 temperature is mixed.** The lowest 5 levels are WOOF's own; the 44 above are HRRR's column interpolated in
  log pressure to WOOF's level pressures. The top two soil layers are WOOF's; the lower two were not saved and are
  hatched.
- **T2 lines:** the WOOF version draws the 50 level surfaces (layer edges). The HRRR version draws the 50 native
  level heights and stops at 20.5 km; HRRR's upper 10 levels are above that.
- **Selected frames:** 7 am is the coldest frame used in the other stills. 9 pm was chosen for T1 and T6 because it
  has cloud and a strong wave on this line.

## Swapping in WOOF data

`load_woof_wrfout(path, tindex=0, tz="MDT")` returns the same `Volume` as `load_hrrr_native()`: heights from
(PH + PHB) / 9.81 destaggered, θ = T + 300, temperature from θ and P + PB, U/V/W destaggered, U/V also rotated to
earth with COSALPHA/SINALPHA, cloud = QCLOUD + QICE, precipitation = QRAIN + QSNOW + QGRAUP.

- T1, T3: pass the volume in place of `hr` in `t1(vol, ...)` and `t3(vol, ...)`.
- T2: build `Section(vol, p0, p1)` (the `source="hrrr"` path); a wrfout has the true level surfaces, so the rebuild
  is not needed.
- T4: replace `WoofLevels` with a one-point `Section` of the volume.
- Storm curtain: `xsec_fable.py --woof <wrfout file> --tz MDT` finds the strongest updraft below 10 km within 30 km of
  the Plaza and draws a 40 km west–east curtain through it to 14 km.

**Not tested on real WOOF 3D output.** `pilot/tornado/status_tor21.json` still said "running" when this was finished,
so there is no tornado curtain. The loader and the `--woof` path were run only on a small synthetic wrfout written to
a scratch folder (uniform 10 m/s wind and a 6 m/s updraft, both recovered).

## QA (rounds actually done)

Each round: every PNG opened at full size, then fixes.

- **Round 1:** key collided with the sub-lines in every temperature figure; the north label ran off the canvas; white
  wind arrows were lost on yellow; T2's face at the front hid the whole block; T5's lifted blocks had opaque white
  backgrounds; T6 was a thin strip and a label was clipped.
- **Round 2:** key moved to its own row; ink arrows with a white edge; T2 face moved to the back; T4 gained the
  terrain block; T5 arrows moved to the near edges; found a T5 label off the right edge and a crowded HRRR label.
- **Round 3:** T5 labels fixed; all 12 figures rerun with `--strict` (text gate passes: Inter, no overflow, no
  overlaps). Full-resolution crops checked for T1 (arrows, Lake Peak), T2 (level labels) and T5 (cells, scale bar).
- The two 9 pm T1 figures were added in round 2, so they have had two rounds, not three.

## Not done

- No tornado storm curtain (files not ready).
- No PyVista variant; approach (a) was chosen and kept.
- T1 and T3 walls carry HRRR 3 km air over the 333 m block, about 15 to 19 columns across. They will sharpen when a
  WOOF volume is passed in.
