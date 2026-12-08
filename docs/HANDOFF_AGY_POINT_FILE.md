# Hand-off to the Antigravity session: a point file per run, for /api/forecast

The site now has a JSON forecast endpoint for programs and AI agents (`functions/api/forecast.js`, documented in
`web/v2/llms.txt`). The twelve named points are served from `points.json`. Any other spot has to be read from the
grids. Decoding the PNG sprites in the function costs about 10 ms of CPU per field (about 110 ms for a spot), but
Cloudflare's free plan allows 10 ms per request. So the endpoint asks the pipeline for one extra file per grid,
arranged for point reads. Until a run has it, other spots answer 503. Nothing on the page changes.

## What to write

In `ops/woof_to_site_nested.py`, `emit_grid_sprites()`, next to the sprites (d01 in the run folder, d02 in `nest/`):

- **`point.bin`**: uint8, cell-major. For cell `c = iy * nx + ix` (row 0 north, the sprites' order), one block of
  `1 + F * T` bytes:
  - byte 0: the model ground, in `elev.png`'s encoding (offset 4000, scale 40, 255 missing);
  - then, for each field in the order of `point.fields`, its `T` hourly bytes (frame 0 first), in that field's
    sprite encoding (offset, scale, 255 missing).

  The bytes are the sprites' own bytes, rearranged.
- **In the grid's manifest** (`manifest.json` and `nest/manifest.json`):
  ```json
  "point": {"file": "point.bin", "fields": ["t2", "wspd", "..."], "frames": 49, "block_bytes": 540,
            "layout": "cell-major: for cell iy*nx+ix (row 0 north) one block: model ground (elev encoding), then each field's frames in 'fields' order, in that field's sprite encoding"}
  ```

Sizes: d01 142 × 120 × 540 bytes is about 9.2 MB, and the nest 132 × 150 × 540 is about 10.7 MB. The function reads
two small byte ranges of it per request; Source Cooperative serves ranges (checked: HTTP 206).

## A sketch, inside `emit_grid_sprites()` after the sprite loop

```python
# point file for /api/forecast: the sprites' bytes, cell-major (see docs/HANDOFF_AGY_POINT_FILE.md)
cube = np.stack([np.where(np.isfinite(s := np.stack(g[k])), np.clip(np.round((s - ENC[k][3]) / ENC[k][4]), 0, 254), 255)
                 .astype(np.uint8) for k in keys])                       # (F, T, ny, nx), same bytes as f_<k>.png
blk = np.concatenate([eb[:, :, None], cube.transpose(2, 3, 0, 1).reshape(ny, nx, len(keys) * nt)], axis=2)
(out_dir / "point.bin").write_bytes(np.ascontiguousarray(blk, dtype=np.uint8).tobytes())
point_meta = {"file": "point.bin", "fields": keys, "frames": nt, "block_bytes": 1 + len(keys) * nt,
              "layout": "cell-major: for cell iy*nx+ix (row 0 north) one block: model ground (elev encoding), then each field's frames in 'fields' order, in that field's sprite encoding"}
```

Notes on the sketch:
- `eb` (the elev bytes) is computed after the loop today; compute it first.
- Return `point_meta` and write it into each grid's manifest as `"point"`.
- Reusing each field's `b` from the sprite loop (reshaped to `(nt, ny, nx)`) avoids encoding twice.

A tested reference that builds the same file from a finished run's sprites is
`scripts/make_point_bin.py` (it adds `point.bin` and the manifest block to a finished run folder; the logic is the lines above). The endpoint was tested against files made
that way for the 2026-12-08T12Z run. Its numbers match the page's own spot forecasts exactly.

## Upload and check

- Upload `point.bin` with the run's other files (same prefix, same cache rules).
- Add `.bin` to the `/api/data` allow-list only if the page ever needs it; the function reads Source Cooperative directly.
- Check after a run:
  ```
  curl -s "https://santa-fe-woof.pages.dev/api/forecast?lat=35.70&lon=-105.90&hours=2"
  ```
  It should answer 200, not 503.

Please don't edit `web/` or `functions/`; this is all on the pipeline's side.
