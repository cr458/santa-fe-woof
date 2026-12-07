# Deploying the Santa Fe WOOF Website on Cloudflare Pages

Zero servers, zero databases, zero Mapbox/API keys, **\$0/month** on Cloudflare Pages free tier (unlimited static bandwidth + 100k/day Pages Functions).

## Architecture

- **Static frontend (`web/v2/`):** HTML/JS/CSS + `palette.js` + `live_client.js` + static DEMs (`dem_region.png`, `dem_crest.png`). Deployed automatically by Cloudflare Pages on every push to `main`.
- **Edge Functions (`functions/api/`):**
  - `GET /api/data/*` — strictly allow-listed edge cache in front of Source Cooperative (`live/latest.json` `60 s` TTL; immutable `live/runs/<cycle>/*` `1 yr immutable` at Cloudflare Edge + browser cache for `<40 ms` cold / `0 ms` warm loads).
  - `GET /api/geocode?q=...` — Northern NM street-address & POI fallback (OSM Photon, zero API keys, `24 h` edge cache).
  - `GET /api/alerts` — active NWS alerts for Santa Fe (`35.687, -105.860`), cached `5 min` at the Cloudflare edge.
  - `GET /api/obs` — latest official NWS API current observations (`KSAF`, `SFWN5`, `KLAM`, `KLVS`, `KAXX`), cached `10 min` at the edge.
- **Live Forecast Data Plane (Source Cooperative):**
  - `https://data.source.coop/geovibes/aeromancy/forecasts/santa-fe-woof/live/latest.json` (`CORS: *`, `60 s` TTL)
  - `.../live/runs/<cycle>Z/` (immutable `1 km` + `333 m` PNG sprites, `points.json`, `trails.json`, `trails.geojson`)
  - `.../store.icechunk` (Icechunk v2 + Zarr v3 historical archive, lazy-loaded via `icechunk-js` + `zarrita`)
- Forecast cycles update **`2×/day`** via `.github/workflows/live_forecast.yml` **without rebuilding or redeploying the website**.

## 3-Step Cloudflare Pages Setup

1. **Connect Repo:** In [Cloudflare Dashboard](https://dash.cloudflare.com/) → **Workers & Pages → Create → Pages → Connect to Git**, select public repo **`cr458/santa-fe-woof`**.
2. **Build Settings:**
   - **Production branch:** `main`
   - **Framework preset:** `None`
   - **Build command:** *(leave empty)*
   - **Build output directory:** `web/v2`
   - Cloudflare automatically picks up `/functions/api/{alerts,obs,geocode}.js` and `/functions/api/data/[[path]].js` from the repo root alongside `web/v2/`.
3. **Custom Domain (optional):** Under **Custom domains**, add your domain (Cloudflare Registrar is at-cost `~\$10/yr` with automatic TLS).

## Local Preview (with live `/api/alerts` and `/api/obs`)

```bash
npx wrangler pages dev web/v2 --port 8788
# Open http://localhost:8788/
# Test edge functions:
curl -s http://localhost:8788/api/alerts | jq '.count, .alerts[0].event'
curl -s http://localhost:8788/api/obs | jq '.stations[] | {id, temp_f, wind_mph}'
curl -s "http://localhost:8788/api/geocode?q=404+Montezuma+Ave+Santa+Fe" | jq '.results[0]'
curl -sI http://localhost:8788/api/data/live/latest.json | grep -i cache-control
```
