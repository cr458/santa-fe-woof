/**
 * Framework-agnostic live data, search, geolocation, and click-to-forecast client
 * for Santa Fe WOOF (`web/v2` & custom frontends).
 *
 * Features:
 *   - Progressive 2-stage loading: Stage 1 fetches tiny JSON metadata for <200 ms first paint;
 *     Stage 2 lazily prefetches PNG field sprites & DEMs in the background (deduplicated cache).
 *   - Instant 0-ms local search over 132+ Santa Fe neighborhoods, ZIP codes (87501-87508),
 *     villages, peaks, stations, coordinates (decimal & DMS), and all 27 curated trails,
 *     with optional debounced `/api/geocode` fallback for street addresses.
 *   - Smart `locateUser()` (browser GPS + instant local "Near <place>" reverse-lookup +
 *     nearest 3 trails + d02/d01 grid check + NWS fallback outside grid).
 *   - Interactive map click-to-forecast: `forecastAt(lat, lon)` extracts a complete 48-hour
 *     lapse-adjusted hourly forecast in <1 ms client-side (zero server calls), automatically
 *     preferring the 333 m `d02` nest inside Santa Fe / Sangres and `1 km d01` outside.
 *   - `sampleAtSync(lat, lon, fieldKey, frameIdx)` for 60 fps hover tooltips.
 *
 * Works as an ES module (`import { loadLiveForecast, searchLocations } from "./live_client.js"`)
 * and as a classic script (`window.SFWoofLive`).
 */
const DEFAULT_ROOT =
  "https://data.source.coop/geovibes/aeromancy/forecasts/santa-fe-woof";
const EDGE_DATA_ROOT = "/api/data";

const D01_BOUNDS = { lat0: 35.31, lat1: 36.39, lon0: -107.0, lon1: -105.07 };
const D02_BOUNDS = { lat0: 35.49, lat1: 35.94, lon0: -106.13, lon1: -105.65 };
const LAPSE_F_PER_1000FT = 3.566;

const COMPASS_8 = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"];

function inBox(box, lat, lon) {
  return (
    Number.isFinite(lat) &&
    Number.isFinite(lon) &&
    lat >= box.lat0 &&
    lat <= box.lat1 &&
    lon >= box.lon0 &&
    lon <= box.lon1
  );
}

function gridForCoord(lat, lon, d01Box = D01_BOUNDS, d02Box = D02_BOUNDS) {
  if (d02Box && inBox(d02Box, lat, lon)) return "d02";
  if (d01Box && inBox(d01Box, lat, lon)) return "d01";
  return "outside";
}

function haversineMi(lat1, lon1, lat2, lon2) {
  const R = 3958.7613;
  const p1 = (lat1 * Math.PI) / 180;
  const p2 = (lat2 * Math.PI) / 180;
  const dp = ((lat2 - lat1) * Math.PI) / 180;
  const dl = ((lon2 - lon1) * Math.PI) / 180;
  const a =
    Math.sin(dp / 2) ** 2 + Math.cos(p1) * Math.cos(p2) * Math.sin(dl / 2) ** 2;
  return 2 * R * Math.asin(Math.min(1, Math.sqrt(a)));
}

function compassBearing(lat1, lon1, lat2, lon2) {
  const p1 = (lat1 * Math.PI) / 180;
  const p2 = (lat2 * Math.PI) / 180;
  const dl = ((lon2 - lon1) * Math.PI) / 180;
  const y = Math.sin(dl) * Math.cos(p2);
  const x = Math.cos(p1) * Math.sin(p2) - Math.sin(p1) * Math.cos(p2) * Math.cos(dl);
  const deg = ((Math.atan2(y, x) * 180) / Math.PI + 360) % 360;
  return COMPASS_8[Math.floor((deg + 22.5) / 45) % 8];
}

function windChillF(tF, mph) {
  if (!Number.isFinite(tF) || !Number.isFinite(mph)) return tF ?? null;
  if (tF > 50 || mph < 3) return tF;
  const v16 = mph ** 0.16;
  return 35.74 + 0.6215 * tF - 35.75 * v16 + 0.4275 * tF * v16;
}

function lapseAdjustF(tF, modelGroundFt, realGroundFt, lapse = LAPSE_F_PER_1000FT) {
  if (!Number.isFinite(tF)) return null;
  if (!Number.isFinite(modelGroundFt) || !Number.isFinite(realGroundFt)) return tF;
  return tF + ((modelGroundFt - realGroundFt) * lapse) / 1000;
}

function nwsFallbackUrl(lat, lon) {
  return `https://forecast.weather.gov/MapClick.php?lat=${lat.toFixed(4)}&lon=${lon.toFixed(4)}`;
}

function normText(s) {
  return String(s || "")
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .trim();
}

function resolveFreshness(initUtcIso) {
  if (!initUtcIso) return { age_hours: null, status: "unknown" };
  const ageH = (Date.now() - Date.parse(initUtcIso)) / 3.6e6;
  const status = ageH <= 14 ? "fresh" : ageH <= 24 ? "aging" : "stale";
  return { age_hours: Math.round(ageH * 10) / 10, status };
}

/**
 * Parse decimal or DMS coordinates, e.g.:
 *   "35.687, -105.938", "35.687 -105.938", "35.687N 105.938W", "35°41'13\"N 105°56'16\"W"
 */
function parseCoords(raw) {
  const s = String(raw || "").trim();
  if (!s) return null;

  // DMS: 35°41'13"N 105°56'16"W (seconds optional)
  const dmsRe =
    /^(\d{1,2})\s*[°d]\s*(\d{1,2})\s*['′m]?\s*(?:(\d{1,2}(?:\.\d+)?)\s*["″s]?)?\s*([NS])?\s*[,;\s]+\s*(-?\d{1,3})\s*[°d]\s*(\d{1,2})\s*['′m]?\s*(?:(\d{1,2}(?:\.\d+)?)\s*["″s]?)?\s*([EW])?$/i;
  const dm = s.match(dmsRe);
  if (dm) {
    let lat = +dm[1] + +dm[2] / 60 + (+dm[3] || 0) / 3600;
    let lon = Math.abs(+dm[5]) + +dm[6] / 60 + (+dm[7] || 0) / 3600;
    if ((dm[4] || "").toUpperCase() === "S") lat = -lat;
    if ((dm[8] || "").toUpperCase() === "W" || +dm[5] < 0 || !dm[8]) lon = -lon;
    if (lat >= -90 && lat <= 90 && lon >= -180 && lon <= 180) {
      return {
        lat: Math.round(lat * 1e5) / 1e5,
        lon: Math.round(lon * 1e5) / 1e5,
        label: `${Math.abs(lat).toFixed(4)}°${lat >= 0 ? "N" : "S"}, ${Math.abs(lon).toFixed(4)}°${lon >= 0 ? "E" : "W"}`,
      };
    }
  }

  // Decimal: 35.687, -105.938 or 35.687°N, 105.938°W
  const decRe =
    /^(-?\d{1,3}(?:\.\d+)?)\s*°?\s*([NS])?\s*[,;\s]+\s*(-?\d{1,3}(?:\.\d+)?)\s*°?\s*([EW])?$/i;
  const m = s.match(decRe);
  if (m) {
    let lat = +m[1];
    let lon = +m[3];
    if ((m[2] || "").toUpperCase() === "S") lat = -Math.abs(lat);
    if ((m[4] || "").toUpperCase() === "W") lon = -Math.abs(lon);
    // Handle lon,lat paste or omitted minus sign in Western Hemisphere (NM)
    if (lat < 0 && lon > 0 && Math.abs(lat) > 90) [lat, lon] = [lon, lat];
    if (lon > 90 && lon <= 130 && !m[4]) lon = -lon;
    if (lat >= -90 && lat <= 90 && lon >= -180 && lon <= 180) {
      return {
        lat: Math.round(lat * 1e5) / 1e5,
        lon: Math.round(lon * 1e5) / 1e5,
        label: `${Math.abs(lat).toFixed(4)}°${lat >= 0 ? "N" : "S"}, ${Math.abs(lon).toFixed(4)}°${lon >= 0 ? "E" : "W"}`,
      };
    }
  }
  return null;
}

/**
 * Instant 0-ms local search across places, neighborhoods, ZIP codes, coordinates, and trails.
 */
function searchLocations(query, places = [], opts = {}) {
  const { limit = 8, includeTrails = true, d01Box = D01_BOUNDS, d02Box = D02_BOUNDS } = opts;
  const raw = String(query || "").trim();
  if (!raw) return [];

  const coords = parseCoords(raw);
  if (coords) {
    const in_d02 = inBox(d02Box, coords.lat, coords.lon);
    const in_d01 = inBox(d01Box, coords.lat, coords.lon);
    return [
      {
        slug: null,
        name: coords.label,
        subtitle: in_d02 ? "333 m Santa Fe nest" : in_d01 ? "1 km Northern NM grid" : "Outside forecast grid",
        kind: "coordinates",
        area: "Coordinates",
        lat: coords.lat,
        lon: coords.lon,
        elev_ft: null,
        point: null,
        trail_id: null,
        in_d02,
        in_d01,
        grid: in_d02 ? "d02" : in_d01 ? "d01" : "outside",
        source: "coords",
      },
    ];
  }

  const q = normText(raw);
  const tokens = q.split(/[\s,/#-]+/).filter(Boolean);
  const isZipQuery = /^\d{5}$/.test(q);
  const scored = [];

  for (const p of places) {
    if (!includeTrails && (p.kind === "trail" || p.trail_id)) continue;
    // name and aliases first; a match on the area alone ("Tesuque Valley") ranks after every direct match
    const fields = [p.name, ...(p.aliases || [])].filter(Boolean).map(normText);
    const area = p.area ? normText(p.area) : "";
    const joined = [...fields, area].join(" ");

    let score = 99;
    if (fields.some((f) => f === q)) {
      score = isZipQuery && p.kind === "zip" ? 0 : 1;
    } else if (fields.some((f) => f.startsWith(q))) {
      score = 2;
    } else if (fields.some((f) => f.split(/[\s,()/#-]+/).some((w) => w.startsWith(q)))) {
      score = 3;
    } else if (tokens.length > 1 && tokens.every((t) => joined.includes(t))) {
      score = 4;
    } else if (q.length >= 4 && fields.some((f) => f.includes(q))) {
      // inside a word only from four letters: "asp" should not find "don gaspar"
      score = 5;
    } else if (area && area.split(/[\s,()/#-]+/).some((w) => w.startsWith(q))) {
      score = 6;
    }

    if (score < 99) {
      const in_d02 = typeof p.in_d02 === "boolean" ? p.in_d02 : inBox(d02Box, p.lat, p.lon);
      const in_d01 = typeof p.in_d01 === "boolean" ? p.in_d01 : inBox(d01Box, p.lat, p.lon);
      // Slight tie-breaker favoring 333 m nest & curated named points
      const tie = (in_d02 ? 0 : in_d01 ? 0.2 : 0.6) + (p.point ? 0 : 0.05);
      scored.push([score + tie, p, in_d02, in_d01]);
    }
  }

  scored.sort((a, b) => a[0] - b[0]);
  return scored.slice(0, limit).map(([, p, in_d02, in_d01]) => ({
    slug: p.slug || null,
    name: p.name,
    subtitle: [p.area, p.elev_ft ? `${p.elev_ft.toLocaleString()} ft` : null]
      .filter(Boolean)
      .join(" · "),
    kind: p.kind || "place",
    area: p.area || null,
    lat: p.lat,
    lon: p.lon,
    elev_ft: p.elev_ft ?? null,
    high_point_ft: p.high_point_ft ?? null,
    distance_mi: p.distance_mi ?? null,
    activities: p.activities || null,
    point: p.point || null,
    trail_id: p.trail_id || null,
    in_d02,
    in_d01,
    grid: in_d02 ? "d02" : in_d01 ? "d01" : "outside",
    source: "local",
  }));
}

/**
 * Street-address & POI fallback geocoder via Cloudflare Pages Function `/api/geocode`.
 */
async function geocodeRemote(query, { apiBase = "", signal } = {}) {
  const q = String(query || "").trim();
  if (q.length < 3) return { ok: true, results: [], attribution: null };
  try {
    const base = apiBase.replace(/\/$/, "");
    const r = await fetch(`${base}/api/geocode?q=${encodeURIComponent(q)}`, { signal });
    if (!r.ok) return { ok: false, results: [], status: r.status };
    const data = await r.json();
    const results = (data.results || []).map((item) => ({
      slug: null,
      name: item.name,
      subtitle: item.subtitle || "",
      kind: item.kind || "address",
      area: item.subtitle || null,
      lat: item.lat,
      lon: item.lon,
      elev_ft: null,
      point: null,
      trail_id: null,
      in_d02: Boolean(item.in_d02),
      in_d01: Boolean(item.in_d01),
      grid: item.in_d02 ? "d02" : item.in_d01 ? "d01" : "outside",
      source: item.source || "osm-photon",
    }));
    return { ok: Boolean(data.ok), results, attribution: data.attribution || null };
  } catch (err) {
    if (err && err.name === "AbortError") throw err;
    return { ok: false, results: [], error: String(err) };
  }
}

/** A query that starts like a street address ("1200 Canyon Rd"): a house number, then a word. */
const ADDRESS_QUERY = /^\d+\s+\S/;
const isAddressQuery = (query) => ADDRESS_QUERY.test(String(query || "").trim());
const isAddressHit = (r) => r.kind === "address" || r.source === "us-census";

/**
 * Unified search: returns instant local hits immediately, and only queries `/api/geocode`
 * when local hits are sparse (< remoteMinLocal) and the query isn't raw coordinates.
 * A street-address query always goes to `/api/geocode` (its words match local places too),
 * and street-address matches (US Census) are listed first.
 */
async function searchLocationsAsync(query, places = [], opts = {}) {
  const { limit = 8, remoteMinLocal = 3, apiBase = "", signal, includeTrails = true } = opts;
  const local = searchLocations(query, places, { limit, includeTrails });
  const address = isAddressQuery(query);
  if (parseCoords(query) || String(query || "").trim().length < 3 || (local.length >= remoteMinLocal && !address)) {
    return { results: local, remoteUsed: false, attribution: null };
  }
  const remote = await geocodeRemote(query, { apiBase, signal });
  const seen = new Set(local.map((x) => `${normText(x.name)}|${x.lat.toFixed(2)}|${x.lon.toFixed(2)}`));
  const merged = [...local];
  for (const r of remote.results || []) {
    const key = `${normText(r.name)}|${r.lat.toFixed(2)}|${r.lon.toFixed(2)}`;
    if (!seen.has(key)) {
      seen.add(key);
      merged.push(r);
    }
  }
  const ranked = [...merged.filter(isAddressHit), ...merged.filter((r) => !isAddressHit(r))];
  return {
    results: ranked.slice(0, limit),
    remoteUsed: true,
    attribution: remote.attribution || null,
  };
}

/**
 * 0-ms local reverse geocoder: turns any clicked map point or GPS fix into a natural Santa Fe label.
 */
function nearestPlace(lat, lon, places = [], { excludeKinds = ["zip", "trail"] } = {}) {
  const exclude = new Set(excludeKinds);
  let best = null;
  let bestMi = Infinity;
  for (const p of places) {
    if (exclude.has(p.kind)) continue;
    const d = haversineMi(lat, lon, p.lat, p.lon);
    if (d < bestMi) {
      bestMi = d;
      best = p;
    }
  }
  if (!best) {
    return {
      place: null,
      dist_mi: null,
      bearing: null,
      label: `${lat.toFixed(4)}°N, ${Math.abs(lon).toFixed(4)}°W`,
    };
  }
  const dist_mi = Math.round(bestMi * 10) / 10;
  const bearing = compassBearing(best.lat, best.lon, lat, lon);
  let label;
  if (bestMi < 0.35) {
    label = best.name;
  } else if (bestMi < 5.0) {
    label = `Near ${best.name} (${dist_mi.toFixed(1)} mi ${bearing})`;
  } else {
    label = `${dist_mi.toFixed(1)} mi ${bearing} of ${best.name}`;
  }
  return { place: best, dist_mi, bearing, label };
}

/**
 * Find the N nearest trails (works with either live `trails.json` objects or `places.json` trail entries).
 */
function nearestTrails(lat, lon, trailsOrPlaces = [], n = 3) {
  const list = [];
  for (const t of trailsOrPlaces) {
    const isLiveTrail = t && t.trailhead && Number.isFinite(t.trailhead.lat);
    const isPlaceTrail = t && (t.kind === "trail" || t.trail_id) && Number.isFinite(t.lat);
    if (!isLiveTrail && !isPlaceTrail) continue;
    const tLat = isLiveTrail ? t.trailhead.lat : t.lat;
    const tLon = isLiveTrail ? t.trailhead.lon : t.lon;
    const dist_mi = Math.round(haversineMi(lat, lon, tLat, tLon) * 10) / 10;
    list.push({ ...t, dist_mi });
  }
  list.sort((a, b) => a.dist_mi - b.dist_mi);
  return list.slice(0, n);
}

/**
 * Browser GPS helper with clean typed error reasons, 0-ms local reverse-lookup,
 * nearest 3 trails, and d02/d01 coverage check.
 */
function locateUser({
  places = [],
  trails = [],
  timeoutMs = 8000,
  maximumAgeMs = 300000,
  highAccuracy = true,
} = {}) {
  return new Promise((resolve) => {
    if (typeof navigator === "undefined" || !navigator.geolocation) {
      resolve({ ok: false, reason: "unsupported", message: "Geolocation is not supported in this browser." });
      return;
    }
    let settled = false;
    const finish = (val) => {
      if (settled) return;
      settled = true;
      clearTimeout(guard);
      resolve(val);
    };
    const guard = setTimeout(
      () => finish({ ok: false, reason: "timeout", message: "Location request timed out." }),
      timeoutMs + 1000,
    );
    try {
      navigator.geolocation.getCurrentPosition(
        (pos) => {
          const lat = Math.round(pos.coords.latitude * 1e5) / 1e5;
          const lon = Math.round(pos.coords.longitude * 1e5) / 1e5;
          const in_d02 = inBox(D02_BOUNDS, lat, lon);
          const in_d01 = inBox(D01_BOUNDS, lat, lon);
          const near = nearestPlace(lat, lon, places);
          const nearTrails = nearestTrails(lat, lon, trails.length ? trails : places, 3);
          finish({
            ok: true,
            lat,
            lon,
            accuracy_m: Math.round(pos.coords.accuracy || 0),
            in_d02,
            in_d01,
            grid: in_d02 ? "d02" : in_d01 ? "d01" : "outside",
            label: near.label,
            nearest_place: near,
            nearest_trails: nearTrails,
            nws_url: nwsFallbackUrl(lat, lon),
          });
        },
        (err) => {
          const code = err?.code;
          const reason =
            code === 1
              ? "permission_denied"
              : code === 2
                ? "position_unavailable"
                : code === 3
                  ? "timeout"
                  : "error";
          const message =
            reason === "permission_denied"
              ? "Location permission denied. Search by neighborhood, ZIP, trail, or click the map."
              : reason === "timeout"
                ? "GPS took too long to respond. Try again or pick a spot on the map."
                : "Could not determine your location.";
          finish({ ok: false, reason, message });
        },
        { enableHighAccuracy: highAccuracy, timeout: timeoutMs, maximumAge: maximumAgeMs },
      );
    } catch (err) {
      finish({ ok: false, reason: "error", message: String(err) });
    }
  });
}

/**
 * LocalStorage persistence for saved places and last-viewed location (safe in private/Node envs).
 */
const savedLocations = {
  _read(key, fallback) {
    try {
      if (typeof localStorage === "undefined") return fallback;
      const raw = localStorage.getItem(key);
      return raw ? JSON.parse(raw) : fallback;
    } catch {
      return fallback;
    }
  },
  _write(key, val) {
    try {
      if (typeof localStorage === "undefined") return false;
      localStorage.setItem(key, JSON.stringify(val));
      return true;
    } catch {
      return false;
    }
  },
  keyOf(loc) {
    if (!loc) return "";
    return loc.slug || loc.trail_id || `${Number(loc.lat).toFixed(3)},${Number(loc.lon).toFixed(3)}`;
  },
  get() {
    return this._read("sfwx.saved", []);
  },
  has(loc) {
    const k = this.keyOf(loc);
    return Boolean(k && this.get().some((x) => this.keyOf(x) === k));
  },
  add(loc, max = 8) {
    const k = this.keyOf(loc);
    const list = this.get().filter((x) => this.keyOf(x) !== k);
    list.unshift({
      name: loc.name || loc.label || "Pinned spot",
      lat: loc.lat,
      lon: loc.lon,
      slug: loc.slug || null,
      point: loc.point || null,
      trail_id: loc.trail_id || null,
      kind: loc.kind || "place",
    });
    return this._write("sfwx.saved", list.slice(0, max));
  },
  remove(locOrKey) {
    const k = typeof locOrKey === "string" ? locOrKey : this.keyOf(locOrKey);
    return this._write("sfwx.saved", this.get().filter((x) => this.keyOf(x) !== k));
  },
  getLast() {
    return this._read("sfwx.last", null);
  },
  setLast(loc) {
    if (!loc) return false;
    return this._write("sfwx.last", {
      name: loc.name || loc.label || "Pinned spot",
      lat: loc.lat,
      lon: loc.lon,
      slug: loc.slug || null,
      point: loc.point || null,
      trail_id: loc.trail_id || null,
      kind: loc.kind || "place",
    });
  },
};

async function fetchJson(url, opts = {}) {
  const { timeoutMs, ...fetchOpts } = opts;
  let timer = null;
  let ctrl = null;
  if (timeoutMs && !fetchOpts.signal && typeof AbortController !== "undefined") {
    ctrl = new AbortController();
    fetchOpts.signal = ctrl.signal;
    timer = setTimeout(() => ctrl.abort(), timeoutMs);
  }
  try {
    const r = await fetch(url, { mode: "cors", ...fetchOpts });
    if (!r.ok) throw new Error(`HTTP ${r.status} for ${url}`);
    return await r.json();
  } finally {
    if (timer) clearTimeout(timer);
  }
}

/**
 * Decode a value-encoded 8-bit greyscale PNG sprite sheet (`f_<field>.png` or `elev.png`)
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
  return buildSpriteSampler(bytes, canvas.width, grid ? grid.ny : canvas.height, meta, grid);
}

/**
 * Pure sampler wrapper around a decoded 8-bit sprite buffer (testable in Node too).
 */
function buildSpriteSampler(bytes, nx, ny, meta, grid) {
  const frames = grid ? Math.max(1, Math.round(bytes.length / (grid.nx * grid.ny))) : 1;
  const missing = meta.missing ?? 255;
  const offset = meta.offset ?? 0;
  const scale = meta.scale ?? 1;
  const interp = meta.interp || "linear";

  return {
    bytes,
    nx,
    ny,
    frames,
    offset,
    scale,
    missing,
    sample(frameIdx, lat, lon) {
      if (!grid || frameIdx < 0 || frameIdx >= frames) return null;
      const fx = (lon - grid.lon0) / grid.dlon - 0.5;
      const fy = (grid.lat1 - lat) / grid.dlat - 0.5;
      if (fx < -0.5 || fy < -0.5 || fx > grid.nx - 0.5 || fy > grid.ny - 0.5) return null;
      const base = frameIdx * grid.nx * grid.ny;
      const decode = (ix, iy) => {
        const b = bytes[base + iy * grid.nx + ix];
        return b === missing ? null : offset + scale * b;
      };
      if (interp === "nearest") {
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
      const v00 = decode(x0, y0);
      const v10 = decode(x1, y0);
      const v01 = decode(x0, y1);
      const v11 = decode(x1, y1);
      if (v00 == null || v10 == null || v01 == null || v11 == null) {
        return v00 ?? v10 ?? v01 ?? v11;
      }
      return (
        v00 * (1 - dx) * (1 - dy) +
        v10 * dx * (1 - dy) +
        v01 * (1 - dx) * dy +
        v11 * dx * dy
      );
    },
  };
}

/**
 * Decode a real-ground DEM PNG (`dem_crest.png` / `dem_region.png`, encoding: `feet = R*256 + G`).
 */
async function loadDemLayer(url, info) {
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
  const w = canvas.width;
  const h = canvas.height;
  const feet = new Float32Array(w * h);
  for (let i = 0; i < w * h; i++) {
    feet[i] = rgba[i * 4] * 256 + rgba[i * 4 + 1];
  }
  const [lon0, lat0, lon1, lat1] = info.bbox;
  return {
    w,
    h,
    bbox: info.bbox,
    feet,
    contains(lat, lon) {
      return lat >= lat0 && lat <= lat1 && lon >= lon0 && lon <= lon1;
    },
    sampleFt(lat, lon) {
      if (!this.contains(lat, lon)) return null;
      const ix = Math.max(0, Math.min(w - 1, ((lon - lon0) / (lon1 - lon0)) * (w - 1)));
      const iy = Math.max(0, Math.min(h - 1, ((lat1 - lat) / (lat1 - lat0)) * (h - 1)));
      const x0 = Math.floor(ix);
      const y0 = Math.floor(iy);
      const x1 = Math.min(w - 1, x0 + 1);
      const y1 = Math.min(h - 1, y0 + 1);
      const dx = ix - x0;
      const dy = iy - y0;
      return (
        feet[y0 * w + x0] * (1 - dx) * (1 - dy) +
        feet[y0 * w + x1] * dx * (1 - dy) +
        feet[y1 * w + x0] * (1 - dx) * dy +
        feet[y1 * w + x1] * dx * dy
      );
    },
  };
}

/**
 * Progressive live forecast loader.
 *
 * Stage 1 (awaited — fast <200 ms JSON metadata):
 *   `latest.json`, `d01` + `d02` manifests, `points.json`, `places.json`, `trails.json`.
 *   When `progressive: false` (default for backwards compatibility), also awaits `/api/alerts`,
 *   `/api/obs`, and `trails.geojson` in parallel (with a fast 2.5 s timeout on `/api/*`).
 *   When `progressive: true`, returns immediately after Stage 1 and resolves `auxReady` +
 *   background sprite prefetch asynchronously.
 */
async function loadLiveForecast({
  rootUrl = DEFAULT_ROOT,
  apiBase = "",
  placesUrl = undefined,
  includeTrails = true,
  includeTrailsGeojson = true,
  includeAlerts = true,
  includeObs = true,
  progressive = false,
  prefetch = true,
  prefetchFields = ["t2", "wspd", "gust", "snow", "precip"],
  apiTimeoutMs = 2500,
} = {}) {
  const root = rootUrl.replace(/\/$/, "");
  const isEdgeProxy = root.startsWith("/") || root.endsWith("/api/data");
  const latest = await fetchJson(`${root}/live/latest.json`, { cache: "no-cache" });
  const runBase = isEdgeProxy
    ? `${root}/live/runs/${latest.cycle}`
    : (latest.base_url || `${root}/live/runs/${latest.cycle}`).replace(/\/$/, "");
  const freshness = resolveFreshness(latest.init_utc);
  const resolvedPlacesUrl =
    placesUrl !== undefined ? placesUrl : typeof window !== "undefined" ? "./data/places.json" : null;

  const opt = async (url, opts) => {
    try {
      return await fetchJson(url, opts);
    } catch {
      return null;
    }
  };

  // Start aux calls in parallel right away (never block Wave 2 when progressive=true)
  const trailsGeoPromise =
    includeTrails && includeTrailsGeojson ? opt(`${runBase}/trails.geojson`) : Promise.resolve(null);
  const alertsPromise = includeAlerts
    ? opt(`${apiBase}/api/alerts`, { timeoutMs: apiTimeoutMs })
    : Promise.resolve(null);
  const obsPromise = includeObs
    ? opt(`${apiBase}/api/obs`, { timeoutMs: apiTimeoutMs })
    : Promise.resolve(null);

  // Stage 1 / Wave 2: ALL critical JSON metadata in ONE parallel round-trip (eliminates 3rd RTT)
  const [d01, d02, pointsData, trailsData, localPlacesData, runPlacesData] = await Promise.all([
    fetchJson(`${runBase}/manifest.json`),
    latest.d02_manifest ? opt(`${runBase}/nest/manifest.json`) : Promise.resolve(null),
    opt(`${runBase}/points.json`),
    includeTrails ? opt(`${runBase}/trails.json`) : Promise.resolve(null),
    resolvedPlacesUrl ? opt(resolvedPlacesUrl) : Promise.resolve(null),
    opt(`${runBase}/places.json`),
  ]);

  const places = (localPlacesData?.places?.length >= (runPlacesData?.places?.length || 0)
    ? localPlacesData?.places
    : runPlacesData?.places) || [];
  const points = pointsData?.points || [];
  const trails = trailsData?.trails || [];

  const pointsById = Object.fromEntries(points.map((p) => [p.id, p]));
  const trailsById = Object.fromEntries(trails.map((t) => [t.id, t]));
  const placesBySlug = Object.fromEntries(places.filter((p) => p.slug).map((p) => [p.slug, p]));

  const d01Box = d01?.grid || D01_BOUNDS;
  const d02Box = d02?.grid || D02_BOUNDS;
  const lapseRate = d01?.dem?.lapse_f_per_1000ft || LAPSE_F_PER_1000FT;

  // Deduplicated in-memory sprite & DEM caches (promises + resolved values for sync hover)
  const spritePromises = new Map();
  const spriteResolved = new Map();
  const demPromises = new Map();
  const demResolved = new Map();

  function loadField(fieldKey, domain = "d01") {
    const dom = domain === "d02" && d02 ? "d02" : "d01";
    const key = `${dom}:${fieldKey}`;
    if (spritePromises.has(key)) return spritePromises.get(key);
    const m = dom === "d02" ? d02 : d01;
    const meta = fieldKey === "elev" ? m.elev : m.fields?.[fieldKey];
    if (!meta || !meta.file) return Promise.resolve(null);
    const prefix = dom === "d02" ? `${runBase}/nest` : runBase;
    const p = loadSpriteField(`${prefix}/${meta.file}`, meta, m.grid)
      .then((s) => {
        spriteResolved.set(key, s);
        return s;
      })
      .catch((err) => {
        spritePromises.delete(key);
        throw err;
      });
    spritePromises.set(key, p);
    return p;
  }

  const staticBase = typeof window !== "undefined" ? "./data" : null;

  function loadDem(kind = "region") {
    if (demPromises.has(kind)) return demPromises.get(kind);
    const info = d01?.dem?.[kind] || {
      region: { file: "dem_region.png", bbox: [-107.0, 35.31, -105.07, 36.39], w: 696, h: 480 },
      crest: { file: "dem_crest.png", bbox: [-105.95632248749972, 35.665101848104676, -105.6236775125003, 35.93489815189532], w: 420, h: 420 },
    }[kind];
    if (!info || !info.file) return Promise.resolve(null);
    const urls = staticBase
      ? [`${staticBase}/${info.file}`, `${runBase}/${info.file}`]
      : [`${runBase}/${info.file}`];
    const p = (async () => {
      for (const u of urls) {
        try {
          const layer = await loadDemLayer(u, info);
          demResolved.set(kind, layer);
          return layer;
        } catch {
          // try next source
        }
      }
      demPromises.delete(kind);
      return null;
    })();
    demPromises.set(kind, p);
    return p;
  }

  function realGroundFtSync(lat, lon) {
    const crest = demResolved.get("crest");
    if (crest && crest.contains(lat, lon)) return crest.sampleFt(lat, lon);
    const region = demResolved.get("region");
    if (region && region.contains(lat, lon)) return region.sampleFt(lat, lon);
    return null;
  }

  async function realGroundFt(lat, lon) {
    const crestInfo = d01?.dem?.crest;
    if (crestInfo) {
      const [lon0, lat0, lon1, lat1] = crestInfo.bbox;
      if (lat >= lat0 && lat <= lat1 && lon >= lon0 && lon <= lon1) {
        const crest = await loadDem("crest");
        if (crest) return crest.sampleFt(lat, lon);
      }
    }
    const region = await loadDem("region");
    return region ? region.sampleFt(lat, lon) : null;
  }

  function pickDomain(lat, lon, domain = "auto") {
    if (domain === "d02" && d02 && inBox(d02Box, lat, lon)) return "d02";
    if (domain === "d01" && inBox(d01Box, lat, lon)) return "d01";
    if (domain === "auto") {
      if (d02 && inBox(d02Box, lat, lon)) return "d02";
      if (inBox(d01Box, lat, lon)) return "d01";
    }
    return "outside";
  }

  /**
   * Synchronous 60-fps point sampler for hover tooltips (returns null if sprite not yet loaded).
   */
  function sampleAtSync(lat, lon, fieldKey = "t2", frameIdx = 0, { domain = "auto", lapseAdjust = true } = {}) {
    const dom = pickDomain(lat, lon, domain);
    if (dom === "outside") return null;
    const sp = spriteResolved.get(`${dom}:${fieldKey}`) || (dom === "d02" ? spriteResolved.get(`d01:${fieldKey}`) : null);
    if (!sp) return null;
    let val = sp.sample(frameIdx, lat, lon);
    if (val == null) return null;
    if (lapseAdjust && fieldKey === "t2") {
      const elevSp = spriteResolved.get(`${dom}:elev`);
      const modelFt = elevSp ? elevSp.sample(0, lat, lon) : null;
      const realFt = realGroundFtSync(lat, lon);
      val = lapseAdjustF(val, modelFt, realFt, lapseRate);
    }
    return val;
  }

  /**
   * Interactive click-to-forecast: returns a complete lapse-adjusted 48-hour forecast for ANY
   * clicked `(lat, lon)` on the map, automatically using 333 m `d02` inside Santa Fe / Sangres
   * and `1 km d01` outside. Zero server calls once sprites are cached!
   */
  async function forecastAt(lat, lon, opts = {}) {
    const {
      domain = "auto",
      fields = ["t2", "wspd", "gust", "wdir", "snow", "snowd", "precip", "snowlvl", "sky", "rh", "dt2", "dsnow"],
      placeHint = null,
    } = opts;
    const dom = pickDomain(lat, lon, domain);
    const near = nearestPlace(lat, lon, places);
    const nearTrails = nearestTrails(lat, lon, trails.length ? trails : places, 3);
    const label = placeHint?.name || near.label;

    if (dom === "outside") {
      return {
        inside: false,
        lat,
        lon,
        grid: "outside",
        label,
        nearest_place: near,
        nearest_trails: nearTrails,
        nws_url: nwsFallbackUrl(lat, lon),
      };
    }

    const m = dom === "d02" ? d02 : d01;
    const availFields = fields.filter((k) => Boolean(m.fields?.[k]));

    // Load required sprites + model elevation + real DEM in parallel (instant if prefetched)
    const [realFt, elevSp, ...loaded] = await Promise.all([
      realGroundFt(lat, lon),
      loadField("elev", dom).catch(() => null),
      ...availFields.map((k) => loadField(k, dom).catch(() => null)),
    ]);
    const byKey = {};
    availFields.forEach((k, i) => {
      if (loaded[i]) byKey[k] = loaded[i];
    });

    const modelFt = elevSp ? elevSp.sample(0, lat, lon) : null;
    const finalRealFt = Number.isFinite(realFt) ? Math.round(realFt) : Number.isFinite(modelFt) ? Math.round(modelFt) : null;
    const finalModelFt = Number.isFinite(modelFt) ? Math.round(modelFt) : null;
    const lapse_f =
      Number.isFinite(modelFt) && Number.isFinite(realFt)
        ? Math.round(((modelFt - realFt) * lapseRate) / 100) / 10
        : 0;

    const hours = m.frame_hours || [];
    const series = {
      hours,
      t: [],
      wspd: [],
      gust: [],
      wdir: [],
      snow_acc: [],
      snow_hr: [],
      snow_depth: [],
      precip_acc: [],
      precip_hr: [],
      snowlvl: [],
      sky: [],
      rh: [],
      wchill: [],
      hrrr_t: [],
      hrrr_snow_acc: [],
    };

    const round1 = (v) => (Number.isFinite(v) ? Math.round(v * 10) / 10 : null);
    const round2 = (v) => (Number.isFinite(v) ? Math.round(v * 100) / 100 : null);

    for (let f = 0; f < hours.length; f++) {
      const rawT = byKey.t2 ? byKey.t2.sample(f, lat, lon) : null;
      const t = rawT != null ? lapseAdjustF(rawT, modelFt, realFt, lapseRate) : null;
      const wspd = byKey.wspd ? byKey.wspd.sample(f, lat, lon) : null;
      const gust = byKey.gust ? byKey.gust.sample(f, lat, lon) : null;
      const wdir = byKey.wdir ? byKey.wdir.sample(f, lat, lon) : null;
      const snow = byKey.snow ? byKey.snow.sample(f, lat, lon) : null;
      const snowd = byKey.snowd ? byKey.snowd.sample(f, lat, lon) : null;
      const precip = byKey.precip ? byKey.precip.sample(f, lat, lon) : null;
      const snowlvl = byKey.snowlvl ? byKey.snowlvl.sample(f, lat, lon) : null;
      const sky = byKey.sky ? byKey.sky.sample(f, lat, lon) : null;
      const rh = byKey.rh ? byKey.rh.sample(f, lat, lon) : null;
      const dt2 = byKey.dt2 ? byKey.dt2.sample(f, lat, lon) : null;
      const dsnow = byKey.dsnow ? byKey.dsnow.sample(f, lat, lon) : null;

      const prevSnow = f > 0 ? series.snow_acc[f - 1] : 0;
      const prevPrecip = f > 0 ? series.precip_acc[f - 1] : 0;

      series.t.push(round1(t));
      series.wspd.push(round1(wspd));
      series.gust.push(round1(gust));
      series.wdir.push(Number.isFinite(wdir) ? Math.round(wdir) : null);
      series.snow_acc.push(round2(snow));
      series.snow_hr.push(snow != null && prevSnow != null ? round2(Math.max(0, snow - prevSnow)) : null);
      series.snow_depth.push(round1(snowd));
      series.precip_acc.push(round2(precip));
      series.precip_hr.push(precip != null && prevPrecip != null ? round2(Math.max(0, precip - prevPrecip)) : null);
      series.snowlvl.push(Number.isFinite(snowlvl) ? Math.round(snowlvl) : null);
      series.sky.push(sky != null ? round2(Math.max(0, Math.min(1, sky))) : null);
      series.rh.push(Number.isFinite(rh) ? Math.round(rh) : null);
      series.wchill.push(t != null && wspd != null ? round1(windChillF(t, wspd)) : round1(t));
      series.hrrr_t.push(t != null && dt2 != null ? round1(t - dt2) : null);
      series.hrrr_snow_acc.push(snow != null && dsnow != null ? round2(Math.max(0, snow - dsnow)) : null);
    }

    const fin = (arr) => arr.filter(Number.isFinite);
    const ts = fin(series.t);
    const ws = fin(series.wspd);
    const gs = fin(series.gust);
    const wcs = fin(series.wchill);
    const sns = fin(series.snow_acc);
    const prs = fin(series.precip_acc);

    return {
      inside: true,
      lat: Math.round(lat * 1e5) / 1e5,
      lon: Math.round(lon * 1e5) / 1e5,
      grid: dom === "d02" ? "d02_333m" : "d01_1km",
      dx_km: m.grid?.dx_km || (dom === "d02" ? 0.333 : 1.0),
      label,
      real_ground_ft: finalRealFt,
      model_ground_ft: finalModelFt,
      lapse_f,
      nearest_place: near,
      nearest_trails: nearTrails,
      nws_url: nwsFallbackUrl(lat, lon),
      summary: {
        t_min_f: ts.length ? Math.min(...ts) : null,
        t_max_f: ts.length ? Math.max(...ts) : null,
        min_wchill_f: wcs.length ? Math.min(...wcs) : null,
        max_wind_mph: ws.length ? Math.max(...ws) : null,
        max_gust_mph: gs.length ? Math.max(...gs) : null,
        snow_total_in: sns.length ? sns[sns.length - 1] : 0,
        precip_total_in: prs.length ? prs[prs.length - 1] : 0,
      },
      series,
    };
  }

  /**
   * Stage 2 background prefetcher: warms primary field sprites + DEMs quietly after first paint.
   */
  function startPrefetch(fields = prefetchFields) {
    const run = () => {
      const doms = d02 ? ["d02", "d01"] : ["d01"];
      for (const dom of doms) {
        loadField("elev", dom).catch(() => {});
        for (const f of fields) loadField(f, dom).catch(() => {});
      }
      loadDem("crest").catch(() => {});
      loadDem("region").catch(() => {});
    };
    if (typeof requestIdleCallback === "function") {
      requestIdleCallback(run, { timeout: 1500 });
    } else if (typeof setTimeout === "function") {
      setTimeout(run, 50);
    }
  }

  const client = {
    latest,
    freshness,
    runBase,
    d01,
    d02,
    points,
    pointsById,
    places,
    placesBySlug,
    trails,
    trailsById,
    trailsGeojson: null,
    alerts: [],
    obs: [],
    loadField,
    loadDem,
    realGroundFt,
    realGroundFtSync,
    sampleAtSync,
    forecastAt,
    startPrefetch,
    getPoint: (id) => pointsById[id] || null,
    getTrail: (id) => trailsById[id] || null,
    getPlace: (slug) => placesBySlug[slug] || null,
    search: (q, opts) => searchLocations(q, places, opts),
    searchAsync: (q, opts) => searchLocationsAsync(q, places, { apiBase, ...opts }),
    nearestPlace: (lat, lon, opts) => nearestPlace(lat, lon, places, opts),
    nearestTrails: (lat, lon, n = 3) => nearestTrails(lat, lon, trails.length ? trails : places, n),
    locate: (opts) => locateUser({ places, trails, ...opts }),
    auxReady: null,
  };

  const auxReady = Promise.all([trailsGeoPromise, alertsPromise, obsPromise]).then(
    ([trailsGeojson, alertsData, obsData]) => {
      client.trailsGeojson = trailsGeojson;
      client.alerts = alertsData?.alerts || [];
      client.obs = obsData?.stations || [];
      return {
        trailsGeojson: client.trailsGeojson,
        alerts: client.alerts,
        obs: client.obs,
      };
    },
  );
  client.auxReady = auxReady;

  if (!progressive) {
    await auxReady;
  }
  if (prefetch && typeof createImageBitmap === "function") {
    startPrefetch();
  }

  return client;
}

const api = {
  DEFAULT_ROOT,
  EDGE_DATA_ROOT,
  D01_BOUNDS,
  D02_BOUNDS,
  LAPSE_F_PER_1000FT,
  loadLiveForecast,
  loadSpriteField,
  loadDemLayer,
  buildSpriteSampler,
  resolveFreshness,
  parseCoords,
  searchLocations,
  geocodeRemote,
  searchLocationsAsync,
  nearestPlace,
  nearestTrails,
  locateUser,
  savedLocations,
  haversineMi,
  windChillF,
  lapseAdjustF,
  nwsFallbackUrl,
  inBox,
  gridForCoord,
};
if (typeof window !== "undefined") window.SFWoofLive = api;

export {
  DEFAULT_ROOT,
  EDGE_DATA_ROOT,
  D01_BOUNDS,
  D02_BOUNDS,
  LAPSE_F_PER_1000FT,
  loadLiveForecast,
  loadSpriteField,
  loadDemLayer,
  buildSpriteSampler,
  resolveFreshness,
  parseCoords,
  searchLocations,
  geocodeRemote,
  searchLocationsAsync,
  nearestPlace,
  nearestTrails,
  locateUser,
  savedLocations,
  haversineMi,
  windChillF,
  lapseAdjustF,
  nwsFallbackUrl,
  inBox,
  gridForCoord,
};
export default api;
