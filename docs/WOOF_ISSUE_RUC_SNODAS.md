<!-- DRAFT for https://github.com/recastsystems/woof/issues — not sent. Review, then paste the text below the line.
     Attach figures/overnight/g_crash.png and figures/overnight/i_ruc_nosnow.png where marked. Written 7 Dec 2026. -->

---

**Title:** RUC on the nested HRRR route: skin temperature runs away to 374 K under SNODAS start snow, then `ValueError: transp must be finite`

## Summary

- **The failure:**
  - A 1 km + 333 m nested HRRR forecast with the HRRR suite (`thompson-mp28-mynn-gsd41-mynn-ruc-rrtmg-legacy-v1`) fails
    after 2 h 03 min with `ValueError: transp must be finite`.
  - The runaway is a handful of 333 m land cells: skin temperature 374 K, sensible heat 5.3 kW m⁻², latent heat
    15.5 kW m⁻².
- **The failing cells share one start state:**
  - frozen top soil (265–266 K) with no soil ice (SMFR3D = 0);
  - under 16–21 kg m⁻² of SNODAS start snow.
- **With the SNODAS analysis switched off, the same run completes:** `WOOF_SNOW_ANALYSIS=off`, everything else
  identical. The 333 m nest then starts from the forcing's thin snow.
- **The Noah suite is fine:** `thompson-mp8-ysu-mm5-noah-rte-rrtmgp-v1`, on the same domain with the same SNODAS snow,
  runs 15 h without trouble.

## Environment

- **WOOF:** `recast-woof[all-cu12]==1.2.2`, Python 3.13, installed with `uv` on a fresh container
  (`runpod/pytorch:1.0.2-cu1281-torch280-ubuntu2404`).
- **GPUs:**
  - RTX 3090 24 GB, driver 595.112.07;
  - A40 48 GB.
  - The failure is bit-identical on both: the same step, and the same fields up to it.
- **Setup:** `woof fetch-tables`, `woof fetch-tables --wif`, `woof fetch-geog --datasets wrf`.

## To reproduce

`box.geojson`:

```json
{"type":"Feature","properties":{"name":"santa-fe-333m-nest"},
 "geometry":{"type":"Polygon","coordinates":[[[-106.14,35.48],[-105.64,35.48],[-105.64,35.95],[-106.14,35.95],[-106.14,35.48]]]}}
```

```bash
woof domain --polygon box.geojson --buffer-km 50,0 --root-dx 1 --chain 3 --source hrrr --cycle 2026-12-06T00 \
  --hours 3 --card 24gb --physics-profile thompson-mp28-mynn-gsd41-mynn-ruc-rrtmg-legacy-v1 --out sf.toml --name sf-t5
woof check sf.toml
woof go sf.toml --products none --keep-checkpoints 0
```

- **The grids it emits:**
  - d01: 147 × 155 at 1 km, 5 s step;
  - d02: 139 × 163 at 333 m, ratio 3, 1.667 s step;
  - one-way nest, fixed time step.
- **The snow note in `go`:**
  `note: snow: snodas-conus 2026-12-05 06Z on 22354 of 22354 land cell(s); mean SWE 3.3 -> 4.4 kg/m2`.
- **The end of the launch log:**

```
d01 2026-12-06_02:02:50 woof: domain end, 1474 steps
d02 2026-12-06_02:02:45 woof: domain end, 4419 steps
woof: FAIL INCOMPLETE SIMULATION, 5893 steps, 463.3 wall seconds
prepare: the forecast failed (ValueError: transp must be finite); stopping the preparation
```

That is 7:02:50 pm MST (02:02:50 UTC 6 Dec), 2 h 02 min 50 s into the run.

## Where it fails

[attach g_crash.png]

- **Only the 333 m grid runs away.**
  - At the last saved frame (7 pm MST, 02 UTC), 9 d02 cells have skin temperature above 290 K.
  - They form a strip: rows 103–110, columns 121–123 (0-based array indices; WRF j, i are one higher), about
    2.7 km north–south.
  - d01 stays physical. Its warmest skin is 286.3 K, at a water cell.
- **The worst cell:** d02 (104, 122).
  - 35.786 N, 105.689 W, model height 2,946 m;
  - land use 1 (evergreen needleleaf forest), soil class 6 (loam);
  - VEGFRA 60 %, LAI 0.89.

| d02 (104, 122) | 5:00 | 6:00 | 6:15 | 6:30 | 6:45 | 7:00 pm MST |
|---|---|---|---|---|---|---|
| TSK (K) | 265.5 | 261.8 | 264.9 | 264.9 | 273.5 | **373.9** |
| HFX (W m⁻²) | 0 | −10 | −30 | −28 | +215 | **+5,306** |
| LH (W m⁻²) | 0 | −1 | +7 | +7 | +57 | **+15,487** |
| GRDFLX (W m⁻²) | 0 | +18 | +57 | +8 | −251 | **−3,639** |
| TSLB, top level (K) | 265.7 | 268.0 | 265.0 | 267.4 | 273.7 | **339.2** |
| GLW (W m⁻²) | 300 | 191 | 191 | 214 | 270 | 272 |

- **The onset:**
  - The column starts to oscillate after 6 pm.
  - It runs away between 6:45 and 7 pm, as cloud arrives: GLW goes from 214 to 270 W m⁻².
- **The Noah run:** its skin in the same cells stays at 256–266 K.

## The start state of the failing cells

- **Soil:**
  - top level TSLB 265.3–266.0 K;
  - SMOIS 0.107–0.110;
  - SH2O equal to SMOIS;
  - SMFR3D 0.
- **Snow (SNODAS):**
  - SNOW 16–21 kg m⁻²;
  - SNOWH 9–11 cm;
  - about 50 % cover.

| Start state, 333 m land cells | Cells | Ran away by 7 pm |
|---|---|---|
| Top soil below 271 K with no ice, snow ≥ 10 kg m⁻² | 15 | 8 |
| Same, snow 0–10 kg m⁻² | 171 | 0 |
| Same, no snow | 1,898 | 0 |
| Top soil with ice, snow ≥ 10 kg m⁻² | 2,549 | 1 (a neighbour of the strip) |
| Top soil with ice, snow < 10 kg m⁻² | 17,721 | 0 |

- **The 30″ land data gives the same result:** the same suite with standard 30″ land cover and soil on d02 fails at
  the same step. There, 16 cells are snow on ice-free frozen soil and 10
  of them run away. So the land data is not the cause.
- **d01 has ice-free frozen top soil too** (974 cells), but its snow there is only 1–1.6 kg m⁻², from the forcing.

## With the snow analysis off, it completes

[attach i_ruc_nosnow.png]

- **The change:** the same commands, with `WOOF_SNOW_ANALYSIS=off` exported before `woof go`.
- **The result:**
  - `go: complete`, 3 h, 1,093 s;
  - no d02 cell's skin above 290 K at any 15-minute output;
  - d01's start is identical.
- **At d02 (104, 122):**
  - start SNOW is 1.4 kg m⁻² instead of 16.0;
  - TSK stays at 262.9–265.6 K through 8 pm MST.
- **The start-state class above** (no soil ice, snow ≥ 10 kg m⁻²) has 0 cells instead of 15.

## Questions

1. **Is "no ice at 265 K" expected?** The top soil is loam with SMOIS ≈ 0.11. We read that `ruc_cold_start`
   (`ruclsminit`) derives SH2O and SMFR3D from TSLB and SMOIS by RUC's freezing curve. So is SMFR3D = 0 at 265 K the
   expected result for dry loam, or a sign that the cold start did not reach these cells?
2. **When the snow analysis replaces SNOW and SNOWH on a RUC run, is the rest of RUC's snow state made consistent with
   it?** For example the snow temperature, density and cover. This is a guess on our side; we have not checked it in
   the code.
3. **Is there a supported way to get `--health-debug` on the CONFIG route?** `woof go --restart <checkpoint>
   --health-debug` was refused: "--health-debug controls WRF-input execution; this CONFIG route would not consume it.
   Add --wrfinput DIR". The diagnosis above therefore comes from the saved output fields, not from WOOF's own health
   ledger.
4. **Is a per-domain opt-out of the snow analysis possible?** For example, keep SNODAS on the parent but not on the
   nest. Or is the environment switch the intended control?

## Also seen

- **Another RUC suite failed earlier on an L4:** `thompson-mp8-mynn-mynn-ruc-rte-rrtmgp-implemented-unverified-v1` (same
  domain and cycle) failed at 6:55:41 pm MST. Its launch log was not kept, so we cannot tell whether it is the same
  failure.
- **A 48 h single-domain 1 km Santa Fe run with the HRRR suite did not fail.** It was from an 18Z cycle. On
  a 1 km grid, cells with that much snow on ice-free frozen soil may simply not occur.
- **Available on request:** the d01 and d02 output (15-minute d02 frames), configs, namelists and launch logs from both
  runs.
