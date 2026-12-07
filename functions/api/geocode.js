/**
 * Cloudflare Pages Function: GET /api/geocode?q=...
 *
 * Street-address & POI fallback geocoder bounded to Northern New Mexico (Santa Fe WOOF domain).
 * Only called when the browser's instant 0-ms local places/trails/ZIP index has no exact match.
 * Backed by Komoot Photon (OpenStreetMap, zero API keys) with 24-hour Cloudflare edge caching.
 */
const PHOTON_URL = "https://photon.komoot.io/api/";
// Slightly padded around our 1 km d01 grid (35.31..36.39 N, -107.00..-105.07 W)
const BBOX = "-107.05,35.25,-105.00,36.45";
const D01 = { lat0: 35.31, lat1: 36.39, lon0: -107.0, lon1: -105.07 };
const D02 = { lat0: 35.49, lat1: 35.94, lon0: -106.13, lon1: -105.65 };

const CORS_HEADERS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET, HEAD, OPTIONS",
  "Content-Type": "application/json; charset=utf-8",
};

const inBox = (b, lat, lon) =>
  lat >= b.lat0 && lat <= b.lat1 && lon >= b.lon0 && lon <= b.lon1;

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
  normKey.searchParams.set("q", q.toLowerCase());
  const cache = caches.default;
  const cacheReq = new Request(normKey.toString(), { method: "GET" });
  const cached = await cache.match(cacheReq);
  if (cached) return cached;

  try {
    const pUrl =
      `${PHOTON_URL}?q=${encodeURIComponent(q)}` +
      `&lat=35.687&lon=-105.938&bbox=${BBOX}&limit=6&lang=en`;
    const resp = await fetch(pUrl, {
      headers: {
        "User-Agent": "santa-fe-woof-forecast/1.0 (https://github.com/cr458/santa-fe-woof)",
        Accept: "application/json",
      },
      cf: { cacheTtl: 86400, cacheEverything: true },
    });
    if (!resp.ok) {
      return new Response(
        JSON.stringify({ schema: "sfwx.geocode/v1", ok: false, status: resp.status, q, results: [] }),
        { status: 502, headers: { ...CORS_HEADERS, "Cache-Control": "public, max-age=60" } },
      );
    }
    const raw = await resp.json();
    const seen = new Set();
    const results = [];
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
      const key = `${primary.toLowerCase()}|${lat.toFixed(3)}|${lon.toFixed(3)}`;
      if (seen.has(key)) continue;
      seen.add(key);
      results.push({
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
    // Prefer results inside d02 (333 m) then d01 (1 km)
    results.sort((a, b) => Number(b.in_d02) - Number(a.in_d02) || Number(b.in_d01) - Number(a.in_d01));

    const out = new Response(
      JSON.stringify({
        schema: "sfwx.geocode/v1",
        ok: true,
        q,
        attribution: "© OpenStreetMap contributors (via Photon)",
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
