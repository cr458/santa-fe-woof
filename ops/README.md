# Santa Fe WOOF Operations Runbook (`ops/`)

Designed to run **off any temporary VM** using:
- **Compute:** Google Colab CLI (`L4` primary `2.73 CU/hr`, `T4` standard fallback `1.32 CU/hr`), optional RunPod fallback.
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
  wps_geog_sf_subset.tar.gz    # Minimal Santa Fe WPS_GEOG tiles (~63 MB vs 26 GB global!)
  thompson_tables.tar.gz       # Classic Thompson mp8 tables
  thompson_wif.tar.gz          # Optional aerosol climatology (mp28 only)
  woof_bridges_1.2.2.tar.gz    # Pinned rw_zarr / rw_soundings bridges
  cupy_kernels_<sm>_*.tar.gz   # Optional pre-compiled fast-libm NVRTC kernels per GPU arch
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

## 5. Key Data Integrity Notes

- **Verified `SFWN5` (Santa Fe Watershed RAWS) location:** `35.68686°N, -105.86031°W, 2,361.9 m` (official NWS API, matches MADIS `2,362 m` and 30 m DEM `2,358 m`; supersedes stale IEM `NM_DCP` entry `35.6739, -105.8664, 2,600 m`). See `ops/stations_registry.py`.
- **SNOTEL 08 UTC drop:** drop the 08 UTC value (daily mean, not instantaneous).
- **NBM GRIB2 scanning:** odd rows are boustrophedon-flipped and must be reversed when decoding.
- **`SNOWFALLAC` units:** WRF/WOOF writes accumulated snowfall in **`mm`** (not meters).
- **Detached Colab execution:** always launch long `woof go` jobs via `Popen(..., start_new_session=True)` and poll logs, since long `colab exec` websockets can drop.
