/**
 * The National Weather Service's alerts in effect in the forecast area, shared by /api/alerts and /api/forecast.
 * New Mexico's active alerts (api.weather.gov), kept when they name one of the area's zones (web/v2/data/nws_zones.json,
 * built by scripts/build_nws_zones.py) or their own outline reaches into the area; each with the zones it names, its
 * outline when it has one, and its colour and rank on the NWS hazard map (web/v2/data/nws_hazards.json). Which ones
 * cover a given spot: live_client.js alertsAt. Cached at the edge for 5 minutes. (No route here: helpers only.)
 */
const NWS_ALERTS_URL = "https://api.weather.gov/alerts/active?area=NM&status=actual";
const AREA = { lat0: 35.31, lat1: 36.39, lon0: -107.0, lon1: -105.07 };
const UA = "santa-fe-woof-forecast/1.0 (https://github.com/cr458/santa-fe-woof)";

async function asset(context, path) {
  const r = await context.env.ASSETS.fetch(new URL(path, context.request.url));
  if (!r.ok) throw new Error(`site data ${path}: HTTP ${r.status}`);
  return r.json();
}
// a storm-based warning's outline, [lon, lat] rings rounded to about 10 m
function rings(geometry) {
  if (!geometry) return null;
  const polys = geometry.type === "Polygon" ? [geometry.coordinates] : geometry.type === "MultiPolygon" ? geometry.coordinates : [];
  const out = polys.map((p) => (p[0] || []).map(([x, y]) => [Math.round(x * 1e4) / 1e4, Math.round(y * 1e4) / 1e4])).filter((r) => r.length >= 4);
  return out.length ? out : null;
}
const touchesArea = (rs) => rs.some((r) => {
  const xs = r.map((p) => p[0]), ys = r.map((p) => p[1]);
  return Math.min(...xs) <= AREA.lon1 && Math.max(...xs) >= AREA.lon0 && Math.min(...ys) <= AREA.lat1 && Math.max(...ys) >= AREA.lat0;
});

/** { ok, fetched_utc, alerts, zones } — zones: the outlines, for matching. Throws when the NWS or the site data fails. */
export async function areaAlerts(context) {
  const cache = caches.default, key = new Request(new URL(context.request.url).origin + "/_cache/nws_alerts_v2");
  const hit = await cache.match(key);
  const zonesP = asset(context, "/data/nws_zones.json");
  if (hit) return { ...(await hit.json()), zones: (await zonesP).zones || [] };
  const [resp, zonesDoc, hazardsDoc] = await Promise.all([
    fetch(NWS_ALERTS_URL, { headers: { "User-Agent": UA, Accept: "application/geo+json" }, cf: { cacheTtl: 120, cacheEverything: true } }),
    zonesP, asset(context, "/data/nws_hazards.json"),
  ]);
  if (!resp.ok) throw new Error(`The National Weather Service did not answer (HTTP ${resp.status}).`);
  const raw = await resp.json(), ours = new Set((zonesDoc.zones || []).map((z) => z.id)), hz = hazardsDoc.events || {};
  const alerts = [];
  for (const f of raw.features || []) {
    const p = f.properties || {};
    if (p.messageType === "Cancel" || (p.status && p.status !== "Actual")) continue;
    const zones = (p.affectedZones || []).map((u) => String(u).split("/").pop()).filter(Boolean);
    const polygons = rings(f.geometry);
    if (!(polygons ? touchesArea(polygons) : zones.some((z) => ours.has(z)))) continue;
    const [color, rank] = hz[p.event] || [null, 999];
    alerts.push({
      id: p.id || f.id, event: p.event || "", severity: p.severity || "", urgency: p.urgency || "", certainty: p.certainty || "",
      headline: p.headline || p.event || "", area: p.areaDesc || "", sent: p.sent || null,
      onset: p.onset || p.effective || null, ends: p.ends || null, expires: p.expires || null,
      description: p.description || "", instruction: p.instruction || "", sender: p.senderName || "NWS Albuquerque",
      zones: zones.filter((z) => ours.has(z)), polygons, color, rank,
    });
  }
  alerts.sort((a, b) => a.rank - b.rank || String(a.onset).localeCompare(String(b.onset)));
  const doc = { ok: true, fetched_utc: new Date().toISOString(), alerts };
  context.waitUntil(cache.put(key, new Response(JSON.stringify(doc), { headers: { "Content-Type": "application/json", "Cache-Control": "public, max-age=300" } })));
  return { ...doc, zones: zonesDoc.zones || [] };
}
