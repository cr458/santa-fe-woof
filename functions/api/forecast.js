/**
 * Cloudflare Pages Function: GET /api/forecast  (the forecast as JSON, for scripts and AI agents; see /llms.txt)
 *
 *   /api/forecast?place=ski-santa-fe-base     a named place, by its slug (the list: /data/places.json)
 *   /api/forecast?q=tesuque peak              a name to look up, with the page's own place search
 *   /api/forecast?lat=35.7956&lon=-105.8022   any spot in the forecast area
 *   /api/forecast?trail=winsor-254            a trail: its trailhead and its high point (also via place= or q=)
 *   /api/forecast?p=...&at=...&n=...&t=...    the site's own share-link parameters, so any link to the site (a saved
 *                                             place, a shared spot) becomes a query by swapping "/?" for "/api/forecast?"
 *     &hours=24       hours to return (default: all that remain in the run, up to 48)
 *     &units=metric   °C, km/h, mm, cm, m (default: °F, mph, in, ft)
 *
 * Twelve named places carry hourly series in the run's points.json and are read from there, as the page does. Any
 * other spot is read from the run's point.bin (cell-major bytes: two small range reads, no image decoding, so it fits
 * the free plan's CPU time), with temperatures moved from the model's ground to the real ground as on the page. Until
 * a run carries point.bin, other spots get the nearest of the twelve within 10 mi, said so in `substituted`. Each answer
 * also lists the National Weather Service alerts in effect at the spot (`alerts`, functions/_lib/nws_alerts.js).
 * Data: CC BY 4.0. Nothing is logged or stored.
 */
import { nearestPlace, searchLocations, windChillF, nwsFallbackUrl, haversineMi, D01_BOUNDS, D02_BOUNDS, LAPSE_F_PER_1000FT, alertsAt } from "../../web/v2/src/live_client.js";
import { areaAlerts } from "../_lib/nws_alerts.js";

const UPSTREAM = "https://data.source.coop/geovibes/aeromancy/forecasts/santa-fe-woof";
const LICENSE = "CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/)";
const CREDIT = "Santa Fe 333 m forecast, santa-fe-woof.pages.dev: the WOOF-ArWen weather model at 1 km, and at 333 m around Santa Fe, driven by NOAA's HRRR.";
const DISCLAIMER = "Not an official forecast. For watches and warnings, use the National Weather Service: https://www.weather.gov/abq/";
const SNOW_GROUND_FT = 150; // snow level this close to the model ground counts as at the ground (as on the page)
const COMPASS16 = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"];
const HEADERS = { "Content-Type": "application/json; charset=utf-8", "Access-Control-Allow-Origin": "*" };

class Answer extends Error {
  constructor(status, body) { super(body.error); this.status = status; this.body = body; }
}
const json = (obj, status = 200, maxAge = 300) =>
  new Response(JSON.stringify({ schema: "sfwx.forecast/v1", ok: !obj.error, ...obj }, null, 1), {
    status, headers: { ...HEADERS, "Cache-Control": status === 200 ? `public, max-age=${maxAge}` : "public, max-age=60" },
  });
const r1 = (v) => (Number.isFinite(v) ? Math.round(v * 10) / 10 : null);
const r2 = (v) => (Number.isFinite(v) ? Math.round(v * 100) / 100 : null);
const ri = (v) => (Number.isFinite(v) ? Math.round(v) : null);

// ------------------------------------------------------------------ data (the Cache API keeps run files at the edge)
async function cached(ctx, url, ttl, rev = "") {
  const keyUrl = rev ? `${url}${url.includes("?") ? "&" : "?"}v=${encodeURIComponent(rev)}` : url;
  const cache = typeof caches !== "undefined" ? caches.default : null, key = new Request(keyUrl);
  const hit = cache && (await cache.match(key));
  if (hit) return hit;
  const r = await fetch(url);
  if (!r.ok) throw new Answer(502, { error: `The forecast data did not load (HTTP ${r.status}). Please try again shortly.` });
  const out = new Response(r.body, { headers: { "Content-Type": r.headers.get("Content-Type") || "application/octet-stream", "Cache-Control": `public, max-age=${ttl}` } });
  if (cache) ctx.waitUntil(cache.put(key, out.clone()));
  return out;
}
const cachedJSON = async (ctx, url, ttl, rev = "") => (await cached(ctx, url, ttl, rev)).json();
async function asset(ctx, path) {
  const r = await ctx.env.ASSETS.fetch(new URL(path, ctx.request.url));
  if (!r.ok) throw new Answer(502, { error: `Site data ${path} did not load.` });
  return r;
}
async function bytesAt(url, a, b) {
  const r = await fetch(url, { headers: { Range: `bytes=${a}-${b}` } });
  const buf = new Uint8Array(await r.arrayBuffer());
  if (r.status !== 206 || buf.length !== b - a + 1) throw new Answer(502, { error: "The forecast data did not load in one piece. Please try again." });
  return buf;
}

// ------------------------------------------------------------------ sampling, as live_client.js's sprite sampler
function cellFrac(g, lat, lon) {
  const fx = (lon - g.lon0) / g.dlon - 0.5, fy = (g.lat1 - lat) / g.dlat - 0.5;
  const x0 = Math.max(0, Math.min(g.nx - 1, Math.floor(fx))), y0 = Math.max(0, Math.min(g.ny - 1, Math.floor(fy)));
  return { fx, fy, x0, y0, x1: Math.min(g.nx - 1, x0 + 1), y1: Math.min(g.ny - 1, y0 + 1),
    dx: Math.max(0, Math.min(1, fx - x0)), dy: Math.max(0, Math.min(1, fy - y0)) };
}
function blend(c, get, interp) {
  if (interp === "nearest") {
    const ix = Math.max(0, Math.min(c.x1, Math.round(c.fx))), iy = Math.max(0, Math.min(c.y1, Math.round(c.fy)));
    return get(Math.max(c.x0, ix), Math.max(c.y0, iy));
  }
  const v00 = get(c.x0, c.y0), v10 = get(c.x1, c.y0), v01 = get(c.x0, c.y1), v11 = get(c.x1, c.y1);
  if (v00 == null || v10 == null || v01 == null || v11 == null) return v00 ?? v10 ?? v01 ?? v11;
  return v00 * (1 - c.dx) * (1 - c.dy) + v10 * c.dx * (1 - c.dy) + v01 * (1 - c.dx) * c.dy + v11 * c.dx * c.dy;
}
// the real ground, from web/v2/data/dem_<kind>.u16 (scripts/build_dem_raw.py), sampled as live_client.js's loadDemLayer
async function realGround(ctx, dem, lat, lon) {
  for (const kind of ["crest", "region"]) {
    const info = dem && dem[kind];
    if (!info) continue;
    const [lon0, lat0, lon1, lat1] = info.bbox;
    if (lat < lat0 || lat > lat1 || lon < lon0 || lon > lon1) continue;
    const buf = await (await asset(ctx, `/data/dem_${kind}.u16`)).arrayBuffer();
    if (buf.byteLength !== info.w * info.h * 2) continue;
    const dv = new DataView(buf), w = info.w, h = info.h, at = (x, y) => dv.getUint16((y * w + x) * 2, true);
    const ix = Math.max(0, Math.min(w - 1, ((lon - lon0) / (lon1 - lon0)) * (w - 1))), iy = Math.max(0, Math.min(h - 1, ((lat1 - lat) / (lat1 - lat0)) * (h - 1)));
    const x0 = Math.floor(ix), y0 = Math.floor(iy), x1 = Math.min(w - 1, x0 + 1), y1 = Math.min(h - 1, y0 + 1), dx = ix - x0, dy = iy - y0;
    return at(x0, y0) * (1 - dx) * (1 - dy) + at(x1, y0) * dx * (1 - dy) + at(x0, y1) * (1 - dx) * dy + at(x1, y1) * dx * dy;
  }
  return null;
}

// any spot: two range reads of the run's point.bin (rows y0 and y1, cells x0..x1)
async function spotSeries(ctx, run, m, dom, lat, lon) {
  const P = m.point, g = m.grid;
  if (!P || !P.file) return null;   // this run has no point file: the caller falls back to the nearest hourly place
  const B = P.block_bytes, T = P.frames, c = cellFrac(g, lat, lon), url = `${dom === "d02" ? run.base + "/nest" : run.base}/${P.file}`;
  const rows = {};
  for (const y of new Set([c.y0, c.y1])) rows[y] = await bytesAt(url, (y * g.nx + c.x0) * B, (y * g.nx + c.x1 + 1) * B - 1);
  const byte = (x, y, off) => rows[y][(x - c.x0) * B + off];
  const dec = (meta, b) => (b === (meta.missing ?? 255) ? null : (meta.offset ?? 0) + (meta.scale ?? 1) * b);
  const field = (k, f) => {
    const fi = P.fields.indexOf(k), meta = m.fields[k];
    if (fi < 0 || !meta) return null;
    return blend(c, (x, y) => dec(meta, byte(x, y, 1 + fi * T + f)), meta.interp);
  };
  const model = blend(c, (x, y) => dec(m.elev || { offset: 4000, scale: 40, missing: 255 }, byte(x, y, 0)), "linear");
  const real = await realGround(ctx, run.d01.dem, lat, lon);
  const lapse = (run.d01.dem && run.d01.dem.lapse_f_per_1000ft) || LAPSE_F_PER_1000FT;
  const adj = Number.isFinite(model) && Number.isFinite(real) ? ((model - real) * lapse) / 1000 : 0;
  const s = { t: [], wspd: [], gust: [], wdir: [], sky: [], rh: [], snow_acc: [], precip_acc: [], snow_depth: [], snowlvl: [] };
  for (let f = 0; f < T; f++) {
    const t = field("t2", f);
    s.t.push(t == null ? null : t + adj);
    s.wspd.push(field("wspd", f)); s.gust.push(field("gust", f)); s.wdir.push(field("wdir", f)); s.sky.push(field("sky", f));
    s.rh.push(field("rh", f)); s.snow_acc.push(field("snow", f)); s.precip_acc.push(field("precip", f));
    s.snow_depth.push(field("snowd", f)); s.snowlvl.push(field("snowlvl", f));
  }
  return { s, hours: m.frame_hours, real: Number.isFinite(real) ? real : model, model, grid: dom === "d02" ? "333 m" : "1 km" };
}

// ------------------------------------------------------------------ the request
export async function onRequestGet(context) {
  const url = new URL(context.request.url), q = url.searchParams, base = url.origin;
  const help = {
    usage: "GET /api/forecast?place=<slug> | ?q=<name> | ?lat=<deg>&lon=<deg> | ?trail=<id>, optional &hours=<n> and &units=metric; any link to the site works with /? swapped for /api/forecast?. Docs: " + base + "/llms.txt",
    examples: [`${base}/api/forecast?place=santa-fe-plaza`, `${base}/api/forecast?q=ski santa fe`, `${base}/api/forecast?lat=35.7956&lon=-105.8022&hours=24`, `${base}/api/forecast?trail=winsor-254`],
  };
  if (![...q.keys()].length) return json({ ...help, places: `${base}/data/places.json`, license: LICENSE }, 200, 3600);
  const metric = (q.get("units") || "").toLowerCase().startsWith("m");
  try {
    // the NWS alerts in the area, asked for at once; at most 2.5 s, and the forecast never waits on a failure
    const alertsP = Promise.race([areaAlerts(context), new Promise((_, no) => setTimeout(() => no(new Error("timeout")), 2500))]).catch(() => null);
    // the run
    const latest = await cachedJSON(context, `${UPSTREAM}/live/latest.json`, 60);
    const runRev = (() => {
      const t = Date.parse(latest?.updated_utc || "");
      return Number.isFinite(t) && t > 0 ? String(Math.floor(t / 1000)) : (latest?.bundle_bytes ? String(latest.bundle_bytes) : "");
    })();
    const runBase = latest.base_url || `${UPSTREAM}/live/runs/${latest.cycle}`;
    const [d01, pts, placesDoc] = await Promise.all([
      cachedJSON(context, `${runBase}/manifest.json`, 86400, runRev), cachedJSON(context, `${runBase}/points.json`, 86400, runRev), (await asset(context, "/data/places.json")).json(),
    ]);
    const places = placesDoc.places || [], points = pts.points || pts;
    const slugOf = Object.fromEntries(places.filter((p) => p.point).map((p) => [p.point, p.slug]));
    const run = { base: runBase, d01, points, slugOf };

    // the spot (place= or the share link's p=; lat= and lon= or the share link's at=lat,lon and n=name; trail=)
    const P = (k) => (q.get(k) || "").trim(), placeQ = P("place") || P("p"), at = P("at").split(",").map(Number);
    const nameQ = P("n").replace(/[\u0000-\u001f<>]/g, "").slice(0, 60);
    let spot = null, also = [], trailId = P("trail") || null, substitute = null;
    if (trailId) {
      spot = { name: null, slug: null, kind: "trail", lat: NaN, lon: NaN, point: null };
    } else if (placeQ) {
      const p = places.find((x) => x.slug === placeQ.toLowerCase());
      if (!p) {
        const words = placeQ.split(/[-\s]+/).filter(Boolean);
        let sug = searchLocations(words.join(" "), places, { limit: 5 }).filter((x) => x.slug);
        if (!sug.length && words.length) sug = searchLocations(words[0], places, { limit: 5 }).filter((x) => x.slug);
        throw new Answer(200, { error: `No place called "${placeQ}".`, did_you_mean: sug.map((x) => ({ name: x.name, place: x.slug })), ...help });
      }
      spot = { name: p.name, slug: p.slug, kind: p.kind, lat: p.lat, lon: p.lon, point: p.point || null };
      trailId = p.trail_id || null;
    } else if (q.get("q")) {
      const hits = searchLocations(q.get("q").slice(0, 120), places, { limit: 5 });
      if (!hits.length) throw new Answer(200, { error: `Nothing found for "${q.get("q")}". Try a place's name, or lat and lon.`, ...help });
      const h = hits[0];
      spot = { name: h.name, slug: h.slug || null, kind: h.kind || null, lat: h.lat, lon: h.lon, point: h.point || null };
      trailId = h.trail_id || null;
      also = hits.slice(1).map((x) => ({ name: x.name, place: x.slug || null, lat: x.lat, lon: x.lon }));
    } else {
      let lat = Number(q.get("lat")), lon = Number(q.get("lon"));
      if (at.length === 2 && at.every(Number.isFinite)) [lat, lon] = at;
      if (!Number.isFinite(lat) || !Number.isFinite(lon)) throw new Answer(400, { error: "Give place=, q=, trail=, or both lat= and lon= in decimal degrees.", ...help });
      spot = { name: nameQ || null, slug: null, kind: null, lat, lon, point: null };
    }

    // hours: from now, or from the share link's t= (an hour still to come), for &hours= of them
    const init = Date.parse(d01.init), off = (d01.tz && d01.tz.offset_hours) ?? -7, tzName = (d01.tz && d01.tz.name) || "MST";
    const local = (ms) => new Date(ms + off * 3.6e6).toISOString().slice(0, 16) + `${off < 0 ? "-" : "+"}${String(Math.abs(off)).padStart(2, "0")}:00`;
    // the alerts covering these spots (a trail: its trailhead and its top), official text and local times; null if unknown
    const alertsFor = async (spots) => {
      const a = await alertsP;
      if (!a) return null;
      const got = new Map();
      for (const [la, lo] of spots) for (const x of alertsAt(a.alerts, a.zones, la, lo)) got.set(x.id, x);
      const t = (iso) => (iso && Number.isFinite(Date.parse(iso)) ? local(Date.parse(iso)) : null);
      return [...got.values()].map((x) => ({ event: x.event, severity: x.severity, urgency: x.urgency, headline: x.headline, from_local: t(x.onset), until_local: t(x.ends),
        message_expires_local: t(x.expires), area: x.area, description: x.description, instruction: x.instruction || null, issued_by: x.sender }));
    };
    const alertNote = (al) => (al == null ? ["alerts: the National Weather Service's alerts could not be checked just now; see links.official_forecast."]
      : al.length ? ["alerts: the National Weather Service's watches, warnings and advisories in effect here. They are official (this forecast is not): tell the person about them first."] : []);
    const span = (H) => {
      const step = (H[1] - H[0]) || 1, now = Math.max(0, Math.min(H.length - 1, Math.round((Date.now() - init) / 3.6e6 / step)));
      const tq = Date.parse(P("t").replace(/Z$/, ":00Z")), ti = H.findIndex((h) => init + h * 3.6e6 === tq), from = ti >= now ? ti : now;
      return { now, from, n: Math.max(1, Math.min(H.length - from, Number(q.get("hours")) || H.length)) };
    };
    const T = (f) => (metric ? r1(((f - 32) * 5) / 9) : r1(f)), W = (mph) => (metric ? r1(mph * 1.609344) : r1(mph));
    const IN = (inch, cm) => (metric ? r1(inch * (cm ? 2.54 : 25.4)) : r2(inch)), FT = (ft) => (metric ? ri(ft * 0.3048) : ri(ft));
    const u = metric ? { t: "c", w: "kmh", p: "mm", s: "cm", h: "m" } : { t: "f", w: "mph", p: "in", s: "in", h: "ft" };
    const col = (rows, k) => rows.map((h) => h[k]).filter(Number.isFinite), sum = (a) => a.reduce((x, y) => x + y, 0);
    const lo = (a) => (a.length ? Math.min(...a) : null), hi = (a) => (a.length ? Math.max(...a) : null);
    const forecastBlock = (H, w) => ({ run_utc: d01.init, run_local: local(init), answered_at_local: local(Math.floor(Date.now() / 6e4) * 6e4), nearest_hour_to_now: local(init + H[w.now] * 3.6e6),
      first_row: local(init + H[w.from] * 3.6e6), timezone: `America/Denver (${tzName}, UTC${off < 0 ? "−" : "+"}${Math.abs(off)})`, hours_left_in_run: H.length - w.now,
      new_runs: "twice a day, from the 5 am and 5 pm MST model runs, usually ready about 3½ hours later" });
    // a column with no values at all in this run (e.g. gusts) is left out, with a note
    const dropEmpty = (rows, keys, notes) => { for (const k of keys) if (rows.length && rows.every((r) => r[k] == null)) { rows.forEach((r) => delete r[k]); notes.push(`${k.replace(/_[a-z]+$/, "")}: this run has none, so it is left out.`); } };
    const tail = (lat, lon, page) => ({ links: { page: page.toString().replace(/%2C/g, ","), official_forecast: nwsFallbackUrl(lat, lon), docs: `${base}/llms.txt` }, license: LICENSE, credit: CREDIT, disclaimer: DISCLAIMER });

    // a trail: the pipeline's own trail forecast (trails.json): its trailhead and its high point, hour by hour
    if (trailId) {
      const tj = await cachedJSON(context, `${runBase}/trails.json`, 86400, runRev), trails = tj.trails || [];
      const norm = (x) => String(x || "").toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();
      const tr = trails.find((x) => x.id === trailId) || trails.find((x) => norm(x.name).includes(norm(trailId)));
      if (!tr) throw new Answer(200, { error: `No trail called "${trailId}".`, trails: trails.map((x) => ({ trail: x.id, name: x.name })), ...help });
      const ts = tr.series || {}, H = tj.hours || d01.series_hours || d01.frame_hours, w = span(H), rows = [];
      for (let i = w.from; i < w.from + w.n; i++) {
        const dS = i === 0 ? 0 : Number.isFinite(ts.hi_snow_acc?.[i]) && Number.isFinite(ts.hi_snow_acc?.[i - 1]) ? Math.max(0, ts.hi_snow_acc[i] - ts.hi_snow_acc[i - 1]) : null;
        rows.push({
          time: local(init + H[i] * 3.6e6),
          [`trailhead_temp_${u.t}`]: Number.isFinite(ts.th_t?.[i]) ? T(ts.th_t[i]) : null,
          [`top_temp_${u.t}`]: Number.isFinite(ts.hi_t?.[i]) ? T(ts.hi_t[i]) : null,
          [`top_feels_like_${u.t}`]: Number.isFinite(ts.hi_wchill?.[i]) ? T(ts.hi_wchill[i]) : null,
          [`top_wind_${u.w}`]: Number.isFinite(ts.hi_wspd?.[i]) ? W(ts.hi_wspd[i]) : null,
          [`top_gust_${u.w}`]: Number.isFinite(ts.hi_gust?.[i]) ? W(ts.hi_gust[i]) : null,
          [`top_precip_${u.p}`]: Number.isFinite(ts.hi_precip_hr?.[i]) ? IN(ts.hi_precip_hr[i], false) : null,
          [`top_new_snow_${u.s}`]: dS == null ? null : IN(dS, true),
          [`top_snow_depth_${u.s}`]: Number.isFinite(ts.hi_snow_depth?.[i]) ? IN(ts.hi_snow_depth[i], true) : null,
          top_humidity_pct: Number.isFinite(ts.hi_rh?.[i]) ? ri(ts.hi_rh[i]) : null,
        });
      }
      const sm = tr.summary || {}, th = tr.trailhead || {}, top = tr.high_point || {}, tnotes = [];
      // best 3 hours up top each day: the mildest feels-like between 8 am and 5 pm local, from now on
      const best = [], byDay = {};
      for (let i = w.now; i < H.length; i++) {
        const tl = local(init + H[i] * 3.6e6), hr = +tl.slice(11, 13), fl = Number.isFinite(ts.hi_wchill?.[i]) ? ts.hi_wchill[i] : ts.hi_t?.[i];
        if (hr >= 8 && hr <= 16 && Number.isFinite(fl)) (byDay[tl.slice(0, 10)] ||= []).push({ i, hr, fl });
      }
      for (const [day, hs] of Object.entries(byDay)) {
        let pick = null;
        for (let k = 0; k + 2 < hs.length; k++) {
          if (hs[k + 2].i - hs[k].i !== 2) continue;
          const m = (hs[k].fl + hs[k + 1].fl + hs[k + 2].fl) / 3;
          if (!pick || m > pick.m) pick = { m, a: hs[k].i, b: hs[k + 2].i + 1 };
        }
        if (pick) best.push({ date: day, from: local(init + H[pick.a] * 3.6e6), to: local(init + H[pick.b - 1] * 3.6e6 + 3.6e6), [`top_feels_like_${u.t}`]: T(pick.m) });
      }
      dropEmpty(rows, [`top_gust_${u.w}`], tnotes);
      const page = new URL(base + "/"); page.searchParams.set("at", `${(+th.lat).toFixed(4)},${(+th.lon).toFixed(4)}`); page.searchParams.set("n", tr.name);
      const talerts = await alertsFor([[+th.lat, +th.lon], [+top.lat, +top.lon]].filter(([a, b]) => Number.isFinite(a) && Number.isFinite(b)));
      return json({
        trail: { trail: tr.id, name: tr.name, area: tr.area || null, activities: tr.activities || [], [`length_${metric ? "km" : "mi"}`]: metric ? r1(tr.distance_mi * 1.609344) : tr.distance_mi,
          [`climb_${u.h}`]: FT(tr.elev_span_ft), faces: tr.dominant_aspect || null, grid: String(tr.grid).startsWith("d02") ? "333 m" : "1 km",
          trailhead: { lat: th.lat, lon: th.lon, [`ground_${u.h}`]: FT(th.elev_ft) }, top: { lat: top.lat, lon: top.lon, [`ground_${u.h}`]: FT(top.elev_ft) } },
        forecast: forecastBlock(H, w),
        alerts: talerts,
        summary: {
          conditions_up_top: sm.condition || null, note: sm.condition_note || null,
          best_hours_up_top: best,
          [`trailhead_low_${u.t}`]: lo(col(rows, `trailhead_temp_${u.t}`)), [`trailhead_high_${u.t}`]: hi(col(rows, `trailhead_temp_${u.t}`)),
          [`top_low_${u.t}`]: lo(col(rows, `top_temp_${u.t}`)), [`top_high_${u.t}`]: hi(col(rows, `top_temp_${u.t}`)),
          [`top_max_wind_${u.w}`]: hi(col(rows, `top_wind_${u.w}`)), ...(col(rows, `top_gust_${u.w}`).length ? { [`top_max_gust_${u.w}`]: hi(col(rows, `top_gust_${u.w}`)) } : {}),
          [`top_total_precip_${u.p}`]: metric ? r1(sum(col(rows, `top_precip_${u.p}`))) : r2(sum(col(rows, `top_precip_${u.p}`))),
          [`top_total_new_snow_${u.s}`]: metric ? r1(sum(col(rows, `top_new_snow_${u.s}`))) : r2(sum(col(rows, `top_new_snow_${u.s}`))),
        },
        hours: rows,
        notes: [
          "Each row is for `time` (local time, with its UTC offset): temperatures and wind at that moment, precip and new snow in the hour ending then; the first row is the hour nearest to now. trailhead_* is the trailhead; top_* is the trail's high point.",
          "best_hours_up_top: for each day, the 3 hours between 8 am and 5 pm with the mildest feels-like temperature at the high point.",
          ...alertNote(talerts),
          ...tnotes,
        ],
        ...tail(th.lat, th.lon, page),
      });
    }

    const inside = (b) => spot.lat >= b.lat0 && spot.lat <= b.lat1 && spot.lon >= b.lon0 && spot.lon <= b.lon1;
    if (!inside(D01_BOUNDS)) {
      throw new Answer(200, { error: `Outside the forecast area (${D01_BOUNDS.lat0}–${D01_BOUNDS.lat1}° N, ${-D01_BOUNDS.lon1}–${-D01_BOUNDS.lon0}° W).`, official_forecast: nwsFallbackUrl(spot.lat, spot.lon) });
    }
    if (!spot.name) spot.name = nearestPlace(spot.lat, spot.lon, places).label;

    // the series: the named point's own, or the grid's at this spot
    let S;
    const pt = spot.point && points.find((p) => p.id === spot.point);
    if (pt) {
      S = { s: pt.series, hours: d01.series_hours || d01.frame_hours, real: pt.elev_ft, model: pt.model_ground_ft, grid: String(pt.grid).startsWith("d02") ? "333 m" : "1 km" };
    } else {
      const inNest = d01.nest && inside(D02_BOUNDS);
      const m = inNest ? await cachedJSON(context, `${runBase}/${d01.nest.manifest || "nest/manifest.json"}`, 86400, runRev) : d01;
      S = await spotSeries(context, run, m, inNest ? "d02" : "d01", spot.lat, spot.lon);
      if (!S) {
        const near = points.map((p) => ({ p, mi: haversineMi(spot.lat, spot.lon, p.lat, p.lon) })).sort((a, b) => a.mi - b.mi)[0];
        const here = await realGround(context, d01.dem, spot.lat, spot.lon);
        if (!near || near.mi > 10) {
          throw new Answer(200, { error: "This run has no forecast for that exact spot, and no place with an hourly forecast is within 10 miles of it. Ask for a named place (place= or q=) or a trail (trail=).",
            nearest_hourly_place: near ? { name: near.p.name, place: slugOf[near.p.id] || null, miles_away: r1(near.mi) } : null });
        }
        const np = near.p;
        S = { s: np.series, hours: d01.series_hours || d01.frame_hours, real: np.elev_ft, model: np.model_ground_ft, grid: String(np.grid).startsWith("d02") ? "333 m" : "1 km" };
        substitute = { asked_for: { near: spot.name, lat: Math.round(spot.lat * 1e4) / 1e4, lon: Math.round(spot.lon * 1e4) / 1e4, [`ground_${u.h}`]: FT(here) },
          using: np.name, place: slugOf[np.id] || null, miles_away: r1(near.mi),
          height: Number.isFinite(here) ? (() => { const d = np.elev_ft - here, dt = (Math.abs(d) * (run.d01.dem?.lapse_f_per_1000ft || LAPSE_F_PER_1000FT)) / 1000;
            return `${np.name} is ${FT(Math.abs(d)).toLocaleString("en-US")} ${u.h} ${d < 0 ? "lower" : "higher"} than the spot asked for, so expect the spot to be about ${metric ? r1(dt * 5 / 9) + " °C" : r1(dt) + " °F"} ${d < 0 ? "colder" : "warmer"}.`; })() : null,
          why: "This run's data has no forecast for the exact spot yet (it comes with a pipeline update), so this is the forecast for the nearest place that has one." };
        spot = { name: np.name, slug: slugOf[np.id] || null, kind: np.kind || null, lat: np.lat, lon: np.lon, point: np.id };
      }
    }

    const wet = [d01.fields.precip].some((f) => f && !(f.max < 0.01)), w = span(S.hours);
    const s = S.s, hours = [];
    for (let i = w.from; i < w.from + w.n; i++) {
      const t = s.t[i], sp = s.wspd[i], dir = s.wdir ? s.wdir[i] : null;
      const dP = Number.isFinite(s.precip_acc?.[i]) && Number.isFinite(s.precip_acc?.[i - 1]) ? Math.max(0, s.precip_acc[i] - s.precip_acc[i - 1]) : i === 0 ? 0 : null;
      const dS = Number.isFinite(s.snow_acc?.[i]) && Number.isFinite(s.snow_acc?.[i - 1]) ? Math.max(0, s.snow_acc[i] - s.snow_acc[i - 1]) : i === 0 ? 0 : null;
      const row = {
        time: local(init + S.hours[i] * 3.6e6),
        [`temp_${u.t}`]: Number.isFinite(t) ? T(t) : null,
        [`feels_like_${u.t}`]: Number.isFinite(t) && Number.isFinite(sp) ? T(windChillF(t, sp)) : null,
        [`wind_${u.w}`]: Number.isFinite(sp) ? W(sp) : null,
        [`gust_${u.w}`]: Number.isFinite(s.gust?.[i]) ? W(s.gust[i]) : null,
        wind_from: Number.isFinite(dir) ? COMPASS16[Math.round((((dir % 360) + 360) % 360) / 22.5) % 16] : null,
        cloud_cover_pct: Number.isFinite(s.sky?.[i]) ? ri(s.sky[i] * 100) : null,
        humidity_pct: Number.isFinite(s.rh?.[i]) ? ri(s.rh[i]) : null,
        [`precip_${u.p}`]: dP == null ? null : IN(dP, false),
        [`new_snow_${u.s}`]: dS == null ? null : IN(dS, true),
        [`snow_depth_${u.s}`]: Number.isFinite(s.snow_depth?.[i]) ? IN(s.snow_depth[i], true) : null,
      };
      if (wet) {
        const sl = s.snowlvl?.[i];
        row[`snow_level_${u.h}`] = !Number.isFinite(sl) || (Number.isFinite(S.model) && sl <= S.model + SNOW_GROUND_FT) ? null : FT(sl);
      }
      hours.push(row);
    }
    const temps = col(hours, `temp_${u.t}`), gusts = col(hours, `gust_${u.w}`), winds = col(hours, `wind_${u.w}`), snotes = [];
    dropEmpty(hours, [`gust_${u.w}`], snotes);
    const page = new URL(base + "/");
    if (spot.slug && places.some((p) => p.slug === spot.slug)) page.searchParams.set("p", spot.slug);
    else { page.searchParams.set("at", `${spot.lat.toFixed(4)},${spot.lon.toFixed(4)}`); if (nameQ || q.get("q")) page.searchParams.set("n", spot.name); }

    if (w.from !== w.now) page.searchParams.set("t", new Date(init + S.hours[w.from] * 3.6e6).toISOString().slice(0, 13) + "Z");
    const pageUrl = page.toString().replace(/%2C/g, ",");
    const salerts = await alertsFor([[spot.lat, spot.lon]]);
    return json({
      ...(substitute ? { substituted: substitute } : {}),
      place: { name: spot.name, place: spot.slug, kind: spot.kind, lat: Math.round(spot.lat * 1e4) / 1e4, lon: Math.round(spot.lon * 1e4) / 1e4,
        [`ground_${u.h}`]: FT(S.real), [`model_ground_${u.h}`]: FT(S.model), grid: S.grid },
      ...(also.length ? { other_matches: also } : {}),
      forecast: forecastBlock(S.hours, w),
      alerts: salerts,
      summary: {
        [`low_${u.t}`]: temps.length ? Math.min(...temps) : null, [`high_${u.t}`]: temps.length ? Math.max(...temps) : null,
        [`max_wind_${u.w}`]: winds.length ? Math.max(...winds) : null, ...(gusts.length ? { [`max_gust_${u.w}`]: Math.max(...gusts) } : {}),
        [`total_precip_${u.p}`]: metric ? r1(sum(col(hours, `precip_${u.p}`))) : r2(sum(col(hours, `precip_${u.p}`))),
        [`total_new_snow_${u.s}`]: metric ? r1(sum(col(hours, `new_snow_${u.s}`))) : r2(sum(col(hours, `new_snow_${u.s}`))),
        rain_or_snow_in_run: wet,
      },
      hours,
      notes: [
        ...(substitute ? [`No forecast for the exact spot asked for in this run yet: these are ${substitute.using}'s, ${substitute.miles_away} mi away (see substituted).`] : []),
        ...alertNote(salerts),
        "Each row is for `time` (local time, with its UTC offset): temperatures, wind, cloud and humidity at that moment; precip and new_snow are the amounts in the hour ending then (precip is liquid: rain plus melted snow). The first row is the hour nearest to now (forecast.first_row).",
        "Temperatures are moved from the model's ground to the real ground at this spot, about 3.6 °F per 1,000 ft (2 °C per 300 m).",
        wet ? "snow_level is the height above sea level where rain turns to snow; null means it is at the ground here, so anything falling is snow." : "No rain or snow anywhere in this run, so there is no snow level.",
        ...snotes,
      ],
      links: { page: pageUrl, official_forecast: nwsFallbackUrl(spot.lat, spot.lon), docs: `${base}/llms.txt` },
      license: LICENSE, credit: CREDIT, disclaimer: DISCLAIMER,
    });
  } catch (e) {
    if (e instanceof Answer) return json(e.body, e.status);
    return json({ error: "Something went wrong reading the forecast. Please try again shortly." }, 500);
  }
}
