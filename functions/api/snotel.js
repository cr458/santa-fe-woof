/**
 * Cloudflare Pages Function: GET /api/snotel
 *
 * Fetches the latest hourly snow depth (SNWD) and snow water equivalent (WTEQ)
 * from the USDA NRCS AWDB REST API for all 10 SNOTEL stations inside the
 * Santa Fe forecast area (35.31–36.39° N, 105.07–107.00° W), batched into one
 * upstream call and cached at the Cloudflare edge for 15 minutes.
 */
const STATIONS = [
  { id: "922",  triplet: "922:NM:SNTL",  name: "Santa Fe",           slug: "santa-fe-snotel", lat: 35.77154, lon: -105.78487, elev_ft: 11480, in_d02: true },
  { id: "921",  triplet: "921:NM:SNTL",  name: "Elk Cabin",          slug: null,              lat: 35.70730, lon: -105.80584, elev_ft: 8220,  in_d02: true },
  { id: "854",  triplet: "854:NM:SNTL",  name: "Wesner Springs",     slug: null,              lat: 35.77584, lon: -105.54337, elev_ft: 11110, in_d02: false },
  { id: "1254", triplet: "1254:NM:SNTL", name: "Rio Santa Barbara",  slug: null,              lat: 36.07196, lon: -105.62949, elev_ft: 10640, in_d02: false },
  { id: "491",  triplet: "491:NM:SNTL",  name: "Gallegos Peak",      slug: null,              lat: 36.19418, lon: -105.55742, elev_ft: 9460,  in_d02: false },
  { id: "1083", triplet: "1083:NM:SNTL", name: "Tres Ritos",         slug: null,              lat: 36.12790, lon: -105.52706, elev_ft: 8740,  in_d02: false },
  { id: "1173", triplet: "1173:NM:SNTL", name: "Garita Peak",        slug: null,              lat: 36.00469, lon: -106.54805, elev_ft: 10100, in_d02: false },
  { id: "708",  triplet: "708:NM:SNTL",  name: "Quemazon",           slug: null,              lat: 35.92195, lon: -106.39179, elev_ft: 9500,  in_d02: false },
  { id: "1017", triplet: "1017:NM:SNTL", name: "Vacas Locas",        slug: null,              lat: 36.02653, lon: -106.81361, elev_ft: 9350,  in_d02: false },
  { id: "744",  triplet: "744:NM:SNTL",  name: "Senorita Divide #2", slug: null,              lat: 36.00152, lon: -106.83408, elev_ft: 8560,  in_d02: false },
];

const CORS_HEADERS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET, HEAD, OPTIONS",
  "Content-Type": "application/json; charset=utf-8",
};

const MAX_AGE_MS = 36 * 3600 * 1000;
const round1 = (v) => Math.round(v * 10) / 10;
const ymd = (ms) => new Date(ms).toISOString().slice(0, 10);

// NRCS AWDB hourly timestamps for NM SNOTEL stations are in PST (UTC-8, dataTimeZone: -8.0).
function parsePstUtc(s) {
  if (typeof s !== "string" || !/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$/.test(s)) return null;
  const ms = Date.parse(s.replace(" ", "T") + ":00-08:00");
  return Number.isFinite(ms) ? ms : null;
}

function latestReading(dataArr, code, nowMs) {
  const el = (dataArr || []).find((e) => e?.stationElement?.elementCode === code);
  if (!el || !Array.isArray(el.values)) return null;
  for (let i = el.values.length - 1; i >= 0; i--) {
    const row = el.values[i];
    const val = row?.value;
    if (typeof val !== "number" || !Number.isFinite(val) || val < 0) continue;
    const ms = parsePstUtc(row.date);
    if (ms === null || ms > nowMs + 15 * 60 * 1000 || nowMs - ms > MAX_AGE_MS) continue;
    return { value: round1(val), ms, iso: new Date(ms).toISOString() };
  }
  return null;
}

export async function onRequest(context) {
  const method = context.request.method;
  if (method === "OPTIONS") {
    return new Response(null, { status: 204, headers: CORS_HEADERS });
  }
  if (method !== "GET" && method !== "HEAD") {
    return new Response(JSON.stringify({ ok: false, error: "Method not allowed" }), {
      status: 405,
      headers: CORS_HEADERS,
    });
  }

  const cache = typeof caches !== "undefined" && caches.default ? caches.default : null;
  const origin = new URL(context.request.url).origin;
  const cacheKey = new Request(origin + "/api/snotel", { method: "GET" });
  if (cache) {
    const cached = await cache.match(cacheKey);
    if (cached) {
      return method === "HEAD"
        ? new Response(null, { status: cached.status, headers: cached.headers })
        : cached;
    }
  }

  const nowMs = Date.now();
  const beginDate = ymd(nowMs - 2 * 86400 * 1000);
  const endDate = ymd(nowMs + 86400 * 1000);
  const triplets = STATIONS.map((s) => s.triplet).join(",");
  const url = `https://wcc.sc.egov.usda.gov/awdbRestApi/services/v1/data?stationTriplets=${triplets}&elements=SNWD,WTEQ&duration=HOURLY&beginDate=${beginDate}&endDate=${endDate}`;

  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), 8000);
  try {
    const resp = await fetch(url, {
      headers: {
        "User-Agent": "santa-fe-woof-forecast/1.0 (https://github.com/cr458/santa-fe-woof)",
        Accept: "application/json",
      },
      signal: ctrl.signal,
      cf: { cacheTtl: 900, cacheEverything: true },
    });
    if (!resp.ok) throw new Error(`NRCS AWDB HTTP ${resp.status}`);
    const raw = await resp.json();
    if (!Array.isArray(raw)) throw new Error("Unexpected NRCS AWDB response shape");
    const byTriplet = new Map(raw.map((r) => [r?.stationTriplet, r?.data || []]));

    const stations = STATIONS.map((st) => {
      const dataArr = byTriplet.get(st.triplet) || [];
      const snwd = latestReading(dataArr, "SNWD", nowMs);
      const wteq = latestReading(dataArr, "WTEQ", nowMs);
      const snow_depth_in = snwd ? snwd.value : null;
      const swe_in = wteq ? wteq.value : null;
      const observed_utc = snwd ? snwd.iso : wteq ? wteq.iso : null;
      return {
        ...st,
        ok: snow_depth_in !== null || swe_in !== null,
        snow_depth_in,
        swe_in,
        observed_utc,
      };
    });

    const body = JSON.stringify({
      schema: "sfwx.snotel/v1",
      ok: true,
      fetched_utc: new Date(nowMs).toISOString(),
      source: "USDA NRCS SNOTEL (AWDB REST API, public domain)",
      stations,
    });
    const headers = { ...CORS_HEADERS, "Cache-Control": "public, max-age=300, s-maxage=900" };
    const out = new Response(body, { status: 200, headers });
    if (cache && typeof context.waitUntil === "function") {
      context.waitUntil(cache.put(cacheKey, out.clone()));
    }
    return method === "HEAD" ? new Response(null, { status: 200, headers }) : out;
  } catch (err) {
    const body = JSON.stringify({
      schema: "sfwx.snotel/v1",
      ok: false,
      error: "Live SNOTEL observations could not be loaded just now.",
      detail: String((err && err.message) || err).slice(0, 200),
      stations: [],
    });
    const headers = { ...CORS_HEADERS, "Cache-Control": "public, max-age=60" };
    return new Response(method === "HEAD" ? null : body, { status: 502, headers });
  } finally {
    clearTimeout(timer);
  }
}
