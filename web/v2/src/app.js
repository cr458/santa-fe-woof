/* Santa Fe forecast, critical above-the-fold application shell (Round 2).
   Below-the-fold tables, 48 h chart, search/streets, zoom LOD, share/agent/report live in ./below.js. */
import { loadLiveForecast, EDGE_DATA_ROOT, DEFAULT_ROOT, savedLocations, alertsAt } from './live_client.js';

const $ = id => document.getElementById(id);
const { fmt, TS } = SF;
const PLAZA_FALLBACK = { slug: 'santa-fe-plaza', name: 'Santa Fe Plaza', kind: 'town', area: 'Santa Fe', lat: 35.687, lon: -105.9378, elev_ft: 7000, point: 'plaza', in_d02: true, in_d01: true };
// an /api/alerts answer; it carries the outlines of the NWS zones its alerts name, all that placing a spot needs
let ZONES = null;
async function withZones(p) {
  const j = await Promise.resolve(p).catch(() => null);
  if (j && j.ok !== false && Array.isArray(j.zone_outlines)) ZONES = j.zone_outlines;
  return j;
}

// The live run: through the Cloudflare edge cache (/api/data) when deployed, else straight from Source Cooperative.
// <meta name="sf-data-root" content="..."> overrides both (local previews). Only the single boot bundle is awaited;
// the current hour's map frame loads via Range (~6.7 kB) while full sprites and terrain follow after first paint.
async function boot() {
  const meta = document.querySelector('meta[name="sf-data-root"]');
  const roots = meta ? [meta.content] : [EDGE_DATA_ROOT, DEFAULT_ROOT];
  let live = null, err = null;
  for (const rootUrl of roots) {
    try {
      const isEdge = rootUrl === EDGE_DATA_ROOT;
      live = await loadLiveForecast({
        rootUrl, progressive: true, prefetch: false, includeAlerts: false, includeObs: false, includeTrailsGeojson: false,
        bootPromise: isEdge ? window.SF_BOOT : null,
        latestPromise: isEdge ? window.SF_LATEST : null,
        placesPromise: window.SF_PLACES || null,
        deferPlaces: Boolean(window.__SF_DEFER_PLACES),
        fallbackPlaces: [PLAZA_FALLBACK],
        prefetchedRanges: isEdge ? window.SF_RANGE_PREFETCH : null,
        spotApi: Boolean(window.__SF_SPOT_API),
        extraRunFiles: ['towns.json', 'verify.json', 'rivers.json'],
      });
      live._root = rootUrl.replace(/\/$/, ''); break;
    } catch (e) { err = e; }
  }
  if (!live) throw err;
  const x = live.extra || {};
  const f0 = new URLSearchParams(location.search).get('f');
  const hrs0 = live.d01.frame_hours || [], step0 = (hrs0[1] - hrs0[0]) || 1;
  const firstFrame = Math.max(0, Math.min(hrs0.length - 1, Math.round((Date.now() - Date.parse(live.d01.init)) / 3600e3 / step0)));
  live.d01.default_frame = firstFrame;
  const D = SF.fromLive(live, {
    towns: (x['towns.json'] && x['towns.json'].towns) || [],
    ver: x['verify.json'] || { rows: [] },
    rivers: (x['rivers.json'] && x['rivers.json'].rivers) || [],
    first: !f0 || f0 === 'freeze' ? 't2' : f0,
    firstFrame,
  });
  D.alertsP = withZones(window.SF_ALERTS || null);
  // Resolve any saved non-named grid spot early so its <head>-prefetched point.bin + dem_*.bin resolve before first paint!
  const sq0 = new URLSearchParams(location.search), at0 = (sq0.get('at') || '').split(',').map(Number), p0 = sq0.get('p') && SF.bySlug(D, sq0.get('p'));
  let iSel = null, iSpot = false;
  if (p0 || (at0.length === 2 && at0.every(Number.isFinite))) {
    if (p0) iSel = p0;
    else { iSel = { name: (sq0.get('n') || '').replace(/[\u0000-\u001f<>]/g, '').trim().slice(0, 60) || null, near: null, lat: at0[0], lon: at0[1] }; iSpot = true; }
  } else if (!location.hash) {
    const last0 = savedLocations.getLast() || SF.store.get()[0];
    if (last0 && Number.isFinite(last0.lat)) {
      const sl0 = last0.slug && SF.bySlug(D, last0.slug);
      if (sl0) iSel = sl0;
      else { iSel = { name: last0.name || null, near: null, lat: last0.lat, lon: last0.lon }; iSpot = true; }
    }
  }
  if (iSpot) {
    const np0 = live.nearestPlace(iSel.lat, iSel.lon);
    if (!iSel.name && np0.place && np0.dist_mi < 0.35 && np0.place.point && D.byId[np0.place.point]) {
      iSel = SF.bySlug(D, np0.place.slug); iSpot = false;
    } else if (!iSel.name) {
      iSel.name = np0.label;
    }
  }
  D.initSel = iSel;
  D.isPreview = Boolean(meta);
  const spotCacheKey = iSpot ? `${live.runKey || live.latest.cycle}|${iSel.lat.toFixed(5)}|${iSel.lon.toFixed(5)}|${live.d01.fields?.sky ? 1 : 0}` : '';
  D.spotCacheKey = spotCacheKey;
  let syncSpotFc;
  if (iSpot && !meta) {
    try {
      if (localStorage.getItem('sfwx.r2.sk') === spotCacheKey) {
        const spCached = JSON.parse(localStorage.getItem('sfwx.r2.sp') || 'null');
        if (spCached && spCached.inside) syncSpotFc = spCached;
      }
    } catch (e) {}
  }
  D.initSpotFc = syncSpotFc;
  D.initSpotP = iSpot && syncSpotFc === undefined
    ? live.forecastAt(iSel.lat, iSel.lon, { fields: ['t2', 'wspd', 'gust', 'wdir', 'snow', 'precip', 'rh', 'snowd'].concat(live.d01.fields?.sky ? ['sky'] : []) }).catch(e => { console.warn(e); return null; })
    : null;
  D.alerts0 = window.SF_ALERTS_SYNC !== undefined
    ? window.SF_ALERTS_SYNC
    : await Promise.race([D.alertsP, new Promise(r => setTimeout(() => r(undefined), 1500))]);
  // If point.bin + dem_*.bin already landed in <head>, consume forecastAt in ~1 ms before first paint (zero network wait!).
  if (D.initSpotP && live.hasReadySpot && live.hasReadySpot(iSel.lat, iSel.lon)) {
    D.initSpotFc = await D.initSpotP;
  }
  return D;
}

boot().then(D => {
  try { SF.setUnit(localStorage.getItem('sfwx.units') || 'F'); } catch (e) {}
  if (D.m.fields.gust && D.pts.length && !D.pts.some(p => (p.series.gust || []).some(v => v != null))) {
    delete D.m.fields.gust; delete D.fields.gust;
    D.m.not_available = Object.assign({}, D.m.not_available, { gust: 'Max wind is not in this run.' });
  }
  // a freezing map: the 2 m temperature in the NWS freeze categories (hard freeze 28 °F and below, freeze 28-32 °F,
  // frost possible 32-36 °F, as in its freeze warnings and frost advisories); it reads the temperature map's frames
  if (D.m.fields.t2) {
    SF_PALETTE.freeze = { bounds: [28, 32, 36], under: '#2c4fb8', colors: ['#7fb0ec', '#d6e5f7', '#ffffff'], emphasis: { value: 32, label: '32 °F' } };
    D.m.fields.freeze = { ...D.m.fields.t2, label: 'Freezing and frost', short: 'freezing', file: null };
    const syncFrz = () => { D.fields.freeze = D.fields.t2; if (D.u8 && D.u8.t2) D.u8.freeze = D.u8.t2; };
    const need0 = D.need, needFrame0 = D.needFrame;
    D.need = k => (k === 'freeze' ? need0('t2').then(syncFrz) : need0(k).then(() => { if (k === 't2') syncFrz(); }));
    if (needFrame0) D.needFrame = (k, f, pri) => (k === 'freeze' ? needFrame0('t2', f, pri).then(syncFrz) : needFrame0(k, f, pri).then(() => { if (k === 't2') syncFrz(); }));
    if (D.fields.t2) syncFrz();
  }
  const HAS = k => SF.hasField(D, k), NAME = k => SF.fieldName(D, k);
  // the comparison with HRRR is hidden for now (7 Dec): its section, the map's difference layers and the score note;
  // set this to true (and un-hide #hrrr-s) to bring it back
  const SHOW_HRRR = false;
  // rain or snow anywhere in the run? Without any, the snow level means nothing (the model then reports the ground), so
  // its map and its row on the card are left out. A run that does not say counts as wet.
  const WET = [D.m.fields.precip, D.live && D.live.d02 && D.live.d02.fields && D.live.d02.fields.precip].some(f => f && !(f.max < 0.01));
  const ORDER = SF.FIELD_ORDER.flatMap(k => (k === 't2' ? ['t2', 'freeze'] : [k])).filter(HAS).filter(k => SHOW_HRRR || (k !== 'dt2' && k !== 'dsnow')).filter(k => k !== 'snowlvl' || WET);
  // open on the hour nearest now, inside the run
  D.m.default_frame = Math.max(0, Math.min(D.m.frame_hours.length - 1, Math.round((Date.now() - Date.parse(D.m.init)) / 3600e3 / ((D.m.frame_hours[1] - D.m.frame_hours[0]) || 1))));
  const opt = v => Number.isFinite(v);

  // ---------------------------------------------------------------- map style: NWS colour fill over the shaded terrain
  // ---------------------------------------------------------------- the model's own pixels: each square is one model cell,
  // 1 km everywhere and 333 m inside the nest (dashed box), drawn from the nest's own sprites through the live client
  const NEST_ASK = {};
  // snow level within this much of the model ground counts as at the ground: whatever falls there is snow (the model
  // reports the ground when its whole column is below 0 °C wet-bulb; both fields are stored in 40-50 ft steps)
  const SNOW_GROUND_FT = 150;
  let nestElev = null;
  const nestElevFor = () => {
    if (nestElev === null) { nestElev = 'loading'; D.live.loadField('elev', 'd02').then(sp => { nestElev = sp || false; if (sp && A) A.M.draw(); }).catch(() => { nestElev = false; }); }
    return nestElev && nestElev !== 'loading' ? nestElev : null;
  };
  function nestFrameFor(f, frame) {
    const k = f === 'freeze' ? 't2' : f, m2 = D.live.d02;
    if (!m2 || !m2.fields || !m2.fields[k] || k === 'wdir') return null;
    if (!D.fields[k] || !D.fields[k][frame]) return null; // the 1 km field first: it covers the whole map; the nest's follows when it is in
    const cached = D.live.getCachedFrame ? D.live.getCachedFrame(k, 'd02', frame) : null;
    if (cached) return cached;
    const fk = `${k}:${frame}`;
    if (!NEST_ASK[fk]) {
      NEST_ASK[fk] = true;
      (D.live.loadFieldFrame ? D.live.loadFieldFrame(k, 'd02', frame, 'auto') : D.live.loadField(k, 'd02'))
        .then(fr => { if (fr && A) A.M.draw(); }).catch(() => { delete NEST_ASK[fk]; });
    }
    return null;
  }
  function drawNest(ctx, M) {
    if (!D.live.d02) return;
    const fr = nestFrameFor(M.field, M.frame), g2 = D.live.d02.grid;
    if (!fr || !g2) return;
    const { nx, ny } = g2, n = nx * ny, c = document.createElement('canvas'); c.width = nx; c.height = ny;
    const cc = c.getContext('2d'), img = cc.createImageData(nx, ny), el = M.field === 'snowlvl' ? nestElevFor() : null;
    if (!el && SF.colorLut) {
      const lut = SF.colorLut(D, M.field, fr), d32 = new Uint32Array(img.data.buffer), fb = fr.bytes;
      for (let i = 0; i < n; i++) d32[i] = lut[fb[i]];
    } else {
      const d = img.data;
      for (let i = 0; i < n; i++) {
        const b = fr.bytes[i];
        if (b === fr.missing) continue;
        if (el && el.bytes[i] !== el.missing && fr.offset + fr.scale * b <= el.offset + el.scale * el.bytes[i] + SNOW_GROUND_FT) continue;
        const rgb = SF.colorOf(D, M.field, fr.offset + fr.scale * b);
        if (!rgb) continue;
        d[i * 4] = rgb[0]; d[i * 4 + 1] = rgb[1]; d[i * 4 + 2] = rgb[2]; d[i * 4 + 3] = 255;
      }
    }
    cc.putImageData(img, 0, 0);
    const [x0, y0] = M.project(g2.lat1, g2.lon0), [x1, y1] = M.project(g2.lat0, g2.lon1);
    ctx.imageSmoothingEnabled = false; ctx.drawImage(c, x0, y0, x1 - x0, y1 - y0);
    ctx.setLineDash([3, 3]); ctx.strokeStyle = 'rgba(0,0,0,.55)'; ctx.lineWidth = 1; ctx.strokeRect(x0, y0, x1 - x0, y1 - y0); ctx.setLineDash([]);
  }
  const style = {
    paper: '#ffffff', terrainBlend: 'multiply', order: ['fill', 'terrain'],
    skip: (f, i, v) => f === 'snowlvl' && D.elev && v <= D.elev[i] + SNOW_GROUND_FT,
    skipOnly: 'snowlvl',
    fill: { alpha: 1, raw: true, stepped: ['freeze'] },
    after: () => {},
    overlay: (ctx, M) => drawAlertAreas(ctx, M),
    afterFill: (ctx, M) => drawNest(ctx, M),
    drawTerrain: () => {},
    labels: () => [],
  };

  let A = null, belowMod = null, belowP = null;
  // the "not an official NWS product" note sits by the name in the header; this line is only for sample data
  $('meta').innerHTML = D.m.sample ? '<span>Sample data, not a forecast</span>' : '';
  $('meta').hidden = !D.m.sample;

  // field list (desktop) and select (phone)
  const F1 = ORDER.filter(k => k !== 'dt2' && k !== 'dsnow');
  $('fields').innerHTML = F1.map(k => `<li><button type="button" data-f="${k}" aria-pressed="false">${NAME(k)}</button></li>`).join('');
  $('fields2').closest('.fl2').hidden = !SHOW_HRRR;
  $('fields2').innerHTML = [['dt2', 'temperature'], ['dsnow', 'snow']].filter(([k]) => SHOW_HRRR && HAS(k)).map(([k, t]) => `<li><button type="button" data-f="${k}" aria-pressed="false">${t}</button></li>`).join('');
  $('fields2').addEventListener('click', e => { const b = e.target.closest('button[data-f]'); if (b) A.setField(b.dataset.f); });
  $('fsel').innerHTML = ORDER.map(k => `<option value="${k}">${NAME(k)}</option>`).join('');
  $('fields').addEventListener('click', e => { const b = e.target.closest('button[data-f]'); if (b) A.setField(b.dataset.f); });
  // after a choice on a touch screen the picker lets go of the focus, so no focus outline lingers on it
  $('fsel').addEventListener('change', e => { A.setField(e.target.value); if (matchMedia('(pointer: coarse)').matches) e.target.blur(); });
  const fitSel = () => {
    const el = $('fsel'), o = el.options[el.selectedIndex]; if (!o || WIDE.matches) return;
    const c = (fitSel.c = fitSel.c || document.createElement('canvas').getContext('2d'));
    c.font = '600 16px "IBM Plex Mono",monospace';
    el.style.width = Math.ceil(c.measureText(o.text).width + 24) + 'px';
  };
  window.addEventListener('resize', fitSel);

  // time
  const SC = SF.scrubber($('scrub'), D, i => A.setFrame(i));
  $('play').addEventListener('click', () => { const on = SC.play(); $('play').textContent = on ? '❚❚ pause' : '▶ play'; });
  const hrs = D.m.frame_hours, last = hrs[hrs.length - 1];
  const seenDay = new Set();
  $('days').innerHTML = hrs.filter(h => { const c = SF.clock(D, h); if ((c.hr !== 11 && c.hr !== 12) || seenDay.has(c.day)) return false; seenDay.add(c.day); return true; }).map(h => `<span style="left:${(h / last * 100).toFixed(2)}%">${SF.clock(D, h).dShort}</span>`).join('');

  // Minimal stub for #q / #loc until below.js attaches full finder + streets.js
  let finderBound = false;
  const triggerFinder = () => { if (!finderBound) { finderBound = true; ensureBelow(); } };
  $('q').addEventListener('focus', triggerFinder);
  $('q').addEventListener('input', triggerFinder);
  $('loc').onclick = () => ensureBelow().then(b => b.locateClick());

  // a spot that is not a named forecast point: the 1 km reading at once, then the live client's forecast for it
  // (333 m inside the nest, 1 km outside, moved to the real ground), which replaces it when it arrives
  let spotN = 0, spotId = null;
  function spot(lat, lon, name, near) {
    const np = D.live.nearestPlace(lat, lon);
    if (!name && np.place && np.dist_mi < 0.35 && np.place.point && D.byId[np.place.point]) { A.select(SF.bySlug(D, np.place.slug)); return; }
    const sel = { name: name || np.label, near: near || null, lat, lon };
    A.select(sel);
    // cloud cover too, so the spot's weather icons come with the rest of its forecast
    D.live.forecastAt(lat, lon, { fields: ['t2', 'wspd', 'gust', 'wdir', 'snow', 'precip', 'rh', 'snowd'].concat(SHOW_HRRR ? ['dt2', 'dsnow'] : [], HAS('sky') ? ['sky'] : []) }).then(fc => {
      if (A.st.sel !== sel || !fc.inside) return;
      if (spotId) delete D.byId[spotId];
      spotId = '_spot' + (++spotN);
      const f = fc.series;
      D.byId[spotId] = { id: spotId, name: sel.name, lat, lon, elev_ft: fc.real_ground_ft, model_ground_ft: fc.model_ground_ft, grid: fc.grid,
        series: { t: f.t, wspd: f.wspd, gust: f.gust, wdir: f.wdir, snow_acc: f.snow_acc, snow_hr: f.snow_hr, precip_acc: f.precip_acc, rh: f.rh,
          wchill: f.wchill, hrrr_t: f.hrrr_t, hrrr_snow_acc: f.hrrr_snow_acc, hrrr_gust: [], snowlvl: [], sky: f.sky || [], wx: [],
          snow_depth: f.snow_depth && f.snow_depth.some(v => v != null) ? f.snow_depth : undefined } };
      sel.point = spotId;
      if (belowMod) belowMod.resetSel(); A.render();
    }).catch(e => console.warn(e));
  }
  const openSaved = s => (s.slug && SF.bySlug(D, s.slug) ? A.select(SF.bySlug(D, s.slug)) : spot(s.lat, s.lon, s.name));

  // ---------------------------------------------------------------- phone: next 24 hours as a sideways strip; tap an hour to show it
  // the hourly series of a spot, with water and snow per hour and cloud cover (NaN where the run has none)
  // interim sky icons: when the run has no cloud cover of its own, HRRR's for the same cycle from a side file
  // (web/v2/data/sky_hrrr/<cycle>.json, made by scripts/hrrr_sky_sidecar.py); ignored once a run carries WOOF's own
  let SKYX = null;
  const skyX = (lat, lon, h) => {
    const g = SKYX, i = Math.round((lat - g.lat0) / g.dlat), j = Math.round((lon - g.lon0) / g.dlon);
    return i < 0 || j < 0 || i >= g.ny || j >= g.nx || h < 0 || h >= g.hours ? NaN : g.b[(h * g.ny + i) * g.nx + j] / 100;
  };
  function hourly(sel) {
    const ser = SF.series(D, sel), p = sel.point && D.byId[sel.point], H = ser.hours, num = v => (v == null ? NaN : v);
    const pacc = p ? (p.series.precip_acc || []) : H.map((h, f) => SF.sample(D, 'precip', f, sel.lat, sel.lon));
    return {
      H, t: ser.t.map(num), wspd: ser.wspd.map(num), gust: (ser.gust || []).map(num), wdir: ser.wdir.map(num), snow_hr: (ser.snow_hr || []).map(num),
      snow_acc: ser.snow_acc,
      precip_hr: H.map((h, i) => (i === 0 ? 0 : Math.max(0, num(pacc[i]) - num(pacc[i - 1])))),
      sky: p && p.series.sky && p.series.sky.some(v => v != null) ? p.series.sky.map(num)
        : HAS('sky') ? H.map((h, f) => SF.sample(D, 'sky', f, sel.lat, sel.lon)) : SKYX ? H.map(h => skyX(sel.lat, sel.lon, h)) : H.map(() => NaN),
    };
  }
  // snow on the ground (in): the point's series, else the 1 km field; null when the run has neither
  function snowDepthAt(s, ro) {
    const p = s.point && D.byId[s.point];
    if (p && p.series.snow_depth && p.series.snow_depth.some(v => v != null)) { const v = p.series.snow_depth[ro.h]; return v == null ? NaN : v; }
    return HAS('snowd') ? SF.sample(D, 'snowd', ro.frame, s.lat, s.lon) : null;
  }
  // sun elevation (deg), low-precision solar position (USNO approximate formulas; ~0.1° near 2026)
  function sunElev(lat, lon, ms) {
    const d = ms / 864e5 - 10957.5, rad = Math.PI / 180;
    const g = (357.529 + 0.98560028 * d) * rad, q = 280.459 + 0.98564736 * d;
    const L = (q + 1.915 * Math.sin(g) + 0.020 * Math.sin(2 * g)) * rad, e = (23.439 - 3.6e-7 * d) * rad;
    const dec = Math.asin(Math.sin(e) * Math.sin(L)), ra = Math.atan2(Math.cos(e) * Math.sin(L), Math.cos(L));
    const ha = (((18.697374558 + 24.06570982441908 * d) % 24) * 15 + lon) * rad - ra;
    return Math.asin(Math.sin(lat * rad) * Math.sin(dec) + Math.cos(lat * rad) * Math.cos(dec) * Math.cos(ha)) / rad;
  }
  // the hour's weather: precipitation type first (water and snow per hour, temperature), else NWS sky-cover
  // categories (oktas: 0-1, 1-3, 3-5, 5-7, 7-8 eighths); windy at a sustained 25 mph; night when the sun is down
  function wx(R, i, lat, lon) {
    if (i < 0) return { kind: null, night: false, windy: false };
    const t = R.t[i], sn = R.snow_hr[i], pr = R.precip_hr[i], sky = R.sky[i];
    let kind = null;
    if (sn >= 0.1 || (pr >= 0.01 && t <= 32)) kind = 'snow';
    else if (pr >= 0.01 && t <= 34) kind = 'mix';
    else if (pr >= 0.01) kind = 'rain';
    else if (Number.isFinite(sky)) kind = sky < 0.125 ? 'clear' : sky < 0.375 ? 'mostly-clear' : sky < 0.625 ? 'partly' : sky < 0.875 ? 'mostly-cloudy' : 'cloudy';
    return { kind, night: sunElev(lat, lon, (D._initMs || (D._initMs = Date.parse(D.m.init))) + R.H[i] * 3600e3) < -0.833, windy: R.wspd[i] >= 25 };
  }
  const WORDS = { clear: ['Sunny', 'Clear'], 'mostly-clear': ['Mostly sunny', 'Mostly clear'], partly: ['Partly cloudy', 'Partly cloudy'],
    'mostly-cloudy': ['Mostly cloudy', 'Mostly cloudy'], cloudy: ['Cloudy', 'Cloudy'], rain: ['Rain', 'Rain'], snow: ['Snow', 'Snow'], mix: ['Rain and snow', 'Rain and snow'] };
  const word = w => [w.kind ? WORDS[w.kind][w.night ? 1 : 0] : '', w.windy ? (w.kind ? 'windy' : 'Windy') : ''].filter(Boolean).join(', ');
  // coloured weather icons: Meteocons by Bas Milius (MIT; web/v2/icons/meteocons/LICENSE), each its own file so their
  // gradient ids never clash; 'at' gives SVG <image> attributes for the graph, else an <img> for the page
  const ICON_FILE = { clear: ['clear-day', 'clear-night'], 'mostly-clear': ['partly-cloudy-day', 'partly-cloudy-night'],
    partly: ['partly-cloudy-day', 'partly-cloudy-night'], 'mostly-cloudy': ['overcast-day', 'overcast-night'], cloudy: ['overcast', 'overcast'],
    rain: ['rain', 'rain'], snow: ['snow', 'snow'], mix: ['sleet', 'sleet'] };
  const iconSrc = w => { const f = w.kind ? ICON_FILE[w.kind][w.night ? 1 : 0] : w.windy ? 'wind' : null; return f ? `icons/meteocons/${f}.svg` : null; };
  function icon(w) { const src = iconSrc(w); return src ? `<img class="wxi" src="${src}" alt="" width="28" height="28">` : ''; }
  // an arrow pointing the way the wind blows (drawn pointing down, i.e. for a north wind; rotated by the direction it comes from)
  const arrow = (x, y, dir, cls = 'g-a') => Number.isFinite(dir) ? `<path class="${cls}" transform="translate(${x.toFixed(1)},${y.toFixed(1)}) rotate(${Math.round(dir)})" d="M0,-6.5V6M-3.6,2.4L0,6.2L3.6,2.4"/>` : '';
  // 24 hours, as weather apps draw them: icons; temperature line; water/snow bars with amounts; a wind band (sustained
  // speed, gusts dashed when the run has them) with arrows, speed and direction; hours. A tap picks the nearest hour.
  let GX = [];
  function graph(R, items, st, W) {
    const n = items.length;
    if (!n) return '';
    const padX = Math.max(22, Math.round(W * 0.06)), x = k => padX + (n === 1 ? 0 : k / (n - 1) * (W - 2 * padX));
    const sp = (W - 2 * padX) / Math.max(1, n - 1), step = [1, 2, 3, 6].find(k => sp * k >= 40) || 6, sel = items.findIndex(o => o.fi === st.frame), f1 = v => v.toFixed(1);
    GX = items.map((o, k) => x(k));
    const line = (vals, y) => { let d = '', pen = false; vals.forEach((v, k) => { if (Number.isFinite(v)) { d += `${pen ? 'L' : 'M'}${f1(x(k))},${f1(y(v))}`; pen = true; } else pen = false; }); return d; };
    // rows (a dry stretch has no rain or snow bars: the temperature line takes their room)
    const wet = items.some(o => R.snow_hr[o.i] >= 0.05 || R.precip_hr[o.i] >= 0.01);
    const yI = 8, yT0 = 58, yT1 = wet ? 116 : 126, yP = 140, yW0 = 158, yW1 = 196, yA = 212, yS = 232, yD = 246, yH = 264, yDay = 286, Hh = 294;
    const tv = items.map(o => R.t[o.i]), ts = tv.filter(Number.isFinite), lo = Math.min(...ts), hi = Math.max(...ts);
    const yT = v => yT1 - (v - lo) / Math.max(4, hi - lo) * (yT1 - yT0);
    // the temperature's highs and lows: a high once the line has fallen a step below it, a low once it has risen a step
    // above it (the middle hour of a flat top or bottom). The step is a fifth of the range shown, 3 to 5 °F, so an
    // evening's 2-degree wobbles are not turns. One still open at the end is where the run stops, not a turn, and a first
    // turn within 2 °F of "now" says nothing "now" doesn't
    const turns = [], tStep = Math.min(5, Math.max(3, 0.2 * (hi - lo)));
    {
      let dir = 0, hS = -1, hE = -1, lS = -1, lE = -1;
      tv.forEach((t, k) => {
        if (!Number.isFinite(t)) return;
        if (hS < 0) { hS = hE = lS = lE = k; return; }
        if (dir >= 0) { if (t > tv[hS]) hS = hE = k; else if (t === tv[hS] && hE === k - 1) hE = k; }
        if (dir <= 0) { if (t < tv[lS]) lS = lE = k; else if (t === tv[lS] && lE === k - 1) lE = k; }
        if (dir >= 0 && t <= tv[hS] - tStep) { turns.push({ k: Math.round((hS + hE) / 2), hi: true }); dir = -1; lS = lE = k; }
        else if (dir <= 0 && t >= tv[lS] + tStep) { turns.push({ k: Math.round((lS + lE) / 2), hi: false }); dir = 1; hS = hE = k; }
      });
      if (turns.length && Math.abs(tv[turns[0].k] - tv[0]) < 2) turns.shift();
      // the bigger swings first, where two would crowd each other
      const ends = [0, ...turns.map(u => u.k), n - 1];
      turns.forEach((u, j) => { u.swing = Math.max(Math.abs(tv[u.k] - tv[ends[j]]) || 0, Math.abs(tv[u.k] - tv[ends[j + 2]]) || 0); });
    }
    const turnAt = new Map(turns.filter(u => u.k > 0 && u.k < n - 1).map(u => [u.k, u]));
    // labelled hours, each a column (icon, temperature, wind, direction, hour): "now" at the start, then every high and
    // low, then the clock (midnight, 6 am, noon, 6 pm with a 6-hour step, then 3 am, 9 am… where they still fit). A
    // column goes in only where its widest label clears its neighbours' (mono: 7.2 px a character at 12 px, 6.6 at 11)
    const showG = k => { const w = R.wspd[items[k].i], gu = R.gust[items[k].i]; return Number.isFinite(gu) && gu >= (Number.isFinite(w) ? w : 0) + 10; };
    const half = k => {
      const o = items[k], w = R.wspd[o.i], gu = R.gust[o.i];
      const wl = (Number.isFinite(w) ? String(Math.round(w)).length : 1) + (showG(k) ? 2 + String(Math.round(gu)).length : 0);
      return Math.max(15, o.lab.length * 3.6, wl * 3.3, SF.tdeg(tv[k]).length * 3.6);
    };
    const tickAt = new Array(n).fill(false), cols = [];
    const clash = (j, k) => Math.abs(x(j) - x(k)) < half(j) + half(k) + 2;
    const tryCol = k => { if (tickAt[k] || cols.some(j => clash(j, k))) return; tickAt[k] = true; cols.push(k); };
    tryCol(0);
    [...turnAt.values()].sort((a, b) => b.swing - a.swing).forEach(u => tryCol(u.k));
    // (no clock hour right beside a high or low that found no room, within a value label's width: it would read as
    // the high or low)
    const crowded = [...turnAt.keys()].filter(k => !tickAt[k]), tryTick = k => { if (!crowded.some(j => Math.abs(x(j) - x(k)) < 22)) tryCol(k); };
    items.forEach((o, k) => { if (o.c.hr % step === 0) tryTick(k); });
    if (step === 6) items.forEach((o, k) => { if (o.c.hr % 3 === 0) tryTick(k); });
    const ws = items.map(o => R.wspd[o.i]), gs = items.map(o => R.gust[o.i]), hasG = gs.some(Number.isFinite);
    const wMax = Math.max(20, Math.ceil(Math.max(...ws.filter(Number.isFinite), ...gs.filter(Number.isFinite), 0) / 10) * 10), yWv = v => yW1 - v / wMax * (yW1 - yW0);
    let g = `<svg class="gr" viewBox="0 0 ${W} ${Hh}" width="${W}" height="${Hh}" role="img" aria-label="Next ${n - 1} hours: weather, temperature, precipitation and wind">`;
    // the weather icons are ordinary images laid over the graph (placed in % so they scale with it): an SVG <image>
    // of an SVG file is not drawn by every phone browser
    const GI = [];
    // days: a dotted line at each midnight, and each day's name under its stretch of hours
    const mids = items.map((o, k) => (k > 0 && o.c.hr === 0 ? k : -1)).filter(k => k >= 0), cuts = [0, ...mids, n - 1];
    // (below the icons, and broken where the wind, direction and hour labels are)
    mids.forEach(k => { const X = f1(x(k)); g += `<line class="g-mid" x1="${X}" x2="${X}" y1="40" y2="${yW1}"/><line class="g-mid" x1="${X}" x2="${X}" y1="${yH + 8}" y2="${Hh - 2}"/>`; });
    for (let j = 0; j + 1 < cuts.length; j++) {
      const a = x(cuts[j]), b = x(cuts[j + 1]), c = items[cuts[j]].c, wd = b - a;
      const t = wd >= 80 ? `${c.dShort} ${c.date}` : wd >= 36 ? c.dShort : '';
      if (t) g += `<text class="g-day" x="${f1((a + b) / 2)}" y="${yDay}" text-anchor="middle">${SF.esc(t)}</text>`;
    }
    // the wind band's label (11 px mono: 6.6 px a character); it, the rain and snow bars and each temperature placed
    // are boxes the temperatures keep clear of
    const wl = `wind${hasG ? ', gusts dashed' : ''} · mph`;
    const boxes = [[padX - 6, yW0 - 17, padX - 2 + wl.length * 6.6, yW0 - 3]];
    // water / snow per hour, labelled
    items.forEach((o, k) => {
      const sn = R.snow_hr[o.i], pr = R.precip_hr[o.i], snowy = sn >= 0.05, wetH = pr >= 0.01;
      if (!snowy && !wetH) return;
      const hh = Math.max(3, Math.min(1, snowy ? sn / 1 : pr / 0.1) * 20);
      g += `<rect class="g-p" x="${f1(x(k) - 3)}" y="${f1(yP - hh)}" width="6" height="${f1(hh)}"/>`;
      boxes.push([x(k) - 3, yP - hh, x(k) + 3, yP]);
      if (tickAt[k]) {
        const s = `${snowy ? sn.toFixed(1) : pr.toFixed(2)}″`;
        g += `<text class="g-pl" x="${f1(x(k))}" y="${f1(yP - hh - 3)}" text-anchor="middle">${s}</text>`;
        boxes.push([x(k) - s.length * 3.3, yP - hh - 12, x(k) + s.length * 3.3, yP - hh - 2]);
      }
    });
    // the wind band: gridline, sustained speed as a shaded area, gusts dashed
    g += `<line class="g-base" x1="${padX}" x2="${W - padX}" y1="${yW1}" y2="${yW1}"/>`;
    // the band's label, on a patch of background so the selected-hour and day lines don't run through it
    const windLab = `<rect class="g-rbg" x="${padX - 6}" y="${yW0 - 17}" width="${f1(wl.length * 6.6 + 4)}" height="14"/><text class="g-r" x="${padX - 4}" y="${yW0 - 6}">${wl}</text>`;
    const area = line(ws, yWv);
    if (area) g += `<path class="g-wa" d="${area}L${f1(x(n - 1))},${yW1}L${f1(x(0))},${yW1}Z"/><path class="g-wl" d="${area}"/>`;
    if (hasG) g += `<path class="g-gl" d="${line(gs, yWv)}"/>`;
    g += `<text class="g-r" x="${W - padX + 4}" y="${f1(yWv(wMax) + 4)}" text-anchor="end">${wMax}</text>`;
    // selected hour
    if (sel >= 0) g += `<line class="g-sel" x1="${f1(x(sel))}" x2="${f1(x(sel))}" y1="38" y2="${yW1}"/>`;
    g += windLab;
    g += `<path class="g-t" d="${line(tv, yT)}"/>`;
    // temperatures, in this order: the selected hour, "now", the highs and lows (bigger swings first), the other
    // columns. A high's value sits over the line and a low's under it (over it where rain or snow bars are drawn); a
    // value moves to the other side if the line or something already placed is in the way, and one with no clear side
    // is left out (the selected hour's never is)
    const pxH = n === 1 ? 1 : (W - 2 * padX) / (n - 1);
    const lineY = px => { const f = Math.max(0, Math.min(n - 1, (px - padX) / pxH)), k = Math.min(n - 2, Math.floor(f)), a = tv[k], b = tv[k + 1]; return n > 1 && Number.isFinite(a) && Number.isFinite(b) ? yT(a + (b - a) * (f - k)) : NaN; };
    const hitsLine = b => { for (let px = b[0] - 2; px <= b[2] + 2; px += 1) { const y = lineY(px); if (y >= b[1] - 2 && y <= b[3] + 2) return true; } return false; };
    const clearOf = b => !boxes.some(c => b[0] < c[2] + 2 && c[0] < b[2] + 2 && b[1] < c[3] + 2 && c[1] < b[3] + 2);
    const fits = b => b[1] >= 36 && b[3] <= yW0 - 3 && !hitsLine(b) && clearOf(b);
    const byTurn = [...turnAt.values()].sort((a, b) => b.swing - a.swing).map(u => u.k);
    [...new Set([sel, 0, ...byTurn, ...cols])].forEach(k => {
      const v = tv[k], isSel = k === sel;
      if (k < 0 || !Number.isFinite(v) || !(isSel || tickAt[k] || turnAt.has(k))) return;
      const s = SF.tdeg(v), w2 = s.length * 3.6, X = x(k), Y = yT(v), u = turnAt.get(k);
      const over = [X - w2, Y - 19, X + w2, Y - 7], under = [X - w2, Y + 9, X + w2, Y + 21];
      const pref = u && !u.hi && !wet ? under : over, other = pref === over ? under : over;
      const b = fits(pref) ? pref : fits(other) ? other : isSel || clearOf(pref) ? pref : null;
      if (!b && !tickAt[k]) return;
      g += `<circle class="g-d${isSel ? ' on' : ''}" cx="${f1(X)}" cy="${f1(Y)}" r="${isSel ? 4.5 : 2.6}"/>`;
      if (!b) return;
      boxes.push(b);
      g += `<text class="g-v${isSel ? ' on' : ''}" x="${f1(X)}" y="${f1(b === over ? Y - 10 : Y + 19)}" text-anchor="middle">${s}</text>`;
    });
    items.forEach((o, k) => {
      if (!tickAt[k]) return;
      const src = iconSrc(o.W);
      if (src) GI.push({ src, x: x(k) - 15, y: yI - 4 });
      const w = R.wspd[o.i], gu = R.gust[o.i], d = R.wdir[o.i];
      g += arrow(x(k), yA, d);
      g += `<text class="g-w${o.W.windy ? ' windy' : ''}" x="${f1(x(k))}" y="${yS}" text-anchor="middle">${Number.isFinite(w) ? Math.round(w) : '–'}${showG(k) ? `<tspan class="g-g"> G${Math.round(gu)}</tspan>` : ''}</text>`;
      g += `<text class="g-dir" x="${f1(x(k))}" y="${yD}" text-anchor="middle">${SF.dir16(d)}</text>`;
      g += `<text class="g-h${o.isNow ? ' now' : ''}" x="${f1(x(k))}" y="${yH}" text-anchor="middle">${o.lab}</text>`;
    });
    const pc = (v, of) => (v / of * 100).toFixed(3) + '%';
    return g + '</svg>' + GI.map(i => `<img class="gri" src="${i.src}" alt="" style="left:${pc(i.x, W)};top:${pc(i.y, Hh)};width:${pc(30, W)}">`).join('');
  }
  const WIDE = window.matchMedia('(min-width: 901px)');
  const placeSearch = () => { const sr = $('srch'); if (WIDE.matches) { if (sr.parentNode.tagName !== 'HEADER') $('hright').before(sr); } else if (sr.parentNode.tagName !== 'ASIDE') document.querySelector('aside').prepend(sr); };
  placeSearch(); WIDE.addEventListener && WIDE.addEventListener('change', placeSearch);
  WIDE.addEventListener && WIDE.addEventListener('change', () => { if (A) A.render(); });

  function renderHours(st, a, R, hrsW) {
    const el = $('hours');
    $('band').innerHTML = '';
    if (!el || !st.sel || !SF.inGrid(D, st.sel.lat, st.sel.lon)) return;
    R = R || hourly(st.sel);
    const H = R.H, h0 = hrs[D.m.default_frame], i0 = Math.max(0, H.indexOf(h0)), i1 = H.length;
    const nowH = (Date.now() - Date.parse(D.m.init)) / 3600e3, items = [];
    for (let i = i0; i < i1; i++) {
      const h = H[i], fi = hrs.indexOf(h);
      if (fi < 0) continue;
      const c = SF.clock(D, h), isNow = Math.abs(nowH - h) <= 0.5;
      items.push({ i, h, fi, c, isNow, lab: isNow ? 'now' : c.hr === 12 ? 'noon' : `${c.h12}${TS}${c.am ? 'am' : 'pm'}`, W: wx(R, i, st.sel.lat, st.sel.lon) });
    }
    const noSky = items.every(o => !Number.isFinite(R.sky[o.i]));
    // from now to the end of the run
    const shown = items.length ? items[items.length - 1].h - items[0].h : 0;
    const title = shown >= 1 ? `Next ${shown} hours, to ${SF.tShort(D, items[items.length - 1].h)}` : 'This forecast run has ended';
    const head = `<div class="hh"><h4>${title}</h4></div>`;
    const note = noSky ? '<p class="hn">Icons show rain, snow and wind only: this run has no cloud cover, so dry hours have none.</p>' : ''; // HRRR cloud credit: in About
    el.innerHTML = head + `<div class="grw">${graph(R, items, st, hrsW || el.clientWidth || 360)}</div>` + note;
    // a tap or click on the graph picks the nearest hour
    const gs = el.querySelector('svg.gr');
    if (gs) gs.onclick = e => {
      const r = gs.getBoundingClientRect(), px = (e.clientX - r.left) * (gs.viewBox.baseVal.width / r.width);
      let best = 0; GX.forEach((gx, k) => { if (Math.abs(gx - px) < Math.abs(GX[best] - px)) best = k; });
      a.setFrame(items[best].fi);
    };
  }

  // ---------------------------------------------------------------- status bar: how old this forecast is, whether a newer one
  // is out (latest.json, checked every 10 minutes while the page is open and when it comes back to the front), and a refresh
  const ST = { checked: Date.now(), newer: null, err: false, busy: false, run: null }, INIT = Date.parse(D.m.init);
  const ampm = c => `${c.dShort} ${c.h12}${TS}${c.am ? 'am' : 'pm'}`;
  const nowFrame = () => Math.max(0, Math.min(hrs.length - 1, Math.round((Date.now() - INIT) / 3600e3 / ((hrs[1] - hrs[0]) || 1))));
  // when the next forecast should be out: runs start from HRRR's 00Z and 12Z cycles (cron 01:20Z and 13:20Z in
  // .github/workflows/live_forecast.yml) and take about 2 hours on the GPU, so each is out about 3.5 hours after its
  // start time. A `next_expected_utc` in latest.json, if the pipeline writes one, takes precedence.
  const CYCLE_H = 12, READY_H = 3.5, GRACE_H = 1;
  const NEXT = Date.parse((D.live.latest || {}).next_expected_utc || '') || INIT + (CYCLE_H + READY_H) * 3.6e6;
  const atTime = t => {
    const off = D.m.tz.offset_hours * 3.6e6, d = new Date(Math.round(t / 18e5) * 18e5 + off), n = new Date(Date.now() + off), hr = d.getUTCHours(), m = d.getUTCMinutes();
    const day = d.toISOString().slice(0, 10) === n.toISOString().slice(0, 10) ? '' : ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'][d.getUTCDay()] + ' ';
    return `${day}${hr % 12 || 12}${m ? ':' + String(m).padStart(2, '0') : ''}${TS}${hr < 12 ? 'am' : 'pm'}`;
  };
  function renderStatus() {
    // green until the next run is an hour overdue, amber while it is late, red once another one is due as well
    const now = Date.now(), ageH = (now - INIT) / 3.6e6, late = now - NEXT;
    const state = ST.newer ? 'new' : late < GRACE_H * 3.6e6 ? 'fresh' : late < CYCLE_H * 3.6e6 ? 'aging' : 'stale';
    // a forecast run going on GitHub Actions right now (/api/run): say so, with when it should be out
    const run = !ST.newer && ST.run, eta = run ? run.eta : 0;
    // wide screens get the full sentence, phones a short one that fits on one line
    const onTime = run && now < eta + 20 * 6e4;
    const nxtW = run ? (onTime ? `new forecast being made, out about ${atTime(eta)}` : 'new forecast being made, taking longer than usual')
      : state === 'fresh' ? (late < 0 ? `next forecast about ${atTime(NEXT)}` : 'next forecast due now') : state === 'aging' ? `next was due about ${atTime(NEXT)}` : '';
    // (phones: a red age already says a very old one is late)
    const nxtP = run ? (onTime ? `new one ~${atTime(eta)}` : 'new one late')
      : state === 'fresh' ? (late < 0 ? `next ~${atTime(NEXT)}` : 'next due now') : state === 'aging' ? 'next is late' : '';
    const nxt = (nxtW ? `<span class="st-w">${nxtW}</span>` : '') + (nxtP ? `<span class="st-p">${nxtP}</span>` : '');
    const mins = Math.round((Date.now() - ST.checked) / 6e4), chk = mins < 1 ? 'just now' : mins < 60 ? `${mins}${TS}min ago` : `${Math.round(mins / 60)}${TS}h ago`;
    const main = ST.newer
      ? (ST.newer.init_utc && Date.parse(ST.newer.init_utc) === INIT
          ? '<b>An updated forecast is out</b>'
          : `<b>A newer forecast is out</b>, from ${ampm(SF.clock(D, (Date.parse(ST.newer.init_utc) - INIT) / 3.6e6))}`)
      : `<span class="st-w">Forecast from ${ampm(SF.clock(D, 0))}<span class="st-tz"> ${SF.esc(D.m.tz.name)}</span> · </span><span class="st-p st-fw">Forecast </span><span class="st-age" style="white-space:nowrap">${ageH < 1 ? 'under an hour' : Math.round(ageH) + TS + 'h'} old</span>${state === 'stale' ? '<span class="st-w"> · newer runs are late</span>' : ''}${nxt ? `<span class="st-n"><span class="st-sep${nxtW ? '' : ' st-p'}${nxtP ? '' : ' st-w'}"> · </span>${nxt}</span>` : ''}`;
    const sub = ST.busy ? 'checking…' : ST.err ? 'couldn’t check for a newer one' : `checked ${chk}`;
    const el = $('status');
    el.className = 'status ' + state + (run ? ' run' : '');
    el.innerHTML = `<span class="st-m"><span class="dot" aria-hidden="true"></span>${main}</span><span class="st-s">${sub}</span>` +
      '<span class="st-g">' + (ST.newer ? '' : `<button type="button" class="st-a" id="st-a" title="Copy instructions for an AI agent (ChatGPT, Claude…)" aria-label="Copy instructions for an AI agent"><svg viewBox="0 0 16 16" aria-hidden="true"><rect x="5.5" y="5.5" width="8" height="9" rx="1" fill="none" stroke="currentColor" stroke-width="1.3"/><path d="M10.5 3.5v-1a1 1 0 0 0-1-1h-6a1 1 0 0 0-1 1v8a1 1 0 0 0 1 1h1" fill="none" stroke="currentColor" stroke-width="1.3"/></svg>agents</button>`) +
      `<button type="button" class="st-r" id="st-r" aria-label="${ST.newer ? 'load the newer forecast' : `check for a newer forecast (${sub})`}">${ST.newer ? 'load it' : '↻<span class="st-rl"> refresh</span>'}</button>` + '</span>';
    $('st-r').onclick = () => {
      if (!ST.newer) return ensureBelow().then(b => b.check());
      try {
        for (const k of ['sfwx.r2.boot', 'sfwx.r2.al', 'sfwx.r2.fk', 'sfwx.r2.fb', 'sfwx.r2.sk', 'sfwx.r2.sp']) localStorage.removeItem(k);
      } catch (e) {}
      location.reload();
    };
    if ($('st-a')) $('st-a').onclick = () => ensureBelow().then(b => b.copyAgent());
  }
  renderStatus();

  // "Near Stewart Lake (3.4 mi N)" and "6.2 mi NE of Pecos" as "Near Stewart Lake", "Near Pecos" where room is short
  const shortName = n => String(n).replace(/\s*\([\d.]+\s*mi [NSEW]{1,3}\)$/, '').replace(/^[\d.]+\s*mi [NSEW]{1,3} of (.+)$/, 'Near $1');
  // phone: what the map tap or the time slider just picked, right under the map
  function renderPick(st, ro) {
    const el = $('pick');
    if (!ro) { el.innerHTML = ''; return; }
    // "Near Stewart Lake (3.4 mi N)" and "6.2 mi NE of Pecos" read as "Near Stewart Lake", "Near Pecos" here
    const s = ro.sel, nm = shortName(s.name || `${fmt.lat(s.lat)}, ${fmt.lon(s.lon)}`);
    const val = ro.inside ? `${fmt.temp(ro.t2)} · ${SF.dir16(ro.wdir)} ${fmt.mph(ro.wspd)}` : 'outside our grid';
    el.innerHTML = `<span class="pk-n">${SF.esc(nm)}</span><span class="pk-v">${SF.esc(val)}</span>`;
  }
  let lastKeyF = null;
  function renderKey(f, keyW) {
    if (f === lastKeyF) return;
    lastKeyF = f;
    const u = D.m.fields[f].units;
    const src = f === 'dt2' || f === 'dsnow' ? 'blue: lower than HRRR' : '';
    const note = f === 'snow' ? 'Under 0.1 in: no fill.' : f === 'snowlvl' ? 'No fill: the snow level is at the ground, so anything falling there is snow.' : f === 'precip' ? 'Under 0.01 in: no fill.' : f === 'gust' && !D.m.sample ? 'The strongest 10 m wind in the past hour; none at the start of the run.' : f === 'dt2' && !D.m.sample ? 'HRRR moved to this model’s ground (3.6 °F per 1,000 ft) before subtracting.' : '';
    const nm = (D.m.fields[f] && D.m.fields[f].label) || NAME(f);
    const name = { dt2: 'Temperature, this model minus HRRR', dsnow: 'New snow, this model minus HRRR' }[f] || nm;
    if (f === 'freeze') {
      const P = SF_PALETTE.freeze, row = (c, t) => `<span class="fz"><i style="background:${c}"></i>${t}</span>`;
      $('key').innerHTML = `<div class="key-h"><b>Freezing and frost, air at 2 m</b><span>NWS categories</span></div><div class="fzl">` +
        (SF.unit() === 'C'
          ? row(P.under, 'hard freeze: −2 °C and below') + row(P.colors[0], 'freeze: −2 to 0 °C') + row(P.colors[1], 'frost possible: 0 to 2 °C') + row(P.colors[2], 'above 2 °C')
          : row(P.under, 'hard freeze: 28 °F and below') + row(P.colors[0], 'freeze: 28 to 32 °F') + row(P.colors[1], 'frost possible: 32 to 36 °F') + row(P.colors[2], 'above 36 °F')) +
        '</div>';
      return;
    }
    $('key').innerHTML = `<div class="key-h"><b>${SF.esc(name)}, ${SF.esc(u === '°F' ? SF.tu() : u)}</b><span>${src}</span></div>` + SF.keyStrip(D, f, keyW || $('key').clientWidth || 360) +
      `<div class="key-n">${SF.esc(note)}</div>`;
  }

  // ---------------------------------------------------------------- NWS alerts: the watches, warnings and advisories in effect
  // at the spot, at the top of its card. /api/alerts lists those anywhere in the forecast area; which cover the spot is
  // worked out here from the NWS zone outlines (live_client.js alertsAt), so the spot is never sent anywhere.
  const AL = { ok: null, list: [], t: 0, open: new Set() };
  function takeAlerts(j) {
    // (with zone alerts listed but no zone outlines to place them, nothing can be said about a spot: treated as not loaded)
    if (j && j.ok !== false && Array.isArray(j.alerts) && (j.alerts.every(a => a.polygons && a.polygons.length) || ZONES)) { AL.ok = true; AL.list = j.alerts; AL.t = Date.now(); }
    else if (!(AL.ok && Date.now() - AL.t < 30 * 60e3)) { AL.ok = false; AL.list = []; } // keep a recent list through a failed check
  }
  takeAlerts(D.alerts0);
  async function refreshAlerts() {
    const j = await withZones(fetch(window.SF_ALERTS_URL, { cache: 'no-cache' }).then(r => (r.ok ? r.json() : null)).catch(() => null));
    const before = JSON.stringify(AL.list.map(a => a.id)) + AL.ok;
    takeAlerts(j);
    if (JSON.stringify(AL.list.map(a => a.id)) + AL.ok !== before) { if (belowMod) belowMod.resetSel(); A.render(); A.M.draw(); }
  }
  const alertsHere = s => (AL.ok && AL.list.length && Number.isFinite(s.lat) ? alertsAt(AL.list, ZONES, s.lat, s.lon) : []);
  let AL_FMT = null;
  const alTime = iso => {
    const d = new Date(iso);
    if (!Number.isFinite(d.getTime())) return '';
    if (!AL_FMT) AL_FMT = new Intl.DateTimeFormat('en-US', { timeZone: 'America/Denver', weekday: 'short', hour: 'numeric', minute: '2-digit', hour12: true });
    const p = Object.fromEntries(AL_FMT.formatToParts(d).map(x => [x.type, x.value]));
    return `${p.weekday} ${p.hour}${p.minute !== '00' ? ':' + p.minute : ''}${TS}${String(p.dayPeriod || '').toLowerCase()}`;
  };
  // the alerts at a map hour: in effect at any time in the hour around it (a frame is the top of an hour)
  const alertsAtHour = h => {
    const t = INIT + h * 3600e3;
    return AL.ok ? AL.list.filter(a => { const on = Date.parse(a.onset || a.sent), end = Date.parse(a.ends || a.expires); return !(on > t + 30 * 60e3) && !(end <= t - 30 * 60e3); }) : [];
  };
  const alColor = a => (/^#[0-9a-f]{6}$/i.test(a.color || '') ? a.color : '#111111');
  // under the map key: the alerts drawn on the map at this hour, and those that start later
  function renderAlertKey(st) {
    const el = $('alkey'), t = INIT + hrs[st.frame] * 3600e3, uniq = l => [...new Map(l.map(a => [a.event + a.color, a])).values()];
    const all = alertsAtHour(hrs[st.frame]), lean = a => (all.indexOf(a) % 2 ? '45deg' : '-45deg'), on = uniq(all), later = uniq(AL.ok ? AL.list.filter(a => Date.parse(a.onset || a.sent) > t + 30 * 60e3) : []);
    el.hidden = !on.length && !later.length;
    el.innerHTML = el.hidden ? '' : (on.length ? 'NWS alerts at this hour, outlined on the map: ' + on.map(a => `<span class="ak"><i class="ak-c" style="--c:${alColor(a)};--a:${lean(a)}"></i>${SF.esc(a.event)}</span>`).join(' ') : 'NWS alerts: none at this hour.') +
      (later.length ? ` Later: ${later.map(a => `${SF.esc(a.event)} from ${SF.esc(alTime(a.onset))}`).join('; ')}.` : '');
  }
  // NWS alert areas at the hour shown (alertsAtHour), over everything else and under the labels: a dark line on the
  // area's edge, a line in the alert's hazard-map colour just inside it, then a hatched band a few px wide, so even an
  // area as big as the map leaves the forecast clear. Storm-based warnings by their own outline; the others by the
  // zones they name, whose shared borders drop out (neighbouring zones share their border points exactly:
  // scripts/build_nws_zones.py), leaving the edge of the whole area. The most important is drawn last, on top; a
  // second alert's hatching leans the other way. Drawn by the map's overlay hook (core.js), so it is there from the
  // first frame, before below.js and its roads arrive.
  const AREAS = { k: '', list: [] };
  let OFF = null;
  const ringsPath = (c, rings) => { c.beginPath(); for (const P of rings) { c.moveTo(P[0], P[1]); for (let i = 2; i < P.length; i += 2) c.lineTo(P[i], P[i + 1]); c.closePath(); } };
  const segPath = (c, S) => { c.beginPath(); for (let i = 0; i < S.length; i += 4) { c.moveTo(S[i], S[i + 1]); c.lineTo(S[i + 2], S[i + 3]); } };
  // [lon, lat] -> model-cell coordinates (the map's drawing space)
  const cellXY = (M, lon, lat) => { const g = D.g; return [(lon - g.lon0) / (g.lon1 - g.lon0) * M.GW, (g.lat1 - lat) / (g.lat1 - g.lat0) * M.GH]; };
  const ringCells = (M, r) => { const P = new Float32Array(r.length * 2); r.forEach(([lon, lat], i) => { const [x, y] = cellXY(M, lon, lat); P[2 * i] = x; P[2 * i + 1] = y; }); return P; };
  // [lon, lat] rings -> the edge of their union: the segments no two rings share, in cell coordinates
  const edgeOf = (M, rings) => {
    const n = new Map(), out = [];
    for (const r of rings) for (let i = 1; i < r.length; i++) {
      const u = r[i - 1], v = r[i];
      if (u[0] === v[0] && u[1] === v[1]) continue;
      const k = u[0] < v[0] || (u[0] === v[0] && u[1] < v[1]) ? `${u[0]},${u[1]},${v[0]},${v[1]}` : `${v[0]},${v[1]},${u[0]},${u[1]}`;
      const e = n.get(k);
      if (e) e.c++; else n.set(k, { u, v, c: 1 });
    }
    for (const e of n.values()) if (e.c === 1) out.push(...cellXY(M, e.u[0], e.u[1]), ...cellXY(M, e.v[0], e.v[1]));
    return new Float32Array(out);
  };
  function drawAlertAreas(ctx, M) {
    const on = alertsAtHour(hrs[M.frame]), k = on.map(a => a.id).join('|') + '#' + (ZONES ? ZONES.length : 0);
    if (k !== AREAS.k) {
      AREAS.k = k;
      AREAS.list = on.slice().reverse().map(a => {
        const rr = a.polygons && a.polygons.length ? a.polygons : (ZONES || []).filter(z => (a.zones || []).includes(z.id)).flatMap(z => z.rings);
        return { a, rings: rr.map(r => ringCells(M, r)), edge: edgeOf(M, rr) };
      }).filter(x => x.rings.length);
    }
    if (!AREAS.list.length) return;
    const s = M.s, d = M.dpr, T = [d * s, 0, 0, d * s, -M.X0 * s * d, -M.Y0 * s * d], W = M.W, H = M.H, BAND = 11;
    if (!OFF) OFF = document.createElement('canvas');
    if (OFF.width !== M.cv.width || OFF.height !== M.cv.height) { OFF.width = M.cv.width; OFF.height = M.cv.height; }
    const o = OFF.getContext('2d');
    AREAS.list.forEach(({ a, rings, edge }, n) => {
      const back = (AREAS.list.length - 1 - n) % 2;
      o.setTransform(1, 0, 0, 1, 0, 0); o.globalCompositeOperation = 'source-over'; o.clearRect(0, 0, OFF.width, OFF.height);
      o.setTransform(...T); o.lineCap = o.lineJoin = 'round'; o.lineWidth = 2 * BAND / s; o.strokeStyle = '#000';
      segPath(o, edge); o.stroke();                                                  // a band on both sides of the edge,
      o.globalCompositeOperation = 'destination-in'; ringsPath(o, rings); o.fill();   // its inside half,
      o.globalCompositeOperation = 'source-in'; o.setTransform(d, 0, 0, d, 0, 0);    // hatched
      o.strokeStyle = alColor(a); o.lineWidth = 1.4; o.beginPath();
      for (let x = -H; x < W + H; x += 6) { o.moveTo(x, back ? 0 : H); o.lineTo(x + H, back ? H : 0); }
      o.stroke();
      ctx.save(); ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.globalAlpha = 0.85; ctx.drawImage(OFF, 0, 0); ctx.restore();
    });
    ctx.save(); ctx.setTransform(...T); ctx.lineCap = ctx.lineJoin = 'round';
    ctx.strokeStyle = '#222'; ctx.lineWidth = 2.2 / s;
    for (const { edge } of AREAS.list) { segPath(ctx, edge); ctx.stroke(); }
    for (const { a, rings, edge } of AREAS.list) {
      ctx.save(); ringsPath(ctx, rings); ctx.clip();
      segPath(ctx, edge); ctx.lineWidth = 2 * 3 / s; ctx.strokeStyle = alColor(a); ctx.stroke();
      ctx.restore();
    }
    ctx.restore();
  }
  const alWhen = a => {
    const on = Date.parse(a.onset), end = a.ends ? `until ${alTime(a.ends)}` : a.expires ? `expires ${alTime(a.expires)}` : '';
    return [Number.isFinite(on) && on > Date.now() + 5 * 60e3 ? `from ${alTime(a.onset)}` : '', end].filter(Boolean).join(' ');
  };
  // NWS text comes hard-wrapped: lines join into paragraphs, blank lines part them
  const alParas = t => String(t || '').replace(/\r/g, '').split(/\n\s*\n/).map(x => x.replace(/\s*\n\s*/g, ' ').trim()).filter(Boolean);
  function alertsHtml(list, s) {
    if (!list.length) return '';
    return '<div class="alrts">' + list.map(a => {
      const c = alColor(a), id = SF.esc(a.id || a.event);
      const body = [a.headline && a.headline !== a.event ? `<p class="al-hl">${SF.esc(a.headline)}</p>` : '', ...alParas(a.description).map(x => `<p>${SF.esc(x)}</p>`),
        ...alParas(a.instruction).map(x => `<p>${SF.esc(x)}</p>`),
        `<p class="al-s">${SF.esc(a.sender || 'National Weather Service')} · <a href="${SF.nwsLink(s.lat, s.lon)}">weather.gov<span class="ar"> ↗</span></a></p>`].join('');
      return `<details class="alrt" data-al="${id}"${AL.open.has(a.id || a.event) ? ' open' : ''}><summary><i class="al-c" style="background:${c}"></i><span class="al-e">${SF.esc(a.event)}</span> <span class="al-w">${SF.esc(alWhen(a))}</span></summary><div class="al-b">${body}</div></details>`;
    }).join('') + '</div>';
  }
  // an opened alert stays open while the card redraws (the hour changes, the map is tapped)
  $('ro').addEventListener('toggle', e => { const d = e.target; if (d.matches && d.matches('details[data-al]')) { if (d.open) AL.open.add(d.dataset.al); else AL.open.delete(d.dataset.al); } }, true);

  // ---------------------------------------------------------------- report a problem: a form that the site's /api/report
  // files as an issue in a private repository (no address of the owner's anywhere). Its links show only when that is
  // switched on; in the preview (no server) the form opens but sends nothing.
  const REP = { on: false, demo: !!document.querySelector('meta[name="sf-data-root"]'), key: null, ts: null, wid: null, ctx: null };
  function renderReadout(st, ro, a, R) {
    if (!ro) { $('ro').innerHTML = ''; return; }
    const s = ro.sel, own = s.name || `${fmt.lat(s.lat)}, ${fmt.lon(s.lon)}`, sv = st.saved.find(x => SF.selKey(x) === SF.selKey(s)), name = (sv && sv.label) || own;
    if (!ro.inside) {
      const u = SF.nwsLink(s.lat, s.lon);
      $('ro').innerHTML = `<h2>${SF.esc(name)}</h2><div class="sub">${fmt.lat(s.lat)}, ${fmt.lon(s.lon)}</div>
        <div class="out"><p>Outside our grid. This forecast covers 35.31–36.39°${TS}N and 105.07–107.00°${TS}W.</p>
        <p>The National Weather Service forecast for this spot: <a href="${u}">forecast.weather.gov</a></p><p class="url">${SF.esc(u)}</p></div>`;
      return;
    }
    const saved = a.isSaved(s);
    const here = alertsHere(s);
    const sd = snowDepthAt(s, ro);
    R = R || hourly(s);
    const W = wx(R, R.H.indexOf(ro.h), s.lat, s.lon), cond = icon(W) ? `<br><span class="cond">${icon(W)} ${SF.esc(word(W))}</span>` : '';
    // snow still to fall: from the hour shown to the end of the run
    const acc = (R.snow_acc || []).map(v => (v == null ? NaN : v)), hEnd = hrs[hrs.length - 1], iH = R.H.indexOf(ro.h);
    const ahead = iH >= 0 && Number.isFinite(acc[acc.length - 1]) && Number.isFinite(acc[iH]) ? Math.max(0, acc[acc.length - 1] - acc[iH]) : NaN;
    const byEnd = SF.tShort(D, hEnd), snowLine = ahead >= 0.1 ? `<br><span class="snowx">Snow: ${SF.esc(fmt.inch(ahead))} by ${SF.esc(byEnd)}</span>` : '';
    const rows = [
      ['temperature', fmt.temp(ro.t2)], ['wind', `${SF.dir16(ro.wdir)} ${fmt.mph(ro.wspd)}`], ['wind chill', fmt.temp(ro.wchill)],
      [`snow expected by ${SF.esc(byEnd)}`, fmt.inch(ahead)], ['new snow so far', ro.snow >= 0.05 ? fmt.inch(ro.snow) : null], ['snow on the ground', sd === null || !Number.isFinite(sd) ? null : fmt.inch(sd)],
      ['snow level', HAS('snowlvl') && WET && Number.isFinite(ro.snowlvl) ? (Number.isFinite(ro.model) && ro.snowlvl <= ro.model + SNOW_GROUND_FT ? 'below this spot' : fmt.ft(Math.round(ro.snowlvl / 50) * 50)) : null], ['humidity', fmt.pct(ro.rh)],
      ['NWS alerts', AL.ok && !here.length ? 'none in effect' : null],
      ['official forecast', `<a href="${SF.nwsLink(s.lat, s.lon)}">weather.gov<span class="ar"> ↗</span></a>`],
    ].filter(r => r[1] !== null);
    const gp = s.point && D.byId[s.point], grid = gp && gp.grid ? (String(gp.grid).startsWith('d02') ? '333 m grid' : '1 km grid') : '1 km grid';
    $('ro').innerHTML = `<h2>${SF.esc(name)}</h2><div class="sub">${name !== own ? SF.esc(own) + '<br>' : ''}${s.near ? SF.esc(s.near) + '<br>' : ''}${Number.isFinite(ro.real) ? fmt.ft(ro.real) + ' · ' : ''}${SF.esc(SF.tShort(D, ro.h))} ${SF.esc(D.m.tz.name)} · ${grid}</div>${alertsHtml(here, s)}
      <div class="hero"><span class="big">${opt(ro.t2) ? SF.neg(Math.round(SF.tconv(ro.t2))) : '–'}<small>${SF.tu()}</small></span><span class="hw">${SF.dir16(ro.wdir)} ${fmt.mph(ro.wspd)}<br><span>feels like</span> ${fmt.temp(ro.wchill)}${cond}${snowLine}</span></div>
      <div class="hours" id="hours"></div>
      <dl>${rows.map(([k, v]) => { const hx = k === 'temperature' || k === 'wind' || k === 'wind chill' ? ' class="hx"' : ''; return `<dt${hx}>${k}</dt><dd${hx}>${v}</dd>`; }).join('')}</dl>
      <div class="acts"><button class="lk" type="button" id="save" aria-label="${saved ? 'remove from your places' : 'save to your places'}">${saved ? 'remove<span class="lg"> from your places</span>' : 'save<span class="lg"> to your places</span>'}</button><button class="lk" type="button" id="share">share</button>${REP.on ? '<button class="lk" type="button" data-rep>report a problem</button>' : ''}</div>`;
    $('save').onclick = () => a.toggleSave();
    const say = [opt(ro.t2) ? fmt.temp(ro.t2) : null, word(W) ? word(W).toLowerCase() : null, opt(ro.wspd) ? `wind ${SF.dir16(ro.wdir)} ${fmt.mph(ro.wspd)}` : null].filter(Boolean).join(', ');
    $('share').onclick = () => ensureBelow().then(b => b.shareSpot(s, `${s.name === 'Your location' ? 'Here' : own}, ${ro.frame === D.m.default_frame ? 'now' : SF.tShort(D, ro.h)}: ${say}`));
  }

  // your places, in the panel: one place a row, the one shown in bold. "edit" turns each row into its name, to rename
  // (kept on this device with the place; an empty name goes back to the place's own) or remove. Drawn again only when
  // the list, the place shown or the mode changes, so a name being typed is never redrawn under the cursor
  let SVED = false, svSig = '';
  const ownName = sv => sv.name || `${fmt.lat(sv.lat)}, ${fmt.lon(sv.lon)}`, svName = sv => sv.label || ownName(sv);
  const svSigOf = st => JSON.stringify([SVED, st.sel ? SF.selKey(st.sel) : '', st.saved.map(x => [SF.selKey(x), x.label || '', x.name || ''])]);
  function renameSaved(st, i, v) {
    const sv = st.saved[i];
    if (!sv) return;
    v = String(v || '').replace(/[\u0000-\u001f\u007f]/g, '').replace(/\s+/g, ' ').trim().slice(0, 40);
    if (v && v !== ownName(sv)) sv.label = v; else delete sv.label;
    if (!SF.store.put(st.saved)) st.msg = 'Saved for this visit only; this browser is not keeping data.';
    svSig = svSigOf(st);   // the rows already show what was typed
    A.render();
  }
  function renderSaved(st) {
    const el = $('saved');
    if (!st.saved.length) SVED = false;
    el.hidden = !st.saved.length;
    const sig = svSigOf(st);
    if (sig === svSig) return;
    svSig = sig;
    if (!st.saved.length) { el.innerHTML = ''; return; }   // nothing saved yet: no heading, no edit button
    const cur = st.sel ? SF.selKey(st.sel) : '';
    el.innerHTML = `<div class="sv-hd"><span>your places</span><button class="lk" type="button" id="sv-ed" aria-pressed="${SVED}">${SVED ? 'done' : 'edit'}</button></div><ul class="svl">` +
      st.saved.map((sv, i) => {
        const nm = SF.esc(svName(sv));
        return SVED
          ? `<li class="ed"><input class="sv-in" data-i="${i}" value="${nm}" maxlength="40" autocomplete="off" spellcheck="false" enterkeyhint="done" aria-label="Name for ${SF.esc(ownName(sv))}"><button class="lk" type="button" data-rm="${i}" aria-label="Remove ${nm} from your places">remove</button></li>`
          : `<li><button class="lk" type="button" data-s="${i}" title="${nm}"${SF.selKey(sv) === cur ? ' aria-current="true"' : ''}>${nm}</button></li>`;
      }).join('') + '</ul>';
    el.querySelectorAll('[data-s]').forEach(b => b.onclick = () => openSaved(st.saved[+b.dataset.s]));
    el.querySelectorAll('[data-rm]').forEach(b => b.onclick = () => { st.saved.splice(+b.dataset.rm, 1); SF.store.put(st.saved); A.render(); });
    el.querySelectorAll('.sv-in').forEach(inp => {
      inp.onchange = () => renameSaved(st, +inp.dataset.i, inp.value);
      inp.onkeydown = e => {
        if (e.key === 'Enter') { e.preventDefault(); inp.blur(); }
        else if (e.key === 'Escape') { inp.value = svName(st.saved[+inp.dataset.i]); inp.blur(); }
      };
    });
    $('sv-ed').onclick = () => { SVED = !SVED; A.render(); };
  }

  let lastFitF = null;
  function render(st, ro, a) {
    const keyW = lastKeyF !== st.field ? ($('key').clientWidth || 360) : 360;
    const hrsW = WIDE.matches ? 360 : (document.documentElement.clientWidth || 360);
    document.querySelectorAll('#fields button, #fields2 button').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.f === st.field)));
    $('fsel').value = st.field;
    if (lastFitF !== st.field) { lastFitF = st.field; fitSel(); }
    const h = hrs[st.frame];
    $('now').textContent = SF.tShort(D, h);
    SC.set(st.frame);
    renderKey(st.field, keyW);
    renderAlertKey(st);
    $('msg').hidden = !st.msg; $('msg').textContent = st.msg;
    renderSaved(st);
    const R = ro && ro.inside ? hourly(ro.sel) : null;
    renderReadout(st, ro, a, R);
    renderHours(st, a, R, hrsW);
    renderPick(st, ro);
    if (belowMod) belowMod.renderBelow(st, ro);
  }

  const initSel = D.initSel;
  const applySpotFc = (sel0, fc) => {
    if (!fc || !fc.inside) return false;
    if (spotId) delete D.byId[spotId];
    spotId = '_spot' + (++spotN);
    const f = fc.series;
    D.byId[spotId] = { id: spotId, name: sel0.name, lat: sel0.lat, lon: sel0.lon, elev_ft: fc.real_ground_ft, model_ground_ft: fc.model_ground_ft, grid: fc.grid,
      series: { t: f.t, wspd: f.wspd, gust: f.gust, wdir: f.wdir, snow_acc: f.snow_acc, snow_hr: f.snow_hr, precip_acc: f.precip_acc, rh: f.rh,
        wchill: f.wchill, hrrr_t: f.hrrr_t, hrrr_snow_acc: f.hrrr_snow_acc, hrrr_gust: [], snowlvl: [], sky: f.sky || [], wx: [],
        snow_depth: f.snow_depth && f.snow_depth.some(v => v != null) ? f.snow_depth : undefined } };
    sel0.point = spotId;
    return true;
  };
  if (initSel && D.initSpotFc) {
    applySpotFc(initSel, D.initSpotFc);
    if (!D.isPreview && D.initSpotP && D.spotCacheKey) setTimeout(() => { try { localStorage.setItem('sfwx.r2.sk', D.spotCacheKey); localStorage.setItem('sfwx.r2.sp', JSON.stringify(D.initSpotFc)); } catch (e) {} }, 0);
  }

  A = SF.app(D, { mapEl: $('map'), mapStyle: style, render, defaultSlug: 'santa-fe-plaza', initialSel: initSel,
    onSelect: sel => savedLocations.setLast({ ...sel, point: sel.point && !String(sel.point).startsWith('_') ? sel.point : null }) });
  if (initSel && D.initSpotP && D.initSpotFc === undefined) {
    D.initSpotP.then(fc => {
      if (!D.isPreview && fc && fc.inside && D.spotCacheKey) setTimeout(() => { try { localStorage.setItem('sfwx.r2.sk', D.spotCacheKey); localStorage.setItem('sfwx.r2.sp', JSON.stringify(fc)); } catch (e) {} }, 0);
      if (A.st.sel !== initSel) return;
      if (applySpotFc(initSel, fc)) { if (belowMod) belowMod.resetSel(); A.render(); }
    });
  }
  document.documentElement.classList.remove('boot');
  (D.firstReady || Promise.resolve()).then(() => requestAnimationFrame(() => $('mapbox').classList.remove('ld')));
  if (D.alerts0 === undefined) D.alertsP.then(j => { takeAlerts(j); if (belowMod) belowMod.resetSel(); A.render(); A.M.draw(); });

  // a tap on the map opens that spot in the card. On phones and tablets the card is above the map, so always scroll
  // back up to it; no position check, because inside a frame as tall as the page (the Claude app) the card always
  // looks "in view" from here. On desktop the card sits beside the map and nothing moves.
  A.M.onPick = (lat, lon) => {
    spot(lat, lon);
    if (WIDE.matches) return;
    const calm = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    $('ro').scrollIntoView({ behavior: calm ? 'auto' : 'smooth', block: 'start' });
  };

  // Initial selection & saved grid spot were already started inside boot() to reuse <head> prefetches cleanly.
  const SQ = new URLSearchParams(location.search), sAt = (SQ.get('at') || '').split(',').map(Number), sP = SQ.get('p') && SF.bySlug(D, SQ.get('p'));
  if (sP || (sAt.length === 2 && sAt.every(Number.isFinite))) {
    const f = SQ.get('f'), t = Date.parse((SQ.get('t') || '').replace(/Z$/, ':00Z')), i = hrs.findIndex(h => INIT + h * 3600e3 === t);
    if (f && F1.includes(f)) A.setField(f);
    if (i >= nowFrame()) A.setFrame(i);
    try { history.replaceState(null, '', location.pathname + (A.st.sel && A.st.sel.slug ? '#' + A.st.sel.slug : '')); } catch (e) {}
  }

  $('agent-copy').onclick = () => ensureBelow().then(b => b.copyAgent());

  // °F / °C, remembered
  const renderUnits = () => {
    $('units').innerHTML = ['F', 'C'].map(u => `<button type="button" data-u="${u}" aria-pressed="${SF.unit() === u}">°${u}</button>`).join('');
    $('units').querySelectorAll('[data-u]').forEach(b => b.onclick = () => {
      SF.setUnit(b.dataset.u);
      try { localStorage.setItem('sfwx.units', b.dataset.u); } catch (e) {}
      renderUnits(); lastKeyF = null; A.M.draw(); A.render();
      if (belowMod) { belowMod.resetSel(); belowMod.renderStatic(); }
    });
  };
  renderUnits();

  function ensureBelow() {
    if (belowP) return belowP;
    belowP = import('./below.js').then(m => m.initBelow({
      D, A, SF, $, hrs, HAS, NAME, SHOW_HRRR, ORDER, style, WIDE, EDGE_DATA_ROOT,
      spot, openSaved, shortName, renderStatus, ST, INIT, nowFrame,
      alertsHere, refreshAlerts, AL, REP,
      markFinderBound: () => { finderBound = true; },
      setSkyX: obj => { SKYX = obj; },
      hasSkyX: () => Boolean(SKYX),
      onBelowReady: api => { belowMod = api; },
    }));
    return belowP;
  }

  const afterCrit = D.initSpotP ? Promise.all([D.firstReady || Promise.resolve(), D.initSpotP]) : (D.firstReady || Promise.resolve());
  afterCrit.then(() => requestAnimationFrame(() => setTimeout(ensureBelow, 30)));
  if (initSel && initSel.point && !D.byId[initSel.point]) ensureBelow();
}).catch(e => {
  console.error(e);
  document.documentElement.classList.remove('boot'); $('mapbox').classList.remove('ld');
  const ro = $('ro'), msg = 'The forecast data could not be loaded. Please try again in a few minutes.';
  if (ro && !ro.textContent.trim()) ro.innerHTML = `<p class="sub">${msg}</p>`; else document.body.insertAdjacentHTML('beforeend', `<p style="padding:16px">${msg}</p>`);
});
