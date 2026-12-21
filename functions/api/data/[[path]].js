/**
 * Cloudflare Pages Function: GET /api/data/*
 *
 * Strictly allow-listed read-only edge cache in front of Source Cooperative's public
 * Santa Fe WOOF forecast prefix. Source Coop sends `Cache-Control: private, no-cache`
 * (`cf-cache-status: DYNAMIC`); proxying through Cloudflare Pages adds:
 *   - `live/latest.json`, `live/boot.json` and `live/boot-min.json`: 60 s edge cache + 5 min stale-while-revalidate (~20 ms TTFB)
 *   - `live/scores.json`: 15 min edge cache + 5 min stale-while-revalidate (updated daily by verify_rolling.yml)
 *   - `live/runs/<cycle>/*`: 1 year immutable edge + browser cache (0 ms repeat loads!)
 *   - a run's `point.bin` and `dem_*.bin` are read in byte ranges (one spot's rows, about 1 KB): those pass straight
 *     through to Source Cooperative and back (206), not cached here and not logged, so a spot's forecast never needs
 *     the whole file.
 *   - a run's `frames.bin` is read in byte ranges per (field, forecast hour) — identical for every visitor — so its
 *     immutable 206 responses are edge-cached keyed by range.
 *
 * Zero secrets, zero API keys, $0 on Cloudflare Pages free tier (100k req/day).
 */
const UPSTREAM_ROOT =
  "https://data.source.coop/geovibes/aeromancy/forecasts/santa-fe-woof";

// Strict allow-list: only live/latest.json, live/scores.json, live/boot*.json, and immutable live/runs/<cycle>/... files
const ALLOWED_PATH_RE =
  /^live\/(?:latest\.json|scores\.json|boot(?:-(?:min|extra))?\.json|runs\/[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}Z\/[A-Za-z0-9_./-]+\.(?:json|geojson|png|bin))$/;
// point.bin is only served in ranges: one simple range of at most this many bytes
const RANGE_RE = /^bytes=(\d{1,9})-(\d{1,9})$/;
const MAX_RANGE = 65536;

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

  const isBoot = /^live\/boot(?:-(?:min|extra))?\.json$/.test(relPath);
  const isScores = relPath === "live/scores.json";
  const isLatest = relPath === "live/latest.json" || isBoot;
  const reqUrl = new URL(context.request.url);
  const rawV = reqUrl.searchParams.get("v");
  const rev = !isLatest && !isScores && rawV && /^[A-Za-z0-9._-]{1,32}$/.test(rawV) ? rawV : "";
  const canonicalBase = `${reqUrl.origin}${reqUrl.pathname}${rev ? `?v=${rev}` : ""}`;

  if (relPath.endsWith(".bin")) {
    const m = RANGE_RE.exec(context.request.headers.get("Range") || "");
    if (!m || +m[2] < +m[1] || +m[2] - +m[1] >= MAX_RANGE) {
      return new Response(JSON.stringify({ ok: false, error: "Read this file in byte ranges (Range: bytes=a-b, up to 64 KB)" }), {
        status: 416, headers: { ...CORS_HEADERS, "Content-Type": "application/json" },
      });
    }
    // Public frame-indexed map slices (`frames.bin`) depend only on (field, hour), never on user coordinates,
    // so edge-caching them by range avoids upstream Source Cooperative RTTs. Point and DEM reads are never cached.
    const cacheableRange = relPath.endsWith("/frames.bin");
    const rangeCache = cacheableRange ? caches.default : null;
    const rangeCacheKey = cacheableRange
      ? new Request(`${canonicalBase}${rev ? "&" : "?"}__range=${m[1]}-${m[2]}`, { method: "GET" })
      : null;
    if (rangeCache) {
      const hit = await rangeCache.match(rangeCacheKey);
      if (hit) {
        const headers = new Headers(hit.headers);
        headers.delete("X-Range-Cached");
        return context.request.method === "HEAD"
          ? new Response(null, { status: 206, headers })
          : new Response(hit.body, { status: 206, headers });
      }
    }
    const r = await fetch(`${UPSTREAM_ROOT}/${relPath}${rev ? `?v=${rev}` : ""}`, { headers: { Range: m[0] } });
    if (r.status === 200) {
      // upstream ignored the range: never stream the whole file through
      if (r.body) r.body.cancel();
      return new Response(JSON.stringify({ ok: false, error: "Upstream did not answer the range" }), {
        status: 502, headers: { ...CORS_HEADERS, "Content-Type": "application/json", "Cache-Control": "no-store" },
      });
    }
    const headers = new Headers(CORS_HEADERS);
    headers.set("Content-Type", "application/octet-stream");
    headers.set("Cache-Control", r.status === 206 ? "public, max-age=31536000, s-maxage=31536000, immutable" : "public, max-age=30");
    for (const k of ["Content-Range", "Content-Length", "ETag"]) if (r.headers.get(k)) headers.set(k, r.headers.get(k));
    const out = new Response(context.request.method === "HEAD" ? null : r.body, { status: r.status, headers });
    if (rangeCache && r.status === 206 && context.request.method === "GET") {
      // Cache API stores 200 responses; wrap the exact sliced body with its Content-Range header and restore 206 on hit.
      const toStore = out.clone();
      const cacheHeaders = new Headers(headers);
      cacheHeaders.set("X-Range-Cached", "1");
      context.waitUntil(rangeCache.put(rangeCacheKey, new Response(toStore.body, { status: 200, headers: cacheHeaders })));
    }
    return out;
  }

  const cacheControl = isLatest
    ? "public, max-age=30, s-maxage=60, stale-while-revalidate=60"
    : isScores
      ? "public, max-age=300, s-maxage=900, stale-while-revalidate=300"
      : "public, max-age=31536000, s-maxage=31536000, immutable";

  const cache = caches.default;
  const cacheKey = new Request(canonicalBase, { method: "GET" });
  const cached = await cache.match(cacheKey);
  if (cached) {
    return context.request.method === "HEAD"
      ? new Response(null, { status: cached.status, headers: cached.headers })
      : cached;
  }

  const upstreamUrl = `${UPSTREAM_ROOT}/${relPath}${rev ? `?v=${rev}` : ""}`;
  let resp = await fetch(upstreamUrl, { method: "GET" });
  // live/boot.json and live/boot-min.json are only good while they name the same run and revision as live/latest.json
  // (the pipeline writes them just before flipping latest.json; a run published without them would leave them behind).
  // If they differ, answer 404 so the page takes the next path (boot-min -> boot -> latest) instead of an older run.
  if (resp.ok && isBoot) {
    const [text, latest] = await Promise.all([
      resp.text(),
      fetch(`${UPSTREAM_ROOT}/live/latest.json`)
        .then((r) => (r.ok ? r.json() : null)).catch(() => null),
    ]);
    let cycle = null;
    let updated = null;
    try {
      const b = JSON.parse(text);
      cycle = b?.latest?.cycle ?? b?.cycle ?? null;
      updated = b?.latest?.updated_utc ?? null;
    } catch { /* unreadable: treated as behind */ }
    if (!latest || !cycle || cycle !== latest.cycle || (latest.updated_utc && updated && updated !== latest.updated_utc)) {
      return new Response(JSON.stringify({ error: `${relPath.slice(5)} is not for the latest run; use live/latest.json` }), {
        status: 404, headers: { ...CORS_HEADERS, "Content-Type": "application/json", "Cache-Control": "public, max-age=30" },
      });
    }
    resp = new Response(text, { status: 200, headers: resp.headers });
  }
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
