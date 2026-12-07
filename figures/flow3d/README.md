# 3D air flow in the WOOF tornado-case run (flow3d)

Everything here is drawn from one WOOF forecast: started from HRRR at 5 pm MDT, Sat 24 Oct 2026, physics B, 333 m
nest (`pilot/tornado/tor23/`, read only). All times are MDT (UTC − 6). The only thing that is not model output is the
surveyed tornado path (NWS: 7:00–7:08 pm, 35.6339 N 105.9786 W to 35.6552 N 105.9758 W). The model does not resolve
a tornado; it resolves the storm and its rotating updrafts.

## Files

All in `/home/christopherren/santa_fe_woof/figures/flow3d/`. Stills are 2400 px wide.

| File | What |
|---|---|
| `storm_hero.png`, `storm_hero_nws.png` | The storm at 7:00 pm: cloud water, 10 m/s updraft surface, flow lines, rain on the ground |
| `storm_anvil.png` | Same view with ice and snow added: the anvil covers the block (why the hero leaves it out) |
| `rotation.png`, `rotation_nws.png` | Close-up at 7:25 pm: low-level rotation, its track since 6:55 pm, flow through it |
| `grid_1km_vs_333m.png` | Same storm, same time, in the 1 km parent grid and the 333 m nest |
| `air_paths.mp4`, `air_paths_nws.mp4` | Animation 6:15–7:45 pm, 1920 × 1080, 24 s at 30 fps |
| `air_paths_web.mp4`, `air_paths_nws_web.mp4` | 1280 × 720 copies |
| `anim_still.png`, `anim_still_nws.png` | The 7:00 pm animation frame |
| `*_numbers.json`, `survey.json`, `anim_numbers.json` | Numbers behind each figure, computed at render time |
| `previous/`, `tests/` | Earlier rounds; camera, cloud and tool tests |

**Colour versions.** Reflectivity on the ground has a house version (blue water ramp, 10 dBZ classes from 20 dBZ) and
an NWS version (`_nws`, the NWS radar scale from `scripts/tornado/nws_reflectivity.py`, 1 dBZ bins from 20 dBZ). Flow
lines by height (viridis), the updraft surface (orange), rotation (violet) and cloud have no NWS convention and are
house only. `grid_1km_vs_333m.png` and `storm_anvil.png` are house only (the first colours no reflectivity; the
second is a companion to the hero).

## Scripts

In `/home/christopherren/santa_fe_woof/scripts/flow3d/`; run with `/home/christopherren/santa_fe_woof/.venv_flow3d/bin/python -I`.

| Script | Role |
|---|---|
| `flow_data.py` | Reads a wrfout frame onto regular heights (1.5–15.9 km above sea level, every 150 m) |
| `march.py` | Numba ray-marcher: cloud volume, shaded surfaces, 3D lines, ground drape, cloud shadow |
| `scene.py` | Terrain block and camera from `make_obliques` (imported, not edited), calls into the marcher |
| `traj.py` | RK4 air paths and streamlines; storm motion by cross-correlation |
| `figkit.py` | Band, keys, labels, saving with the text gate |
| `storm_still.py` | `--round N [--time 19:00] [--nws] [--anvil]` |
| `rotation.py` | `--round N [--time 19:25] [--nws]` |
| `compare_1km.py` | `--round N` |
| `anim.py` | `prep`, `still K`, `render A B`, `encode` |
| `survey.py` | Per-frame table of the run (`survey.json`) |
| `test_views.py`, `test_pyvista.py` | Look tests and the PyVista test |

## Tool choice

- **PyVista / VTK 9.7 (pip):** tested, does not render here. No X server, and the machine has neither EGL nor OSMesa
  libraries (`test_pyvista.py` aborts with "Failed to load EGL", "libOSMesa not found"). Getting OSMesa without sudo
  means a conda stack; not pursued.
- **Chosen: own numpy/numba ray-marcher on the existing oblique renderer.** It uses the same camera and the terrain's
  per-pixel depth, so the air sits exactly in the house terrain block (hillshade, roads, scale bar, labels) and
  terrain and air hide each other correctly. A 2400 px still at 2× supersampling takes 7–20 s for the air on 8
  threads; one video frame about 6.4 s on 2 threads.
- **Mitsuba and Blender:** not tried. The ray-marcher gave a usable lit cloud within the first hour.

## What each visual shows (numbers from the JSON files)

**Storm hero, 7:00 pm.** Camera in the south-east looking north-west (azimuth 320°, 22° down). No vertical
exaggeration. Two bodies of air rising at 10 m/s or more:

- **"Updraft":** the larger one, 36.6 km³, between 4.35 and 10.35 km above sea level, peak 16.0 m/s. Its centre is
  1.0 km west and 3.0 km south of the tornado start. It is high above the ground, so in a perspective view it appears
  to stand over ground further away (toward Tesuque). The orange outline on the ground is its footprint, straight
  below. This is the updraft of the mid-level mesocyclone in `docs/TORNADO_20261024_WOOF.md` (2–5 km updraft helicity
  390 m²/s² at 7:00 pm, 6.0 km SSW of the start in my survey).
- **"Rotating updraft":** the smaller one near Eldorado, 9.8 km³, 2.7–5.1 km above sea level, peak 17.6 m/s (the
  strongest in the block), 0.4 km east and 12.7 km south of the tornado start. It has the strongest low-level
  rotation in the block at 7:00 pm (vertical vorticity 0.027 s⁻¹ between 0.3 and 2 km above ground). The label goes
  to whichever updraft has the stronger low-level rotation within 3 km.
- **Both are drawn** because both matter: the first is closest to the path at tornado time; the second is the one
  that rotates near the ground and reaches the path area 25 minutes later (rotation figure).
- **Flow lines:** 30 streamlines of the 7:00 pm wind relative to the moving cells (cell motion 3.1 m/s east,
  14.8 m/s north = 54.5 km/h toward 012°), through seeds spread inside air rising at 8 m/s or more between 3 and
  6.5 km. They are streamlines of one instant, not paths of air parcels. Low-level air comes in from the east and
  south-east, rises, and leaves north-east aloft.
- **Rain on the ground:** lowest-model-level reflectivity (8 m above ground), at most 53.5 dBZ at 7:00 pm. The
  61 dBZ in the quick look is the column maximum.

**Rotation close-up, 7:25 pm.** A 26 × 30 km cut of the block. Violet: the surface where vertical vorticity is
0.01 s⁻¹, below 6 km above sea level (no smoothing). Pale orange: the 10 m/s updraft, see-through. Lines: 16
streamlines relative to the rotation's own motion, seeded inside it.

- **How the centre is defined:** take the largest vertical vorticity between 0.3 and 2.0 km above ground in each
  column; a patch is 30 or more connected columns above 0.012 s⁻¹; the centre is the patch's mean position. The
  patch is followed from frame to frame (nearest patch within 6 km).
- **Track** (east, north of the tornado start; peak vorticity; strongest updraft above):

| Time | East km | North km | Vorticity s⁻¹ | Updraft m/s |
|---|---|---|---|---|
| 6:55 | −2.6 | −13.6 | 0.030 | 15.7 |
| 7:00 | 0.1 | −12.4 | 0.027 | 17.6 |
| 7:05 | 1.2 | −12.2 | 0.020 | 17.1 |
| 7:10 | 1.9 | −9.6 | 0.022 | 18.4 |
| 7:15 | 2.0 | −7.4 | 0.023 | 15.6 |
| 7:20 | 2.6 | −3.8 | 0.023 | 14.9 |
| 7:25 | 2.6 | −0.7 | 0.020 | 12.7 |
| 7:30 | 3.1 | 0.9 | 0.019 | 12.8 |

- It moves north at about 30 km/h (radar put the real storm at about 33 km/h NNE) and is closest to the tornado
  start at 7:25 pm, 2.7 km away to the east: about 20 minutes after the observed tornado.
- **This is not the same feature as the verification's "main mesocyclone".** `docs/TORNADO_20261024_WOOF.md` follows
  the 2–5 km updraft-helicity maximum, which belongs to the larger, higher updraft; that one crosses the path
  start's latitude at 7:07 pm, 1.8 km west. Mine is the 0.3–2 km vorticity patch under the second, lower updraft
  that trails it by about 10 km. Both statements hold; they describe two rotating updrafts of the same storm. From
  7:10 pm the block's largest 2–5 km helicity also sits on the second updraft (408 m²/s², 9.3 km SSE).

**1 km against 333 m, 7:00 pm.** Same camera, same surfaces. Air rising at 10 m/s or more: 4.9 km³ on the 1 km grid
(peak 11.1 m/s inside the block) against 46.6 km³ on the 333 m grid (peak 17.6 m/s). The 1 km cloud is smoother and
has no separate low updraft near Eldorado.

**Animation, 6:15–7:45 pm.** One video second is 3 min 45 s of model time.

- **Particles:** 85,000 released (500 every 30 s) at random points 50–1500 m above ground over the whole grid, and
  carried by the model wind. 2,022 (2.4%) rise 3 km or more above their release height; a fixed random 450 of
  those are drawn, each with the last 4 minutes of its path, coloured by height. Air that never rises is not drawn.
  On average 189 are on screen. The highest reaches 11.5 km.
- **Timeline:** the black bar is the observed tornado, 7:00–7:08 pm; the path mark thickens during it.

## Method notes and caveats

- **Cloud is liquid cloud water only (QCLOUD).** Ice plus snow form an anvil between about 8.7 and 11.5 km that
  covers 98% of the block at 7:00 pm and hides everything (`storm_anvil.png`). This departs from the brief's
  QCLOUD + QICE + QSNOW.
- **Cloud opacity is capped** (93% in the hero and video, 50% in the rotation figure), and flow lines inside cloud
  are shown at no less than 75% strength, so the inside of the storm stays readable. A real cloud would hide them.
- **Lighting is illustrative.** The sun is the hillshade's (north-west, 42° up); the real sun had set. Cloud shading
  is single-direction attenuation, not full scattering.
- **Heights:** fields are interpolated linearly in height from model levels to a 150 m grid. Vertical velocity on
  this grid peaks slightly lower than on native levels. Winds are grid-relative (the grid is within 0.2° of north).
- **Time interpolation (video and particle paths).** Output is every 5 minutes and cells move 4.5 km in that time.
  - Particle wind: the two bracketing frames are each shifted with the mean cell motion to the wanted time, then
    blended (advection correction). A blended updraft is weaker than either frame (peak about 10–20% lower
    half-way), so particle ascent between frames is somewhat underestimated.
  - Cloud and rain in the video: same idea, with a local motion field matched tile by tile on the updrafts.
  - Updraft surface in the video: not blended. Blending cut the 10 m/s volume by about 40% half-way and made the
    surface pulse. Each frame's own surface is carried along and one fades into the next. Half-way between
    frames two half-strength surfaces can show.
- **Cell motion** (54.5 km/h toward 012°) is the median displacement of column-maximum reflectivity, 6:00–8:00 pm.
  Single cells move faster than the storm as a whole; the rotation patch moves at about 30 km/h.
- **Streamlines** in the stills are for a frozen instant in a moving frame; they loop where the flow rotates.
- **Selected moments:** 7:00 pm is the tornado start; 7:25 pm is when the low-level rotation is closest to the path.
- **OSM fix:** areas tagged `building=no` are left out of the ground drape (same fix as `make_anim.anim_fabric`).
- **Scale bars** are checked on the ellipsoid (10.0 and 5.0 km). Perspective shortens distances further back.

## Timings (8 threads unless noted)

- Terrain block, 2400 px at 2×: 11 s. Air: 7 s (hero), 20 s (anvil), 28 s whole rotation figure.
- Video: 720 frames, both colour versions from one march, 6.4 s per frame on 2 threads; 4 processes, about 20 min.
  Particle paths: under 2 min. Encoding: about 1 min.
- Disk: frames 1.4 GB in `data/flow3d/frames_house` and `frames_nws` (kept; safe to delete), venv 1.3 GB.

## QA (rounds actually done)

- **Hero:** 5 rounds (`previous/storm_hero_r1…r4.png`). Round 1: band text collisions, ruler label off canvas, too
  many lines. Round 2: cloud too pale; view from the south-west made the updraft seem north of the city. Round 3: new
  camera, ground footprints, second updraft labelled; label hit a place name. Round 4: 30 spread seeds, text gate
  passes. Round 5: building=no fix, NWS version.
- **Animation:** 3 still rounds and 2 frame renders. Found and fixed: keys over the block; a seam along the south
  edge from the time interpolation; streaks cut off at the top; the pulsing updraft surface. Frames checked at 6:23,
  6:41, 6:45, 7:00, 7:03, 7:10, 7:13 and 7:26 pm. I inspected frames, not the moving video.
- **Rotation:** 2 rounds (overlapping track labels thinned; track no longer runs past the shown time).
- **Anvil and 1 km comparison:** one round each, text gate passes, viewed at full size.
- Known leftovers: in `rotation.png` the "7:00" label sits close to the 7:05 dot; in the hero the rain is mostly
  under cloud, so the rain key describes little of the picture.

## Not done

- No vortex lines. No HRRR mountain-wave contrast. No second run (`tor21`).
- No Mitsuba or Blender test.
- Streamline version of the 1 km comparison.

## Small multiples (redesign after review: "3D is too noisy")

One quantity per panel; every panel has the same camera, time and terrain block, and in the video they move together.

| File | What |
|---|---|
| `storm_panels.png` | 7:00 pm still, 2400 × 1350, rain in NWS radar colours |
| `storm_panels_house.png` | Same with the house blue rain ramp |
| `storm_panels.mp4`, `storm_panels_web.mp4` | 6:15–7:45 pm, 30 fps, 24 s, 1920 × 1080 and 1280 × 720, NWS rain |
| `storm_panels_house.mp4`, `storm_panels_house_web.mp4` | House rain ramp |
| `storm_panels_numbers.json` | Text-gate result, scale bar check, the rotation track |

Script: `scripts/flow3d/panels.py` (`still 360 --round N`, `render A B`, `encode`). The single-view versions are
unchanged in this folder and copied to `previous/single_view/`.

- **Cloud and rain:** liquid cloud water (opacity capped at 80% so the rain shows through) and lowest-level
  reflectivity on the ground. Only this panel differs between the NWS and house versions.
- **Rising air:** every second one of the animation's 450 drawn particles (225), with 4-minute tails coloured by
  height, the 10 m/s updraft surface at 55% opacity and its footprint on the ground. No cloud.
- **Rotation near the ground:** the surface where vertical vorticity is 0.01 s⁻¹ below 6 km above sea level, over
  the whole block (lightened house violet). The dotted line is the low-level rotation centre every 5 minutes from
  6:55 to 7:30 pm (definition above); it is drawn whole at all times, and a larger dot marks where the centre is
  at the frame's time. The small patches elsewhere, including over the mountains, are other places that reach the
  same vorticity; they are not the tracked rotation and I have not looked into what causes them.
- **Where:** the plain block with the city, places, the surveyed tornado path, a 10 km bar. The tornado path and a
  dot for Santa Fe are in every panel; the path thickens while the tornado was on the ground.
- **Same honesty notes as above:** model output except the surveyed path; the tornado itself is not resolved;
  heights are true to scale; lighting is illustrative; cloud is liquid water only; the updraft and rotation
  surfaces between 5-minute frames are each frame's own surface carried along and cross-faded.
- **QA:** still 3 rounds (key text off the panel, tornado label on the scale bar, timeline label under the marker);
  video frames checked at 7:00 and 7:25 pm before the full render, and a sample after it.
