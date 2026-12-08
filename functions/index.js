/**
 * Cloudflare Pages Function: GET /  (link previews for shared spots)
 *
 * The page's share button makes links like  /?p=santa-fe-plaza  or  /?at=35.6870,-105.9378&n=1200 Canyon Rd,
 * with &t=<hour, UTC> and &f=<map field> when those are not the defaults. The page reads them itself; this only
 * puts the spot (and the hour) into the page's title and description, so chat apps and social sites, which read
 * the HTML and never run the page's script, show which spot was shared. Anything else passes through untouched.
 * Nothing about the request is stored or logged.
 */
const SITE = "Santa Fe 333 m forecast";
const DESC = "Hour-by-hour forecast for Santa Fe and the mountains around it, from a weather model run at 1 km, and at 333 m around the city: temperature, wind, snow and more for the next two days.";

const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const cleanName = (n) => (n || "").replace(/[\u0000-\u001f<>]/g, "").trim().slice(0, 60);

async function spotName(context, url) {
  const q = url.searchParams;
  if (q.get("p")) {
    const r = await context.env.ASSETS.fetch(new URL("/data/places.json", url));
    if (!r.ok) return null;
    const p = ((await r.json()).places || []).find((x) => x.slug === q.get("p"));
    return p ? p.name : null;
  }
  const [lat, lon] = (q.get("at") || "").split(",").map(Number);
  if (!Number.isFinite(lat) || !Number.isFinite(lon) || Math.abs(lat) > 90 || Math.abs(lon) > 180) return null;
  return cleanName(q.get("n")) || `${Math.abs(lat).toFixed(3)}° ${lat < 0 ? "S" : "N"}, ${Math.abs(lon).toFixed(3)}° ${lon < 0 ? "W" : "E"}`;
}

function hourText(q) {
  const t = Date.parse((q.get("t") || "").replace(/Z$/, ":00Z"));
  if (!Number.isFinite(t)) return "";
  const f = new Intl.DateTimeFormat("en-US", { timeZone: "America/Denver", weekday: "short", month: "short", day: "numeric", hour: "numeric", timeZoneName: "short" });
  return f.format(t).replace(",", "");
}

export async function onRequestGet(context) {
  const url = new URL(context.request.url), q = url.searchParams;
  if (!q.has("p") && !q.has("at")) return context.next();
  let name = null, when = "";
  try { name = await spotName(context, url); when = hourText(q); } catch (e) { name = null; }
  const res = await context.next();
  if (!name || !(res.headers.get("content-type") || "").includes("text/html")) return res;
  const title = `${name} · ${SITE}`;
  const desc = `${name}${when ? `, ${when}` : ""}: an hour-by-hour forecast for the next two days, from a weather model run at 1 km, and at 333 m around Santa Fe.`;
  const html = (await res.text())
    .replace(`<title>${SITE}</title>`, `<title>${esc(title)}</title>`)
    .replace(`<meta property="og:title" content="${SITE}">`, `<meta property="og:title" content="${esc(title)}">`)
    .replace(`<meta name="description" content="${DESC}">`, `<meta name="description" content="${esc(desc)}">`)
    .replace(`<meta property="og:description" content="${DESC}">`, `<meta property="og:description" content="${esc(desc)}">`);
  const h = new Headers(res.headers);
  h.delete("content-length");
  return new Response(html, { status: res.status, headers: h });
}
