# Santa Fe WOOF Operations Runbook (`ops/`)

Designed to run **off any temporary VM** using:
- **Compute (`--compute {colab-then-runpod, colab, runpod}`):**
  - **Primary:** Google Colab CLI (`T4` standard `1.32 CU/hr` + warm `sm_75` pack, upward fallback `T4 --high-mem` → `L4` `2.73 CU/hr`).
  - **Automatic Fallback / Alternative (`ops/runpod_runner.py`):** RunPod on-demand pod via ephemeral per-run Ed25519 SSH key (`NVIDIA RTX A5000` Secure `\$0.27/hr` → `RTX 4000 Ada` Secure `\$0.28/hr` → `RTX A5000` Community `\$0.16/hr` → `RTX 4090` Community `\$0.34/hr` → `RTX 4090` Secure `\$0.89/hr`, hard-capped by `--runpod-max-price 0.95`, guaranteed `podTerminate` in `finally`). Reuses the exact same already-staged Source Coop bundle and fresh post-sim STS token.
- **Public storage & serving:** Source Cooperative (`https://data.source.coop/geovibes/aeromancy/forecasts/santa-fe-woof/`).
  - Verified capabilities (7 Dec 2026): `CORS: *`, HTTP `206` byte-range, immediate `latest.json` visibility (`CF-Cache-Status: DYNAMIC`), inline HTML (`text/html; charset=utf-8`), 1-hour STS exchange via `https://data.source.coop/.sts`, and S3 conditional writes (`If-None-Match` / `If-Match` → `PreconditionFailed`).
- **Transactional archive:** **Icechunk v2 + Zarr v3** (`store.icechunk/`), readable directly in Python (`icechunk.http_storage`) and in browsers (`@earthmover/icechunk` WASM or `icechunk-js` + `zarrita`).

## 1. Persistent Source Cooperative Auth

**Never** use interactive `source-coop-cli` OAuth tokens for unattended jobs, and **never** commit API keys.

- **On a server/cron host:** Use a scoped Service Account (`geovibes--sf-woof`, read/write granted only on `geovibes/aeromancy`) + API key stored in `~/.config/source-coop/sf-woof.token` (`chmod 600`) and `~/.config/source-coop/env` (see `ops/env.example`).
  - Critical: `AWS_ENDPOINT_URL_STS=https://data.source.coop/.sts` (note `/.sts`!) and `unset AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN AWS_PROFILE` so existing shell AWS keys don't shadow `AWS_WEB_IDENTITY_TOKEN_FILE`.
  - Colab VMs **never** receive the permanent API key — `ops/mint_source_coop_sts.py` exchanges it locally for a **1-hour temporary STS token**.
- **On GitHub Actions:** Native GitHub OIDC token exchange in `.github/workflows/live_forecast.yml` (**zero static Source Coop secrets**).

## 2. Bucket Layout (`s3://geovibes/aeromancy/forecasts/santa-fe-woof/`)

```text
cache/woof-1.2.2/              # Open-licensed static cache + kernel_warm_pack (NO raw GLO-30, NO tokens)
  manifest.json                # SHA-256 checksums + restore paths + licence citations
  CGLC_MODIS_LCZ.tif           # 2.28 GB (CC BY 4.0)
  soilgrids_d02.tar.gz         # bbox subset (CC BY 4.0)
  wps_geog_sf_subset.tar.gz    # Minimal Santa Fe WPS_GEOG subset (26.47 MB / 23 files vs 26 GB global!)
  thompson_tables.tar.gz       # Classic Thompson mp8 tables (289.68 MB)
  thompson_wif.tar.gz          # Optional aerosol climatology, mp28 only (149.13 MB)
  woof_bridges_1.2.2.tar.gz    # Pinned rw_zarr / rw_soundings bridges (13.58 MB)
  cupy_kernels_sm75_fwdspeed.tar.gz  # Pre-compiled T4 sm_75 fast-libm NVRTC kernels (7.35 MB, 272 files)
live/
  latest.json                  # Atomic pointer overwritten LAST (Cache-Control: public, max-age=60)
  runs/YYYY/MM/<cycle>/        # Immutable site sprites, nest/ sprites, points.json, slim npz, provenance
  failed/<cycle>/              # Crash logs + last restart checkpoint (retained >= 7 days)
backfill/
  runs/YYYY/MM/<cycle>/        # Slim surface + static extracts & receipts
store.icechunk/                # Icechunk v2 + Zarr v3 repo:
  forecasts/{d01,d02}          #   (init_time, lead_time, y, x) shard=(1,49,sy,sx) inner=(1,49,32,32)
  analysis/{d01,d02}           #   (time, y, x) stitched hourly, shard=(8736,8,8) inner=(168,8,8)
  static/{d01,d02}             #   (y, x) HGT, LU_INDEX, XLAT, XLONG, CRS attrs
scores/
  verify.json                  # Rolling verification scoreboard (uses verified NWS SFWN5 coords!)
```

## 3. Querying the Public Icechunk Store

### Python (zero auth)
```python
import icechunk, zarr
storage = icechunk.http_storage(
    "https://data.source.coop/geovibes/aeromancy/forecasts/santa-fe-woof/store.icechunk"
)
repo = icechunk.Repository.open(storage)
session = repo.readonly_session(branch="main")
root = zarr.open_group(session.store, mode="r")
t2_latest = root["forecasts/d02/T2"]  # (init_time, lead_time, y, x) in Kelvin
t2_hist = root["analysis/d02/T2"]     # (time, y, x) in Kelvin — 1-yr x 8x8 shards
```

### Browser JavaScript (zero auth, pure TypeScript via `icechunk-js` + `zarrita`)
```javascript
import { IcechunkStore } from "icechunk-js";
import { open, get } from "zarrita";

const store = await IcechunkStore.open(
  "https://data.source.coop/geovibes/aeromancy/forecasts/santa-fe-woof/store.icechunk"
);
const arr = await open(store.resolve("/analysis/d02/T2"), { kind: "array" });
// Fast multi-year point history at pixel (iy, ix):
const series = await get(arr, [null, iy, ix]);
```

## 4. Common Commands

```bash
# Test Icechunk transactional writes + conflict detection + anonymous HTTP readback:
python3 ops/icechunk_store.py probe

# Initialize production Icechunk store (once physics config is frozen):
python3 ops/icechunk_store.py init

# Convert a nested run to web/v2 site sprites (1 km + 333 m nest/):
python3 ops/woof_to_site_nested.py \
  --d01-sfc d01_sfc.npz --d01-static d01_static.npz \
  --d02-sfc d02_sfc.npz --d02-static d02_static.npz \
  --out /tmp/site_out

# Dry-run the live scheduler:
python3 ops/run_live_scheduler.py --cycle latest --hours 48 --dry-run

# Check HRRRv4 backfill queue status (2,196 daily 12Z runs, newest -> oldest):
python3 ops/backfill_orchestrator.py status

# Run up to 10 backfill cycles stopping strictly above 500 CU:
python3 ops/backfill_orchestrator.py run --gpu L4 --min-cu-balance 500 --max-runs 10 --commit-icechunk
```

## 4b. Activating Unattended 2×/day Live Forecasts (GitHub Actions)

The workflow `.github/workflows/live_forecast.yml` runs **`woof go --prepare-only` on the free 4-vCPU GitHub Actions runner**, packs a slim `hrrr-hierarchy.tar.gz` (excluding the optional stock-WRF `wrf-native-input/` export, cutting transfer by 45%), streams it through Source Coop `staging/`, runs **`woof sim`** on Colab (`T4` primary → `T4 --high-mem` → `L4` upward fallback) with **zero GPU prep time** (`60.2 s` parallel fresh-T4 bootstrap, skipping the 2.28 GB `CGLC_MODIS_LCZ.tif` / `WPS_GEOG` / `soilgrids` downloads), mints a **second fresh 1-h STS token post-sim** (preventing 1-h STS expiry during ~1.85 h runs), stops the Colab VM immediately, then renders the full nested `web/v2` site bundle (`ops/woof_to_site_nested.py` with repo `web/v2/data`), appends + stitches `store.icechunk`, flips `live/latest.json` LAST, and deletes `staging/`.

- **Verified free-prep benchmark (7 Dec 2026, `docs/free_prep_benchmark.json`):** `78.0 s` warm / `83.0 s` cold GLO-30 for 6 h nested on 4 vCPUs (`147.2 MB` slim `tar.gz`) → projects `~5–6 min` & `~525 MB` for 48 h at **`0 CU`**, cutting `2×/day × 48 h` Colab T4 cost from **`~211 CU/mo` → `~147–155 CU/mo`** (**saving `~55–64 CU/mo`**!).
- **Static cache fix (`CGLC_MODIS_LCZ.tif.sha256.json`):** Uploaded the 235-byte sidecar to `cache/woof-1.2.2/manifest.json` (plus defensive writes in `ops/live_job.py` and `ops/run_live_scheduler.py`) so fresh VMs never re-download the 2.28 GB Zenodo GeoTIFF.

1. **Source Coop OIDC trust (zero static Source Coop secrets):** In Source Coop (`geovibes` → Service Accounts → `geovibes--sf-woof`), add a GitHub Actions OIDC trust for `cr458/santa-fe-woof` (`ref: refs/heads/main`).
2. **Colab CLI OAuth secret:** Pipe your local Colab CLI keyring token directly into GitHub Actions secret `COLAB_OAUTH_TOKEN_JSON` (never printed to stdout):
   ```bash
   ~/.local/share/uv/tools/google-colab-cli/bin/python -c \
     'import keyring; print(keyring.get_password("google-colab-cli", "oauth_token") or "")' \
     | gh secret set COLAB_OAUTH_TOKEN_JSON --repo cr458/santa-fe-woof
   ```
   *(Verified `KEYRING_SERVICE_NAME = "google-colab-cli"` and `KEYRING_USERNAME = "oauth_token"` in `colab_cli/auth.py`; `.github/workflows/live_forecast.yml` writes it to `~/.config/colab-cli/token.json` with `PYTHON_KEYRING_BACKEND=keyring.backends.fail.Keyring`.)*
3. **Test & enable schedule:** Run **Actions → Live Santa Fe WOOF Forecast (2x/day) → Run workflow** manually once (`hours=24` or `48`, `flip_latest=false` first), then uncomment `schedule: - cron: "20 1,13 * * *"` (`01:20Z` & `13:20Z` ≈ `6:20 am` & `6:20 pm MST`).

## 5. Key Data Integrity Notes

- **Verified `SFWN5` (Santa Fe Watershed RAWS) location:** `35.68686°N, -105.86031°W, 2,361.9 m` (official NWS API, matches MADIS `2,362 m` and 30 m DEM `2,358 m`; supersedes stale IEM `NM_DCP` entry `35.6739, -105.8664, 2,600 m`). See `ops/stations_registry.py`.
- **SNOTEL 08 UTC drop:** drop the 08 UTC value (daily mean, not instantaneous).
- **NBM GRIB2 scanning:** odd rows are boustrophedon-flipped and must be reversed when decoding.
- **`SNOWFALLAC` units:** WRF/WOOF writes accumulated snowfall in **`mm`** (not meters).
- **Detached Colab execution & `≤10 min` heartbeat:** always launch long `woof go` jobs via `Popen(..., start_new_session=True)` (gzip+base64 script uploads), **AND** issue a lightweight `colab exec` heartbeat at least every **8–10 minutes**. Colab's idle reaper terminates runtimes after ~20–25 min without Jupyter kernel activity even when a detached background process holds the GPU at 100%.
- **Verified fresh-VM bootstrap:** parallel `uv` install of `recast-woof[all-cu12]==1.2.2` (`71.6 s`) overlapped with public Source Coop cache restore (`65.1 s`, SHA-256 verified) + `apply_woof_speed_patches.py apply` + `woof check` (`14.2 s`) completes in **`87.4 s`** (`8.5×` faster than `~738 s` cold setup, no Zenodo dependency, no raw GLO-30 tiles).
- **Upstream WOOF 1.2.2 nested crash fix:** stock `GPUWM_FWD_SPEED=1` (`WOOF_REGIONAL_PHY_PREP_REUSE=1`) crashes nested runs at step 0 with `KeyError: "scratch slot 'physics_prep_layer' has no lifetime audit row"` (`woof/core/preflight.py:9320`). Always pass `--patch-script patches/apply_woof_speed_patches.py` to `ops/live_job.py`.
- **Verified `--speed-tier` presets (`ops/live_job.py`, measured on Colab T4 `1.32 CU/hr`):**
  - `near-exact` (`dt=5/1.67 s, ns=4, bldt=0`, `GPUWM_FWD_SPEED=1 + GPUWM_SMAG_W_STRESS_CACHE=1 + SF_PATCH_*`): `1.38×` calm (`1.46×` with `--use-graph` bit-exact!) / `1.40×` tornado (`T2 r=0.9994`, `UH 0.0 km` shift).
  - `balanced` (**recommended default**, `dt=8/2.67 s, ns=6, bldt=0, SF_D02_DIFF_EVERY=3`): `2.24×` calm (`T2 RMSE 0.127 K`) / `2.78×` tornado (`T2 RMSE 0.375 K`, `UH 1.69 km` shift).
  - `fast` (`dt=10/3.33 s, ns=6, bldt=0, SF_D02_DIFF_EVERY=3`): `2.66×` calm (`T2 RMSE 0.169 K`) / `3.43×` tornado (`T2 RMSE 0.482 K`, `UH −1.6%, 2.73 km` shift).
  - `turbo` (`dt=10/3.33 s, ns=6, bldt=0.5, d01+d02 diff/3, d02 mp/3, adv=3`): `3.08×` calm (`T2 RMSE 0.444 K`) / `3.83×` tornado (damps peak `UH` by `−29.8%` — avoid on severe days).
  - **Keep `bldt = 0.0`:** raising `bldt` to `0.25–0.50` min saves only `~2%` wall time while degrading calm `T2 RMSE` `2.1–2.9×` and `U10 RMSE` `3.1–5.0×`.
  - **Day-1 333 m / Day-2 1 km (`1.60×` extra 48 h speedup):** WOOF 1.2.2 `clock.py:1066` requires periodic interior schedules (rejecting mid-run `SF_D02_END_SECONDS`); implement as a clean 2-stage restart (`0–24 h` nested → `24–48 h` `d01`-only).
- **HRRR mirror:** AWS S3 (`--transport s3`, `29.6 MiB/s`) is 23% faster than GCS (`24.1 MiB/s`) from Colab `euw4a0`.
- **IEM ASOS / HADS rate limit:** batch all ASOS stations (`SAF, LAM, LVS, AXX`) into a single request and sleep `≥2.5 s` before hitting `hads.py` to avoid `HTTP 429`.
