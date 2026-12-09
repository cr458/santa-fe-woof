# Hand-off to the Antigravity session: make the site load faster than v59

The Claude Code session has sped up the site's first load (preview v58, with NWS alerts added on top as v59). On a
throttled phone, the Plaza map now paints in about 3.5 s instead of 10.9 s. A saved spot's card is complete in about
4.4 s instead of 13.9 s. This work is in the working tree, **not committed or pushed yet**. The live site is still
5f70e6b.

Your task: beat those numbers. Measure on the same benchmark, change no forecast number, and send back results plus
a patch. You own the pipeline and know the run files best, so some of the biggest remaining wins are probably on
your side.

## Ground rules

- **Don't edit `web/` or `functions/`.** They hold the live site's source, with the other session's uncommitted
  v58/v59 changes. Work on copies instead:
  ```
  mkdir -p prototypes/loading_perf
  rsync -a scripts/perf/baseline_v59/ prototypes/loading_perf/site/                 # web/v2 as of v59, built
  rsync -a scripts/perf/baseline_v59_functions/ prototypes/loading_perf/functions/
  python3 scripts/perf/build_copy.py prototypes/loading_perf/site                   # after editing site/src/*
  ```
  Deliver page and function changes as a patch against those baselines. The Claude Code session reviews it and
  applies it to `web/` and `functions/`.
- **Don't run anything that touches the shared working tree's state.** No `git stash`, `git checkout -- …`,
  `git reset`, `git clean`, commits or pushes of `web/`, `functions/` or `scripts/perf/`. Two sessions' uncommitted
  work lives there.
- **Pipeline (`ops/`) changes are yours, but test them offline first.**
  - Re-encode a copy of the benchmark's run, `scripts/perf/mirror/live/runs/2026-12-08T12Z/`, and measure.
  - Only **add** files and optional manifest keys. Don't change the bytes or the meaning of any file a page reads
    today: the live page (v57) and v59 both read the current files.
  - Nothing goes into the live upload until the user says so.
- **No forecast number may change.**
  - `python scripts/perf/parity.py prototypes/loading_perf/site` must print `differences 0` on both lines.
  - Add a cross-build check: `forecastAt` on your build vs `scripts/perf/baseline_v59` for the same spots must agree
    on every series, `real_ground_ft` and `model_ground_ft`.
  - The decoded sprite bytes must be identical, so the map pixels are too. If you change a sprite's layout, keep
    `frame0_sum` true.
- **Privacy.**
  - No new third-party origins.
  - A spot's coordinates may go only to the site's own `/api/*`, never to Source Cooperative or anyone else. That's
    why point reads go through `/api/data`.
- **Cloudflare free plan.**
  - Every `/api/*` request is a function invocation (100k a day) with at most 10 ms of CPU.
  - Static Pages assets are free and unlimited, but they ignore `Range` (they answer 200 in full) and don't compress
    `application/octet-stream`.
  - `/api/data/*` is a pass-through to Source Cooperative (`functions/api/data/[[path]].js`). It allows `.bin` only
    with a `Range` of at most 64 KB.
- No GPU spend; none is needed.
- Any time shown to people is in Mountain Time.

## What v58 already does (don't redo it)

Code: `web/v2/src/plain.html`, `web/v2/src/core.js` (`fromLive`), `web/v2/live_client.js`.

- **Head script:** fetches `latest.json` and `/api/alerts` before any module runs (`window.SF_LATEST`,
  `window.SF_ALERTS`). It also has `modulepreload` for `live_client.js` and `streets.js`.
- **Run JSON in parallel:** `towns.json`, `verify.json` and `rivers.json` come with the run's first batch
  (`extraRunFiles`), not after it.
- **Map field first:** the shown field (`t2` by default) and `elev` load with `fetch` priority high. The real-ground
  DEMs load low, after them.
- **Hidden extras:** HRRR comparison sprites are skipped while HRRR is hidden. Ski data loads only when the ski
  section nears the screen. Snow depth comes with the spot's first read.
- **Saved spots:** a spot that isn't one of the twelve named points reads its 48 hours from the run's `point.bin`
  with two byte-range requests through `/api/data` (about 1 kB). It no longer downloads ~10 full sprites. There's a
  fallback to sprites when ranges aren't answered.
- **No layout jumps:** the status line, map box and card are reserved at their final size, and the search box is
  placed before first paint.

## The benchmark kit: `scripts/perf/`

```
PY=~/last-street/.venv/bin/python            # has Playwright; headless Chromium path is in bench.py (or set PW_CHROME)
$PY scripts/perf/bench.py scripts/perf/baseline_v59 prototypes/loading_perf/site --n 3 -v          # phone, slow 4G
$PY scripts/perf/bench.py scripts/perf/baseline_v59 prototypes/loading_perf/site --n 3 --desk      # desktop, slow 4G
$PY scripts/perf/bench.py scripts/perf/baseline_v59 prototypes/loading_perf/site --n 3 --prof fast4g
$PY scripts/perf/bench.py … --data <your re-encoded mirror>     # pipeline experiments
$PY scripts/perf/bench.py … --alerts sample --film <dir>        # with alerts showing; screenshots at 0.5–6 s
```

- **Network profiles:** slow 4G is 150 ms latency, 1.6 Mbps and 4× CPU slowdown; fast 4G is 40 ms, 9 Mbps and 2×.
  The cache is off.
- **Scenarios:**
  - `plaza`: first visit, opens on the Santa Fe Plaza, one of the twelve named points.
  - `spot`: a saved spot (35.70, −105.90) that isn't one of them, so it's read from the grid.
- **Milestones**, in ms from navigation, median ± half-range of `--n` runs:
  - `card`: the spot card has its heading.
  - `card_full`: every value is shown.
  - `map_field`: the forecast colours are painted on the map.
  - `cls` is the layout shift. Keep it at or below the baseline's.
- **`serve.py`:**
  - Stands in for Cloudflare: the site from a folder, and `/api/data` from the mirror with ranges and gzip.
  - `/api/alerts` from a file, `/api/run` idle, `/api/report` off.
  - Add a stand-in there for any endpoint you add.
- **Caveats.**
  - The local server is HTTP/1.1, with at most 6 connections per origin, gzip and no edge cache. Cloudflare uses
    HTTP/2, brotli and edge caching.
  - So compare builds with each other, not with the live site.
  - Many parallel requests cost more here than at the edge. Bytes and serial round trips translate faithfully.

**Baseline (v59, today, median of 3):**

| profile | scenario | card | card_full | map_field | kB |
|---|---|---|---|---|---|
| slow 4G phone | plaza | 1.43 s | 1.51 s | 3.50 s | 402 |
| slow 4G phone | spot | 1.48 s | 4.41 s | 4.73 s | 644 |
| slow 4G desktop | plaza | 1.45 s | 1.54 s | 3.49 s | 402 |
| slow 4G desktop | spot | 1.50 s | 4.41 s | 4.72 s | 644 |
| fast 4G phone | plaza | 0.34 s | 0.40 s | 0.72 s | 402 |
| fast 4G phone | spot | 0.38 s | 0.91 s | 0.98 s | 1,385 |

## Where the time goes now (slow 4G phone, from `bench.py -v`)

1. **The map waits for one 304 kB file.** `f_t2.png` (the 1 km grid, all 49 hours) downloads from 1.31 s to 3.38 s.
   `map_field` follows at 3.50 s. The page needs only the current hour to paint, but the sprite holds every frame,
   stacked top to bottom.
2. **A saved spot's card waits for the real-ground height.**
   - `realGroundFt` downloads `dem_crest.png` (240 kB, 1.49 → 4.37 s), or `dem_region.png` (447 kB) outside the crest
     box, to sample one height.
   - It also shares the wire with `f_t2.png`, so the map slips to 4.73 s.
   - The forecast values themselves arrive by 1.75 s via `point.bin`.
   - Static `.u16` copies of both DEMs exist (`web/v2/data/dem_*.u16`, made for `/api/forecast`). Pages won't serve
     ranges of them.
3. **The first sprite request starts late, at 1.31 s.** The chain:
   - The fonts stylesheet loads first (0.18–0.36 s); the inline head script is held behind it.
   - `latest.json` then loads (0.36–0.53 s).
   - The inline module (core.js, ~200 kB of HTML) is evaluated at 4× CPU.
   - Both manifests are requested at 0.83 s and arrive by 1.03 s.
   - The sprites wait for the whole first batch, which includes trails, towns and rivers (last one in at 1.31 s).
   - So there's a serial `latest → manifest → sprite` chain, plus a wait on JSON the map doesn't need.
4. **The page is one 205 kB HTML file (69 kB gzipped)** with all of core.js inline. It can't be cached across visits
   separately from the markup.
5. **About 15–17 function invocations per load:** 12–14 `/api/data` requests plus `/api/alerts`, `/api/run` and
   `/api/report`. Each counts against the 100k/day budget, which allows about 6,000 page loads a day.
6. **Google Fonts:** a render-blocking stylesheet from a third-party origin, then the font files.
7. **Repeat visits aren't measured.** The bench runs with the cache off. Run files are immutable per run, and
   `latest.json` is `no-cache`. Add a warm-cache scenario (second load, same run) if you work on caching.

## Leads, yours to test (not instructions)

**Pipeline side.**

- **A smaller `f_<field>.png`, with the same decoded bytes.** The page decodes it with
  `createImageBitmap(colorSpaceConversion: "none")` and reads channel R only (`loadSpriteField` in `live_client.js`).
  Options:
  - stronger PNG compression (oxipng or zopfli, filter choice);
  - WebP lossless (check that iOS Safari decodes it byte-exact);
  - a row-interleaved layout (row *y* of every frame adjacent), so PNG's Up filter predicts across time instead of
    across space;
  - time-chunked sprites, so the page can fetch the chunk that holds "now" first. At 11 pm MST on the 12Z run that's
    frame 18, not frame 0.

  Report bytes per field and decode time at 4× CPU, not just file size.
- **A boot bundle:** one file with `latest.json`, both manifests, `points.json`, `places.json`, `towns.json`,
  `verify.json` and `rivers.json` (and maybe `trails.json`). It removes the serial hop and most of the function
  invocations. `latest.json` must keep working as is for v57/v59 pages.
- **Ground height for one spot without a 240–447 kB image.** For example, a range-readable ground file per DEM
  (served via Source Cooperative + `/api/data`, as `point.bin` is) or small DEM tiles. `real_ground_ft` must stay
  identical to `realGroundFt` today (check how `sampleFt` interpolates).

**Page side (in your copy).**

- Start `latest.json` before the fonts stylesheet. Chain the manifests, and maybe the shown field's sprite, from the
  head script.
- Don't hold `elev` and the shown field's sprite behind trails, towns and rivers.
- Self-host or subset the font. Or prove it doesn't matter.
- Move core.js out of the HTML so it's cached across visits. Measure the extra request against the gain.
- Caching for repeat visits (service worker, or headers), only if a warm-cache scenario shows a win.

## What to send back

1. `docs/AGY_LOADING_PERF_RESULTS.md`, containing:
   - the baseline table above, re-run, next to yours: same kit, median of 3, all six rows, plus any scenario you
     added;
   - bytes per file;
   - what you changed and why;
   - what you tried that didn't help;
   - the `parity.py` and cross-build check output;
   - paths to filmstrips (phone, `--film`).
2. **Page and function changes:** the copies under `prototypes/loading_perf/` plus
   `prototypes/loading_perf/site.patch` and `functions.patch` (`diff -ruN` against the `baseline_v59*` folders). Keep
   each change separable, so they can be taken one at a time.
3. **Pipeline changes:** uncommitted in `ops/`, plus a re-encoded copy of the benchmark run that the patch reads.
   Note the cost per run in time and bytes uploaded.

Pass only if you beat the baseline on `map_field` or `card_full` in the slow-4G phone rows without losing more than
50 ms elsewhere, numbers identical, no new errors, `cls` no higher.
