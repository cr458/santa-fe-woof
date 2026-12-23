/**
 * Cloudflare Pages Function: POST /api/event  (first-party, cookieless feature telemetry)
 *
 * Writes privacy-safe, aggregate UI interaction events to a Cloudflare Workers Analytics Engine dataset.
 * Never stores IP addresses, cookies, raw search queries, or user GPS coordinates.
 *
 * Cloudflare Pages binding (Project > Settings > Bindings > Add > Analytics Engine):
 *   Variable name: EVENTS
 *   Dataset name:  sfwx_events   (must match EVENTS_DATASET if querying via /api/stats)
 *
 * When the EVENTS binding is not configured yet (e.g. local preview or pre-setup), POST /api/event
 * silently returns 204 so the site never errors or slows down.
 */

const MAX_BODY = 2048;
const MAX_BATCH = 16;

const ALLOWED_EVENTS = new Set([
  "pageview",
  "layer",
  "spot_pick",
  "spot_save",
  "time_play",
  "time_scrub",
  "alert_toggle",
  "alert_open",
  "unit",
  "share",
  "section",
  "map_zoom",
]);

const clean = (v, maxLen = 40) =>
  String(v == null ? "" : v)
    .replace(/[\u0000-\u001f\u007f]/g, "")
    .trim()
    .slice(0, maxLen);

export function normalizeEvent(raw, meta) {
  if (!raw || typeof raw !== "object") return null;
  const name = clean(raw.e, 32).toLowerCase();
  if (!ALLOWED_EVENTS.has(name)) return null;
  const detail = clean(raw.p, 48);
  const target = clean(raw.t, 48);
  const device = raw.d === "mobile" || raw.d === "desktop" ? raw.d : meta.device;
  const ref = clean(raw.r, 64).toLowerCase() || "direct";
  const sid = clean(raw.s, 16).replace(/[^a-zA-Z0-9_-]/g, "");
  const unit = raw.u === "C" ? "C" : "F";
  const num = Number(raw.v);
  const val = Number.isFinite(num) ? Math.max(-1000, Math.min(10000, num)) : 1;
  return {
    indexes: [name],
    blobs: [name, detail, target, device, ref, meta.region, sid, unit],
    doubles: [val],
  };
}

export async function onRequest(context) {
  const { request, env } = context;
  if (request.method === "OPTIONS") {
    return new Response(null, { status: 204, headers: { "Cache-Control": "no-store" } });
  }
  if (request.method !== "POST") {
    return new Response(null, { status: 405, headers: { Allow: "POST", "Cache-Control": "no-store" } });
  }

  // Same-origin guard (sendBeacon always sends Origin on POST)
  const origin = request.headers.get("Origin");
  if (origin && origin !== new URL(request.url).origin) {
    return new Response(null, { status: 403, headers: { "Cache-Control": "no-store" } });
  }

  // If the Analytics Engine binding isn't wired yet, succeed quietly
  if (!env || !env.EVENTS || typeof env.EVENTS.writeDataPoint !== "function") {
    return new Response(null, { status: 204, headers: { "Cache-Control": "no-store" } });
  }

  let text;
  try {
    text = await request.text();
  } catch (e) {
    return new Response(null, { status: 400, headers: { "Cache-Control": "no-store" } });
  }
  if (!text || text.length > MAX_BODY) {
    return new Response(null, { status: 400, headers: { "Cache-Control": "no-store" } });
  }

  let body;
  try {
    body = JSON.parse(text);
  } catch (e) {
    return new Response(null, { status: 400, headers: { "Cache-Control": "no-store" } });
  }

  const cf = request.cf || {};
  const country = clean(cf.country, 4).toUpperCase();
  const regCode = clean(cf.regionCode, 8).toUpperCase();
  const region = country ? (regCode ? `${country}-${regCode}` : country) : "UNK";
  const ua = request.headers.get("User-Agent") || "";
  const device = /Mobi|Android|iPhone|iPad/i.test(ua) ? "mobile" : "desktop";
  const meta = { region, device };

  const list = Array.isArray(body && body.events) ? body.events.slice(0, MAX_BATCH) : [body];
  for (const item of list) {
    const dp = normalizeEvent(item, meta);
    if (!dp) continue;
    try {
      env.EVENTS.writeDataPoint(dp);
    } catch (e) {
      // Never fail a user beacon on telemetry write issues
    }
  }

  return new Response(null, { status: 204, headers: { "Cache-Control": "no-store" } });
}
