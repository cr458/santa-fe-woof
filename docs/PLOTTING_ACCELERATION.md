# Plotting Acceleration Report — `sfplot`

**Date:** Mon 7 Dec 2026, 12:12 am MST  
**Scope:** Quantitative audit of Claude session `5e487f96-4338-47a8-b64c-09be8273faa5` (31 subagent transcripts = 552.6 MB + main session = 170.5 MB) and all 96 Python scripts under `scripts/`, followed by implementation, visual-parity verification, and speed benchmarking of [`scripts/sfplot/`](file:///home/christopherren/santa_fe_woof/scripts/sfplot/__init__.py).

## Executive Summary

- **Plotting dominated the session:** 20 of 31 subagents were visual (17 data-plotting + 3 web-template), consuming **549.6 of 552.6 MB (99.5%)** of subagent transcript bytes and **731.9 of 738.5 min (99.1%)** of active subagent wall time (`652.2 min` = `10.87 hr` active for the 17 data-plotting subagents after stripping `361.4 min` of idle gaps between resumed coordinator assignments; `1,013.6 min` gross elapsed).
- **LLM thinking and visual inspection beat Python CPU:** Inside the `652.2 min` of active data-plotting time, **LLM turns consumed `375.5 min` (57.6%)** vs **`144.7 min` (22.2%)** in plotting/crop/ffmpeg/web/poll `Bash` execution (`132.3 min` in `plot_render` itself). Serial single-image `Read` calls were the biggest unforced tax: **365 of 401 image-read batches (91.0%) read only one PNG at a time** (441 total image `Read`s, 170 tight crops), consuming **`97.7 min` (15.0%)** of active LLM time plus **`~21.6 min`** more across 121 image `Read`s in the coordinator session.
- **Measured `sfplot` speedups at exact visual parity (fresh subprocess wall time):**
  - Dual desktop `hero` (`_nws.png` + `.png`, 2400 × 2195 px): **`15.31 s → 3.22 s` (4.75× faster)**; **`3.81 s` (4.02×)** including two 6-tile 1:1 QA contact sheets; **`1.47 s` (10.41×)** at `DRAFT` 90 DPI (1080 px).
  - Dual desktop + phone `hero` (4 PNGs matching CLI): **`19.85 s → 4.27 s` (4.65× faster)**.
  - 4-panel overnight difference map `b_diff` (2400 × 960 px): **`15.06 s → 1.41 s` (10.68× faster)**.
  - Station MAE dot-CI chart `h_product_8m` (2400 × 1183 px): **`3.09 s → 0.93 s` (3.32× faster)**.
  - Static basemap load (`d01` & `d02` precomputed warm pale hillshade RGBA + `uint16` shade + places/city/stations/rivers, **29.79 MB total**): **`2.41 s → 5.95 ms`** full RAM (**`2.07 ms`** mmap) — **~400× faster**.
  - **Pixel parity vs original figures:** **`0.005–0.006 / 255`** mean absolute RGB diff (`100.00%` of pixels within `≤ 2` RGB, exact 0 px width/height difference) on `hero_nws.png`, `hero.png`, and `b_diff.png`.
- **Projected end-to-end session impact:** **`−190 to −274 min` (`29–42%`, 1.41–1.72×)** on a mixed 2D+3D session equivalent to the 652.2 min archive, and **`70–85%` fewer tool turns** (`16–23 → 3–6` turns) on standard 2D maps and charts.

---

## 1. Quantitative Transcript Profile

Source: line-by-line streaming audit of all 31 subagent JSONL files in `/home/christopherren/.claude/projects/-home-christopherren/5e487f96-4338-47a8-b64c-09be8273faa5/subagents/` plus the coordinator transcript `5e487f96-4338-47a8-b64c-09be8273faa5.jsonl` (`170.5 MB`). All wall times below separate **idle wait between resumed coordinator assignments** (e.g. `2.4 hr`, `1.6 hr`, `1.0 hr` pauses between `SubagentHandback` and subsequent `SendMessage` review follow-ups) from **active wall time**.

### 1.1 Subagent Cohort Summary (31 subagents)

| Cohort | Subagents | Transcript size | Gross span | Idle between tasks | **Active wall** | Total tool calls | Image `Read`s (crops) |
|---|---:|---:|---:|---:|---:|---:|---:|
| Data plotting (`matplotlib` / `pyvista` / `PIL`) | 17 | 506.4 MB | 1,013.6 min | 361.4 min | **652.2 min** | 1,875 | 441 (170) |
| Web-template visual (`Playwright` / HTML) | 3 | 43.2 MB | 79.7 min | 0.0 min | **79.7 min** | 218 | 56 (8) |
| **Subtotal — all visual** | **20** | **549.6 MB** | **1,093.3 min** | **361.4 min** | **731.9 min** | **2,093** | **497 (178)** |
| Non-plotting (status, docs, pricing) | 11 | 3.0 MB | 6.6 min | 0.0 min | **6.6 min** | 30 | 0 (0) |
| **Total (all 31 subagents)** | **31** | **552.6 MB** | **1,099.8 min** | **361.4 min** | **738.5 min** | **2,123** | **497 (178)** |

**Tool mix inside the 17 data-plotting subagents (1,875 calls):** `Bash` **1,264** (`543` plot renders, `596` other/data/inline patches, `72` PIL crop/QA scripts, `22` sleep/poll checks, `20` `ffmpeg`, `11` web screenshots), `Read` **467** (`441` images — of which `170` were crop/zoom/tmp files — and `26` text/code files), `Write` **84** (`62` `.py` files), `Edit` **23** (`20` `.py` files), `SubagentHandback` **18**, `Agent` **6**, `WebSearch` **5**, `TaskStop` **4**, other **4**.

> **Hidden edit pattern:** Only 20 `.py` edits used the `Edit` tool, because subagents patched `.py` scripts **280 times via inline Python inside `Bash`** (`.write_text()` / `.replace()`), bundling edits directly into re-render commands.

**Coordinator (main session) plotting load (`170.5 MB`):** `121` image `Read`s (`20` crops), `69` `SendUserFile` deliveries, `31` `Agent` spawns, and **`15` `SendMessage` follow-ups explicitly mentioning NWS** to retroactively add `_nws` versions. Coordinator visual inspection consumed **`21.6 min`** (`817 s` post-image critique + `481 s` preparing image reads).

### 1.2 Active Wall-Time Attribution (17 Data-Plotting Subagents = 652.2 min)

| Category | Active minutes | Share | Notes |
|---|---:|---:|---|
| **Bash — plot renders** (`543` calls) | 132.3 min | 20.3% | Python script runtime (includes repeated DEM/hillshade recompute + PyVista frames) |
| **LLM — other** (planning, inline patches, data inspection, handback) | 123.5 min | 18.9% | Includes composing the 280 inline `.py` patches inside `Bash` |
| **LLM — image inspection & critique** (`401` batches) | 89.2 min | 13.7% | **365 single-image serial batches** vs only 36 parallel multi-image batches |
| **LLM — preparing render commands** | 70.2 min | 10.8% | Multi-round reruns (median max round 3–5; up to round 7) |
| **LLM — writing `.py` scripts** (`62` `Write`s) | 68.0 min | 10.4% | Writing standalone 200–1,300 LOC scripts |
| **Bash — other** (`596` calls) | 64.7 min | 9.9% | Data extraction, downloads, file checks, RunPod queries |
| **System overhead + non-Bash tool exec** | 38.8 min | 5.9% | Transcript/API framing (`36.4 min`), non-Bash tool I/O (`2.3 min`) |
| **Background render waits** | 28.5 min | 4.4% | Detached animation/3D frame jobs (`SYSTEM NOTIFICATION`) |
| **LLM — fixing `text_gate` failures** | 9.6 min | 1.5% | 48 deduplicated gate events (46 hard overlap/overflow crashes) |
| **LLM — calling image `Read`s + writing crop scripts** | 8.6 min | 1.3% | `5.5 min` calling `Read` + `3.1 min` writing ad-hoc PIL crop commands |
| **Bash — PIL crops, sleep polling, web shots, `ffmpeg`** | 12.3 min | 1.9% | `5.3 min` crop/QA + `4.0 min` sleep poll + `2.4 min` web shot + `0.6 min` `ffmpeg` |
| **LLM — `.py` `Edit`s & other Bash error fixes** | 6.4 min | 1.0% | `3.9 min` `Edit` + `2.5 min` non-gate traceback fixes |
| **Total active (17 data-plotting subagents)** | **652.2 min** | **100.0%** | **Sum of LLM buckets = 375.5 min (57.6%)** |

### 1.3 Top Data-Plotting Subagents (by Active Wall Time)

| Subagent ID | Active | Idle | Img `Read`s (crops) | Plot `Bash` | Max `--round` | Description |
|---|---:|---:|---:|---:|---:|---|
| `…70b2cdca` | 130.9 min | 167.3 min | 58 (26) | 85 | 7 | Animation, website page, lidar still |
| `…511b7aed` | 81.6 min | 61.7 min | 32 (6) | 63 | 5 | Fable: 3D flow visualization |
| `…fcbdda60` | 77.1 min | 124.3 min | 48 (29) | 56 | — | HRRR check of Santa Fe tornado |
| `…7afa2df5` | 56.4 min | 3.3 min | 58 (20) | 40 | 3 | Santa Fe 333 m nest stills |
| `…5079236f` | 52.1 min | 3.0 min | 43 (19) | 51 | — | Domain relief map with city boundaries |
| `…4dfe0bd8` | 34.5 min | 0.0 min | 24 (6) | 35 | 5 | 3D cross-section explainer templates |
| `…57c900de` | 33.5 min | 0.0 min | 22 (6) | 35 | 5 | Snowpack visuals and checks |
| `…bd8263e1` | 29.3 min | 1.8 min | 39 (26) | 32 | 4 | Wind animation and wind stills |
| `…389cae1f` | 26.5 min | 0.0 min | 20 (3) | 23 | 4 | Overnight physics tests analysis |
| `…99c885fb` | 25.8 min | 0.0 min | 27 (9) | 39 | 5 | Ladder, physics dial, decoupling explainers |
| `…9e6a2a8c` | 25.5 min | 0.0 min | 18 (8) | 27 | 3 | Before/after post-processing stills |
| `…d1f3a928` | 23.2 min | 0.0 min | 19 (4) | 19 | 1 | Fable: 3D cross-section templates |
| `…5bf4f6bc` | 17.0 min | 0.0 min | 15 (2) | 9 | 1 | Forecast maps per cartography guidance |
| `…d823ee9a` | 15.6 min | 0.0 min | 6 (2) | 7 | — | Stage A: NBM vs HRRR local adjustment |
| `…07a99d30` | 12.1 min | 0.0 min | 2 (0) | 6 | — | Forecast-map colour scheme templates |
| `…155c111b` | 7.8 min | 0.0 min | 6 (3) | 10 | 3 | Stage A2: pooled terrain correction, LOSO |
| `…fc25665e` | 3.2 min | 0.0 min | 4 (1) | 6 | — | CPU WRF vs GPU WOOF diagram |

*(Excluding the 3 PyVista 3D-heavy subagents `…511b7aed`, `…4dfe0bd8`, and `…d1f3a928`, the remaining 14 plotting subagents account for `512.9 min` active and `366` image `Read`s.)*

### 1.4 Boilerplate Duplication Across the 96 `.py` Files in `scripts/`

- **Repository size:** `96` `.py` files = **`28,854 LOC` (`1,427.2 KB`)**; `40` matplotlib/pyvista/PIL plotting scripts = **`20,570 LOC` (`1,013.2 KB`)**.
- **Directly duplicated top-level helper defs & style headers:** **`1,851 LOC` (9.0% of plotting LOC)** across cartographic furniture/labels (`449 LOC`), NWS/colour scales (`346 LOC`), basemap/DEM/hillshade (`344 LOC`), save/crop/QA gate (`287 LOC`), import/palette constants (`197 LOC`), font/style config (`184 LOC`), and units/MST helpers (`44 LOC`).
- **Exact duplicate non-trivial lines (≥ 24 chars, non-comment):** `2,046` redundant copies appearing in `≥ 2` files (`1,324` in `≥ 3` files).
- **Pattern incidence across 96 files:** `sys.path.insert` (`56` files), `text_gate` (`31`), place/TIGER/Nominatim labels (`28`), `previous/` archiving (`25`), `--round` CLI (`24`), PIL `.crop()` QA (`23`), house hex palettes (`22`), `_nws` dual outputs (`22`), DEM/hillshade (`21`), `scale_bar` (`18`), `nws_colors.json` (`18`), `north_arrow` (`14`), UTC→MST / K→°F (`14`), `figstyle` import (`10`), `rgb < 250` tight crop (`10`), `multiprocessing` (`8`).
- **Most frequently redefined top-level functions:** `save` (8×), `render` (7×), `compose` (6×), `mst` (5×), `xy` (5×), `draw` (4×), `temp_scale` (4×), `k_f` (4×), `hillshade` (4×), `scale_bar` (4×), `north_arrow` (4×), `key_band` (4×), `places` (4×).

### 1.5 Top 5 Failure Modes Causing Extra QA Rounds

Extracted directly from **48 deduplicated `text_gate` failures** (`26` hard text↔text overlap assertions, `20` hard canvas-overflow assertions, `1` soft `missed_labels` report, `1` width assertion; **0 silent font fallbacks** thanks to fail-closed Inter checks), **175 post-image critique turns**, and **74 `_nws` Bash commands**:

1. **Text↔text bounding-box collisions (`26` hard `text_gate` crashes + `20` critique turns):** Place labels hitting station IDs (`Santa Fe` ↔ `KSAF`, `Los Alamos` ↔ `Pojoaque`, `Redondo Peak` ↔ `KLAM`), annotations colliding with the north arrow `N` (`Peak within 25 km` ↔ `N` crashed 3× in succession), crowded numeric ticks (`−0.75` ↔ `−0.50` ↔ `−0.25`, origin `0` ↔ `0`), and `40` ↔ `mph` / `domain max` ↔ `domain median` direct-label pile-ups. → **Addressed by `sfplot.qa.text_gate(auto_fix=True)` + pre-spaced `timeseries()` end labels.**
2. **Canvas-edge text overflow & tight margins (`20` hard `text_gate` crashes + `13` critique turns):** Key ticks dipping `2–61 px` past edges (`0.1` at `y = −8 px`, `25` at `y = −61 px`, `20` at `x = −16.5 px`, `0°` at `x = −10.4 px`) and right-edge direct labels overflowing `2400 px` (`2 h late`, `domain max`, `8`). → **Addressed by tested inch-exact template geometry + single-pass per-axes shrink/nudge in `text_gate(auto_fix=True)`.**
3. **Retroactive / separate NWS colour-version reruns (`15` coordinator `SendMessage`s, `74` `_nws` Bash calls, `33` palette/contrast critique turns):** Generating house colours first, then patching scripts and recomputing DEM/hillshade/interpolation a second time to emit `_nws.png`. → **Addressed by `sfplot.render_dual()` emitting `_nws.png` first and `.png` second in one pass sharing resampled arrays.**
4. **Sequential single-image crop inspection & unconditional 3–7 round churn (`365/401` single-image batches, `170` crop `Read`s, `72` PIL crop commands = `103.1 min` combined):** Reading 4–6 individual tight crops serially inflated turn latency and context size (base64 PNGs drove ~500 MB of transcript storage). Running 3–5 rounds even on clean routine templates multiplied re-renders. → **Addressed by `save_contact_sheet()` (one 6-tile 1:1 PNG) + parallel `Read` batching + 1-round shipping for verified clean templates.**
5. **Key bar, scale bar, north arrow & phone-layout geometry defects (`26` key/scalebar + `15` small-font/phone critique turns + geodesic `scale_bar` assertion `(4.9776, 5.0)`):** Saturation triangle spacing, `32°F` isoline mark placement, small labels on 5 in phone layouts, and map-factor errors. *(For 3D PyVista/oblique scenes, camera framing/clutter accounted for an additional 29 critique turns.)* → **Addressed by locked `key_bar()`, geodesically checked `auto_scale_km()` + `scale_bar()`, and `PHONE` preset (`5 in`, `216 DPI`, `1080 px`).**

---

## 2. Package Architecture — `scripts/sfplot/`

| Module | Lines / KB | Responsibility |
|---|---:|---|
| [`__init__.py`](file:///home/christopherren/santa_fe_woof/scripts/sfplot/__init__.py) | 157 / 3.8 KB | Flat public API (`import sfplot as sp`) |
| [`style.py`](file:///home/christopherren/santa_fe_woof/scripts/sfplot/style.py) | 583 / 21.8 KB | Persistent writable `MPLCONFIGDIR`, fail-closed bundled **Inter** font registration (reuses [`aeromancy_p1b_figures_20261020/fonts/`](file:///home/christopherren/aeromancy_p1b_figures_20261020/fonts/Inter-Regular.ttf)), exact palette constants (`PAPER`, `INK`, `INK2`, `INK3`, `FAINT`, `CMAP`, `CMAP_DIV`, `CMAP_PUOR`, `WATER`), presets (`DOC`, `PHONE`, `DRAFT`, `ANIM_HD`), `Scale` + NWS tables from [`web/v2/nws_colors.json`](file:///home/christopherren/santa_fe_woof/web/v2/nws_colors.json) + official RIDGE reflectivity via [`nws_reflectivity.py`](file:///home/christopherren/santa_fe_woof/scripts/tornado/nws_reflectivity.py), Mountain Time (`MST`/`MDT`/`America/Denver`) helpers |
| [`basemap.py`](file:///home/christopherren/santa_fe_woof/scripts/sfplot/basemap.py) | 1,238 / 48.9 KB | Offline precomputed `d01` & `d02` cache builder/loader (`< 8 ms` disk load, `29.79 MB` total), exact adaptive DEM hillshade, `Grid`, fast linear-lerp `panel_base()` cache, zero-extra-draw `draw_places()` & `isolines()`, offline Natural Earth 10m rivers, verified station coords, geodesic `scale_bar()` (auto-sized `≥ 10%` panel width), `north_arrow()`, `key_bar()` |
| [`qa.py`](file:///home/christopherren/santa_fe_woof/scripts/sfplot/qa.py) | 697 / 28.2 KB | Upgraded `text_gate(fig, auto_fix=True)` (Inter verification, legend & canvas overflow, text↔text collision tagging, single-pass axes margin shrink, corner `x`-tick↔`y`-tick expansion, iterative label nudging), automatic 6-tile **1:1 `save_contact_sheet()`**, `previous/` archiving, zero-double-draw Agg `buffer_rgba()` tight-crop `save()` |
| [`templates.py`](file:///home/christopherren/santa_fe_woof/scripts/sfplot/templates.py) | 858 / 32.2 KB | One-call `render_dual()` (`_nws.png` first, `.png` second), `map_panel()`, `diff_panel()`, `multi_map()`, `dot_ci()`, `bar_ci()`, `timeseries()` (direct end-of-line labels with thin leader stubs) |
| [`parallel.py`](file:///home/christopherren/santa_fe_woof/scripts/sfplot/parallel.py) | 131 / 4.4 KB | Spawn-safe `render_batch()` (resets Agg + Inter per worker, pins BLAS/OMP threads to 1, caps workers safely) + `encode_mp4()` |
| [`cli.py`](file:///home/christopherren/santa_fe_woof/scripts/sfplot/cli.py) | 75 / 2.7 KB | `python -m sfplot.cli build-cache | contact-sheet | info` |
| [`bench_parity.py`](file:///home/christopherren/santa_fe_woof/scripts/sfplot/bench_parity.py) | 392 / 15.8 KB | Reproducible parity & speed benchmark suite |

**Cache path note:** To stay strictly inside owned directories, prebuilt caches live in [`scripts/sfplot/_cache/`](file:///home/christopherren/santa_fe_woof/scripts/sfplot/_cache/) (**`29.79 MB` total**: `d02` = `17.10 MB`, `d01` = `12.70 MB`). `basemap.default_cache_dir()` automatically reads `data/sfplot_cache/` first if that folder is populated (or moved/symlinked there), or honors `SFPLOT_CACHE_DIR`.

**Key runtime optimisations (zero visual change):**
1. **Precomputed static hillshade (`uint8` RGBA + `uint16` shade):** eliminates per-run `gaussian_filter` / `uniform_filter` / `np.gradient` + TIGER shapefile parsing (`2.41 s → 5.95 ms`).
2. **Direct 2-stop RGB lerp in `panel_base()`** instead of repeated `LinearSegmentedColormap.__call__` on 4M pixels.
3. **Eliminated redundant `canvas.draw()` inside `draw_places()` & `isolines()`:** uses the cached Agg renderer + running bbox list instead of re-rasterising the entire map raster once per label (~10–12× fewer rasterisations).
4. **Zero-double-draw `qa.save()`:** extracts RGB directly from `fig.canvas.buffer_rgba()` already drawn by `text_gate()` instead of calling `savefig()` → PNG encode → PIL decode → crop → PNG encode #2, with fast `compress_level=4`.
5. **Single-pass `render_dual()`:** resamples bilinear model fields and 100 m isoline grids once inside `ctx` and emits both `_nws.png` and `.png`.
6. **Persistent `MPLCONFIGDIR`:** prevents Matplotlib from rebuilding its font cache into `/tmp` on every fresh subprocess when `~/.config/matplotlib` is read-only.

---

## 3. Parity Verification & Speed Benchmarks

All timings measured sequentially (uncontended CPU, Python `/home/christopherren/sw_rain_2026/.venv/bin/python -I`, matplotlib 3.11.2, numpy 2.5.4). Full machine-readable output: [`figures/sfplot_bench/bench_results.json`](file:///home/christopherren/santa_fe_woof/figures/sfplot_bench/bench_results.json).

### 3.1 Subprocess Wall-Clock & Script Size Comparison

| Figure / Task | Original script LOC (KB) | `sfplot` call LOC (KB) | Original subprocess | `sfplot` subprocess | Speedup |
|---|---:|---:|---:|---:|---:|
| Dual `hero` desktop (`_nws` + house, 2400 × 2195) | 1,189 (58.2 KB)* | **15 (0.73 KB)** | 15.31 s | **3.22 s** | **4.75×** |
| Dual `hero` desktop + 2× 6-tile QA contact sheets | 1,189 + ad-hoc crop | **15 (0.73 KB)** | 15.31 s+ | **3.81 s** | **4.02×** |
| Dual `hero` desktop + phone (4 PNGs, CLI) | 1,189 (58.2 KB) | **23 (1.1 KB)** | 19.85 s | **4.27 s** | **4.65×** |
| Dual `hero` `DRAFT` 90 DPI preview (1080 px) | 1,189 (58.2 KB) | **15 (0.75 KB)** | 15.31 s | **1.47 s** | **10.41×** |
| `b_diff` 4-panel overnight diff (2400 × 960) | 1,326 (63.6 KB) | **15 (0.86 KB)** | 15.06 s | **1.41 s** | **10.68×** |
| `h_product_8m` station MAE dot-CI (2400 × 1183) | 191 (9.3 KB)† | **19 (1.34 KB)** | 3.09 s | **0.93 s** | **3.32×** |
| `d02` basemap + adaptive hillshade + places | — | 1 call | 2.41 s | **5.95 ms** (`2.07 ms` mmap) | **~405×** |

*\*Lines 1–665 of [`make_stills.py`](file:///home/christopherren/santa_fe_woof/scripts/nest_stills/make_stills.py) are required for `hero`/`hero_nws` alone.*  
*†[`score_8m.py`](file:///home/christopherren/santa_fe_woof/scripts/overnight/score_8m.py) imports `analyse.py` → `make_stills.py`, eagerly loading `nest_b` + `HRRR` + `places` just to draw a dot plot.*

**In-process warm render times (after `load_basemap`):** `hero_7am` dual = `2.26 s` (`3.04 s` with 2 sheets; `0.72 s` draft 90 DPI), `myj_minus_b` single diff = `1.04 s`, `b_diff_4panel` = `0.77 s`, `station_error_8m` = `0.37 s`, `plaza_timeseries` = `0.30 s`.  
**Cold cache build (`d01` + `d02` from DEMs + TIGER + OSM + offline rivers):** `1.64 s` one-time (`29.79 MB` on disk).  
**Multiprocessing (`parallel.render_batch`, 8 draft `d02` frames, `spawn`):** `2.87 s` (1 worker) → `1.62 s` (4 workers) → **`1.34 s` (8 workers, 2.15× speedup** including fresh spawn startup; larger 60–300 frame animations amortise spawn overhead for near-linear scaling up to ~12 workers).

### 3.2 Pixel Parity & Visual QA Verification

Every rendered PNG and its single-image 6-tile 1:1 contact sheet was verified with strict `text_gate` **and** opened via `read_file`:

| Output PNG | Contact sheet | Size (px) | `text_gate` | Mean abs RGB diff vs original | `% px ≤ 2 RGB` | Visual QA status |
|---|---|---:|---|---:|---:|---|
| [`hero_7am_nws.png`](file:///home/christopherren/santa_fe_woof/figures/sfplot_bench/hero_7am_nws.png) | [`_qa_sheet.png`](file:///home/christopherren/santa_fe_woof/figures/sfplot_bench/hero_7am_nws_qa_sheet.png) | 2400 × 2195 | pass (25 texts) | **0.005** vs [`hero_nws.png`](file:///home/christopherren/santa_fe_woof/figures/nest_stills/hero_nws.png) | **100.00%** | Pass — exact visual match |
| [`hero_7am.png`](file:///home/christopherren/santa_fe_woof/figures/sfplot_bench/hero_7am.png) | [`_qa_sheet.png`](file:///home/christopherren/santa_fe_woof/figures/sfplot_bench/hero_7am_qa_sheet.png) | 2400 × 2195 | pass (26 texts) | **0.006** vs [`hero.png`](file:///home/christopherren/santa_fe_woof/figures/nest_stills/hero.png) | **100.00%** | Pass — `25°F` isoline + relief exact |
| [`b_diff_4panel.png`](file:///home/christopherren/santa_fe_woof/figures/sfplot_bench/b_diff_4panel.png) | [`_qa_sheet.png`](file:///home/christopherren/santa_fe_woof/figures/sfplot_bench/b_diff_4panel_qa_sheet.png) | 2400 × 960 | pass (20 texts) | **0.005** vs [`b_diff.png`](file:///home/christopherren/santa_fe_woof/figures/overnight/b_diff.png) | **100.00%** | Pass — diverging ramp & triangles exact |
| [`myj_minus_b.png`](file:///home/christopherren/santa_fe_woof/figures/sfplot_bench/myj_minus_b.png) | [`_qa_sheet.png`](file:///home/christopherren/santa_fe_woof/figures/sfplot_bench/myj_minus_b_qa_sheet.png) | 2400 × 2195 | pass (21 texts) | new single-panel layout | — | Pass after R1 fix* |
| [`station_error_8m.png`](file:///home/christopherren/santa_fe_woof/figures/sfplot_bench/station_error_8m.png) | [`_qa_sheet.png`](file:///home/christopherren/santa_fe_woof/figures/sfplot_bench/station_error_8m_qa_sheet.png) | 2400 × 1183 | pass (20 texts) | **0.890** vs [`h_product_8m.png`](file:///home/christopherren/santa_fe_woof/figures/overnight/h_product_8m.png)† | **98.21%** | Pass — crisp markers & grid |
| [`plaza_timeseries.png`](file:///home/christopherren/santa_fe_woof/figures/sfplot_bench/plaza_timeseries.png) | [`_qa_sheet.png`](file:///home/christopherren/santa_fe_woof/figures/sfplot_bench/plaza_timeseries_qa_sheet.png) | 2400 × 890 | pass (22 texts) | new `timeseries()` check | — | Pass after R1 leader stubs |
| [`hero_7am_draft_nws.png`](file:///home/christopherren/santa_fe_woof/figures/sfplot_bench/hero_7am_draft_nws.png) | — | 1080 × 988 | pass (25 texts) | 90 DPI draft preview | — | Pass — crisp fast preview |

*\*Round 1 contact-sheet inspection caught the vertical colorbar's high-saturation triangle touching `"°F"` and a slightly wide `"MYJ − Reference"` right title. Fixed permanently inside `templates.map_panel()` (`tri_hi` clearance + title width fit) and re-verified in Round 2. Contact-sheet tile selection was also refined in Round 2 so `"HRRR 3 km"` is never misclassified as a scale bar and every tile stays strictly 1:1.*  
*†The `0.89` RGB difference on `station_error_8m.png` is solely the added `8 °F` tick/gridline on the right (the Santa Fe airport HRRR CI extends to `~7.9 °F`, whereas the original stopped ticks at `7 °F`).*

**`text_gate(auto_fix=True)` stress test:** 3 deliberately colliding + right-overflowing direct labels (`before: 3 overlaps, 3 overflows`) resolved automatically to **`0 overlaps, 0 overflows` in 2 iterations** (single axes right-shrink of `338 px` + symmetric vertical label separation).  
**Offline NWS reflectivity check:** `nws_reflectivity_scale(20, 75, verify=True)` passed exact palette verification against `ridge_KABX_0.gif` (55 1-dBZ bins).  
**Automatic archiving:** confirmed prior render moved to [`figures/sfplot_bench/previous/`](file:///home/christopherren/santa_fe_woof/figures/sfplot_bench/previous/).

---

## 4. Estimated Turn & Time Reduction

Applying the measured `sfplot` savings to the audited `652.2 min` active data-plotting profile (leaving `bash_other` data fetching, `bg_render_wait`, and PyVista 3D geometry tuning untouched):

| Lever | Baseline bucket | Conservative cut | High (2D-heavy) cut |
|---|---|---:|---:|
| 1-image QA contact sheet + parallel `Read` batching | `97.7 min` LLM inspect + `5.3 min` crop Bash | −57.7 min (55% / 75%) | −72.9 min (70% / 85%) |
| `sfplot` templates (15–19 LOC vs 191–1,189 LOC) | `68.0 min` LLM write `.py` | −23.8 min (35%) | −37.4 min (55%) |
| Cached basemap + single-pass dual NWS + `buffer_rgba` | `132.3 min` Bash `plot_render` | −59.5 min (45%) | −86.0 min (65%) |
| `text_gate(auto_fix=True)` + fewer round 2–5 reruns | `9.6 min` gate fix + `70.2 min` rerun + `123.5 min` other | −48.9 min (60% / 35% / 15%) | −77.2 min (80% / 55% / 25%) |
| **Total active subagent time saved** | **652.2 min** | **−189.9 min (−29%, 1.41×)** | **−273.5 min (−42%, 1.72×)** |

- **Per-figure turn budget (routine 2D map/chart):** Old workflow (write script + house render + `text_gate` fix + rerun + PIL crops + 4 serial `Read`s + Round 2 + Round 3 + separate `_nws` patch/rerun/reads) took **~16–23 tool turns**. With `sfplot` + single-image contact sheet + parallel `Read`, a clean verified template ships in **3 tool turns** (`Write` 15-line script → `Bash` `render_dual(contact_sheet=True)` → parallel `Read` of `_nws.png`, `.png`, `_qa_sheet.png`), or **6 tool turns** if a visual defect needs one fix round (**70–85% fewer turns**).
- **Proposed Claude plotting rule update:** see [`docs/DRAFT_CLAUDE_PLOTTING_RULE.md`](file:///home/christopherren/santa_fe_woof/docs/DRAFT_CLAUDE_PLOTTING_RULE.md) (draft only; nothing inside `~/.claude/` was modified).

---

## 5. Minimal Usage Examples

```python
import sys, numpy as np
sys.path.insert(0, "/home/christopherren/santa_fe_woof/scripts")
import sfplot as sp

# 1. Dual NWS (primary) + house 333 m map in one pass with 6-tile 1:1 QA sheet
bm = sp.load_basemap("d02")
sp.render_dual(
    lambda mode, ctx: sp.map_panel(
        bm, t2_f, mode=mode, kind="t2", title="Temperature",
        when_str="7 am MST, Sun 6 Dec", relief=0.30, iso_house=(25.0,), ctx=ctx,
    ),
    stem="t2_7am", out_dir="figures/my_run", contact_sheet=True,
)

# 2. Signed difference strip (symmetric at 0, saturation triangles, house only — no NWS convention)
sp.diff_panel(
    bm, [d_mynn, d_myj], labels=["MYNN", "MYJ"],
    subtitle="°F, test minus reference, 7 am MST",
    out_dir="figures/my_run", stem="t2_diff", contact_sheet=True,
)

# 3. Rebuild offline caches or inspect status from CLI
# PYTHONPATH=scripts /home/christopherren/sw_rain_2026/.venv/bin/python -m sfplot.cli info
# PYTHONPATH=scripts /home/christopherren/sw_rain_2026/.venv/bin/python -m sfplot.cli build-cache
```
