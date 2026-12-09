/**
 * Cloudflare Pages Function: GET /api/alerts
 *
 * The National Weather Service's watches, warnings and advisories in effect anywhere in the forecast area
 * (functions/_lib/nws_alerts.js): each with the zones it names, its own outline when it has one, and its colour and
 * rank on the NWS hazard map, so a page or a program can tell which cover a spot without sending the spot anywhere
 * (`zone_outlines`: the outlines of the zones these alerts name, all a spot check needs; every zone in the area:
 * /data/nws_zones.json; matching: web/v2/live_client.js alertsAt). Cached at the edge for 5 minutes.
 * No key, no logging. The alerts are NOAA's, in the public domain.
 */
import { areaAlerts } from "../_lib/nws_alerts.js";

const CORS_HEADERS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET, HEAD, OPTIONS",
  "Content-Type": "application/json; charset=utf-8",
};

export async function onRequest(context) {
  if (context.request.method === "OPTIONS") return new Response(null, { status: 204, headers: CORS_HEADERS });
  if (context.request.method !== "GET" && context.request.method !== "HEAD") {
    return new Response(JSON.stringify({ ok: false, error: "Method not allowed" }), { status: 405, headers: CORS_HEADERS });
  }
  let body, status = 200, cc = "public, max-age=120";
  try {
    const a = await areaAlerts(context);
    body = {
      schema: "sfwx.alerts/v2", ok: true, fetched_utc: a.fetched_utc,
      source: "National Weather Service, api.weather.gov (public domain)",
      area: "the forecast area, 35.31–36.39° N and 105.07–107.00° W",
      how_to_match: "An alert with `polygons` covers the spots inside them; one without covers the spots in any of its `zones` (their outlines: `zone_outlines`, [lon, lat] rings). Colours and ranks: the NWS hazard map's (rank 1 first).",
      count: a.alerts.length, alerts: a.alerts,
      zone_outlines: a.zones.filter((z) => a.alerts.some((x) => !x.polygons && x.zones.includes(z.id))),
    };
  } catch (err) {
    status = 502; cc = "public, max-age=60";
    body = { schema: "sfwx.alerts/v2", ok: false, error: "The alerts could not be loaded just now.", detail: String((err && err.message) || err).slice(0, 200), alerts: [] };
  }
  const headers = { ...CORS_HEADERS, "Cache-Control": cc };
  return new Response(context.request.method === "HEAD" ? null : JSON.stringify(body), { status, headers });
}
