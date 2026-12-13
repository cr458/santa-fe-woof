/**
 * Framework-agnostic live data, search, geolocation, and click-to-forecast client
 * for Santa Fe WOOF (`web/v2` & custom frontends).
 *
 * Round-2 enhancements:
 *   - Supports slim `boot-min.json` + deferred `boot-extra.json` (with transparent fallback to `boot.json` / `latest.json`).
 *   - Optional `deferPlaces` mode for instant above-the-fold first paint (`setPlaces` / `loadPlaces` on demand).
 *   - Client-side `Cache Storage` (`sfwx-r2-v1`) for immutable cycle-versioned Range reads (`frames.bin`, `point.bin`,
 *     `dem_*.bin`) so warm repeat visits render with 0 network bytes (server/edge remain uncached/unlogged for point/DEM).
 *
 * Works as an ES module (`import { loadLiveForecast, searchLocations } from "./live_client.js"`)
 * and as a classic script (`window.SFWoofLive`).
 */
const DEFAULT_ROOT =
  "https://data.source.coop/geovibes/aeromancy/forecasts/santa-fe-woof";
const EDGE_DATA_ROOT = "/api/data";
const CACHE_NAME = "sfwx-r2-v1";

function u8ToB64(u8) {
  let s = "";
  for (let i = 0; i < u8.length; i += 8192) s += String.fromCharCode(...u8.subarray(i, i + 8192));
  return btoa(s);
}
function b64ToU8(b64, expectedLen) {
  const s = atob(b64);
  if (expectedLen && s.length !== expectedLen) return null;
  const out = new Uint8Array(s.length);
  for (let i = 0; i < s.length; i++) out[i] = s.charCodeAt(i);
  return out;
}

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

const WC3_POW = 3 ** 0.16;
function windChillF(tF, mph) {
  if (!Number.isFinite(tF) || !Number.isFinite(mph)) return tF ?? null;
  if (tF > 50 || mph <= 0) return tF;
  if (mph >= 3) {
    const v16 = mph ** 0.16;
    return Math.min(tF, 35.74 + 0.6215 * tF - 35.75 * v16 + 0.4275 * tF * v16);
  }
  const wc3 = Math.min(tF, 35.74 + 0.6215 * tF - 35.75 * WC3_POW + 0.4275 * tF * WC3_POW);
  return tF + (mph / 3) * (wc3 - tF);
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
async function loadSpriteField(url, meta, grid, priority = "auto") {
  const blob = await fetch(url, { mode: "cors", priority }).then((r) => {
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

async function inflateDeflateRaw(u8, expectedLen) {
  const ds = new DecompressionStream("deflate-raw");
  const w = ds.writable.getWriter();
  w.write(u8);
  w.close();
  const r = ds.readable.getReader();
  const chunks = [];
  let total = 0;
  for (;;) {
    const { done, value } = await r.read();
    if (done) break;
    chunks.push(value);
    total += value.length;
  }
  if (expectedLen != null && total !== expectedLen) {
    throw new Error(`frame size mismatch: got ${total}, expected ${expectedLen}`);
  }
  const raw = chunks.length === 1 ? chunks[0] : new Uint8Array(total);
  if (chunks.length !== 1) {
    let off = 0;
    for (const ch of chunks) {
      raw.set(ch, off);
      off += ch.length;
    }
  }
  return raw;
}

function paethUnfilterRaw(raw, nx, ny) {
  const expected = nx * ny;
  if (raw.length !== expected) throw new Error(`frame size mismatch: got ${raw.length}, expected ${expected}`);
  const out = new Uint8Array(expected);
  for (let y = 0; y < ny; y++) {
    const row = y * nx, prev = row - nx;
    for (let x = 0; x < nx; x++) {
      const a = x ? out[row + x - 1] : 0;
      const b = y ? out[prev + x] : 0;
      const c = x && y ? out[prev + x - 1] : 0;
      const p = a + b - c;
      const pa = Math.abs(p - a), pb = Math.abs(p - b), pc = Math.abs(p - c);
      const pr = pa <= pb && pa <= pc ? a : pb <= pc ? b : c;
      out[row + x] = (raw[row + x] + pr) & 255;
    }
  }
  return out;
}

/**
 * Inflate a raw-DEFLATE Paeth-filtered single-frame slice from `frames.bin` into exact 8-bit grid bytes.
 * Bit-for-bit identical to the corresponding frame of `f_<field>.png` (~1.3 ms at 4x CPU, zero canvas).
 */
async function decodePaethDeflateRaw(u8, nx, ny) {
  const raw = await inflateDeflateRaw(u8, nx * ny);
  return paethUnfilterRaw(raw, nx, ny);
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
async function loadDemLayer(url, info, priority = "auto") {
  const blob = await fetch(url, { mode: "cors", priority }).then((r) => {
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

function openLocalCache() {
  try {
    if (typeof window !== "undefined" && window.SF_CACHE) return window.SF_CACHE;
    if (typeof caches !== "undefined") return caches.open(CACHE_NAME).catch(() => null);
  } catch { /* private mode */ }
  return Promise.resolve(null);
}

function rangeCacheUrl(url, a, b) {
  try {
    if (typeof location !== "undefined") {
      const u = new URL(url, location.href);
      return `${u.toString()}${u.search ? "&" : "?"}__r=${a}-${b}`;
    }
  } catch { /* ignore */ }
  return null;
}

async function pruneLocalCache(activeCycle, activeRev = "") {
  if (!activeCycle) return;
  try {
    const cache = await openLocalCache();
    if (!cache) return;
    const keys = await cache.keys();
    const keepToken = `/runs/${activeCycle}/`;
    const revToken = activeRev ? `v=${activeRev}` : "";
    const keep = (req) => req.url.includes(keepToken) && (!revToken || req.url.includes(revToken));
    const stale = keys.filter((req) => !keep(req));
    if (stale.length) await Promise.all(stale.map((req) => cache.delete(req)));
    if (keys.length - stale.length > 80) {
      const rest = keys.filter(keep);
      await Promise.all(rest.slice(0, rest.length - 60).map((req) => cache.delete(req)));
    }
  } catch { /* quota / private mode */ }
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
  extraRunFiles = [],
  latestPromise = null,
  bootPromise = null,
  placesPromise = null,
  deferPlaces = false,
  fallbackPlaces = null,
  prefetchedRanges = null,
  spotApi = false,
} = {}) {
  const root = rootUrl.replace(/\/$/, "");
  const isEdgeProxy = root.startsWith("/") || root.endsWith("/api/data");
  const opt = async (url, opts) => {
    try {
      return await fetchJson(url, opts);
    } catch {
      return null;
    }
  };
  // Combined boot (live/boot-min.json, then live/boot.json): eliminates the serial latest -> manifest/points/places/
  // towns/rivers/verify/trails round-trip and collapses 8+ /api/data invocations into 1. Falls back transparently to
  // latest.json when absent.
  let boot = bootPromise === globalThis.SF_BOOT && globalThis.SF_BOOT_SYNC
    ? globalThis.SF_BOOT_SYNC
    : bootPromise ? await bootPromise.catch(() => null) : null;
  if (!boot && !latestPromise) {
    boot = await opt(`${root}/live/boot.json`, { cache: "no-cache" });
  }
  const isBootMin = Boolean(boot && boot.schema === "sfwx.boot-min/v1" && boot.latest && boot.d01);
  const isBootFull = Boolean(boot && boot.schema === "sfwx.boot/v1" && boot.latest && boot.d01);
  if (!isBootMin && !isBootFull) boot = null;

  const latest = boot
    ? boot.latest
    : (latestPromise && (await latestPromise.catch(() => null))) || (await fetchJson(`${root}/live/latest.json`, { cache: "no-cache" }));
  const runBase = isEdgeProxy
    ? `${root}/live/runs/${latest.cycle}`
    : (latest.base_url || `${root}/live/runs/${latest.cycle}`).replace(/\/$/, "");
  const runRev = (() => {
    const t = Date.parse(latest?.updated_utc || "");
    if (Number.isFinite(t) && t > 0) return String(Math.floor(t / 1000));
    return latest?.bundle_bytes ? String(latest.bundle_bytes) : "";
  })();
  const runKey = runRev ? `${latest.cycle}@${runRev}` : latest.cycle;
  const withRev = (u) => (isEdgeProxy && runRev ? `${u}${u.includes("?") ? "&" : "?"}v=${runRev}` : u);
  const freshness = resolveFreshness(latest.init_utc);
  const resolvedPlacesUrl =
    placesUrl !== undefined ? placesUrl : typeof window !== "undefined" ? "./data/places.json" : null;

  // Start aux calls in parallel right away (never block Wave 2 when progressive=true)
  const trailsGeoPromise =
    includeTrails && includeTrailsGeojson ? opt(withRev(`${runBase}/trails.geojson`)) : Promise.resolve(null);
  const alertsPromise = includeAlerts
    ? opt(`${apiBase}/api/alerts`, { timeoutMs: apiTimeoutMs })
    : Promise.resolve(null);
  const obsPromise = includeObs
    ? opt(`${apiBase}/api/obs`, { timeoutMs: apiTimeoutMs })
    : Promise.resolve(null);

  let d01, d02, pointsData, trailsData, places, extra;
  if (boot) {
    d01 = boot.d01;
    d02 = boot.d02 || null;
    pointsData = boot.points || null;
    trailsData = includeTrails ? (boot.trails || null) : null;
    places = boot.places?.places || [];
    if (isBootFull) {
      const bootMap = {
        "towns.json": boot.towns,
        "verify.json": boot.verify,
        "rivers.json": boot.rivers,
        "places.json": boot.places,
      };
      const missingExtra = extraRunFiles.filter((f) => bootMap[f] == null);
      const fetchedMissing = missingExtra.length
        ? await Promise.all(missingExtra.map((f) => opt(withRev(`${runBase}/${f}`))))
        : [];
      const fetchedByFile = Object.fromEntries(missingExtra.map((f, i) => [f, fetchedMissing[i]]));
      extra = Object.fromEntries(extraRunFiles.map((f) => [f, bootMap[f] ?? fetchedByFile[f] ?? null]));
    } else {
      extra = {};
    }
    if (!places.length) {
      const lp = placesPromise ? await placesPromise.catch(() => null) : null;
      if (lp?.places?.length) {
        places = lp.places;
      } else if (deferPlaces) {
        places = Array.isArray(fallbackPlaces) ? fallbackPlaces : [];
      } else {
        const lp2 = resolvedPlacesUrl ? await opt(resolvedPlacesUrl) : null;
        places = lp2?.places || [];
        if (!places.length) {
          const rp = await opt(withRev(`${runBase}/places.json`));
          places = rp?.places || [];
        }
      }
    }
  } else {
    // Stage 1 / Wave 2 fallback: ALL critical JSON metadata in ONE parallel round-trip
    const [d01_, d02_, pointsData_, trailsData_, localPlacesData, ...extraData] = await Promise.all([
      fetchJson(withRev(`${runBase}/manifest.json`)),
      latest.d02_manifest ? opt(withRev(`${runBase}/nest/manifest.json`)) : Promise.resolve(null),
      opt(withRev(`${runBase}/points.json`)),
      includeTrails ? opt(withRev(`${runBase}/trails.json`)) : Promise.resolve(null),
      resolvedPlacesUrl ? opt(resolvedPlacesUrl) : Promise.resolve(null),
      ...extraRunFiles.map((f) => opt(withRev(`${runBase}/${f}`))),
    ]);
    d01 = d01_;
    d02 = d02_;
    pointsData = pointsData_;
    trailsData = trailsData_;
    extra = Object.fromEntries(extraRunFiles.map((f, i) => [f, extraData[i]]));
    if (localPlacesData?.places?.length) {
      places = localPlacesData.places;
    } else {
      const runPlacesData = await opt(withRev(`${runBase}/places.json`));
      places = runPlacesData?.places || [];
    }
  }

  let points = pointsData?.points || [];
  let trails = trailsData?.trails || [];

  const pointsById = Object.fromEntries(points.map((p) => [p.id, p]));
  const trailsById = Object.fromEntries(trails.map((t) => [t.id, t]));
  const placesBySlug = Object.fromEntries(places.filter((p) => p.slug).map((p) => [p.slug, p]));

  const d01Box = d01?.grid || D01_BOUNDS;
  const d02Box = d02?.grid || D02_BOUNDS;
  const lapseRate = d01?.dem?.lapse_f_per_1000ft || LAPSE_F_PER_1000FT;

  // Deduplicated in-memory sprite, single-frame & DEM caches (promises + resolved values for sync hover)
  const spritePromises = new Map();
  const spriteResolved = new Map();
  const framePromises = new Map();
  const frameResolved = new Map();
  const noFrameRanges = new Set();
  const demPromises = new Map();
  const demResolved = new Map();
  // Precomputed cumulative byte offsets for each domain's frames.bin
  const frameOffsets = new Map();
  const cacheOpenP = openLocalCache();

  let bootExtraP = null;
  let bootExtraLoaded = !isBootMin;
  function loadBootExtra() {
    if (bootExtraLoaded) return Promise.resolve(null);
    if (bootExtraP) return bootExtraP;
    bootExtraP = (async () => {
      const ex = (await opt(withRev(`${runBase}/boot-extra.json`))) || (await opt(`${root}/live/boot-extra.json`));
      bootExtraLoaded = true;
      if (!ex) return null;
      if (ex.d01_frames) {
        d01.frames = ex.d01_frames;
        frameOffsets.delete("d01");
      }
      if (d02 && ex.d02_frames) {
        d02.frames = ex.d02_frames;
        frameOffsets.delete("d02");
      }
      if (ex.points?.points?.length) {
        points = ex.points.points;
        client.points = points;
        for (const pt of points) pointsById[pt.id] = pt;
      }
      if (includeTrails && ex.trails?.trails?.length) {
        trails = ex.trails.trails;
        client.trails = trails;
        for (const tr of trails) trailsById[tr.id] = tr;
      }
      if (ex.towns) extra["towns.json"] = ex.towns;
      if (ex.rivers) extra["rivers.json"] = ex.rivers;
      if (ex.verify) extra["verify.json"] = ex.verify;
      return ex;
    })();
    return bootExtraP;
  }

  let placesLoaded = Boolean(places.length && (!deferPlaces || !isBootMin));
  let placesLoadP = placesPromise || null;
  function setPlaces(arr) {
    if (!Array.isArray(arr) || !arr.length) return;
    places = arr;
    client.places = arr;
    for (const k of Object.keys(placesBySlug)) delete placesBySlug[k];
    for (const p of arr) if (p.slug) placesBySlug[p.slug] = p;
    placesLoaded = true;
  }
  function loadPlaces() {
    if (placesLoaded) return Promise.resolve(places);
    if (placesLoadP) {
      return placesLoadP.then((lp) => {
        if (lp?.places?.length) {
          setPlaces(lp.places);
          return places;
        }
        placesLoadP = null;
        return loadPlaces();
      });
    }
    placesLoadP = (async () => {
      const lp = resolvedPlacesUrl ? await opt(resolvedPlacesUrl) : null;
      if (lp?.places?.length) {
        setPlaces(lp.places);
        return lp;
      }
      const rp = await opt(withRev(`${runBase}/places.json`));
      if (rp?.places?.length) {
        setPlaces(rp.places);
        return rp;
      }
      return null;
    })();
    return placesLoadP.then(() => places);
  }

  // Shared Range reader that transparently reuses any range request already kicked off in <head>.
  async function fetchRangeBytes(url, a, b, priority = "high") {
    const pkey = `${url}#${a}-${b}`;
    if (prefetchedRanges && prefetchedRanges.has(pkey)) {
      const pre = await prefetchedRanges.get(pkey).catch(() => null);
      if (pre && pre.status === 206 && pre.buf && pre.buf.length === b - a + 1) return pre.buf;
      if (pre && pre.status && pre.status !== 206) {
        const err = new Error(`no range read (HTTP ${pre.status}) for ${url}`);
        err.noRange = true;
        throw err;
      }
    }
    const ck = rangeCacheUrl(url, a, b);
    const cache = ck ? await cacheOpenP : null;
    if (cache) {
      try {
        const hit = await cache.match(ck);
        if (hit) {
          const buf = new Uint8Array(await hit.arrayBuffer());
          if (buf.length === b - a + 1) return buf;
        }
      } catch { /* ignore */ }
    }
    const ctrl = typeof AbortController !== "undefined" ? new AbortController() : null;
    const r = await fetch(url, { mode: "cors", headers: { Range: `bytes=${a}-${b}` }, priority, signal: ctrl?.signal });
    if (r.status !== 206) {
      ctrl?.abort();
      const err = new Error(`no range read (HTTP ${r.status}) for ${url}`);
      err.noRange = true;
      throw err;
    }
    const buf = new Uint8Array(await r.arrayBuffer());
    if (buf.length !== b - a + 1) throw new Error(`short range read for ${url}`);
    if (cache && ck) {
      try {
        cache.put(ck, new Response(buf, { status: 200, headers: { "Content-Type": "application/octet-stream" } })).catch(() => {});
      } catch { /* quota */ }
    }
    return buf;
  }

  function getFrameRange(dom, fieldKey, frameIdx) {
    const m = dom === "d02" ? d02 : d01;
    const F = m?.frames;
    if (!F || F.codec !== "paeth-deflate-raw" || !F.file || !F.lens?.[fieldKey]) return null;
    let tbl = frameOffsets.get(dom);
    if (!tbl) {
      tbl = {};
      if (F.offsets) {
        for (const k of Object.keys(F.lens)) {
          const ls = F.lens[k];
          if (!Array.isArray(ls) || F.offsets[k] == null) continue;
          let off = F.offsets[k];
          const arr = new Array(ls.length);
          for (let i = 0; i < ls.length; i++) {
            arr[i] = [off, off + ls[i] - 1];
            off += ls[i];
          }
          tbl[k] = arr;
        }
      } else {
        let off = 0;
        for (const k of F.fields || Object.keys(F.lens)) {
          const ls = F.lens[k];
          if (!Array.isArray(ls)) continue;
          const arr = new Array(ls.length);
          for (let i = 0; i < ls.length; i++) {
            arr[i] = [off, off + ls[i] - 1];
            off += ls[i];
          }
          tbl[k] = arr;
        }
      }
      frameOffsets.set(dom, tbl);
    }
    const pair = tbl[fieldKey]?.[frameIdx];
    return pair ? { file: F.file, a: pair[0], b: pair[1] } : null;
  }

  function loadField(fieldKey, domain = "d01", priority = "auto") {
    const dom = domain === "d02" && d02 ? "d02" : "d01";
    const key = `${dom}:${fieldKey}`;
    if (spritePromises.has(key)) return spritePromises.get(key);
    const m = dom === "d02" ? d02 : d01;
    const meta = fieldKey === "elev" ? m.elev : m.fields?.[fieldKey];
    if (!meta || !meta.file) return Promise.resolve(null);
    const prefix = dom === "d02" ? `${runBase}/nest` : runBase;
    const p = loadSpriteField(withRev(`${prefix}/${meta.file}`), meta, m.grid, priority)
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

  /**
   * Fetch & decode a single forecast hour of a map field from `frames.bin` (~6-9 KB via Range + deflate-raw).
   * Falls back to `loadField` (full PNG sprite) if `frames.bin`, `DecompressionStream`, or HTTP ranges are unavailable.
   */
  function loadFieldFrame(fieldKey, domain = "d01", frameIdx = 0, priority = "high") {
    const dom = domain === "d02" && d02 ? "d02" : "d01";
    const m = dom === "d02" ? d02 : d01;
    const meta = m?.fields?.[fieldKey];
    const g = m?.grid;
    if (!meta || !g) return Promise.resolve(null);
    const full = spriteResolved.get(`${dom}:${fieldKey}`);
    if (full) {
      const n = g.nx * g.ny;
      return Promise.resolve({
        bytes: full.bytes.subarray(frameIdx * n, (frameIdx + 1) * n),
        nx: g.nx,
        ny: g.ny,
        offset: full.offset,
        scale: full.scale,
        missing: full.missing,
        frameIdx,
      });
    }
    const fkey = `${dom}:${fieldKey}:${frameIdx}`;
    if (framePromises.has(fkey)) return framePromises.get(fkey);

    const p = (async () => {
      if (!bootExtraLoaded && m?.frames && !m.frames.lens?.[fieldKey]) {
        await loadBootExtra();
      }
      const rng = !noFrameRanges.has(dom) && typeof DecompressionStream === "function" ? getFrameRange(dom, fieldKey, frameIdx) : null;
      if (!rng) {
        const sp = await loadField(fieldKey, dom, priority);
        if (!sp) return null;
        const n = g.nx * g.ny;
        return { bytes: sp.bytes.subarray(frameIdx * n, (frameIdx + 1) * n), nx: g.nx, ny: g.ny, offset: sp.offset, scale: sp.scale, missing: sp.missing, frameIdx };
      }
      const prefix = dom === "d02" ? `${runBase}/nest` : runBase;
      const url = withRev(`${prefix}/${rng.file}`);
      const pkey = `${url}#${rng.a}-${rng.b}`;
      let bytes = null;
      if (prefetchedRanges && prefetchedRanges.has(pkey)) {
        const pre = await prefetchedRanges.get(pkey).catch(() => null);
        if (pre && pre.status === 206 && pre.inflated) bytes = paethUnfilterRaw(pre.inflated, g.nx, g.ny);
        else if (pre && pre.status && pre.status !== 206) {
          const err = new Error(`no range read (HTTP ${pre.status}) for ${url}`);
          err.noRange = true;
          throw err;
        }
      }
      if (!bytes) {
        const ck = rangeCacheUrl(url, rng.a, rng.b);
        const cache = ck ? await cacheOpenP : null;
        if (cache) {
          try {
            const hit = await cache.match(ck);
            if (hit) {
              const arr = new Uint8Array(await hit.arrayBuffer());
              if (hit.headers.get("X-SF-Inflated") === "1" && arr.length === g.nx * g.ny) {
                bytes = paethUnfilterRaw(arr, g.nx, g.ny);
              }
            }
          } catch { /* ignore */ }
        }
        if (!bytes) {
          const buf = await fetchRangeBytes(url, rng.a, rng.b, priority);
          const raw = await inflateDeflateRaw(buf, g.nx * g.ny);
          if (cache && ck) {
            try {
              cache.put(ck, new Response(raw, { status: 200, headers: { "Content-Type": "application/octet-stream", "X-SF-Inflated": "1" } })).catch(() => {});
            } catch { /* quota */ }
          }
          bytes = paethUnfilterRaw(raw, g.nx, g.ny);
        }
      }
      if (frameIdx === 0 && typeof meta.frame0_sum === "number") {
        let s = 0;
        for (let i = 0; i < bytes.length; i++) s += bytes[i];
        if (s !== meta.frame0_sum) {
          console.warn(`[SFWoofLive] frame0_sum mismatch for ${url} (${fieldKey}): got ${s}, expected ${meta.frame0_sum}`);
        }
      }
      const out = { bytes, nx: g.nx, ny: g.ny, offset: meta.offset ?? 0, scale: meta.scale ?? 1, missing: meta.missing ?? 255, frameIdx };
      frameResolved.set(fkey, out);
      if (isEdgeProxy && dom === "d01" && priority === "high" && bytes.length <= 32768 && typeof localStorage !== "undefined") {
        setTimeout(() => {
          try {
            localStorage.setItem("sfwx.r2.fk", `${runKey}|${fieldKey}|${frameIdx}`);
            localStorage.setItem("sfwx.r2.fb", u8ToB64(bytes));
          } catch {}
        }, 0);
      }
      return out;
    })().catch((err) => {
      framePromises.delete(fkey);
      if (err && err.noRange) noFrameRanges.add(dom);
      return loadField(fieldKey, dom, priority).then((sp) => {
        if (!sp) return null;
        const n = g.nx * g.ny;
        return { bytes: sp.bytes.subarray(frameIdx * n, (frameIdx + 1) * n), nx: g.nx, ny: g.ny, offset: sp.offset, scale: sp.scale, missing: sp.missing, frameIdx };
      });
    });
    framePromises.set(fkey, p);
    return p;
  }

  function getCachedFrame(fieldKey, domain = "d01", frameIdx = 0) {
    const dom = domain === "d02" && d02 ? "d02" : "d01";
    const full = spriteResolved.get(`${dom}:${fieldKey}`);
    if (full) {
      const m = dom === "d02" ? d02 : d01, n = m.grid.nx * m.grid.ny;
      return { bytes: full.bytes.subarray(frameIdx * n, (frameIdx + 1) * n), nx: m.grid.nx, ny: m.grid.ny, offset: full.offset, scale: full.scale, missing: full.missing, frameIdx };
    }
    return frameResolved.get(`${dom}:${fieldKey}:${frameIdx}`) || null;
  }

  function trySyncFrame(fieldKey, domain = "d01", frameIdx = 0) {
    const dom = domain === "d02" && d02 ? "d02" : "d01";
    const cached = getCachedFrame(fieldKey, dom, frameIdx);
    if (cached) return cached;
    const m = dom === "d02" ? d02 : d01;
    const meta = m?.fields?.[fieldKey], g = m?.grid;
    if (!meta || !g) return null;
    if (isEdgeProxy && dom === "d01" && typeof localStorage !== "undefined" && !globalThis.__SF_SKIP_LS) {
      try {
        if (localStorage.getItem("sfwx.r2.fk") === `${runKey}|${fieldKey}|${frameIdx}`) {
          const b64 = localStorage.getItem("sfwx.r2.fb");
          const bytes = b64 ? b64ToU8(b64, g.nx * g.ny) : null;
          if (bytes) {
            const out = { bytes, nx: g.nx, ny: g.ny, offset: meta.offset ?? 0, scale: meta.scale ?? 1, missing: meta.missing ?? 255, frameIdx };
            const fkey = `${dom}:${fieldKey}:${frameIdx}`;
            frameResolved.set(fkey, out);
            framePromises.set(fkey, Promise.resolve(out));
            return out;
          }
        }
      } catch {}
    }
    if (!prefetchedRanges?.ready) return null;
    const rng = getFrameRange(dom, fieldKey, frameIdx);
    if (!rng) return null;
    const prefix = dom === "d02" ? `${runBase}/nest` : runBase;
    const url = withRev(`${prefix}/${rng.file}`);
    const pre = prefetchedRanges.ready.get(`${url}#${rng.a}-${rng.b}`);
    if (!pre || pre.status !== 206 || !pre.inflated) return null;
    try {
      const bytes = paethUnfilterRaw(pre.inflated, g.nx, g.ny);
      if (frameIdx === 0 && typeof meta.frame0_sum === "number") {
        let s = 0;
        for (let i = 0; i < bytes.length; i++) s += bytes[i];
        if (s !== meta.frame0_sum) console.warn(`[SFWoofLive] frame0_sum mismatch for ${url} (${fieldKey}): got ${s}, expected ${meta.frame0_sum}`);
      }
      const out = { bytes, nx: g.nx, ny: g.ny, offset: meta.offset ?? 0, scale: meta.scale ?? 1, missing: meta.missing ?? 255, frameIdx };
      const fkey = `${dom}:${fieldKey}:${frameIdx}`;
      frameResolved.set(fkey, out);
      framePromises.set(fkey, Promise.resolve(out));
      if (isEdgeProxy && dom === "d01" && bytes.length <= 32768 && typeof localStorage !== "undefined") {
        setTimeout(() => {
          try {
            localStorage.setItem("sfwx.r2.fk", `${runKey}|${fieldKey}|${frameIdx}`);
            localStorage.setItem("sfwx.r2.fb", u8ToB64(bytes));
          } catch {}
        }, 0);
      }
      return out;
    } catch {
      return null;
    }
  }

  function hasReadySpot(lat, lon) {
    if (!prefetchedRanges?.ready) return false;
    const dom = pickDomain(lat, lon, "auto");
    if (dom === "outside") return false;
    const m = dom === "d02" ? d02 : d01, P = m?.point, g = m?.grid;
    if (!P || !P.file || !g || !(P.block_bytes > 0)) return false;
    const fx = (lon - g.lon0) / g.dlon - 0.5, fy = (g.lat1 - lat) / g.dlat - 0.5;
    const x0 = Math.max(0, Math.min(g.nx - 1, Math.floor(fx))), y0 = Math.max(0, Math.min(g.ny - 1, Math.floor(fy)));
    const x1 = Math.min(g.nx - 1, x0 + 1), y1 = Math.min(g.ny - 1, y0 + 1), B = P.block_bytes;
    const purl = withRev(`${dom === "d02" ? `${runBase}/nest` : runBase}/${P.file}`);
    for (const y of y0 === y1 ? [y0] : [y0, y1]) {
      const pre = prefetchedRanges.ready.get(`${purl}#${(y * g.nx + x0) * B}-${(y * g.nx + x1 + 1) * B - 1}`);
      if (!pre || pre.status !== 206 || !pre.buf) return false;
    }
    const dem = d01?.dem;
    if (dem) {
      for (const kind of ["crest", "region"]) {
        const info = dem[kind];
        if (!info?.bin || !info.bbox) continue;
        const [lon0, lat0, lon1, lat1] = info.bbox;
        if (lat < lat0 || lat > lat1 || lon < lon0 || lon > lon1) continue;
        if (demResolved.has(kind)) return true;
        const w = info.w, h = info.h;
        const ix = Math.max(0, Math.min(w - 1, ((lon - lon0) / (lon1 - lon0)) * (w - 1)));
        const iy = Math.max(0, Math.min(h - 1, ((lat1 - lat) / (lat1 - lat0)) * (h - 1)));
        const dx0 = Math.floor(ix), dy0 = Math.floor(iy), dx1 = Math.min(w - 1, dx0 + 1), dy1 = Math.min(h - 1, dy0 + 1);
        const dpre = prefetchedRanges.ready.get(`${withRev(`${runBase}/${info.bin}`)}#${(dy0 * w + dx0) * 2}-${(dy1 * w + dx1) * 2 + 1}`);
        return Boolean(dpre && dpre.status === 206 && dpre.buf);
      }
    }
    return true;
  }

  const staticBase = typeof window !== "undefined" ? "./data" : null;

  function loadDem(kind = "region", priority = "auto") {
    if (demPromises.has(kind)) return demPromises.get(kind);
    const info = d01?.dem?.[kind] || {
      region: { file: "dem_region.png", bbox: [-107.0, 35.31, -105.07, 36.39], w: 696, h: 480 },
      crest: { file: "dem_crest.png", bbox: [-105.95632248749972, 35.665101848104676, -105.6236775125003, 35.93489815189532], w: 420, h: 420 },
    }[kind];
    if (!info || !info.file) return Promise.resolve(null);
    const urls = staticBase
      ? [`${staticBase}/${info.file}`, withRev(`${runBase}/${info.file}`)]
      : [withRev(`${runBase}/${info.file}`)];
    const p = (async () => {
      for (const u of urls) {
        try {
          const layer = await loadDemLayer(u, info, priority);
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

  // Single-range real-ground lookup from dem_crest.bin / dem_region.bin (~844 B or ~1,396 B instead of 240-447 KB PNG).
  // Exact same bilinear interpolation as loadDemLayer.sampleFt; falls back to loadDem PNG if ranges are unsupported.
  const demRangeCache = new Map();
  let noDemRanges = false;
  async function demRangeSampleFt(kind, info, lat, lon, priority = "high") {
    if (noDemRanges || !info?.bin || !(info.w > 0) || !(info.h > 0) || !Array.isArray(info.bbox)) return null;
    const [lon0, lat0, lon1, lat1] = info.bbox;
    if (lat < lat0 || lat > lat1 || lon < lon0 || lon > lon1) return null;
    const w = info.w, h = info.h;
    const ix = Math.max(0, Math.min(w - 1, ((lon - lon0) / (lon1 - lon0)) * (w - 1)));
    const iy = Math.max(0, Math.min(h - 1, ((lat1 - lat) / (lat1 - lat0)) * (h - 1)));
    const x0 = Math.floor(ix), y0 = Math.floor(iy);
    const x1 = Math.min(w - 1, x0 + 1), y1 = Math.min(h - 1, y0 + 1);
    const dx = ix - x0, dy = iy - y0;
    const a = (y0 * w + x0) * 2, b = (y1 * w + x1) * 2 + 1;
    const url = withRev(`${runBase}/${info.bin}`), key = `${url}#${a}-${b}`;
    if (!demRangeCache.has(key)) {
      const p = fetchRangeBytes(url, a, b, priority);
      p.catch(() => demRangeCache.delete(key));
      demRangeCache.set(key, p);
    }
    let buf;
    try {
      buf = await demRangeCache.get(key);
    } catch (e) {
      if (e && e.noRange) noDemRanges = true;
      return null;
    }
    const dv = new DataView(buf.buffer, buf.byteOffset, buf.byteLength);
    const at = (x, y) => dv.getUint16((y * w + x) * 2 - a, true);
    return (
      at(x0, y0) * (1 - dx) * (1 - dy) +
      at(x1, y0) * dx * (1 - dy) +
      at(x0, y1) * (1 - dx) * dy +
      at(x1, y1) * dx * dy
    );
  }

  async function realGroundFt(lat, lon, priority = "auto") {
    const crestInfo = d01?.dem?.crest;
    if (crestInfo) {
      const [lon0, lat0, lon1, lat1] = crestInfo.bbox;
      if (lat >= lat0 && lat <= lat1 && lon >= lon0 && lon <= lon1) {
        const cached = demResolved.get("crest");
        if (cached) return cached.sampleFt(lat, lon);
        const fast = await demRangeSampleFt("crest", crestInfo, lat, lon, priority);
        if (fast != null) return fast;
        const crest = await loadDem("crest", priority);
        if (crest) return crest.sampleFt(lat, lon);
      }
    }
    const cachedReg = demResolved.get("region");
    if (cachedReg) return cachedReg.sampleFt(lat, lon);
    const regInfo = d01?.dem?.region;
    if (regInfo) {
      const fast = await demRangeSampleFt("region", regInfo, lat, lon, priority);
      if (fast != null) return fast;
    }
    const region = await loadDem("region", priority);
    return region ? region.sampleFt(lat, lon) : null;
  }

  // A spot's forecast from the run's point.bin (docs/HANDOFF_AGY_POINT_FILE.md) when the run has one: two small range
  // reads (rows y0 and y1, cells x0..x1, about 1 KB each) instead of every field's 49-hour sprite. The bytes are the
  // sprites' own and the sampling is buildSpriteSampler's, so the numbers are the same. The reads go through the same
  // address as the sprites (the site's own /api/data when deployed), so the spot is not sent to anyone else. null when
  // the run has no point file or the server does not answer ranges; the caller then loads the sprites.
  const pointRows = new Map(), noRanges = new Set();
  function pointRow(dom, y, x0, x1) {
    const m = dom === "d02" ? d02 : d01, P = m.point, B = P.block_bytes;
    const a = (y * m.grid.nx + x0) * B, b = (y * m.grid.nx + x1 + 1) * B - 1;
    const url = withRev(`${dom === "d02" ? `${runBase}/nest` : runBase}/${P.file}`), key = `${url}#${a}`;
    if (!pointRows.has(key)) {
      const p = fetchRangeBytes(url, a, b, "high").catch((e) => {
        if (e && e.noRange) noRanges.add(dom); // this server does not answer ranges (or the file is missing): sprites from now on
        pointRows.delete(key);
        throw e;
      });
      pointRows.set(key, p);
    }
    return pointRows.get(key);
  }

  function makeSamplersFromRows(m, rows, x0, y0, x1, y1) {
    const P = m.point, g = m.grid, B = P.block_bytes, T = P.frames;
    // buildSpriteSampler's sample(), over these four cells (off: the byte of frame 0 in each cell's block)
    const sampler = (meta, off, frames) => {
      const missing = meta.missing ?? 255, offset = meta.offset ?? 0, scale = meta.scale ?? 1, interp = meta.interp || "linear";
      const at = (ix, iy, f) => {
        const b = rows[iy][(ix - x0) * B + off + f];
        return b === missing ? null : offset + scale * b;
      };
      return {
        frames,
        sample(f, la, lo) {
          if (f < 0 || f >= frames) return null;
          const fx = (lo - g.lon0) / g.dlon - 0.5, fy = (g.lat1 - la) / g.dlat - 0.5;
          if (fx < -0.5 || fy < -0.5 || fx > g.nx - 0.5 || fy > g.ny - 0.5) return null;
          if (interp === "nearest") return at(Math.max(x0, Math.min(x1, Math.round(fx))), Math.max(y0, Math.min(y1, Math.round(fy))), f);
          const dx = Math.max(0, Math.min(1, fx - x0)), dy = Math.max(0, Math.min(1, fy - y0));
          const v00 = at(x0, y0, f), v10 = at(x1, y0, f), v01 = at(x0, y1, f), v11 = at(x1, y1, f);
          if (v00 == null || v10 == null || v01 == null || v11 == null) return v00 ?? v10 ?? v01 ?? v11;
          return v00 * (1 - dx) * (1 - dy) + v10 * dx * (1 - dy) + v01 * (1 - dx) * dy + v11 * dx * dy;
        },
      };
    };
    const out = new Map([["elev", sampler(m.elev || { offset: 4000, scale: 40, missing: 255 }, 0, 1)]]);
    P.fields.forEach((k, i) => {
      if (m.fields?.[k]) out.set(k, sampler(m.fields[k], 1 + i * T, T));
    });
    return out;
  }

  async function pointSamplers(dom, lat, lon) {
    const m = dom === "d02" ? d02 : d01, P = m?.point, g = m?.grid;
    if (!P || !P.file || !g || noRanges.has(dom) || !Array.isArray(P.fields) || !(P.block_bytes > 0) || P.frames !== (m.frame_hours || []).length) return null;
    const fx0 = (lon - g.lon0) / g.dlon - 0.5, fy0 = (g.lat1 - lat) / g.dlat - 0.5;
    const x0 = Math.max(0, Math.min(g.nx - 1, Math.floor(fx0))), y0 = Math.max(0, Math.min(g.ny - 1, Math.floor(fy0)));
    const x1 = Math.min(g.nx - 1, x0 + 1), y1 = Math.min(g.ny - 1, y0 + 1);
    const ys = [...new Set([y0, y1])];
    let got;
    try {
      got = await Promise.all(ys.map((y) => pointRow(dom, y, x0, x1)));
    } catch (e) {
      console.warn(`[SFWoofLive] ${e.message}; loading the sprites instead`);
      return null;
    }
    const rows = Object.fromEntries(ys.map((y, i) => [y, got[i]]));
    return makeSamplersFromRows(m, rows, x0, y0, x1, y1);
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

  async function trySpotEndpoint(dom, lat, lon) {
    if (!spotApi) return null;
    const m = dom === "d02" ? d02 : d01, P = m?.point, g = m?.grid;
    if (!P || !g || !P.file) return null;
    const u = `${apiBase}/api/spot?c=${encodeURIComponent(latest.cycle)}&lat=${lat.toFixed(5)}&lon=${lon.toFixed(5)}`;
    const pre = prefetchedRanges && prefetchedRanges.has(u) ? await prefetchedRanges.get(u).catch(() => null) : null;
    const j = pre || (await opt(u, { priority: "high" }));
    if (!j || !j.ok || !j.rows_b64 || !Number.isFinite(j.real_ft)) return null;
    const b64 = (s) => Uint8Array.from(atob(s), (c) => c.charCodeAt(0));
    const rows = {};
    for (const [ys, s] of Object.entries(j.rows_b64)) rows[+ys] = b64(s);
    const pts = makeSamplersFromRows(m, rows, j.x0, j.y0, j.x1, j.y1);
    return { realFt: j.real_ft, pts };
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
    const inMem = ["elev", ...availFields].every((k) => spriteResolved.has(`${dom}:${k}`));

    let realFt, pts;
    const coalesced = !inMem && spotApi ? await trySpotEndpoint(dom, lat, lon) : null;
    if (coalesced) {
      realFt = coalesced.realFt;
      pts = coalesced.pts;
    } else {
      // The sprites when they are all in memory already; otherwise the run's point file (two small reads) for the fields
      // it has, and the sprites for any it lacks. The real ground (the terrain file) loads alongside, first in line.
      const realP = realGroundFt(lat, lon, "high");
      pts = inMem ? null : await pointSamplers(dom, lat, lon);
      realFt = await realP;
    }

    const [elevSp, ...loaded] = await Promise.all([
      pts ? pts.get("elev") : loadField("elev", dom, "high").catch(() => null),
      ...availFields.map((k) => (pts && pts.has(k) ? pts.get(k) : loadField(k, dom, "high").catch(() => null))),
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
    bootSchema: boot?.schema || null,
    latest,
    freshness,
    runBase,
    runRev,
    runKey,
    runUrl: withRev,
    extra,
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
    loadBootExtra,
    setPlaces,
    loadPlaces,
    pruneLocalCache: () => pruneLocalCache(latest.cycle, runRev),
    loadField,
    loadFieldFrame,
    getCachedFrame,
    trySyncFrame,
    hasReadySpot,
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

/**
 * NWS alerts covering a spot. `alerts` as /api/alerts lists them (each with `zones`, the NWS zone ids it names, and
 * `polygons`, its own outline for storm-based warnings); `zones` from web/v2/data/nws_zones.json (each with `id` and
 * `rings`, [lon, lat] outlines). An alert with an outline covers the spots inside it; one without covers the spots in
 * any zone it names. Everything is worked out here, so the spot is never sent anywhere.
 */
function inRings(rings, lat, lon) {
  for (const r of rings || []) {
    let inside = false;
    for (let i = 0, j = r.length - 1; i < r.length; j = i++) {
      const [xi, yi] = r[i], [xj, yj] = r[j];
      if (yi > lat !== yj > lat && lon < ((xj - xi) * (lat - yi)) / (yj - yi) + xi) inside = !inside;
    }
    if (inside) return true;
  }
  return false;
}
function alertsAt(alerts, zones, lat, lon) {
  if (!Array.isArray(alerts) || !alerts.length) return [];
  const here = new Set((zones || []).filter((z) => inRings(z.rings, lat, lon)).map((z) => z.id));
  return alerts.filter((a) => (a.polygons && a.polygons.length ? inRings(a.polygons, lat, lon) : (a.zones || []).some((z) => here.has(z))));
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
  inRings,
  alertsAt,
};
export default api;
