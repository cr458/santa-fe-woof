/**
 * Cloudflare Pages Function: GET /api/extended
 *
 * Returns an exact `sfwx-extended-v1` 7-day forecast JSON for ANY spot inside
 * Northern New Mexico:
 *   /api/extended?place=santa-fe-plaza
 *   /api/extended?lat=35.7956&lon=-105.8022
 *   /api/extended?lat=35.7956&lon=-105.8022&name=Ski+Santa+Fe
 *
 * Days 1–2 (hours 0–48) come untouched from WOOF 333 m / 1 km (`points.json` or
 * two byte-range reads of `point.bin`). Days 3–7 come from two tiny ~904-byte
 * byte-range reads of `extended_7d.bin` (NOAA NBM 2.5 km + ECMWF AIFS synoptic
 * shift + online Cui weights + p50 drizzle gate), stitched cleanly across hour 48
 * with clamped residual decaying exp(-dt / 6 h).
 */
import { nearestPlace, LAPSE_F_PER_1000FT, D01_BOUNDS, D02_BOUNDS } from "../../web/v2/src/live_client.js";

const UPSTREAM = "https://data.source.coop/geovibes/aeromancy/forecasts/santa-fe-woof";
const HEADERS = { "Content-Type": "application/json; charset=utf-8", "Access-Control-Allow-Origin": "*" };
const PARTS = [
  ["Morning", 7, 12, 9],
  ["Afternoon", 12, 18, 15],
  ["Evening", 18, 24, 21],
  ["Overnight", 24, 31, 27],
];

const json = (obj, status = 200, maxAge = 300) =>
  new Response(JSON.stringify(obj, null, 1), {
    status,
    headers: { ...HEADERS, "Cache-Control": status === 200 ? `public, max-age=${maxAge}` : "public, max-age=60" },
  });

async function cached(ctx, url, ttl, rev = "") {
  const keyUrl = rev ? `${url}${url.includes("?") ? "&" : "?"}v=${encodeURIComponent(rev)}` : url;
  const cache = typeof caches !== "undefined" ? caches.default : null;
  const key = new Request(keyUrl);
  const hit = cache && (await cache.match(key));
  if (hit) return hit;
  const r = await fetch(url);
  if (!r.ok) return null;
  const out = new Response(r.body, {
    headers: { "Content-Type": r.headers.get("Content-Type") || "application/octet-stream", "Cache-Control": `public, max-age=${ttl}` },
  });
  if (cache) ctx.waitUntil(cache.put(key, out.clone()));
  return out;
}

async function cachedJSON(ctx, url, ttl, rev = "") {
  const r = await cached(ctx, url, ttl, rev);
  return r ? r.json() : null;
}

async function bytesAt(url, a, b) {
  for (let attempt = 0; attempt < 2; attempt++) {
    try {
      const opts = { headers: { Range: `bytes=${a}-${b}` } };
      if (typeof AbortSignal !== "undefined" && typeof AbortSignal.timeout === "function") {
        opts.signal = AbortSignal.timeout(8000);
      }
      const r = await fetch(url, opts);
      if (r.status === 206) {
        const buf = new Uint8Array(await r.arrayBuffer());
        if (buf.length === b - a + 1) return buf;
      }
      if (r.status >= 400 && r.status < 500) return null;
    } catch (_) {
      // retry transient network/timeout blip once
    }
  }
  return null;
}

function cellFrac(g, lat, lon) {
  const fx = (lon - g.lon0) / g.dlon - 0.5;
  const fy = (g.lat1 - lat) / g.dlat - 0.5;
  const x0 = Math.max(0, Math.min(g.nx - 1, Math.floor(fx)));
  const y0 = Math.max(0, Math.min(g.ny - 1, Math.floor(fy)));
  return {
    fx, fy, x0, y0,
    x1: Math.min(g.nx - 1, x0 + 1),
    y1: Math.min(g.ny - 1, y0 + 1),
    dx: Math.max(0, Math.min(1, fx - x0)),
    dy: Math.max(0, Math.min(1, fy - y0)),
  };
}

function blend2d(c, get, interp) {
  if (interp === "nearest") {
    const ix = Math.max(0, Math.min(c.x1, Math.round(c.fx)));
    const iy = Math.max(0, Math.min(c.y1, Math.round(c.fy)));
    return get(Math.max(c.x0, ix), Math.max(c.y0, iy));
  }
  const v00 = get(c.x0, c.y0), v10 = get(c.x1, c.y0), v01 = get(c.x0, c.y1), v11 = get(c.x1, c.y1);
  if (v00 == null || v10 == null || v01 == null || v11 == null) return v00 ?? v10 ?? v01 ?? v11;
  return v00 * (1 - c.dx) * (1 - c.dy) + v10 * c.dx * (1 - c.dy) + v01 * (1 - c.dx) * c.dy + v11 * c.dx * c.dy;
}

function inBox(b, lat, lon) {
  return lat >= b.lat0 && lat <= b.lat1 && lon >= b.lon0 && lon <= b.lon1;
}

async function realGround(ctx, dem, lat, lon) {
  for (const kind of ["crest", "region"]) {
    const info = dem && dem[kind];
    if (!info) continue;
    const [lon0, lat0, lon1, lat1] = info.bbox;
    if (lat < lat0 || lat > lat1 || lon < lon0 || lon > lon1) continue;
    const res = await ctx.env.ASSETS.fetch(new URL(`/data/dem_${kind}.u16`, ctx.request.url));
    if (!res.ok) continue;
    const buf = await res.arrayBuffer();
    if (buf.byteLength !== info.w * info.h * 2) continue;
    const dv = new DataView(buf), w = info.w, h = info.h;
    const at = (x, y) => dv.getUint16((y * w + x) * 2, true);
    const ix = Math.max(0, Math.min(w - 1, ((lon - lon0) / (lon1 - lon0)) * (w - 1)));
    const iy = Math.max(0, Math.min(h - 1, ((lat1 - lat) / (lat1 - lat0)) * (h - 1)));
    const x0 = Math.floor(ix), y0 = Math.floor(iy), x1 = Math.min(w - 1, x0 + 1), y1 = Math.min(h - 1, y0 + 1);
    const dx = ix - x0, dy = iy - y0;
    return at(x0, y0) * (1 - dx) * (1 - dy) + at(x1, y0) * dx * (1 - dy) + at(x0, y1) * (1 - dx) * dy + at(x1, y1) * dx * dy;
  }
  return null;
}

async function sampleWoofPoint(runBase, man, dom, lat, lon, realFt) {
  const P = man?.point, g = man?.grid;
  if (!P || !P.file || !g) return null;
  const B = P.block_bytes, T = P.frames, c = cellFrac(g, lat, lon);
  const url = `${dom === "d02" ? `${runBase}/nest` : runBase}/${P.file}`;
  const rows = {};
  for (const y of new Set([c.y0, c.y1])) {
    const buf = await bytesAt(url, (y * g.nx + c.x0) * B, (y * g.nx + c.x1 + 1) * B - 1);
    if (!buf) return null;
    rows[y] = buf;
  }
  const byte = (x, y, off) => rows[y][(x - c.x0) * B + off];
  const dec = (meta, b) => (b === (meta.missing ?? 255) ? null : (meta.offset ?? 0) + (meta.scale ?? 1) * b);
  const field = (k, f) => {
    const fi = P.fields.indexOf(k), meta = man.fields?.[k];
    if (fi < 0 || !meta) return null;
    return blend2d(c, (x, y) => dec(meta, byte(x, y, 1 + fi * T + f)), meta.interp);
  };
  const modelFt = blend2d(c, (x, y) => dec(man.elev || { offset: 4000, scale: 40, missing: 255 }, byte(x, y, 0)), "linear");
  const adj = Number.isFinite(modelFt) && Number.isFinite(realFt) ? ((modelFt - realFt) * LAPSE_F_PER_1000FT) / 1000 : 0;
  const s = { t: [], wspd: [], gust: [], wdir: [], sky: [], precip_hr: [], snow_hr: [] };
  let prevP = 0, prevS = 0;
  for (let f = 0; f < T; f++) {
    const t = field("t2", f);
    const pAcc = field("precip", f), sAcc = field("snow", f);
    s.t.push(t == null ? null : t + adj);
    s.wspd.push(field("wspd", f));
    s.gust.push(field("gust", f));
    s.wdir.push(field("wdir", f));
    s.sky.push(field("sky", f));
    s.precip_hr.push(pAcc != null ? Math.max(0, pAcc - prevP) : 0);
    s.snow_hr.push(sAcc != null ? Math.max(0, sAcc - prevS) : 0);
    if (pAcc != null) prevP = pAcc;
    if (sAcc != null) prevS = sAcc;
  }
  return { series: s, grid: dom === "d02" ? "333 m" : "1 km", modelFt };
}

async function sampleExtendedBin(runBase, extMeta, lat, lon) {
  const P = extMeta?.point, g = extMeta?.grid;
  if (!P || !P.file || !g) return null;
  const B = P.block_bytes, T = P.frames, c = cellFrac(g, lat, lon);
  const url = `${runBase}/${P.file}`;
  const rows = {};
  for (const y of new Set([c.y0, c.y1])) {
    const buf = await bytesAt(url, (y * g.nx + c.x0) * B, (y * g.nx + c.x1 + 1) * B - 1);
    if (!buf) return null;
    rows[y] = buf;
  }
  const elevAt = (x, y) => {
    const o = (x - c.x0) * B;
    return rows[y][o] + rows[y][o + 1] * 256;
  };
  const gridElevFt = blend2d(c, elevAt, "linear");
  const byte = (x, y, off) => rows[y][(x - c.x0) * B + off];
  const dec = (meta, b) => (b === (meta.missing ?? 255) ? null : (meta.offset ?? 0) + (meta.scale ?? 1) * b);
  const out = {};
  for (let fi = 0; fi < P.fields.length; fi++) {
    const k = P.fields[fi], meta = extMeta.fields[k];
    const arr = new Array(T);
    for (let f = 0; f < T; f++) {
      arr[f] = blend2d(c, (x, y) => dec(meta, byte(x, y, 2 + fi * T + f)), meta.interp);
    }
    out[k] = arr;
  }
  return { gridElevFt, fields: out };
}

function interp1d(x, xs, ys, fallback = 0) {
  const fx = [], fy = [];
  for (let i = 0; i < xs.length; i++) {
    if (Number.isFinite(xs[i]) && ys[i] != null && Number.isFinite(ys[i])) {
      fx.push(xs[i]);
      fy.push(ys[i]);
    }
  }
  if (!fx.length) return fallback;
  if (x <= fx[0]) return fy[0];
  if (x >= fx[fx.length - 1]) return fy[fy.length - 1];
  let lo = 0, hi = fx.length - 1;
  while (hi - lo > 1) {
    const mid = (lo + hi) >> 1;
    if (fx[mid] <= x) lo = mid; else hi = mid;
  }
  const t = (x - fx[lo]) / Math.max(1e-9, fx[hi] - fx[lo]);
  return fy[lo] + (fy[hi] - fy[lo]) * t;
}

function wxKind(t, snow, precip, sky) {
  if (snow >= 0.05 || (precip >= 0.01 && t <= 32)) return "snow";
  if (precip >= 0.01) return t <= 34 ? "mix" : "rain";
  if (sky < 0.125) return "clear";
  if (sky < 0.375) return "mostly-clear";
  if (sky < 0.625) return "partly";
  if (sky < 0.875) return "mostly-cloudy";
  return "cloudy";
}

// Sun elevation (deg): low-precision solar position (USNO approximate formulas), as in the page's app.js
function sunElev(lat, lon, ms) {
  const d = ms / 864e5 - 10957.5, rad = Math.PI / 180;
  const g = (357.529 + 0.98560028 * d) * rad, q = 280.459 + 0.98564736 * d;
  const L = (q + 1.915 * Math.sin(g) + 0.02 * Math.sin(2 * g)) * rad, e = (23.439 - 3.6e-7 * d) * rad;
  const dec = Math.asin(Math.sin(e) * Math.sin(L)), ra = Math.atan2(Math.cos(e) * Math.sin(L), Math.cos(L));
  const ha = (((18.697374558 + 24.06570982441908 * d) % 24) * 15 + lon) * rad - ra;
  return Math.asin(Math.sin(lat * rad) * Math.sin(dec) + Math.cos(lat * rad) * Math.cos(dec) * Math.cos(ha)) / rad;
}

function shortSummary(tmax, tmin, snow, precip, pop, gust, skyPct, night = false) {
  let s;
  if (snow >= 4.0) s = "Heavy snow likely";
  else if (snow >= 1.0) s = "Snow likely";
  else if (snow >= 0.1 && pop >= 40) s = "Chance of light snow";
  else if (precip >= 0.25 && pop >= 50) s = "Rain likely";
  else if (precip >= 0.05 && pop >= 40) s = "Chance of showers";
  else if (pop >= 30) s = (tmax ?? tmin) > 35 ? "Slight chance of showers" : "Slight chance of flurries";
  else if (night) s = skyPct < 12.5 ? "Clear" : skyPct < 37.5 ? "Mostly clear" : skyPct < 62.5 ? "Partly cloudy" : skyPct < 87.5 ? "Mostly cloudy" : "Cloudy";
  else if (skyPct < 25) s = (tmax ?? 40) < 48 ? "Sunny and crisp" : "Sunny and mild";
  else if (skyPct < 55) s = "Mostly sunny";
  else if (skyPct < 80) s = "Partly sunny";
  else s = "Mostly cloudy";
  if (gust >= 35) s += ", very windy";
  else if (gust >= 24) s += ", breezy";
  return s.slice(0, 45);
}

// America/Denver UTC offset (-7 MST, -6 MDT) via Intl
function denverParts(ms) {
  const parts = new Intl.DateTimeFormat("en-US", {
    timeZone: "America/Denver",
    year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", weekday: "short", hour12: false,
  }).formatToParts(new Date(ms));
  const m = Object.fromEntries(parts.map((p) => [p.type, p.value]));
  return { y: +m.year, mo: +m.month, d: +m.day, h: (+m.hour) % 24, dow: m.weekday };
}

function denverLocalToMs(y, mo, d, hLocal) {
  // Approximate with -7h then refine once using Intl
  let ms = Date.UTC(y, mo - 1, d, hLocal + 7, 0, 0);
  const p = denverParts(ms);
  const diffH = ((p.h - (hLocal % 24) + 36) % 24) - 12;
  if (diffH !== 0) ms -= diffH * 3600000;
  return ms;
}

function buildDailyV1(spot, woofInitMs, woof, extMeta, extSample, nowMs) {
  const gridElevFt = extSample.gridElevFt;
  const elevFt = Number.isFinite(spot.elev_ft) ? spot.elev_ft : gridElevFt;
  const lapseExt = Math.abs(gridElevFt - elevFt) > 330 ? ((gridElevFt - elevFt) * LAPSE_F_PER_1000FT) / 1000 : 0;

  // Align extended frames onto `woofInitMs` via `valid_utc` so even a carried-forward
  // previous-cycle `extended_7d.bin` stitches across hour 48 with zero timestamp skew.
  const extHrs = Array.isArray(extMeta.valid_utc) && extMeta.valid_utc.length
    ? extMeta.valid_utc.map((u) => Math.round((Date.parse(u) - woofInitMs) / 3600000))
    : extMeta.frame_hours;
  const extT = extSample.fields.t2.map((v) => (v == null ? null : v + lapseExt));
  const extW = extSample.fields.wspd;
  const extG = extSample.fields.gust.map((v, i) => Math.max(v ?? 0, extW[i] ?? 0));
  const extD = extSample.fields.wdir;
  const extSky = extSample.fields.sky;
  const extPop = extSample.fields.pop;
  const extP6 = extSample.fields.precip6;
  const extS6 = extSample.fields.snow6;
  const extSlo6 = extSample.fields.snow_lo6 || extS6;
  const extShi6 = extSample.fields.snow_hi6 || extS6;
  const extGate6 = extSample.fields.gated || extP6.map(() => 0);

  const woofEndH = woof?.series?.t?.length ? woof.series.t.length - 1 : -1;
  let rT = 0, rW = 0, rG = 0;
  if (woof && woofEndH >= 0) {
    const clamp = (v, lim) => Math.max(-lim, Math.min(lim, v));
    const wt = woof.series.t[woofEndH], ww = woof.series.wspd[woofEndH], wg = woof.series.gust[woofEndH];
    if (Number.isFinite(wt)) rT = clamp(wt - interp1d(woofEndH, extHrs, extT), 5.0);
    if (Number.isFinite(ww)) rW = clamp(ww - interp1d(woofEndH, extHrs, extW), 6.0);
    if (Number.isFinite(wg)) rG = clamp(wg - interp1d(woofEndH, extHrs, extG), 8.0);
  }

  const HMAX = Math.max(180, extHrs[extHrs.length - 1]);
  const tH = new Float64Array(HMAX + 1), wH = new Float64Array(HMAX + 1), gH = new Float64Array(HMAX + 1);
  const dH = new Float64Array(HMAX + 1), skyH = new Float64Array(HMAX + 1), popH = new Float64Array(HMAX + 1);
  const pH = new Float64Array(HMAX + 1), sH = new Float64Array(HMAX + 1), sloH = new Float64Array(HMAX + 1), shiH = new Float64Array(HMAX + 1), gateH = new Uint8Array(HMAX + 1);

  const sinD = extD.map((d) => Math.sin(((d ?? 0) * Math.PI) / 180));
  const cosD = extD.map((d) => Math.cos(((d ?? 0) * Math.PI) / 180));
  const popX = [], popY = [];
  for (let i = 0; i < extHrs.length; i++) if (extPop[i] != null) { popX.push(extHrs[i]); popY.push(extPop[i]); }

  for (let h = 0; h <= HMAX; h++) {
    tH[h] = interp1d(h, extHrs, extT);
    wH[h] = Math.max(0, interp1d(h, extHrs, extW));
    gH[h] = Math.max(wH[h], interp1d(h, extHrs, extG));
    dH[h] = ((Math.atan2(interp1d(h, extHrs, sinD), interp1d(h, extHrs, cosD)) * 180) / Math.PI + 360) % 360;
    skyH[h] = Math.max(0, Math.min(1, interp1d(h, extHrs, extSky)));
    popH[h] = popX.length ? Math.max(0, Math.min(100, interp1d(h, popX, popY))) : 0;
  }
  for (let i = 0; i < extHrs.length; i++) {
    const vDate = new Date(extMeta.valid_utc[i]);
    if (vDate.getUTCHours() % 6 === 0) {
      const hEnd = Math.round(extHrs[i]);
      const p6 = extP6[i] ?? 0, s6 = extS6[i] ?? 0, slo6 = extSlo6[i] ?? s6, shi6 = extShi6[i] ?? s6, g6 = (extGate6[i] ?? 0) >= 0.5 ? 1 : 0;
      for (let k = Math.max(0, hEnd - 5); k <= Math.min(HMAX, hEnd); k++) {
        pH[k] = p6 / 6; sH[k] = s6 / 6; sloH[k] = slo6 / 6; shiH[k] = shi6 / 6; gateH[k] = g6;
      }
    }
  }
  if (woof && woofEndH >= 0) {
    for (let h = woofEndH + 1; h <= HMAX; h++) {
      const dec = Math.exp(-(h - woofEndH) / 6.0);
      tH[h] += rT * dec;
      wH[h] = Math.max(0, wH[h] + rW * dec);
      gH[h] = Math.max(wH[h], gH[h] + rG * dec);
    }
    for (let h = 0; h <= Math.min(woofEndH, HMAX); h++) {
      if (woof.series.t[h] != null) tH[h] = woof.series.t[h];
      if (woof.series.wspd[h] != null) wH[h] = woof.series.wspd[h];
      if (woof.series.gust[h] != null) gH[h] = woof.series.gust[h];
      if (woof.series.wdir[h] != null) dH[h] = woof.series.wdir[h];
      if (woof.series.sky?.[h] != null) skyH[h] = woof.series.sky[h];
      if (woof.series.precip_hr?.[h] != null) pH[h] = Math.max(0, woof.series.precip_hr[h]);
      if (woof.series.snow_hr?.[h] != null) { sH[h] = Math.max(0, woof.series.snow_hr[h]); sloH[h] = sH[h]; shiH[h] = sH[h]; }
    }
  }

  const nowP = denverParts(nowMs);
  const baseDate = new Date(Date.UTC(nowP.y, nowP.mo - 1, nowP.d - (nowP.h < 4 ? 1 : 0)));
  const nowH = Math.max(0, Math.round((nowMs - woofInitMs) / 3600000));
  // the first day is "Tonight" from sunset (7 pm at the latest) to 4 am: today's high is over, only the night is left
  const tonight = nowP.h >= 19 || nowP.h < 4 || (nowP.h >= 12 && sunElev(spot.lat, spot.lon, nowMs) < -0.833);
  const mtToH = (dObj, hrLocal) => {
    const dayAdd = Math.floor(hrLocal / 24), hMod = hrLocal % 24;
    const ms = denverLocalToMs(dObj.getUTCFullYear(), dObj.getUTCMonth() + 1, dObj.getUTCDate() + dayAdd, hMod);
    return Math.round((ms - woofInitMs) / 3600000);
  };

  const days = [];
  const wTag = woof?.grid || "1 km";
  const extTag = extMeta.source_label || "NBM + AIFS";
  for (let i = 0; i < 7; i++) {
    const dObj = new Date(baseDate.getTime() + i * 86400000);
    const a = Math.max(mtToH(dObj, 7), i === 0 ? nowH : 0);
    const b = Math.min(mtToH(dObj, 31), HMAX);
    if (a >= b) continue;
    const dayEnd = Math.min(mtToH(dObj, 19), HMAX);
    const isTonight = i === 0 && tonight;
    const nightStart = isTonight ? a : Math.max(mtToH(dObj, 19), a), nightEnd = Math.min(mtToH(dObj, 32), HMAX);

    const parts = [];
    for (const [pname, h0, h1, hat] of PARTS) {
      const q = [];
      for (let h = mtToH(dObj, h0); h < mtToH(dObj, h1); h++) if (h >= (i === 0 ? nowH : 0) && h <= HMAX) q.push(h);
      if (q.length < 2) continue;
      const m = Math.min(HMAX, Math.max(mtToH(dObj, hat), i === 0 ? nowH : 0));
      let sSum = 0, pSum = 0, maxPop = 0, maxG = 0;
      for (const h of q) { sSum += sH[h]; pSum += pH[h]; if (popH[h] > maxPop) maxPop = popH[h]; if (gH[h] > maxG) maxG = gH[h]; }
      let popP = Math.round(maxPop / 5) * 5;
      if (sSum >= 0.1 || pSum >= 0.02) popP = Math.max(popP, 55);
      parts.push({
        label: pname, hour_local: hat % 24, t_f: Math.round(tH[m]), pop_pct: Math.min(100, popP),
        precip_in: Math.round(pSum * 100) / 100, snow_in: Math.round(sSum * 10) / 10,
        wspd_mph: Math.round(wH[m]), gust_mph: Math.round(maxG), wdir_deg: (Math.round(dH[m] / 5) * 5) % 360,
        wx: sSum >= 0.1 ? "snow" : wxKind(tH[m], 0, pSum, skyH[m]), night: hat >= 18,
        source_tag: m <= woofEndH ? wTag : extTag,
      });
    }

    let sTot = 0, pTot = 0, sloTot = 0, shiTot = 0, firstWet = null, hasGate = false;
    for (let h = a; h <= b; h++) {
      sTot += sH[h]; pTot += pH[h]; sloTot += sloH[h]; shiTot += shiH[h];
      if (gateH[h]) hasGate = true;
      if (h <= woofEndH && firstWet == null && (sH[h] >= 0.05 || pH[h] >= 0.02)) firstWet = h;
    }
    const inWoof = parts.length > 0 && woofEndH > 0 && parts.every((p) => p.source_tag === wTag);
    const dayGated = !inWoof && hasGate && pTot < 0.05;
    if (dayGated) {
      sTot = 0; pTot = 0; sloTot = 0; shiTot = 0;
      for (const p of parts) {
        if (p.source_tag !== wTag) { p.precip_in = 0; p.snow_in = 0; }
      }
    }
    const jumpH = inWoof ? (i === 0 ? nowH : firstWet ?? Math.min(woofEndH, mtToH(dObj, 9))) : null;
    let tmax = null;
    if (!isTonight && a <= dayEnd) {
      let mx = -999;
      for (let h = a; h <= dayEnd; h++) if (tH[h] > mx) mx = tH[h];
      tmax = Math.round(mx);
    }
    let mn = 999;
    for (let h = nightStart <= nightEnd ? nightStart : a; h <= (nightStart <= nightEnd ? nightEnd : b); h++) if (tH[h] < mn) mn = tH[h];
    const tmin = Math.round(mn);
    let pkH = a, pkG = -1;
    for (let h = a; h <= (!isTonight && a <= dayEnd ? dayEnd : b); h++) if (gH[h] > pkG) { pkG = gH[h]; pkH = h; }
    let skySum = 0, skyN = 0;
    const sky0 = isTonight ? a : mtToH(dObj, 9), sky1 = isTonight ? b : mtToH(dObj, 17);
    for (let h = Math.max(0, sky0); h < Math.min(HMAX + 1, sky1); h++) { skySum += skyH[h]; skyN++; }
    const midSky = skyN ? skySum / skyN : skyH[pkH];
    let popDay = parts.reduce((acc, p) => Math.max(acc, p.pop_pct), 0);
    if (sTot >= 0.2 || pTot >= 0.05) popDay = Math.max(popDay, 55);
    const wx = sTot >= 1.0 ? "snow" : (pTot >= 0.10 && (tmax ?? tmin) > 35 ? "rain" : wxKind(tmax ?? tmin, sTot, pTot, midSky));
    const dateStr = dObj.toISOString().slice(0, 10);
    const dow = denverParts(denverLocalToMs(dObj.getUTCFullYear(), dObj.getUTCMonth() + 1, dObj.getUTCDate(), 12)).dow;
    const entry = {
      date: dateStr, dow, label: i === 0 ? (isTonight ? "Tonight" : "Today") : `${dow} ${dObj.getUTCDate()}`,
      is_today: i === 0, night: isTonight,
      ...(i === 0 ? { now_t_f: Math.round(tH[Math.min(nowH, HMAX)]) } : {}),
      in_woof: inWoof, gated: dayGated, woof_jump_hour: jumpH,
      woof_jump_utc: jumpH != null ? new Date(woofInitMs + jumpH * 3600000).toISOString().replace(".000Z", "Z") : null,
      source_tag: inWoof ? wTag : extTag,
      tmin_f: tmin, tmax_f: tmax, pop_pct: Math.min(100, popDay),
      precip_in: Math.round(pTot * 100) / 100, snow_in: Math.round(sTot * 10) / 10,
      wspd_mph: Math.round(wH[pkH]), gust_mph: Math.round(gH[pkH]), wdir_deg: (Math.round(dH[pkH] / 5) * 5) % 360,
      sky_pct: Math.round(midSky * 100), wx,
      summary: shortSummary(tmax, tmin, sTot, pTot, popDay, gH[pkH], midSky * 100, isTonight),
      parts,
    };
    if (!inWoof && !dayGated && popDay >= 50 && sTot >= 1.0 && shiTot >= sloTot + 0.8) {
      entry.snow_lo_in = Math.round(Math.max(0, sloTot) * 10) / 10;
      entry.snow_hi_in = Math.round(Math.max(sTot, shiTot) * 10) / 10;
    }
    days.push(entry);
  }

  const woofEndMs = woof?.series?.t?.length ? woofInitMs + (woof.series.t.length - 1) * 3600000 : Date.parse(extMeta.woof_end_utc);
  return {
    schema: "sfwx-extended-v1",
    sample: false,
    init_utc: new Date(woofInitMs).toISOString().replace(".000Z", "Z"),
    woof_end_utc: new Date(woofEndMs).toISOString().replace(".000Z", "Z"),
    source: extMeta.source,
    source_label: extMeta.source_label,
    blend: extMeta.blend ?? null,
    snow_range_pct: extMeta.snow_range_pct || [25, 75],
    weights: extMeta.weights,
    spot: {
      name: spot.name || "Spot",
      lat: Math.round(spot.lat * 1e5) / 1e5,
      lon: Math.round(spot.lon * 1e5) / 1e5,
      elev_ft: Math.round(elevFt),
      grid_elev_ft: Math.round(gridElevFt),
    },
    days,
  };
}

export async function onRequestGet(context) {
  const url = new URL(context.request.url), q = url.searchParams;
  try {
    const latest = await cachedJSON(context, `${UPSTREAM}/live/latest.json`, 60);
    if (!latest) return json({ ok: false, error: "Live forecast metadata unavailable." }, 502);
    const runRev = latest.updated_utc ? String(Math.floor(Date.parse(latest.updated_utc) / 1000)) : "";
    const runBase = (latest.base_url || `${UPSTREAM}/live/runs/${latest.cycle}`).replace(/\/$/, "");
    const extPath = (latest.extended || `runs/${latest.cycle}/extended_7d.json`).replace(/^\/+/, "");
    const extUrl = extPath.startsWith("http") ? extPath : `${UPSTREAM}/live/${extPath}`;
    const extBase = extUrl.slice(0, extUrl.lastIndexOf("/"));
    const [d01, extMeta, placesRes] = await Promise.all([
      cachedJSON(context, `${runBase}/manifest.json`, 86400, runRev).catch(() => null),
      cachedJSON(context, extUrl, 86400, runRev).catch(() => null),
      context.env.ASSETS.fetch(new URL("/data/places.json", context.request.url)).catch(() => ({ ok: false })),
    ]);
    if (!extMeta) return json({ ok: false, error: "7-day extended grid not yet published for this cycle." }, 404, 60);
    const places = placesRes.ok ? ((await placesRes.json()).places || []) : [];

    let lat = Number(q.get("lat")), lon = Number(q.get("lon")), name = (q.get("name") || "").slice(0, 60), elevFt = NaN;
    const placeSlug = (q.get("place") || q.get("p") || "").trim().toLowerCase();
    if (placeSlug) {
      const p = places.find((x) => x.slug === placeSlug);
      if (!p) return json({ ok: false, error: `Unknown place "${placeSlug}".` }, 404);
      lat = p.lat; lon = p.lon; name = p.name; elevFt = p.elev_ft;
    }
    if (!Number.isFinite(lat) || !Number.isFinite(lon)) {
      const sf = places.find((x) => x.slug === "santa-fe-plaza") || { name: "Santa Fe Plaza", lat: 35.687, lon: -105.9378, elev_ft: 7000 };
      lat = sf.lat; lon = sf.lon; name = sf.name; elevFt = sf.elev_ft;
    }
    if (!inBox(extMeta.grid || D01_BOUNDS, lat, lon)) {
      return json({ ok: false, error: "Location outside the Northern New Mexico 7-day forecast grid." }, 400);
    }
    if (!name) name = nearestPlace(lat, lon, places).label;

    const useD02 = inBox(D02_BOUNDS, lat, lon) && latest.d02_manifest;
    const [d02, realFt, extSample] = await Promise.all([
      useD02 ? cachedJSON(context, `${runBase}/nest/manifest.json`, 86400, runRev).catch(() => null) : Promise.resolve(null),
      Number.isFinite(elevFt) ? Promise.resolve(elevFt) : realGround(context, d01?.dem, lat, lon).catch(() => null),
      sampleExtendedBin(extBase, extMeta, lat, lon),
    ]);
    if (!extSample) return json({ ok: false, error: "Failed to read extended_7d.bin range." }, 502);

    const woofDom = d02 ? "d02" : "d01";
    const woof = (d02 || d01)
      ? await sampleWoofPoint(runBase, d02 || d01, woofDom, lat, lon, realFt).catch(() => null)
      : null;
    const woofInitMs = Date.parse(latest.init_utc || extMeta.init_utc);
    const out = buildDailyV1(
      { name, lat, lon, elev_ft: Number.isFinite(realFt) ? realFt : extSample.gridElevFt },
      woofInitMs,
      woof,
      extMeta,
      extSample,
      Date.now(),
    );
    return json(out, 200, 300);
  } catch (err) {
    return json({ ok: false, error: String(err?.message || err) }, 500, 60);
  }
}

export { buildDailyV1, interp1d, cellFrac, denverParts, denverLocalToMs };
