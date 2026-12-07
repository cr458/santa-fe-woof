/**
 * Framework-agnostic live data client for Santa Fe WOOF (web/v2 & custom frontends).
 *
 * Reads immutable 1 km + 333 m nested forecast bundles directly from Source Cooperative
 * (`CORS: *`, HTTP 206, $0 egress) and optional Cloudflare Pages Functions (`/api/alerts`, `/api/obs`).
 *
 * Works both as an ES module (`import { loadLiveForecast } from "./live_client.js"`)
 * and as a classic script (`window.SFWoofLive`).
 */
const DEFAULT_ROOT =
  "https://data.source.coop/geovibes/aeromancy/forecasts/santa-fe-woof";

async function fetchJson(url, opts = {}) {
  const r = await fetch(url, { mode: "cors", ...opts });
  if (!r.ok) throw new Error(`HTTP ${r.status} for ${url}`);
  return r.json();
}

function resolveFreshness(initUtcIso) {
  if (!initUtcIso) return { age_hours: null, status: "unknown" };
  const ageH = (Date.now() - Date.parse(initUtcIso)) / 3.6e6;
  const status = ageH <= 14 ? "fresh" : ageH <= 24 ? "aging" : "stale";
  return { age_hours: Math.round(ageH * 10) / 10, status };
}

/**
 * Decode a value-encoded 8-bit greyscale PNG sprite sheet (`f_<field>.png`)
 * with zero color-space mutation and optional `frame0_sum` integrity verification.
 */
async function loadSpriteField(url, meta, grid) {
  const blob = await fetch(url, { mode: "cors" }).then((r) => {
    if (!r.ok) throw new Error(`HTTP ${r.status} for ${url}`);
    return r.blob();
  });
  const bmp = await createImageBitmap(blob, {
    colorSpaceConversion: "none",
    premultiplyAlpha: "none",
  });
  const canvas = document.createElement("canvas");
  canvas.width = bmp.width;
  canvas.height = bmp.height;
  const ctx = canvas.getContext("2d", { willReadFrequently: true });
  ctx.drawImage(bmp, 0, 0);
  bmp.close();
  const rgba = ctx.getImageData(0, 0, canvas.width, canvas.height).data;
  const n = canvas.width * canvas.height;
  const bytes = new Uint8Array(n);
  for (let i = 0; i < n; i++) bytes[i] = rgba[i * 4];

  if (typeof meta.frame0_sum === "number" && grid) {
    const f0 = grid.nx * grid.ny;
    let s = 0;
    for (let i = 0; i < f0; i++) s += bytes[i];
    if (s !== meta.frame0_sum) {
      console.warn(`[SFWoofLive] frame0_sum mismatch for ${url}: got ${s}, expected ${meta.frame0_sum}`);
    }
  }
  return {
    bytes,
    nx: canvas.width,
    ny: grid ? grid.ny : canvas.height,
    frames: grid ? Math.round(canvas.height / grid.ny) : 1,
    offset: meta.offset,
    scale: meta.scale,
    missing: meta.missing ?? 255,
    sample(frameIdx, lat, lon) {
      if (!grid) return null;
      const fx = (lon - grid.lon0) / grid.dlon - 0.5;
      const fy = (grid.lat1 - lat) / grid.dlat - 0.5;
      if (fx < -0.5 || fy < -0.5 || fx > grid.nx - 0.5 || fy > grid.ny - 0.5) return null;
      const base = frameIdx * grid.nx * grid.ny;
      const decode = (ix, iy) => {
        const b = bytes[base + iy * grid.nx + ix];
        return b === this.missing ? null : this.offset + this.scale * b;
      };
      if (meta.interp === "nearest") {
        const ix = Math.max(0, Math.min(grid.nx - 1, Math.round(fx)));
        const iy = Math.max(0, Math.min(grid.ny - 1, Math.round(fy)));
        return decode(ix, iy);
      }
      const x0 = Math.max(0, Math.min(grid.nx - 1, Math.floor(fx)));
      const y0 = Math.max(0, Math.min(grid.ny - 1, Math.floor(fy)));
      const x1 = Math.min(grid.nx - 1, x0 + 1);
      const y1 = Math.min(grid.ny - 1, y0 + 1);
      const dx = Math.max(0, Math.min(1, fx - x0));
      const dy = Math.max(0, Math.min(1, fy - y0));
      const v00 = decode(x0, y0), v10 = decode(x1, y0), v01 = decode(x0, y1), v11 = decode(x1, y1);
      if (v00 == null || v10 == null || v01 == null || v11 == null) return v00 ?? v10 ?? v01 ?? v11;
      return v00 * (1 - dx) * (1 - dy) + v10 * dx * (1 - dy) + v01 * (1 - dx) * dy + v11 * dx * dy;
    },
  };
}

/**
 * Load the active live forecast bundle metadata (`latest.json`, `d01` + `d02` manifests,
 * `points.json`, optional `trails.json` / `trails.geojson`, and optional `/api/alerts` & `/api/obs`).
 */
async function loadLiveForecast({
  rootUrl = DEFAULT_ROOT,
  apiBase = "",
  includeTrails = true,
  includeAlerts = true,
  includeObs = true,
} = {}) {
  const root = rootUrl.replace(/\/$/, "");
  const latest = await fetchJson(`${root}/live/latest.json`, { cache: "no-cache" });
  const runBase = (latest.base_url || `${root}/live/runs/${latest.cycle}`).replace(/\/$/, "");
  const freshness = resolveFreshness(latest.init_utc);

  const [d01, d02, points] = await Promise.all([
    fetchJson(`${runBase}/manifest.json`),
    latest.d02_manifest ? fetchJson(`${runBase}/nest/manifest.json`).catch(() => null) : Promise.resolve(null),
    fetchJson(`${runBase}/points.json`).catch(() => ({ points: [] })),
  ]);

  const opt = async (url) => {
    try {
      return await fetchJson(url);
    } catch {
      return null;
    }
  };

  const [trails, trailsGeojson, alerts, obs] = await Promise.all([
    includeTrails && d01.trails ? opt(`${runBase}/${d01.trails}`) : Promise.resolve(null),
    includeTrails && d01.trails_geojson ? opt(`${runBase}/${d01.trails_geojson}`) : Promise.resolve(null),
    includeAlerts ? opt(`${apiBase}/api/alerts`) : Promise.resolve(null),
    includeObs ? opt(`${apiBase}/api/obs`) : Promise.resolve(null),
  ]);

  return {
    latest,
    freshness,
    runBase,
    d01,
    d02,
    points: points?.points || [],
    trails: trails?.trails || [],
    trailsGeojson,
    alerts: alerts?.alerts || [],
    obs: obs?.stations || [],
    loadField(fieldKey, domain = "d01") {
      const m = domain === "d02" && d02 ? d02 : d01;
      const meta = m.fields?.[fieldKey];
      if (!meta) return Promise.resolve(null);
      const prefix = domain === "d02" && d02 ? `${runBase}/nest` : runBase;
      return loadSpriteField(`${prefix}/${meta.file}`, meta, m.grid);
    },
  };
}

const api = { DEFAULT_ROOT, loadLiveForecast, loadSpriteField, resolveFreshness };
if (typeof window !== "undefined") window.SFWoofLive = api;
export { DEFAULT_ROOT, loadLiveForecast, loadSpriteField, resolveFreshness };
export default api;
