/**
 * Cloudflare Pages Function: GET /api/obs
 *
 * Fetches latest official NWS API surface observations for the frozen Santa Fe
 * verification station roster (KSAF, SFWN5, KLAM, KLVS, KAXX) with 10-minute
 * Cloudflare edge caching so visitors never trigger upstream rate limits.
 */
const STATIONS = [
  { id: "KSAF",  name: "Santa Fe Regional Airport", elev_ft: 6345, in_d02: true },
  { id: "SFWN5", name: "Santa Fe Watershed RAWS",   elev_ft: 7749, in_d02: true },
  { id: "KLAM",  name: "Los Alamos Airport",        elev_ft: 7172, in_d02: false },
  { id: "KLVS",  name: "Las Vegas Municipal",       elev_ft: 6877, in_d02: false },
  { id: "KAXX",  name: "Angel Fire Airport",        elev_ft: 8379, in_d02: false },
];

const CORS_HEADERS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET, HEAD, OPTIONS",
  "Content-Type": "application/json; charset=utf-8",
};

const cToF = (c) => (c == null ? null : Math.round((c * 1.8 + 32) * 10) / 10);
const kmhToMph = (k) => (k == null ? null : Math.round(k * 0.621371 * 10) / 10);
const msToMph = (m) => (m == null ? null : Math.round(m * 2.236936 * 10) / 10);

function windToMph(field) {
  if (!field || field.value == null) return null;
  const u = field.unitCode || "";
  if (u.includes("km_h") || u.includes("km/h")) return kmhToMph(field.value);
  return msToMph(field.value);
}

async function fetchOne(st) {
  const url = `https://api.weather.gov/stations/${st.id}/observations/latest`;
  const resp = await fetch(url, {
    headers: {
      "User-Agent": "santa-fe-woof-forecast/1.0 (https://github.com/cr458/santa-fe-woof)",
      Accept: "application/geo+json",
    },
    cf: { cacheTtl: 600, cacheEverything: true },
  });
  if (!resp.ok) return { ...st, ok: false, status: resp.status };
  const raw = await resp.json();
  const p = raw.properties || {};
  return {
    ...st,
    ok: true,
    timestamp_utc: p.timestamp || null,
    text: p.textDescription || null,
    temp_f: cToF(p.temperature?.value),
    dewpoint_f: cToF(p.dewpoint?.value),
    rh_pct: p.relativeHumidity?.value == null ? null : Math.round(p.relativeHumidity.value),
    wind_mph: windToMph(p.windSpeed),
    gust_mph: windToMph(p.windGust),
    wind_dir_deg: p.windDirection?.value == null ? null : Math.round(p.windDirection.value),
  };
}

export async function onRequest(context) {
  if (context.request.method === "OPTIONS") {
    return new Response(null, { status: 204, headers: CORS_HEADERS });
  }

  const cache = caches.default;
  const cacheKey = new Request(new URL(context.request.url).toString(), { method: "GET" });
  const cached = await cache.match(cacheKey);
  if (cached) return cached;

  const settled = await Promise.allSettled(STATIONS.map(fetchOne));
  const stations = settled.map((r, i) =>
    r.status === "fulfilled" ? r.value : { ...STATIONS[i], ok: false, error: String(r.reason) },
  );

  const body = JSON.stringify({
    schema: "sfwx.obs/v1",
    fetched_utc: new Date().toISOString(),
    stations,
  });
  const out = new Response(body, {
    status: 200,
    headers: { ...CORS_HEADERS, "Cache-Control": "public, max-age=600, s-maxage=600" },
  });
  context.waitUntil(cache.put(cacheKey, out.clone()));
  return out;
}
