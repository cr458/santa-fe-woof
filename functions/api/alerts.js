/**
 * Cloudflare Pages Function: GET /api/alerts
 *
 * Proxies official NWS active weather alerts for the Santa Fe domain
 * (Santa Fe County / Sangre de Cristo Mountains) with a compliant User-Agent
 * and 5-minute edge caching. Zero API keys, $0 on Cloudflare Pages free tier.
 */
const NWS_ALERTS_URL =
  "https://api.weather.gov/alerts/active?point=35.687,-105.860";

const CORS_HEADERS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET, HEAD, OPTIONS",
  "Content-Type": "application/json; charset=utf-8",
};

export async function onRequest(context) {
  if (context.request.method === "OPTIONS") {
    return new Response(null, { status: 204, headers: CORS_HEADERS });
  }

  const cache = caches.default;
  const cacheKey = new Request(new URL(context.request.url).toString(), { method: "GET" });
  const cached = await cache.match(cacheKey);
  if (cached) return cached;

  try {
    const resp = await fetch(NWS_ALERTS_URL, {
      headers: {
        "User-Agent": "santa-fe-woof-forecast/1.0 (https://github.com/cr458/santa-fe-woof)",
        Accept: "application/geo+json",
      },
      cf: { cacheTtl: 300, cacheEverything: true },
    });
    if (!resp.ok) {
      return new Response(
        JSON.stringify({ schema: "sfwx.alerts/v1", ok: false, status: resp.status, alerts: [] }),
        { status: 502, headers: { ...CORS_HEADERS, "Cache-Control": "public, max-age=60" } },
      );
    }
    const raw = await resp.json();
    const alerts = (raw.features || []).map((f) => {
      const p = f.properties || {};
      return {
        id: p.id || f.id,
        event: p.event || "",
        severity: p.severity || "",
        certainty: p.certainty || "",
        urgency: p.urgency || "",
        headline: p.headline || p.event || "",
        area: p.areaDesc || "",
        onset: p.onset || p.effective || null,
        expires: p.expires || p.ends || null,
        description: p.description || "",
        instruction: p.instruction || "",
        sender: p.senderName || "NWS Albuquerque",
      };
    });

    const body = JSON.stringify({
      schema: "sfwx.alerts/v1",
      ok: true,
      fetched_utc: new Date().toISOString(),
      source: NWS_ALERTS_URL,
      count: alerts.length,
      alerts,
    });
    const out = new Response(body, {
      status: 200,
      headers: { ...CORS_HEADERS, "Cache-Control": "public, max-age=300, s-maxage=300" },
    });
    context.waitUntil(cache.put(cacheKey, out.clone()));
    return out;
  } catch (err) {
    return new Response(
      JSON.stringify({ schema: "sfwx.alerts/v1", ok: false, error: String(err), alerts: [] }),
      { status: 502, headers: { ...CORS_HEADERS, "Cache-Control": "public, max-age=60" } },
    );
  }
}
