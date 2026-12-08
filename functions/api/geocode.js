/**
 * Cloudflare Pages Function: GET /api/geocode?q=...
 *
 * Street-address & POI geocoder bounded to Northern New Mexico (Santa Fe WOOF domain).
 * Combines:
 *   1. US Census TIGER/Line Geocoder (free, keyless) for exact residential house-number
 *      interpolation when the query starts with a street number (e.g. "1200 Canyon Rd").
 *   2. Komoot Photon / OpenStreetMap (free, keyless) for POIs, streets, and fallback.
 * Both run in parallel with tight timeouts, results are filtered to the WOOF domain,
 * exact Census address hits rank first, and responses are edge-cached for 24 hours.
 */
const PHOTON_URL = "https://photon.komoot.io/api/";
const CENSUS_URL = "https://geocoding.geo.census.gov/geocoder/locations/onelineaddress";

// Slightly padded around our 1 km d01 grid (35.31..36.39 N, -107.00..-105.07 W)
const BBOX = "-107.05,35.25,-105.00,36.45";
const D01 = { lat0: 35.31, lat1: 36.39, lon0: -107.0, lon1: -105.07 };
const D02 = { lat0: 35.49, lat1: 35.94, lon0: -106.13, lon1: -105.65 };

const LOOKS_LIKE_ADDRESS = /^\d{1,6}[a-z]?\s+\S/i;
const HAS_NM_LOCALITY =
  /\b(santa\s+fe|los\s+alamos|white\s+rock|espa[nñ]ola|taos|las\s+vegas|pecos|eldorado|galisteo|lamy|tesuque|pojoaque|chimay[oó]|glorieta|abiqui[uú]|nambe|namb[eé]|dixon|pe[nñ]asco|questa|angel\s+fire|mora|truchas|madrid|cerrillos|edgewood|bernalillo|rio\s+rancho|albuquerque|nm|new\s+mexico|87[0-9]{3})\b/i;
const HAS_STATE_OR_ZIP = /\b(nm|new\s+mexico|87[0-9]{3})\b/i;

const CORS_HEADERS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET, HEAD, OPTIONS",
  "Content-Type": "application/json; charset=utf-8",
};

const inBox = (b, lat, lon) =>
  lat >= b.lat0 && lat <= b.lat1 && lon >= b.lon0 && lon <= b.lon1;

function titleCase(str) {
  const LOWER = new Set(["de", "del", "la", "las", "los", "el", "y", "of", "and", "at", "in", "on"]);
  const UPPER = new Set(["nm", "us", "ne", "nw", "se", "sw", "n", "s", "e", "w"]);
  return String(str || "")
    .toLowerCase()
    .split(/\s+/)
    .filter(Boolean)
    .map((w, i) => {
      const bare = w.replace(/[^a-z0-9]/g, "");
      if (UPPER.has(bare)) return w.toUpperCase();
      if (i > 0 && LOWER.has(bare)) return w;
      return w.replace(/^[a-z]/, (c) => c.toUpperCase());
    })
    .join(" ");
}

function buildCensusQuery(q) {
  if (HAS_STATE_OR_ZIP.test(q)) return q;
  if (HAS_NM_LOCALITY.test(q)) return `${q}, NM`;
  return `${q}, Santa Fe, NM`;
}

async function queryCensus(q) {
  const addr = buildCensusQuery(q);
  const cUrl =
    `${CENSUS_URL}?address=${encodeURIComponent(addr)}` +
    `&benchmark=Public_AR_Current&format=json`;
  const resp = await fetch(cUrl, {
    signal: AbortSignal.timeout(2500),
    headers: {
      "User-Agent": "santa-fe-woof-forecast/1.0 (https://github.com/cr458/santa-fe-woof)",
      Accept: "application/json",
    },
    cf: { cacheTtl: 86400, cacheEverything: true },
  });
  if (!resp.ok) return [];
  const raw = await resp.json();
  const out = [];
  for (const m of raw?.result?.addressMatches || []) {
    const lon = Number(m?.coordinates?.x);
    const lat = Number(m?.coordinates?.y);
    if (!Number.isFinite(lat) || !Number.isFinite(lon)) continue;
    // Strict domain check so out-of-region matches never leak in
    if (!inBox({ lat0: 35.25, lat1: 36.45, lon0: -107.05, lon1: -105.0 }, lat, lon)) continue;
    const parts = String(m.matchedAddress || "").split(",").map((s) => s.trim()).filter(Boolean);
    const street = titleCase(parts[0] || "");
    const city = titleCase(parts[1] || "Santa Fe");
    const state = (parts[2] || "NM").toUpperCase();
    const zip = parts[3] || "";
    if (!street) continue;
    const rLat = Math.round(lat * 1e5) / 1e5;
    const rLon = Math.round(lon * 1e5) / 1e5;
    out.push({
      name: street,
      subtitle: `${city}, ${state}${zip ? " " + zip : ""}`,
      kind: "address",
      lat: rLat,
      lon: rLon,
      in_d02: inBox(D02, rLat, rLon),
      in_d01: inBox(D01, rLat, rLon),
      source: "us-census",
    });
  }
  return out.slice(0, 3);
}

async function queryPhoton(q) {
  const pUrl =
    `${PHOTON_URL}?q=${encodeURIComponent(q)}` +
    `&lat=35.687&lon=-105.938&bbox=${BBOX}&limit=6&lang=en`;
  const resp = await fetch(pUrl, {
    signal: AbortSignal.timeout(3500),
    headers: {
      "User-Agent": "santa-fe-woof-forecast/1.0 (https://github.com/cr458/santa-fe-woof)",
      Accept: "application/json",
    },
    cf: { cacheTtl: 86400, cacheEverything: true },
  });
  if (!resp.ok) throw new Error(`Photon HTTP ${resp.status}`);
  const raw = await resp.json();
  const out = [];
  for (const f of raw.features || []) {
    const coords = f.geometry?.coordinates;
    if (!Array.isArray(coords) || coords.length < 2) continue;
    const lon = Math.round(coords[0] * 1e5) / 1e5;
    const lat = Math.round(coords[1] * 1e5) / 1e5;
    const p = f.properties || {};
    const street = [p.housenumber, p.street].filter(Boolean).join(" ");
    const primary = p.name || street || p.city || p.locality || "";
    if (!primary) continue;
    const subParts = [
      p.name && street ? street : null,
      p.city || p.locality || p.county || null,
      p.postcode || null,
    ].filter((v, idx, arr) => v && v !== primary && arr.indexOf(v) === idx);
    out.push({
      name: primary,
      subtitle: subParts.join(", "),
      kind: p.osm_value || p.type || "address",
      lat,
      lon,
      in_d02: inBox(D02, lat, lon),
      in_d01: inBox(D01, lat, lon),
      source: "osm-photon",
    });
  }
  return out;
}

export async function onRequest(context) {
  if (context.request.method === "OPTIONS") {
    return new Response(null, { status: 204, headers: CORS_HEADERS });
  }

  const url = new URL(context.request.url);
  const q = (url.searchParams.get("q") || "").trim().slice(0, 120);
  if (q.length < 3) {
    return new Response(
      JSON.stringify({ schema: "sfwx.geocode/v1", ok: true, q, results: [] }),
      { status: 200, headers: { ...CORS_HEADERS, "Cache-Control": "public, max-age=3600" } },
    );
  }

  const normKey = new URL(url.origin + url.pathname);
  normKey.searchParams.set("v", "2");
  normKey.searchParams.set("q", q.toLowerCase());
  const cache = caches.default;
  const cacheReq = new Request(normKey.toString(), { method: "GET" });
  const cached = await cache.match(cacheReq);
  if (cached) return cached;

  try {
    const isAddr = LOOKS_LIKE_ADDRESS.test(q);
    const [censusRes, photonRes] = await Promise.allSettled([
      isAddr ? queryCensus(q) : Promise.resolve([]),
      queryPhoton(q),
    ]);

    const censusHits = censusRes.status === "fulfilled" ? censusRes.value : [];
    const photonHits = photonRes.status === "fulfilled" ? photonRes.value : [];
    if (!censusHits.length && photonRes.status === "rejected") {
      return new Response(
        JSON.stringify({
          schema: "sfwx.geocode/v1",
          ok: false,
          error: String(photonRes.reason || "geocoder unavailable"),
          q,
          results: [],
        }),
        { status: 502, headers: { ...CORS_HEADERS, "Cache-Control": "public, max-age=60" } },
      );
    }

    // Merge: exact US Census house-number matches first, then Photon POIs/streets (deduped)
    const seen = new Set();
    const results = [];
    const pushDedup = (item) => {
      const key = `${item.name.toLowerCase()}|${item.lat.toFixed(3)}|${item.lon.toFixed(3)}`;
      // Also collapse Photon house hit within ~100 m of an already-added Census address
      const nearCensus =
        item.source === "osm-photon" &&
        results.some(
          (r) =>
            r.source === "us-census" &&
            Math.abs(r.lat - item.lat) < 0.001 &&
            Math.abs(r.lon - item.lon) < 0.001,
        );
      if (seen.has(key) || nearCensus) return;
      seen.add(key);
      results.push(item);
    };

    const sortDomain = (arr) =>
      arr.sort((a, b) => Number(b.in_d02) - Number(a.in_d02) || Number(b.in_d01) - Number(a.in_d01));

    for (const h of sortDomain([...censusHits])) pushDedup(h);
    for (const h of sortDomain([...photonHits])) pushDedup(h);

    const hasCensus = results.some((r) => r.source === "us-census");
    const hasPhoton = results.some((r) => r.source === "osm-photon");
    const attribution =
      hasCensus && hasPhoton
        ? "US Census TIGER/Line; © OpenStreetMap contributors (via Photon)"
        : hasCensus
          ? "US Census TIGER/Line"
          : "© OpenStreetMap contributors (via Photon)";

    const out = new Response(
      JSON.stringify({
        schema: "sfwx.geocode/v1",
        ok: true,
        q,
        attribution,
        results: results.slice(0, 6),
      }),
      { status: 200, headers: { ...CORS_HEADERS, "Cache-Control": "public, max-age=86400, s-maxage=86400" } },
    );
    context.waitUntil(cache.put(cacheReq, out.clone()));
    return out;
  } catch (err) {
    return new Response(
      JSON.stringify({ schema: "sfwx.geocode/v1", ok: false, error: String(err), q, results: [] }),
      { status: 502, headers: { ...CORS_HEADERS, "Cache-Control": "public, max-age=60" } },
    );
  }
}
