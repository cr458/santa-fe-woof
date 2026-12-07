/**
 * Cloudflare Pages Function: GET /api/data/*
 *
 * Strictly allow-listed read-only edge cache in front of Source Cooperative's public
 * Santa Fe WOOF forecast prefix. Source Coop sends `Cache-Control: private, no-cache`
 * (`cf-cache-status: DYNAMIC`); proxying through Cloudflare Pages adds:
 *   - `live/latest.json`: 60 s edge cache + 5 min stale-while-revalidate (~20 ms TTFB)
 *   - `live/runs/<cycle>/*`: 1 year immutable edge + browser cache (0 ms repeat loads!)
 *
 * Zero secrets, zero API keys, $0 on Cloudflare Pages free tier (100k req/day).
 */
const UPSTREAM_ROOT =
  "https://data.source.coop/geovibes/aeromancy/forecasts/santa-fe-woof";

// Strict allow-list: only live/latest.json and immutable live/runs/<cycle>/... files
const ALLOWED_PATH_RE =
  /^live\/(?:latest\.json|runs\/[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}Z\/[A-Za-z0-9_./-]+\.(?:json|geojson|png))$/;

const CORS_HEADERS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET, HEAD, OPTIONS",
};

export async function onRequest(context) {
  if (context.request.method === "OPTIONS") {
    return new Response(null, { status: 204, headers: CORS_HEADERS });
  }
  if (context.request.method !== "GET" && context.request.method !== "HEAD") {
    return new Response("Method Not Allowed", { status: 405, headers: CORS_HEADERS });
  }

  const rawParts = context.params?.path;
  const relPath = Array.isArray(rawParts) ? rawParts.join("/") : String(rawParts || "");
  if (!ALLOWED_PATH_RE.test(relPath) || relPath.includes("..")) {
    return new Response(
      JSON.stringify({ ok: false, error: "Path not allowed", path: relPath }),
      { status: 400, headers: { ...CORS_HEADERS, "Content-Type": "application/json" } },
    );
  }

  const isLatest = relPath === "live/latest.json";
  const cacheTtl = isLatest ? 60 : 31536000;
  const cacheControl = isLatest
    ? "public, max-age=60, s-maxage=60, stale-while-revalidate=300"
    : "public, max-age=31536000, s-maxage=31536000, immutable";

  const cache = caches.default;
  const cacheKey = new Request(new URL(context.request.url).toString(), { method: "GET" });
  const cached = await cache.match(cacheKey);
  if (cached) {
    return context.request.method === "HEAD"
      ? new Response(null, { status: cached.status, headers: cached.headers })
      : cached;
  }

  const upstreamUrl = `${UPSTREAM_ROOT}/${relPath}`;
  const resp = await fetch(upstreamUrl, {
    method: "GET",
    cf: { cacheTtl, cacheEverything: true },
  });
  if (!resp.ok) {
    return new Response(resp.body, {
      status: resp.status,
      headers: {
        ...CORS_HEADERS,
        "Content-Type": resp.headers.get("Content-Type") || "text/plain",
        "Cache-Control": "public, max-age=30",
      },
    });
  }

  const headers = new Headers(CORS_HEADERS);
  headers.set(
    "Content-Type",
    resp.headers.get("Content-Type") ||
      (relPath.endsWith(".png") ? "image/png" : "application/json; charset=utf-8"),
  );
  headers.set("Cache-Control", cacheControl);
  const etag = resp.headers.get("ETag");
  if (etag) headers.set("ETag", etag);

  const out = new Response(resp.body, { status: 200, headers });
  context.waitUntil(cache.put(cacheKey, out.clone()));
  return context.request.method === "HEAD"
    ? new Response(null, { status: 200, headers })
    : out;
}
