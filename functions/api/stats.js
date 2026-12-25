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

  // Plain SUM, COUNT(DISTINCT column), WHERE and GROUP BY only: Analytics Engine's SQL refuses e.g. IF(x, blob7, NULL).
  // The headline numbers are added up below. blob7, the page load's random id, is never empty.
  const queries = {
    views: `
      SELECT
        blob2 AS detail,
        blob4 AS device,
        SUM(_sample_interval) AS views
      FROM ${dataset}
      WHERE ${win} AND blob1 = 'pageview'
      GROUP BY detail, device
    `,
    totals: `
      SELECT COUNT(DISTINCT blob7) AS sessions, SUM(_sample_interval) AS events
      FROM ${dataset}
      WHERE ${win}
    `,
    daily: `
      SELECT
        toStartOfInterval(timestamp, INTERVAL '1' DAY) AS day,
        SUM(_sample_interval) AS pageviews,
        COUNT(DISTINCT blob7) AS sessions
      FROM ${dataset}
      WHERE ${win} AND blob1 = 'pageview'
      GROUP BY day
      ORDER BY day ASC
    `,
    top_features: `
      SELECT
        blob1 AS event,
        blob2 AS detail,
        SUM(_sample_interval) AS clicks,
        COUNT(DISTINCT blob7) AS sessions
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
        COUNT(DISTINCT blob7) AS sessions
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
        COUNT(DISTINCT blob7) AS sessions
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
        COUNT(DISTINCT blob7) AS sessions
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
        COUNT(DISTINCT blob7) AS sessions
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
        COUNT(DISTINCT blob7) AS sessions
      FROM ${dataset}
      WHERE ${win} AND blob1 = 'pageview'
      GROUP BY region
      ORDER BY views DESC
      LIMIT 15
    `,
  };

  try {
    // one table that fails leaves the others standing; its message goes out in `errors`
    const names = Object.keys(queries), errors = {};
    const res = await Promise.allSettled(names.map((k) => runSql(env.CF_ACCOUNT_ID, env.CF_ANALYTICS_TOKEN, queries[k])));
    const out = Object.fromEntries(res.map((r, i) => {
      if (r.status === "fulfilled") return [names[i], r.value];
      errors[names[i]] = String(r.reason?.message || r.reason);
      return [names[i], []];
    }));
    const failed = Object.values(errors);
    if (failed.length === names.length) return reply({ ok: false, error: failed[0] }, 502);
    const sum = (test) => out.views.reduce((a, r) => a + (test(r) ? Number(r.views) || 0 : 0), 0);
    const pageviews = sum(() => true), tot = out.totals[0] || {};
    const ov = {
      pageviews,
      sessions: Number(tot.sessions) || 0,
      interactions: Math.max(0, (Number(tot.events) || 0) - pageviews),
      shared_arrivals: sum((r) => String(r.detail).startsWith("shared")),
      mobile_views: sum((r) => r.device === "mobile"),
      desktop_views: sum((r) => r.device === "desktop"),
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
      ...(failed.length ? { errors } : {}),
    });
  } catch (err) {
    return reply({ ok: false, error: String(err && err.message ? err.message : err) }, 502);
  }
}
