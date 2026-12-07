# Draft Update: Fast Verified Plotting Rule (Proposed for Claude Memory / Skill Notes)

> **Status:** Draft only — do **not** treat as applied until Christopher pastes/merges it into `~/.claude/projects/-home-christopherren/memory/` (e.g., `feedback-figure-style.md` and `feedback-verify-rendered-outputs.md`) or `~/.agents/skills/figure-and-cartography/SKILL.md`. Nothing inside `~/.claude/` was edited automatically.

---

```markdown
## Fast Style-Locked Plotting Workflow (`santa_fe_woof`)

Visual rules are unchanged: PNG only, 2400 px wide (12 in, 200 DPI, 18 pt base; phone 5 in, 216 DPI, 1080 px), bundled Inter with zero fallback, white paper `#ffffff`, spineless axes, no headlines/subtitles/source footers/boxes, viridis sequential, diverging-at-zero blue↔orange (`PuOr` next to blue rain), warm pale hillshade at 88% alpha, and dual **NWS (first/primary) + house** outputs whenever NWS has an official scale (`web/v2/nws_colors.json` or `nws_reflectivity.py`). All clock times in Mountain Time (MST/MDT).

To avoid wasting turns and wall time (transcript audit: 57.6% of active plotting time was LLM thinking/serial image inspection, and 91% of image `Read`s were single-file sequential calls):

1. **Always import `sfplot` instead of rewriting boilerplate.**
   - Add `/home/christopherren/santa_fe_woof/scripts` to `sys.path` and `import sfplot as sp` using `/home/christopherren/sw_rain_2026/.venv/bin/python -I`.
   - Use pre-cached basemaps (`sp.load_basemap("d01")` or `sp.load_basemap("d02")` — loads precomputed warm pale hillshade RGBA, places, city outline, stations, and rivers in `< 8 ms` offline). Do **not** recompute DEM gradients or re-parse TIGER shapefiles per script.
   - Do **not** import heavy monolithic analysis scripts (e.g., `make_stills.py`, `analyse.py`) just to borrow `font()`, `save()`, or `scale_bar()`.
   - Use `sp.render_batch()` (`multiprocessing`, `spawn`-safe, BLAS threads pinned to 1) for multi-panel sets or animations (`>= 6` frames).

2. **Emit NWS + house in ONE single pass with `sp.render_dual()`.**
   - Always generate `_nws.png` **first** (primary default for reports/pages) and `.png` (house) in the same run, sharing resampled fields inside `ctx`.
   - For fields with no official NWS convention (differences, updraft helicity, sky longwave, model levels), pass `has_nws=False` (or use `sp.diff_panel()` directly) so only `.png` is written and QA records `"no NWS convention"`. Never invent an NWS ramp.

3. **Preview layout changes at `sp.DRAFT` (90 DPI, 1080 px) first** on novel/heavy maps or animations (~1.5 s cold subprocess), then render final `sp.DOC` (2400 px) once layout is settled.

4. **Use `sp.text_gate(fig, auto_fix=True)` (on by default in `sp.save()`).**
   - Automatically checks bundled Inter font (fail-closed), canvas/legend overflow, and text↔text collisions, and gently nudges movable direct labels / adjusts chart axes margins before failing.
   - Check the returned `qa["fixes"]` list and still verify geometry visually (polygon↔text collisions such as saturation triangles vs unit labels are caught by visual inspection, not text bboxes).

5. **Inspect ONE single-image contact sheet instead of 4–6 separate crop files — and batch `Read` calls in parallel.**
   - Pass `contact_sheet=True` to `sp.save()` / `sp.render_dual()` (or run `python -m sfplot.cli contact-sheet fig.png`). It packs up to 6 **true 1:1 full-resolution crops** (scale bar + N arrow, densest label cluster, smallest text, key bar ends, tightest canvas edges) into `{stem}_qa_sheet.png`.
   - Read the full PNG(s) **and** `_qa_sheet.png` together in **one parallel tool batch**, never one image per turn. Do not write ad-hoc PIL crop scripts unless zooming in on a specific defect outside the 6 tiles.

6. **Right-size QA rounds (1 round for clean verified templates; 3+ rounds for novel/showpiece figures).**
   - **Standard `sfplot` template (`map_panel`, `diff_panel`, `multi_map`, `dot_ci`, `bar_ci`, `timeseries`):** if Round 1 passes strict `text_gate` (`0` overflows, `0` overlaps, `0` missed labels, exact target pixel width) **and** visual inspection of the full PNG + 1:1 contact sheet shows zero defects (no clipping, awkward whitespace, polygon↔text collision, or illegible halos), **ship in 1 round**. Do not churn empty cosmetic edits just to hit round 3.
   - **Fix rounds:** if visual inspection finds any defect, edit cleanly using the `Edit` tool (avoid patching `.py` files via inline `Bash` `.replace()`), archive the prior render automatically into `previous/`, re-render, and re-inspect full + contact sheet until spotless.
   - **Novel layouts, custom schematics, showpiece figures, and 3D/PyVista/lidar views:** keep the full **3 render → inspect → critique → refine rounds** with tight full-resolution crops preserved in `previous/`.

7. **Deliver full clickable `file:///` paths** (NWS version listed first when both exist), reproducible script path, and exact pixel dimensions.
```

---

## Brief-Template Snippet for Subagents

Paste this 4-line block when launching plotting subagents:

```text
Use `/home/christopherren/sw_rain_2026/.venv/bin/python -I` and `import sfplot as sp` (`sys.path.insert(0, "/home/christopherren/santa_fe_woof/scripts")`).
Load cached basemaps with `sp.load_basemap("d02"|"d01")`, emit dual `_nws.png` (primary) + `.png` (house) via `sp.render_dual(..., contact_sheet=True)` (or `has_nws=False` when no NWS scale exists), and inspect full PNG(s) + `*_qa_sheet.png` in a single parallel `Read` batch.
If a standard `sfplot` template passes strict `text_gate` and visual inspection cleanly on Round 1, ship in 1 round; fix and re-inspect only real defects (keep 3 rounds for novel/showpiece/3D figures). All clock times in Mountain Time (MST/MDT).
```
