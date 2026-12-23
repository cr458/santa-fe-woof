/**
 * Cloudflare Pages Function: GET /api/stats?days=7  (private owner-only summary of Analytics Engine telemetry)
 *
 * Queries the Cloudflare Workers Analytics Engine SQL API and returns compact JSON tables:
 *   overview, daily, top_features, layers, spot_methods, top_places, referrers, regions
 *
 * Required secrets/variables in Cloudflare Pages (Settings > Variables and Secrets):
 *   STATS_TOKEN         secret: bearer token you pick to unlock /stats and /api/stats
 *   CF_ACCOUNT_ID       variable: your Cloudflare Account ID (32-hex string from dashboard URL)
 *   CF_ANALYTICS_TOKEN  secret: Cloudflare API Token with Account > Account Analytics: Read
 *   EVENTS_DATASET      optional variable: Analytics Engine dataset name (default "sfwx_events")
 */

const JSON_HEADERS = {
  "Content-Type": "application/json; charset=utf-8",
  "Cache-Control": "no-store",
  "X-Robots-Tag": "noindex, nofollow",
};

const reply = (obj, status = 200) => new Response(JSON.stringify(obj), { status, headers: JSON_HEADERS });

function timingSafeEqual(a, b) {
  const sa = String(a || ""), sb = String(b || "");
  if (sa.length !== sb.length || !sa.length) return false;
  let diff = 0;
  for (let i = 0; i < sa.length; i++) diff |= sa.charCodeAt(i) ^ sb.charCodeAt(i);
  return diff === 0;
}

async function runSql(accountId, apiToken, sql) {
  const r = await fetch(`https://api.cloudflare.com/client/v4/accounts/${accountId}/analytics_engine/sql`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${apiToken}`,
      "Content-Type": "text/plain; charset=utf-8",
    },
    body: sql,
  });
  const text = await r.text();
  if (!r.ok) throw new Error(`CF SQL HTTP ${r.status}: ${text.slice(0, 300)}`);
  let j;
  try {
    j = JSON.parse(text);
  } catch (e) {
    throw new Error(`CF SQL non-JSON: ${text.slice(0, 200)}`);
  }
  return Array.isArray(j.data) ? j.data : [];
}

export async function onRequest(context) {
  const { request, env } = context;
  if (request.method !== "GET" && request.method !== "HEAD") {
    return reply({ ok: false, error: "Use GET." }, 405);
  }

  const missing = [];
  if (!env || !env.STATS_TOKEN) missing.push("STATS_TOKEN");
  if (!env || !env.CF_ACCOUNT_ID) missing.push("CF_ACCOUNT_ID");
  if (!env || !env.CF_ANALYTICS_TOKEN) missing.push("CF_ANALYTICS_TOKEN");
  if (missing.length) {
    return reply({ ok: false, error: `Stats not configured yet; missing: ${missing.join(", ")}` }, 503);
  }

  const url = new URL(request.url);
  const auth = request.headers.get("Authorization") || "";
  const token = auth.startsWith("Bearer ") ? auth.slice(7).trim() : (url.searchParams.get("token") || "").trim();
  if (!timingSafeEqual(token, env.STATS_TOKEN)) {
    return reply({ ok: false, error: "Unauthorized" }, 401);
  }

  const dataset = String(env.EVENTS_DATASET || "sfwx_events").trim();
  if (!/^[a-zA-Z0-9_]{1,64}$/.test(dataset)) {
    return reply({ ok: false, error: "Invalid EVENTS_DATASET name" }, 500);
  }

  const daysRaw = Number.parseInt(url.searchParams.get("days") || "7", 10);
  const days = Number.isFinite(daysRaw) ? Math.max(1, Math.min(90, daysRaw)) : 7;
  const win = `timestamp >= NOW() - INTERVAL '${days}' DAY`;

  const queries = {
    overview: `
      SELECT
        SUM(IF(blob1 = 'pageview', _sample_interval, 0)) AS pageviews,
        COUNT(DISTINCT IF(blob7 != '', blob7, NULL)) AS sessions,
        SUM(IF(blob1 != 'pageview', _sample_interval, 0)) AS interactions,
        SUM(IF(blob1 = 'pageview' AND blob2 LIKE 'shared%', _sample_interval, 0)) AS shared_arrivals,
        SUM(IF(blob1 = 'pageview' AND blob4 = 'mobile', _sample_interval, 0)) AS mobile_views,
        SUM(IF(blob1 = 'pageview' AND blob4 = 'desktop', _sample_interval, 0)) AS desktop_views
      FROM ${dataset}
      WHERE ${win}
    `,
    daily: `
      SELECT
        toStartOfInterval(timestamp, INTERVAL '1' DAY) AS day,
        SUM(IF(blob1 = 'pageview', _sample_interval, 0)) AS pageviews,
        COUNT(DISTINCT IF(blob7 != '', blob7, NULL)) AS sessions,
        SUM(IF(blob1 != 'pageview', _sample_interval, 0)) AS interactions
      FROM ${dataset}
      WHERE ${win}
      GROUP BY day
      ORDER BY day ASC
    `,
    top_features: `
      SELECT
        blob1 AS event,
        blob2 AS detail,
        SUM(_sample_interval) AS clicks,
        COUNT(DISTINCT IF(blob7 != '', blob7, NULL)) AS sessions
      FROM ${dataset}
      WHERE ${win} AND blob1 != 'pageview'
      GROUP BY event, detail
      ORDER BY clicks DESC
      LIMIT 30
    `,
    layers: `
      SELECT
        blob2 AS layer,
        SUM(_sample_interval) AS clicks,
        COUNT(DISTINCT IF(blob7 != '', blob7, NULL)) AS sessions
      FROM ${dataset}
      WHERE ${win} AND blob1 = 'layer'
      GROUP BY layer
      ORDER BY clicks DESC
      LIMIT 20
    `,
    spot_methods: `
      SELECT
        blob2 AS method,
        SUM(_sample_interval) AS clicks,
        COUNT(DISTINCT IF(blob7 != '', blob7, NULL)) AS sessions
      FROM ${dataset}
      WHERE ${win} AND blob1 = 'spot_pick'
      GROUP BY method
      ORDER BY clicks DESC
      LIMIT 15
    `,
    top_places: `
      SELECT
        blob3 AS place,
        SUM(_sample_interval) AS clicks,
        COUNT(DISTINCT IF(blob7 != '', blob7, NULL)) AS sessions
      FROM ${dataset}
      WHERE ${win} AND blob1 IN ('spot_pick', 'pageview', 'share', 'spot_save') AND blob3 != ''
      GROUP BY place
      ORDER BY clicks DESC
      LIMIT 20
    `,
    referrers: `
      SELECT
        blob5 AS referrer,
        SUM(_sample_interval) AS views,
        COUNT(DISTINCT IF(blob7 != '', blob7, NULL)) AS sessions
      FROM ${dataset}
      WHERE ${win} AND blob1 = 'pageview'
      GROUP BY referrer
      ORDER BY views DESC
      LIMIT 15
    `,
    regions: `
      SELECT
        blob6 AS region,
        SUM(_sample_interval) AS views,
        COUNT(DISTINCT IF(blob7 != '', blob7, NULL)) AS sessions
      FROM ${dataset}
      WHERE ${win} AND blob1 = 'pageview'
      GROUP BY region
      ORDER BY views DESC
      LIMIT 15
    `,
  };

  try {
    const entries = await Promise.all(
      Object.entries(queries).map(async ([k, sql]) => [
        k,
        await runSql(env.CF_ACCOUNT_ID, env.CF_ANALYTICS_TOKEN, sql),
      ])
    );
    const out = Object.fromEntries(entries);
    const ov = (out.overview && out.overview[0]) || {
      pageviews: 0,
      sessions: 0,
      interactions: 0,
      shared_arrivals: 0,
      mobile_views: 0,
      desktop_views: 0,
    };
    return reply({
      ok: true,
      schema: "sfwx.stats/v1",
      dataset,
      days,
      generated_utc: new Date().toISOString(),
      overview: ov,
      daily: out.daily,
      top_features: out.top_features,
      layers: out.layers,
      spot_methods: out.spot_methods,
      top_places: out.top_places,
      referrers: out.referrers,
      regions: out.regions,
    });
  } catch (err) {
    return reply({ ok: false, error: String(err && err.message ? err.message : err) }, 502);
  }
}
