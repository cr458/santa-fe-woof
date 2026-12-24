/* Santa Fe forecast, v2 core shared engine (Round 2 critical path).
   Below-the-fold chart/summary builders live in src/below.js. */
/* Santa Fe forecast, v2 shared engine. Inlined into each page by scripts/build_v2.py.
   Reads the data contract in web/DATA_CONTRACT.md (v2). No dependencies. */
const SF = (() => {
  'use strict';
  const TS = ' '; // thin space between number and unit
  const MINUS = '−';
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
  const esc = s => String(s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const hex = h => [parseInt(h.slice(1, 3), 16), parseInt(h.slice(3, 5), 16), parseInt(h.slice(5, 7), 16)];

  // ------------------------------------------------------------------ grid sampling
  function bil(a, nx, ny, gx, gy) {
    if (gx < -0.5 || gy < -0.5 || gx > nx - 0.5 || gy > ny - 0.5) return NaN;
    gx = clamp(gx, 0, nx - 1.0001); gy = clamp(gy, 0, ny - 1.0001);
    const x = Math.floor(gx), y = Math.floor(gy), fx = gx - x, fy = gy - y, i = y * nx + x;
    return a[i] * (1 - fx) * (1 - fy) + a[i + 1] * fx * (1 - fy) + a[i + nx] * (1 - fx) * fy + a[i + nx + 1] * fx * fy;
  }
  const gridXY = (D, lat, lon) => [(lon - D.g.lon0) / D.g.dlon - 0.5, (D.g.lat1 - lat) / D.g.dlat - 0.5];
  function sample(D, field, frame, lat, lon) {
    const [gx, gy] = gridXY(D, lat, lon), { nx, ny } = D.g;
    if (field === 'elev') return D.elev ? bil(D.elev, nx, ny, gx, gy) : NaN;
    if (!D.fields[field]) return NaN; // field not in this run (manifest.not_available)
    const a = D.fields[field][frame];
    if (!a) return NaN; // frame not loaded yet (single-frame progressive load)
    if (D.m.fields[field].interp === 'nearest') {
      const x = Math.round(gx), y = Math.round(gy);
      return x < 0 || y < 0 || x >= nx || y >= ny ? NaN : a[y * nx + x];
    }
    return bil(a, nx, ny, gx, gy);
  }
  const inGrid = (D, lat, lon) => Number.isFinite(lat) && Number.isFinite(lon) && lat >= D.g.lat0 && lat <= D.g.lat1 && lon >= D.g.lon0 && lon <= D.g.lon1;
  function realGround(D, lat, lon) {
    for (const k of ['crest', 'region']) {
      const d = D.dems[k];
      if (!d) continue; // terrain not loaded (yet)
      const [x0, y0, x1, y1] = d.bbox;
      if (lon < x0 || lon > x1 || lat < y0 || lat > y1) continue;
      return bil(d.arr, d.w, d.h, (lon - x0) / (x1 - x0) * d.w - 0.5, (y1 - lat) / (y1 - y0) * d.h - 0.5);
    }
    return NaN;
  }
  const LAPSE = 3.566 / 1000; // °F per ft, 6.5 K/km, as WOOF's scoreboard
  const WC3_POW = Math.pow(3, 0.16);
  function windChill(t, v) {
    if (!(t <= 50) || !(v > 0)) return t;
    if (v >= 3) {
      const p = Math.pow(v, 0.16);
      return Math.min(t, 35.74 + 0.6215 * t - 35.75 * p + 0.4275 * t * p);
    }
    const wc3 = Math.min(t, 35.74 + 0.6215 * t - 35.75 * WC3_POW + 0.4275 * t * WC3_POW);
    return t + (v / 3) * (wc3 - t);
  }

  // ------------------------------------------------------------------ colour classes
  // ------------------------------------------------------------------ colour classes (palette.js, one object per field)
  const PAL = () => (typeof SF_PALETTE !== 'undefined' ? SF_PALETTE : {});
  function classes(D, field) {
    const t = PAL()[field];
    if (!t) return [];
    const out = [];
    if (t.under) out.push({ lo: null, hi: t.bounds[0], rgb: hex(t.under), color: t.under });
    t.bounds.forEach((b, i) => out.push({ lo: b, hi: i + 1 < t.bounds.length ? t.bounds[i + 1] : null, rgb: hex(t.colors[i]), color: t.colors[i] }));
    return out;
  }
  const CLASS_CACHE = new Map();
  const LUT_CACHE = new Map();
  function classOf(D, field, v) {
    if (!Number.isFinite(v)) return -1;
    let cl = CLASS_CACHE.get(field);
    if (!cl) { cl = classes(D, field); CLASS_CACHE.set(field, cl); }
    for (let i = 0; i < cl.length; i++) {
      const c = cl[i];
      if ((c.lo === null || v >= c.lo) && (c.hi === null || v < c.hi)) return i;
    }
    return -1;
  }
  // values below the first class (e.g. under 0.1 in of snow) get no fill
  function colorOf(D, field, v) { const i = classOf(D, field, v); return i < 0 ? null : CLASS_CACHE.get(field)[i].rgb; }
  function colorLut(D, field, meta) {
    const off = meta.offset ?? 0, sc = meta.scale ?? 1, miss = meta.missing ?? 255;
    const key = `${field}|${off}|${sc}|${miss}`;
    let lut = LUT_CACHE.get(key);
    if (lut) return lut;
    const raw = new Uint8Array(1024);
    for (let b = 0; b < 256; b++) {
      if (b === miss) continue;
      const rgb = colorOf(D, field, off + sc * b);
      if (!rgb) continue;
      const j = b * 4;
      raw[j] = rgb[0]; raw[j + 1] = rgb[1]; raw[j + 2] = rgb[2]; raw[j + 3] = 255;
    }
    lut = new Uint32Array(raw.buffer);
    LUT_CACHE.set(key, lut);
    return lut;
  }
  // the classes a key should list: those the data can reach, plus one either side
  function keyClasses(D, field) {
    const cl = classes(D, field), f = D.m.fields[field];
    let lo = cl.findIndex(c => c.hi === null || c.hi > f.min), hi = cl.length - 1;
    for (let i = cl.length - 1; i >= 0; i--) if (cl[i].lo === null || cl[i].lo <= f.max) { hi = i; break; }
    return cl.slice(Math.max(0, lo), hi + 1);
  }
  // stepped key: thin swatches with every class bound labelled; labels alternate above and below when narrow
  function keyStrip(D, f, width, o = {}) {
    const cl = keyClasses(D, f), n = cl.length, stagger = width / n < (o.minPer || 34);
    const isT = f === 't2' || f === 'wchill', isD = f === 'dt2';
    const lab = v0 => { const v = isT ? r(tconv(v0)) : isD && UNIT === 'C' ? Math.round(dconv(v0) * 10) / 10 : v0; return Math.abs(v) >= 1000 ? comma(v) : (v < 0 ? MINUS + Math.abs(v) : String(v)); };
    const marks = [];
    cl.forEach((c, i) => { if (c.lo !== null) marks.push([i, c.lo]); });
    if (cl[n - 1].hi !== null) marks.push([n, cl[n - 1].hi]);
    let top = '', bot = '';
    marks.forEach(([i, v], j) => {
      const cls = i === 0 ? 'b0' : i === n ? 'bn' : '';
      const span = `<span class="${cls}" style="left:${(i / n * 100).toFixed(3)}%">${lab(v)}</span>`;
      if (stagger && j % 2 === 1) top += span; else bot += span;
    });
    return `${stagger ? `<div class="ks-l ks-top">${top}</div>` : ''}<div class="ks-s">${cl.map(c => `<i style="background:${c.color}"></i>`).join('')}</div><div class="ks-l">${bot}</div>`;
  }

  const comma = v => { const s = String(r(v)); return Math.abs(v) >= 1000 ? s.replace(/\B(?=(\d{3})+(?!\d))/g, ',') : s; };
  // ------------------------------------------------------------------ units and words
  const neg = v => (v < 0 ? MINUS : '') + Math.abs(v);
  const r = Math.round;
  // temperatures are stored in °F everywhere; a page may show them in °C (setUnit('C')): tconv for temperatures,
  // dconv for temperature differences, tu() for the unit, tdeg for a bare 'N°' label
  let UNIT = 'F';
  const setUnit = u => { UNIT = u === 'C' ? 'C' : 'F'; };
  const tconv = v => (UNIT === 'C' && Number.isFinite(v) ? (v - 32) * 5 / 9 : v);
  const dconv = v => (UNIT === 'C' && Number.isFinite(v) ? v * 5 / 9 : v);
  const tu = () => (UNIT === 'C' ? '°C' : '°F');
  const tdeg = v => (Number.isFinite(v) ? `${neg(r(tconv(v)))}°` : '–');
  const fmt = {
    temp: v => Number.isFinite(v) ? `${neg(r(tconv(v)))}${TS}${tu()}` : '–',
    deg: v => tdeg(v),
    mph: v => Number.isFinite(v) ? `${r(v)}${TS}mph` : '–',
    inch: v => !Number.isFinite(v) ? '–' : v < 0.05 ? `0${TS}in` : `${v < 10 ? v.toFixed(1) : r(v)}${TS}in`,
    water: v => Number.isFinite(v) ? `${v.toFixed(2)}${TS}in` : '–',
    ft: v => Number.isFinite(v) ? `${comma(v)}${TS}ft` : '–',
    num: v => Number.isFinite(v) ? comma(v) : '–',
    pct: v => Number.isFinite(v) ? `${r(v)}${TS}%` : '–',
    signed: (v, d = 1, u = '') => Number.isFinite(v) ? `${v > 0.05 ? '+' : v < -0.05 ? MINUS : '±'}${Math.abs(v).toFixed(d)}${u ? TS + u : ''}` : '–',
    lat: v => `${Math.abs(v).toFixed(3)}°${TS}${v >= 0 ? 'N' : 'S'}`,
    lon: v => `${Math.abs(v).toFixed(3)}°${TS}${v >= 0 ? 'E' : 'W'}`,
  };
  const DIR16 = ['N', 'NNE', 'NE', 'ENE', 'E', 'ESE', 'SE', 'SSE', 'S', 'SSW', 'SW', 'WSW', 'W', 'WNW', 'NW', 'NNW'];
  const DIR8W = ['north', 'north-east', 'east', 'south-east', 'south', 'south-west', 'west', 'north-west'];
  const dir16 = d => Number.isFinite(d) ? DIR16[Math.round((((d % 360) + 360) % 360) / 22.5) % 16] : '–';
  const dir8w = d => Number.isFinite(d) ? DIR8W[Math.round((((d % 360) + 360) % 360) / 45) % 8] : '';
  const FIELD_NAMES = {
    t2: 'temperature', snow: 'new snow', snowd: 'snow depth', gust: 'gusts', wspd: 'wind', precip: 'water', wchill: 'wind chill',
    snowlvl: 'snow level', rh: 'humidity', dt2: 'temperature vs HRRR', dsnow: 'snow vs HRRR',
  };
  const FIELD_ORDER = ['t2', 'snow', 'snowd', 'gust', 'wspd', 'precip', 'wchill', 'snowlvl', 'rh', 'dt2', 'dsnow'];
  // a run's manifest may rename a field (e.g. gust carrying the hourly max wind); fall back to the defaults
  const fieldName = (D, k) => (D.m.fields[k] && D.m.fields[k].short) || FIELD_NAMES[k];
  const hasField = (D, k) => !!D.m.fields[k];

  // ------------------------------------------------------------------ time
  function clock(D, h) {
    const ms0 = D._initMs || (D._initMs = Date.parse(D.m.init));
    const d = new Date(ms0 + (h + D.m.tz.offset_hours) * 3600e3);
    const hr = d.getUTCHours(), h12 = hr % 12 === 0 ? 12 : hr % 12;
    return {
      day: d.getUTCDay(), hr, h12, am: hr < 12,
      dShort: ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'][d.getUTCDay()],
      dLong: ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday'][d.getUTCDay()],
      date: d.getUTCDate(), month: ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'][d.getUTCMonth()],
      tz: D.m.tz.name,
    };
  }
  const tShort = (D, h) => { const c = clock(D, h); return `${c.dShort} ${c.h12}${TS}${c.am ? 'am' : 'pm'}`; };
  const tProse = (D, h) => { const c = clock(D, h); return c.hr === 12 ? 'noon' : c.hr === 0 ? 'midnight' : `${c.h12}${TS}${c.am ? 'a.m.' : 'p.m.'}`; };
  function parseTimeParam(sq, initMs, hrs) {
    if (!sq || !hrs || !hrs.length || !Number.isFinite(initMs)) return -1;
    const tRaw = (sq.get('t') || '').trim();
    if (tRaw) {
      const norm = /^\d{4}-\d{2}-\d{2}T\d{2}Z$/i.test(tRaw) ? tRaw.slice(0, 13) + ':00Z' : tRaw;
      const ms = Date.parse(norm);
      if (Number.isFinite(ms)) {
        const exact = hrs.findIndex(h => initMs + h * 3600e3 === ms);
        if (exact >= 0) return exact;
        const firstMs = initMs + hrs[0] * 3600e3, lastMs = initMs + hrs[hrs.length - 1] * 3600e3;
        if (ms >= firstMs - 1800e3 && ms <= lastMs + 1800e3) {
          let best = 0, bestD = Infinity;
          for (let i = 0; i < hrs.length; i++) {
            const d = Math.abs(initMs + hrs[i] * 3600e3 - ms);
            if (d < bestD) { bestD = d; best = i; }
          }
          return best;
        }
      }
    }
    const hRaw = (sq.get('h') || '').trim();
    if (hRaw) {
      const hv = Number(hRaw);
      if (Number.isFinite(hv)) {
        const idx = hrs.indexOf(hv);
        if (idx >= 0) return idx;
      }
    }
    return -1;
  }
  function parseViewParam(sq) {
    const raw = (sq && sq.get('v')) || '';
    if (!raw) return null;
    const parts = raw.split(',').map(Number);
    if (parts.length !== 3 || !parts.every(Number.isFinite)) return null;
    const [lat, lon, zoom] = parts;
    if (lat < -90 || lat > 90 || lon < -180 || lon > 180 || zoom < 1) return null;
    return { lat, lon, zoom: Math.min(16, zoom) };
  }
  function formatViewParam(v) {
    if (!v || !Number.isFinite(v.lat) || !Number.isFinite(v.lon) || !(v.zoom > 1.01)) return null;
    const z = clamp(v.zoom, 1, 16);
    return `${v.lat.toFixed(4)},${v.lon.toFixed(4)},${+z.toFixed(2)}`;
  }

  // ------------------------------------------------------------------ readout & series
  // ------------------------------------------------------------------ readout for a selection
  // sel: {name, lat, lon, point?: id, slug?}
  function readout(D, frame, sel) {
    const h = D.m.frame_hours[frame];
    const o = { sel, h, frame, inside: inGrid(D, sel.lat, sel.lon) };
    if (!o.inside) return o;
    const p = sel.point && D.byId[sel.point];
    // a point carries the ground of the grid it was read from (333 m inside the nest); else the 1 km grid's
    o.model = p && Number.isFinite(p.model_ground_ft) ? p.model_ground_ft : sample(D, 'elev', 0, sel.lat, sel.lon);
    o.real = p ? p.elev_ft : realGround(D, sel.lat, sel.lon);
    o.adjust = Number.isFinite(o.real) && Number.isFinite(o.model) ? (o.model - o.real) * LAPSE : 0;
    if (p) {
      const s = p.series;
      const sl = s.snowlvl && s.snowlvl.length ? s.snowlvl[h] : sample(D, 'snowlvl', frame, sel.lat, sel.lon);
      const rh = s.rh && s.rh.length ? s.rh[h] : sample(D, 'rh', frame, sel.lat, sel.lon);
      Object.assign(o, { t2: s.t[h], wspd: s.wspd[h], gust: s.gust[h], wdir: s.wdir[h], snow: s.snow_acc[h], precip: s.precip_acc[h],
        snowlvl: sl, rh, wchill: s.wchill[h], hrrr_t: s.hrrr_t[h], hrrr_snow: s.hrrr_snow_acc[h], wx: s.wx[h] });
    } else {
      for (const k of ['t2', 'wspd', 'gust', 'wdir', 'snow', 'precip', 'snowlvl', 'rh']) o[k] = sample(D, k, frame, sel.lat, sel.lon);
      o.t2 += o.adjust;
      o.wchill = windChill(o.t2, o.wspd);
      o.hrrr_t = o.t2 - sample(D, 'dt2', frame, sel.lat, sel.lon);
      o.hrrr_snow = o.snow - sample(D, 'dsnow', frame, sel.lat, sel.lon);
    }
    return o;
  }
  // hourly (named point) or 3-hourly (anywhere) series for the chart
  function series(D, sel) {
    const p = sel.point && D.byId[sel.point];
    if (p) {
      const s = p.series;
      return { hours: D.m.series_hours, t: s.t, hrrr_t: s.hrrr_t, gust: s.gust, wspd: s.wspd, snow_hr: s.snow_hr, snow_acc: s.snow_acc,
        hrrr_snow: s.hrrr_snow_acc, wdir: s.wdir, sky: s.sky, wchill: s.wchill, step: 1 };
    }
    const hrs = D.m.frame_hours, model = sample(D, 'elev', 0, sel.lat, sel.lon), real = realGround(D, sel.lat, sel.lon);
    const adj = Number.isFinite(real) ? (model - real) * LAPSE : 0;
    const out = { hours: hrs, t: [], hrrr_t: [], gust: [], wspd: [], snow_hr: [], snow_acc: [], hrrr_snow: [], wdir: [], wchill: [], step: (hrs[1] - hrs[0]) || 1 };
    hrs.forEach((h, f) => {
      const t = sample(D, 't2', f, sel.lat, sel.lon) + adj, sp = sample(D, 'wspd', f, sel.lat, sel.lon), sn = sample(D, 'snow', f, sel.lat, sel.lon);
      out.t.push(t); out.hrrr_t.push(t - sample(D, 'dt2', f, sel.lat, sel.lon));
      out.gust.push(sample(D, 'gust', f, sel.lat, sel.lon)); out.wspd.push(sp); out.wdir.push(sample(D, 'wdir', f, sel.lat, sel.lon));
      out.snow_acc.push(sn); out.hrrr_snow.push(sn - sample(D, 'dsnow', f, sel.lat, sel.lon));
      out.snow_hr.push(f === 0 ? 0 : Math.max(0, sn - out.snow_acc[f - 1]));
      out.wchill.push(windChill(t, sp));
    });
    return out;
  }

  // ------------------------------------------------------------------ polyline geometry (used by rivers on map)
  function chaikin(line, n = 2) {
    for (let k = 0; k < n; k++) {
      if (line.length < 3) return line;
      const closed = line[0][0] === line[line.length - 1][0] && line[0][1] === line[line.length - 1][1];
      const out = closed ? [] : [line[0]];
      for (let i = 0; i < line.length - 1; i++) {
        const [x0, y0] = line[i], [x1, y1] = line[i + 1];
        out.push([0.75 * x0 + 0.25 * x1, 0.75 * y0 + 0.25 * y1], [0.25 * x0 + 0.75 * x1, 0.25 * y0 + 0.75 * y1]);
      }
      if (closed) out.push(out[0]); else out.push(line[line.length - 1]);
      line = out;
    }
    return line;
  }
  function lineLength(l) { let s = 0; for (let i = 1; i < l.length; i++) s += Math.hypot(l[i][0] - l[i - 1][0], l[i][1] - l[i - 1][1]); return s; }
  // a mid point and angle along a polyline (for rotated DOM labels)
  function along(l, frac) {
    const L = lineLength(l); let acc = 0, k = 1;
    for (; k < l.length; k++) { const d = Math.hypot(l[k][0] - l[k - 1][0], l[k][1] - l[k - 1][1]); if (acc + d >= L * frac) break; acc += d; }
    k = Math.min(k, l.length - 1);
    const [x0, y0] = l[Math.max(0, k - 4)], [x1, y1] = l[Math.min(l.length - 1, k + 4)];
    let a = Math.atan2(y1 - y0, x1 - x0) * 180 / Math.PI; if (a > 90) a -= 180; if (a < -90) a += 180;
    return { x: l[k][0], y: l[k][1], a };
  }
  function riverLines(D, M) {
    return D.rivers.map(rv => ({ name: rv.name, line: chaikin(rv.coords.map(([lo, la]) => M.project(la, lo)), 2) }));
  }

  // ------------------------------------------------------------------ map
  // ------------------------------------------------------------------ map
  // style: { paper, terrainBlend, drawTerrain(ctx, M), afterFill(ctx, M) (over the fill), after(ctx, M) (on top), labels(M),
  //         skip(field, cellIndex, value) (true: leave that cell unfilled) }
  // the map: pinch, +/- or double tap to zoom, drag to move once zoomed in; a tap still picks a spot. The fill is drawn
  // from an image of the model's own cells (one pixel per 1 km cell; the style draws the 333 m nest on top), scaled
  // with smoothing off, so every zoom level stays sharp and a frame costs a few milliseconds. In the page, one finger
  // scrolls the page until the map is zoomed in; a mouse wheel zooms only with Ctrl or ⌘ held (a trackpad pinch).
  class MapView {
    constructor(host, D, style) {
      this.host = host; this.D = D; this.S = style;
      host.classList.add('sfmap', 'zm');
      host.innerHTML = '<canvas class="sfmap-c"></canvas><div class="sfmap-l" aria-hidden="true"></div><div class="sfmap-sel" hidden></div>' +
        '<div class="zm-ui"><button type="button" class="zm-b" data-z="in" aria-label="Zoom in">+</button><button type="button" class="zm-b" data-z="out" aria-label="Zoom out">−</button>' +
        '<button type="button" class="zm-b zm-all" data-z="all" aria-label="Show the whole map" hidden>whole map</button></div>' +
        '<div class="zm-hint" hidden></div>';
      this.cv = host.querySelector('canvas'); this.lab = host.querySelector('.sfmap-l'); this.mk = host.querySelector('.sfmap-sel');
      this.ui = host.querySelector('.zm-ui'); this.hintEl = host.querySelector('.zm-hint');
      this.GW = D.g.nx; this.GH = D.g.ny; this.s = 0; this.X0 = 0; this.Y0 = 0;
      this.terrain = null; this.field = 't2'; this.frame = D.m.default_frame; this.sel = null; this.onPick = null;
      this.onView = null; this._pendingView = null; this._viewTimer = 0;
      this.cells = new Map(); this.placed = []; this.raf = 0; this.anim = null; this.labelTimer = 0; this._lblInit = false;
      this._ro = new ResizeObserver(() => this.layout()); this._ro.observe(host);
      if (document.fonts) {
        document.fonts.ready.then(() => { if (this.W) this.placeLabels(); });
        document.fonts.addEventListener && document.fonts.addEventListener('loadingdone', () => { if (this.W) this.placeLabels(); });
      }
      this.ui.addEventListener('click', e => {
        const b = e.target.closest('[data-z]'); if (!b) return;
        e.stopPropagation();
        const z = b.dataset.z;
        if (z === 'all') return this.animateTo(this.sFit, this.W / 2, this.H / 2, true);
        this.animateTo(this.s * (z === 'in' ? 2 : 0.5), this.W / 2, this.H / 2);
      });
      this.gestures();
    }
    // ---- view: s = screen px per 1 km cell; (X0, Y0) = the cell coordinates at the top-left corner
    get zoom() { return this.sFit ? this.s / this.sFit : 1; }
    project(lat, lon) {
      const g = this.D.g, X = (lon - g.lon0) / (g.lon1 - g.lon0) * this.GW, Y = (g.lat1 - lat) / (g.lat1 - g.lat0) * this.GH;
      return [(X - this.X0) * this.s, (Y - this.Y0) * this.s];
    }
    unproject(x, y) {
      const g = this.D.g, X = this.X0 + x / this.s, Y = this.Y0 + y / this.s;
      return [g.lat1 - Y / this.GH * (g.lat1 - g.lat0), g.lon0 + X / this.GW * (g.lon1 - g.lon0)];
    }
    getView() {
      if (!this.W || !this.H || !this.s) {
        return this._pendingView
          ? { ...this._pendingView }
          : { lat: (this.D.g.lat0 + this.D.g.lat1) / 2, lon: (this.D.g.lon0 + this.D.g.lon1) / 2, zoom: 1 };
      }
      const [lat, lon] = this.unproject(this.W / 2, this.H / 2);
      return { lat, lon, zoom: this.zoom };
    }
    setView(lat, lon, zoom) {
      if (!Number.isFinite(lat) || !Number.isFinite(lon) || !Number.isFinite(zoom)) return;
      const z = clamp(zoom, 1, 16);
      if (!this.W || !this.H || !this.sFit) { this._pendingView = { lat, lon, zoom: z }; return; }
      cancelAnimationFrame(this.anim);
      const g = this.D.g, cx = (lon - g.lon0) / (g.lon1 - g.lon0) * this.GW, cy = (g.lat1 - lat) / (g.lat1 - g.lat0) * this.GH;
      this.s = this.sFit * z; this.X0 = cx - this.W / this.s / 2; this.Y0 = cy - this.H / this.s / 2;
      this.clampView(); this.draw(); this.placeLabels();
    }
    viewSoon(ms = 220) {
      if (!this.onView) return;
      clearTimeout(this._viewTimer);
      this._viewTimer = setTimeout(() => { if (this.onView) this.onView(); }, ms);
    }
    clampView() {
      const W = this.W, H = this.H;
      this.s = Math.min(this.sFit * 16, Math.max(this.sFit, this.s));
      const vw = W / this.s, vh = H / this.s;
      this.X0 = vw >= this.GW ? (this.GW - vw) / 2 : Math.min(this.GW - vw, Math.max(0, this.X0));
      this.Y0 = vh >= this.GH ? (this.GH - vh) / 2 : Math.min(this.GH - vh, Math.max(0, this.Y0));
      const zoomed = this.zoom > 1.01;
      this.host.classList.toggle('zoomed', zoomed);
      this.ui.querySelector('.zm-all').hidden = !zoomed;
      // one finger scrolls the page until the map is zoomed in; then it moves the map
      this.host.style.touchAction = zoomed ? 'none' : 'pan-y';
    }
    zoomAt(px, py, s1) {
      const wx = this.X0 + px / this.s, wy = this.Y0 + py / this.s;
      this.s = s1; this.X0 = wx - px / s1; this.Y0 = wy - py / s1; this.clampView();
    }
    layout() {
      const r = this.host.getBoundingClientRect(), W = Math.round(r.width);
      const H = Math.round(W * this.GH / this.GW);
      if (!W || !H || (W === this.W && H === this.H)) return;
      // keep the middle of the view and the zoom across a resize
      const hadW = Boolean(this.W);
      let z = this.zoom, cx = hadW ? this.X0 + this.W / this.s / 2 : this.GW / 2, cy = hadW ? this.Y0 + this.H / this.s / 2 : this.GH / 2;
      if (!hadW && this._pendingView) {
        const pv = this._pendingView, g = this.D.g; this._pendingView = null;
        z = clamp(pv.zoom, 1, 16);
        cx = (pv.lon - g.lon0) / (g.lon1 - g.lon0) * this.GW;
        cy = (g.lat1 - pv.lat) / (g.lat1 - g.lat0) * this.GH;
      }
      this.W = W; this.H = H; this.host.style.height = H + 'px';
      this.dpr = Math.min(2, window.devicePixelRatio || 1);
      this.cv.width = Math.round(W * this.dpr); this.cv.height = Math.round(H * this.dpr);
      this.cv.style.width = W + 'px'; this.cv.style.height = H + 'px';
      this.sFit = Math.min(W / this.GW, H / this.GH); this.s = this.sFit * z;
      this.X0 = cx - W / this.s / 2; this.Y0 = cy - H / this.s / 2; this.clampView();
      this.draw();
      if (this._lblInit) this.placeLabels();
      else { this._lblInit = true; requestAnimationFrame(() => setTimeout(() => this.placeLabels(), 0)); }
    }
    set(field, frame) { this.field = field; this.frame = frame; this.draw(); }
    // one pixel per 1 km cell, in the field's colour classes (cached per field and hour)
    cellImage() {
      const k = this.field + '|' + this.frame;
      if (this.cells.has(k)) return this.cells.get(k);
      const a = this.D.fields[this.field] && this.D.fields[this.field][this.frame];
      if (!a) return null;
      const { nx, ny } = this.D.g, n = nx * ny, c = document.createElement('canvas'); c.width = nx; c.height = ny;
      const cc = c.getContext('2d'), img = cc.createImageData(nx, ny), skip = this.S.skip;
      const u8 = this.D.u8 && this.D.u8[this.field] && this.D.u8[this.field][this.frame];
      const meta = this.D.m.fields[this.field];
      if (u8 && meta && (!skip || (this.S.skipOnly === 'snowlvl' && this.field !== 'snowlvl'))) {
        const lut = colorLut(this.D, this.field, meta), d32 = new Uint32Array(img.data.buffer);
        for (let i = 0; i < n; i++) d32[i] = lut[u8[i]];
      } else {
        const d = img.data, rgbOf = new Map();
        for (let i = 0; i < n; i++) {
          if (skip && skip(this.field, i, a[i])) continue; // the style may leave a cell unfilled (e.g. snow level at the ground)
          const ci = classOf(this.D, this.field, a[i]);
          if (ci < 0) continue;
          let rgb = rgbOf.get(ci); if (!rgb) { rgb = CLASS_CACHE.get(this.field)[ci].rgb; rgbOf.set(ci, rgb); }
          d[i * 4] = rgb[0]; d[i * 4 + 1] = rgb[1]; d[i * 4 + 2] = rgb[2]; d[i * 4 + 3] = 255;
        }
      }
      cc.putImageData(img, 0, 0);
      if (this.cells.size > 60) this.cells.delete(this.cells.keys().next().value);
      this.cells.set(k, c);
      return c;
    }
    requestDraw() { if (!this.raf) this.raf = requestAnimationFrame(() => { this.raf = 0; this.draw(); }); }
    draw() {
      if (!this.W) return;
      const ctx = this.cv.getContext('2d'), s = this.s;
      ctx.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);
      ctx.globalCompositeOperation = 'source-over'; ctx.globalAlpha = 1;
      ctx.fillStyle = '#eceae6'; ctx.fillRect(0, 0, this.W, this.H); // outside the model's area
      const gx = -this.X0 * s, gy = -this.Y0 * s, gw = this.GW * s, gh = this.GH * s;
      ctx.fillStyle = this.S.paper; ctx.fillRect(gx, gy, gw, gh);
      ctx.save(); ctx.beginPath(); ctx.rect(gx, gy, gw, gh); ctx.clip(); // everything stays inside the model's area
      const cells = this.cellImage();
      if (cells) { ctx.imageSmoothingEnabled = false; ctx.drawImage(cells, gx, gy, gw, gh); }
      if (this.S.afterFill) { ctx.save(); this.S.afterFill(ctx, this); ctx.restore(); } // the 333 m nest
      // the style draws its terrain over (0, 0, W, H) for the whole grid: map that onto the grid's place on screen
      ctx.save(); ctx.globalCompositeOperation = this.S.terrainBlend || 'source-over';
      ctx.translate(gx, gy); ctx.scale(gw / this.W, gh / this.H); this.S.drawTerrain(ctx, this); ctx.restore();
      if (this.S.after) { ctx.save(); this.S.after(ctx, this); ctx.restore(); }
      if (this.S.overlay) { ctx.save(); this.S.overlay(ctx, this); ctx.restore(); } // NWS alert areas (app.js), over the roads
      ctx.restore();
      this.moveLabels(); this.showSel();
    }
    // ---- labels: placed without overlaps when the map comes to rest, carried along (same size) while it moves
    // Batched DOM write -> single layout read -> single write pass (avoids 25+ forced synchronous reflows per call).
    placeLabels() {
      if (!this.W) return;
      const items = this.S.labels(this);
      this.lab.innerHTML = ''; this.placed = [];
      if (!items.length) return;
      const boxes = [], pad = 2, W = this.W, H = this.H, m = 7, Weff = W * this.zoom;
      // keep clear of the zoom buttons
      const hr = this.host.getBoundingClientRect(), ur = this.ui.getBoundingClientRect();
      if (ur.width) boxes.push({ x: ur.left - hr.left - 4, y: ur.top - hr.top - 4, w: ur.width + 8, h: ur.height + 8 });
      const sorted = items.sort((a, b) => a.pri - b.pri).filter(it => !(it.minW && Weff < it.minW));
      const frag = document.createDocumentFragment();
      const els = sorted.map(it => {
        const el = document.createElement('span');
        el.className = 'sfl ' + (it.cls || ''); el.textContent = it.text;
        if (it.sub) { const sm = document.createElement('small'); sm.textContent = it.sub; el.appendChild(sm); }
        if (it.rot) el.style.transform = `rotate(${it.rot}deg)`;
        frag.appendChild(el);
        return el;
      });
      this.lab.appendChild(frag);
      // Single layout read pass across all candidate labels
      const dims = els.map(el => [el.offsetWidth, el.offsetHeight]);
      // a label may ask for more room around it (it.pad): minor ones keep their distance, so detail stays readable
      let gap = pad;
      const fits = b => b.x >= m && b.y >= m && b.x + b.w <= W - m && b.y + b.h <= H - m &&
        !boxes.some(o => b.x < o.x + o.w + gap && o.x < b.x + b.w + gap && b.y < o.y + o.h + gap && o.y < b.y + b.h + gap);
      const groups = new Set(), marks = document.createDocumentFragment();
      for (let idx = 0; idx < sorted.length; idx++) {
        const it = sorted[idx], el = els[idx];
        if (it.group && groups.has(it.group)) { el.remove(); continue; }
        gap = Math.max(pad, it.pad || 0);
        // a detail marker (zoomed-in town dot, peak triangle) must not land on a label already placed; the main
        // places (priority under 20) keep their place, as on the page's map
        const [px, py] = it.x !== undefined ? [it.x, it.y] : this.project(it.lat, it.lon);
        if (it.mark && it.pri >= 20 && boxes.some(o => px - 4 < o.x + o.w && o.x < px + 4 && py - 5 < o.y + o.h && o.y < py + 4)) {
          el.remove(); continue;
        }
        const [w, h] = dims[idx], g = it.gap ?? 5;
        const cands = it.center ? [[px - w / 2, py - h / 2]] :
          [[px + g, py - h / 2], [px - g - w, py - h / 2], [px - w / 2, py - h - g + 1], [px - w / 2, py + g - 1]];
        let ok = null;
        for (const [x, y] of cands) {
          let b = { x, y, w, h };
          if (it.rot) { const r = Math.abs(it.rot) * Math.PI / 180, rw = w * Math.cos(r) + h * Math.sin(r), rh = w * Math.sin(r) + h * Math.cos(r); b = { x: x + w / 2 - rw / 2, y: y + h / 2 - rh / 2, w: rw, h: rh, ox: x, oy: y }; }
          if (fits(b)) { ok = b; break; }
        }
        if (!ok) { el.remove(); continue; }
        boxes.push(ok);
        const lx = ok.ox ?? ok.x, ly = ok.oy ?? ok.y, ax = this.X0 + px / this.s, ay = this.Y0 + py / this.s;
        el.style.left = lx + 'px'; el.style.top = ly + 'px';
        this.placed.push({ el, ax, ay, dx: lx - px, dy: ly - py });
        if (it.group) groups.add(it.group);
        if (it.mark) {
          const mk = document.createElement('span'); mk.className = 'sfm ' + it.mark;
          mk.style.left = px + 'px'; mk.style.top = py + 'px'; marks.appendChild(mk);
          this.placed.push({ el: mk, ax, ay, dx: 0, dy: 0 });
          boxes.push({ x: px - 3, y: py - 3, w: 6, h: 6 });
        }
      }
      if (marks.childNodes.length) this.lab.appendChild(marks);
    }
    moveLabels() {
      for (const p of this.placed) { p.el.style.left = ((p.ax - this.X0) * this.s + p.dx) + 'px'; p.el.style.top = ((p.ay - this.Y0) * this.s + p.dy) + 'px'; }
    }
    labelsSoon(ms = 140) { clearTimeout(this.labelTimer); this.labelTimer = setTimeout(() => this.placeLabels(), ms); }
    select(sel, keepView) {
      this.sel = sel;
      // zoomed in, a spot picked elsewhere (search, a saved place) that is out of view comes to the middle
      if (!keepView && sel && this.W && this.zoom > 1.01 && inGrid(this.D, sel.lat, sel.lon)) {
        const [x, y] = this.project(sel.lat, sel.lon);
        if (x < 24 || y < 24 || x > this.W - 24 || y > this.H - 24) {
          this.X0 += (x - this.W / 2) / this.s; this.Y0 += (y - this.H / 2) / this.s; this.clampView(); this.draw(); this.placeLabels();
          if (this.onView) this.onView();
          return;
        }
      }
      this.showSel();
    }
    showSel() {
      if (!this.sel || !this.W || !inGrid(this.D, this.sel.lat, this.sel.lon)) { this.mk.hidden = true; return; }
      const [x, y] = this.project(this.sel.lat, this.sel.lon);
      this.mk.hidden = x < -10 || y < -10 || x > this.W + 10 || y > this.H + 10;
      this.mk.style.left = x + 'px'; this.mk.style.top = y + 'px';
    }
    hint(text) {
      this.hintEl.textContent = text; this.hintEl.hidden = false;
      clearTimeout(this.hintT); this.hintT = setTimeout(() => { this.hintEl.hidden = true; }, 1400);
    }
    // a smooth zoom (buttons, double tap): 180 ms, eased, about a screen point
    animateTo(s1, px, py, recenter) {
      cancelAnimationFrame(this.anim);
      const s0 = this.s, X0 = this.X0, Y0 = this.Y0, t0 = performance.now(), wx = X0 + px / s0, wy = Y0 + py / s0;
      s1 = Math.min(this.sFit * 16, Math.max(this.sFit, s1));
      const step = t => {
        const k = Math.min(1, (t - t0) / 180), e = 1 - (1 - k) ** 3, s = s0 * Math.pow(s1 / s0, e);
        if (recenter) { const vw = this.W / s1, vh = this.H / s1, tx = (this.GW - vw) / 2, ty = (this.GH - vh) / 2; this.s = s; this.X0 = X0 + (tx - X0) * e; this.Y0 = Y0 + (ty - Y0) * e; }
        else { this.s = s; this.X0 = wx - px / s; this.Y0 = wy - py / s; }
        this.clampView(); this.draw();
        if (k < 1) this.anim = requestAnimationFrame(step); else { this.placeLabels(); if (this.onView) this.onView(); }
      };
      this.anim = requestAnimationFrame(step);
    }
    // ---- gestures: pointer events (touch, pen, mouse); a tap picks a spot, as before
    gestures() {
      const host = this.host, P = new Map();
      let g = null, moved = false, tDown = 0, lastTap = { t: 0, x: 0, y: 0 }, vel = { x: 0, y: 0, t: 0 }, inertia = 0;
      const local = e => { const r = host.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
      const snap = () => {
        const pts = [...P.values()], c = pts.reduce((a, p) => [a[0] + p[0] / pts.length, a[1] + p[1] / pts.length], [0, 0]);
        const d = pts.length > 1 ? Math.hypot(pts[0][0] - pts[1][0], pts[0][1] - pts[1][1]) : 0;
        g = { s: this.s, X0: this.X0, Y0: this.Y0, c, d, n: pts.length };
      };
      const canMove = () => P.size > 1 || this.zoom > 1.01;
      host.addEventListener('pointerdown', e => {
        if (e.target.closest('.zm-ui') || (e.pointerType === 'mouse' && e.button !== 0)) return;
        cancelAnimationFrame(inertia); cancelAnimationFrame(this.anim);
        P.set(e.pointerId, local(e));
        if (P.size === 1) { moved = false; tDown = performance.now(); vel = { x: 0, y: 0, t: tDown }; }
        if (canMove()) { try { host.setPointerCapture(e.pointerId); } catch (err) { /* */ } host.classList.add('drag'); }
        snap();
      });
      host.addEventListener('pointermove', e => {
        if (!P.has(e.pointerId)) return;
        const prev = P.get(e.pointerId), cur = local(e); P.set(e.pointerId, cur);
        const pts = [...P.values()];
        if (pts.length !== g.n) snap();
        const c = pts.reduce((a, p) => [a[0] + p[0] / pts.length, a[1] + p[1] / pts.length], [0, 0]);
        if (!moved && Math.hypot(c[0] - g.c[0], c[1] - g.c[1]) < 6 && pts.length === 1) return;
        if (!canMove()) return;
        moved = true;
        let s = g.s;
        if (pts.length > 1 && g.d > 0) s = Math.min(this.sFit * 16, Math.max(this.sFit, g.s * Math.hypot(pts[0][0] - pts[1][0], pts[0][1] - pts[1][1]) / g.d));
        const wx = g.X0 + g.c[0] / g.s, wy = g.Y0 + g.c[1] / g.s;
        this.s = s; this.X0 = wx - c[0] / s; this.Y0 = wy - c[1] / s; this.clampView();
        const now = performance.now(), dt = Math.max(1, now - vel.t);
        vel = { x: 0.8 * (cur[0] - prev[0]) / dt + 0.2 * vel.x, y: 0.8 * (cur[1] - prev[1]) / dt + 0.2 * vel.y, t: now };
        this.requestDraw();
        e.preventDefault();
      }, { passive: false });
      const up = e => {
        if (!P.has(e.pointerId)) return;
        host.classList.remove('drag');
        const at = P.get(e.pointerId); P.delete(e.pointerId);
        if (P.size) { snap(); return; }
        const dt = performance.now() - tDown;
        if (!moved && dt < 450 && e.type === 'pointerup') {
          const now = performance.now(), dbl = now - lastTap.t < 320 && Math.hypot(at[0] - lastTap.x, at[1] - lastTap.y) < 30;
          lastTap = { t: dbl ? 0 : now, x: at[0], y: at[1] };
          clearTimeout(this.pickT);
          if (dbl) { this.animateTo(this.s * 2, at[0], at[1]); return; }
          const [lat, lon] = this.unproject(at[0], at[1]), pick = () => this.onPick && this.onPick(lat, lon);
          // a mouse click picks at once; a finger's tap waits out a possible second tap (a double tap zooms, and on a
          // phone a pick scrolls the page up to the card)
          if (e.pointerType === 'mouse') pick(); else this.pickT = setTimeout(pick, 330);
          return;
        }
        if (!moved) return;
        // a fling keeps going for a moment
        let vx = vel.x, vy = vel.y, t = performance.now();
        if (performance.now() - vel.t > 80 || Math.hypot(vx, vy) < 0.25) { this.placeLabels(); if (this.onView) this.onView(); return; }
        const glide = n => {
          const dtt = n - t; t = n; vx *= Math.pow(0.94, dtt / 16); vy *= Math.pow(0.94, dtt / 16);
          this.X0 -= vx * dtt / this.s; this.Y0 -= vy * dtt / this.s; this.clampView(); this.draw();
          if (Math.hypot(vx, vy) > 0.03) inertia = requestAnimationFrame(glide); else { this.placeLabels(); if (this.onView) this.onView(); }
        };
        inertia = requestAnimationFrame(glide);
      };
      host.addEventListener('pointerup', up); host.addEventListener('pointercancel', up);
      // wheel / trackpad: zoom only with Ctrl or ⌘ held (a trackpad pinch sends that), else the page scrolls
      host.addEventListener('wheel', e => {
        if (!(e.ctrlKey || e.metaKey)) { this.hint(navigator.platform.includes('Mac') ? 'Pinch, or hold ⌘ and scroll, to zoom' : 'Hold Ctrl and scroll to zoom'); return; }
        e.preventDefault();
        const [x, y] = local(e);
        this.zoomAt(x, y, this.s * Math.exp(-e.deltaY * (e.deltaMode ? 0.05 : 0.0022)));
        this.requestDraw(); this.labelsSoon(); this.viewSoon();
      }, { passive: false });
      host.addEventListener('dblclick', e => e.preventDefault());
    }
  }

  // ------------------------------------------------------------------ finder helpers
  const store = {
    get() { try { return JSON.parse(localStorage.getItem('sfwx.saved') || '[]'); } catch (e) { return []; } },
    put(list) { try { localStorage.setItem('sfwx.saved', JSON.stringify(list.slice(0, 8))); return true; } catch (e) { return false; } },
  };
  const selKey = s => s.slug || `${s.lat.toFixed(3)},${s.lon.toFixed(3)}`;
  function bySlug(D, slug) { const p = D.places.find(q => q.slug === slug); return p && { name: p.name, lat: p.lat, lon: p.lon, slug: p.slug, point: p.point, kind: p.kind }; }
  const nwsLink = (lat, lon) => `https://forecast.weather.gov/MapClick.php?lat=${lat.toFixed(4)}&lon=${lon.toFixed(4)}`;

  // ------------------------------------------------------------------ app shell
  // ------------------------------------------------------------------ the shared app shell
  // A page supplies: map style, and render functions for readout/lists; this wires state, controls and the finder.
  function app(D, P) {
    const st = {
      field: P.initialField || 't2',
      frame: Number.isInteger(P.initialFrame) ? clamp(P.initialFrame, D.m.default_frame || 0, D.m.frame_hours.length - 1) : D.m.default_frame,
      sel: null, saved: store.get(), msg: '',
    };
    const M = new MapView(P.mapEl, D, P.mapStyle);
    if (P.initialView) M.setView(P.initialView.lat, P.initialView.lon, P.initialView.zoom);
    if (P.onView) M.onView = () => P.onView(M.getView());
    // the hour the map draws: the time chosen, unless the page pins a field to one hour (a whole-run total)
    const mf = () => (P.mapFrame ? P.mapFrame(st.field, st.frame) : st.frame);
    M.onPick = (lat, lon) => select({ name: null, lat, lon }, true);
    function select(sel, fromMap, silent) {
      if (!sel) return;
      if (!sel.name && !sel.slug) {
        // a tapped spot: name it after the nearest named place if very close
        let best = null, bd = 1e9;
        for (const p of D.places) { const d = Math.hypot((p.lat - sel.lat) * 111, (p.lon - sel.lon) * 90); if (d < bd) { bd = d; best = p; } }
        if (best && bd < 0.6) sel = { name: best.name, lat: best.lat, lon: best.lon, slug: best.slug, point: best.point, kind: best.kind };
      }
      st.sel = sel; st.msg = '';
      if (!silent) {
        try {
          if (sel.slug && location.hash !== '#' + sel.slug) history.replaceState(null, '', location.pathname + location.search + '#' + sel.slug);
          else if (!sel.slug && location.hash && location.hash !== '#accuracy') history.replaceState(null, '', location.pathname + location.search);
        } catch (e) { /* sandbox */ }
      }
      M.select(sel, Boolean(silent)); render();
      if (!silent && P.onSelect) P.onSelect(sel, fromMap);
    }
    function setField(f) {
      st.field = f; const fr = mf(); M.set(st.field, fr); render();
      if (P.onField) P.onField(st.field);
      const hasF = D.fields[f] && D.fields[f][fr];
      if (!hasF && D.needFrame) {
        D.needFrame(f, fr, 'high').then(() => { if (st.field === f) { M.set(st.field, mf()); render(); } });
        if (D.need) D.need(f, 'low');
      } else if (!D.fields[f] && D.need) {
        D.need(f).then(() => { if (st.field === f) { M.set(st.field, mf()); render(); } });
      }
    }
    function setFrame(i) {
      // from now on: an hour already past is never shown
      st.frame = clamp(i, D.m.default_frame || 0, D.m.frame_hours.length - 1); const fr = mf(); M.set(st.field, fr); render();
      if (P.onFrame) P.onFrame(st.frame);
      if (D.needFrame && D.m.fields[st.field] && !(D.fields[st.field] && D.fields[st.field][fr])) {
        const want = st.frame, fld = st.field;
        D.needFrame(fld, fr, 'high').then(() => { if (st.field === fld && st.frame === want) { M.set(st.field, mf()); render(); } });
      }
    }
    function toggleSave() {
      if (!st.sel) return;
      const k = selKey(st.sel), i = st.saved.findIndex(s => selKey(s) === k);
      if (i >= 0) st.saved.splice(i, 1); else st.saved.unshift({ name: st.sel.name, lat: st.sel.lat, lon: st.sel.lon, slug: st.sel.slug || null, point: st.sel.point || null });
      if (!store.put(st.saved)) st.msg = 'Saved for this visit only; this browser is not keeping data.';
      render();
    }
    function render() {
      const ro = st.sel ? readout(D, st.frame, st.sel) : null;
      P.render(st, ro, { select, setField, setFrame, toggleSave, isSaved: s => st.saved.some(x => selKey(x) === selKey(s)) });
    }
    // hash links
    function fromHash() {
      const h = decodeURIComponent((location.hash || '').slice(1));
      const s = h && bySlug(D, h);
      if (s) select(s);
      else if (h && D.live && D.live.loadPlaces) D.live.loadPlaces().then(() => { const s2 = bySlug(D, h); if (s2) select(s2); });
    }
    window.addEventListener('hashchange', fromHash);
    const paintMapNow = () => {
      if (!M.W) M.layout();
      else M.set(st.field, mf());
    };
    // background loading (load(..., {lazy: true}) or fromLive): the shown field's current frame, the terrain, then the rest
    const needInit = !(D.fields[st.field] && D.fields[st.field][mf()]);
    M.set(st.field, mf());
    const initial = P.initialSel || (location.hash && bySlug(D, decodeURIComponent(location.hash.slice(1)))) || bySlug(D, P.defaultSlug || 'deception-peak');
    st.sel = initial; M.select(initial, Boolean(P.initialView));
    if (!needInit) paintMapNow();
    render();
    const onFirst = () => {
      paintMapNow();
      if (!st.sel || !st.sel.point || !D.byId[st.sel.point]) render();
    };
    if (needInit) {
      if (D.needFrame) D.needFrame(st.field, mf(), 'high').then(onFirst);
      else if (D.need) D.need(st.field).then(onFirst);
    }
    if (D.demReady) D.demReady.then(() => { M.terrain = null; if (M.cells) M.cells.clear(); M.draw(); if (!st.sel || !st.sel.point || !D.byId[st.sel.point]) render(); });
    if (D.ready) D.ready.then(() => render());
    return { st, M, select, setField, setFrame, render };
  }

  // ------------------------------------------------------------------ live_client adapter
  // ------------------------------------------------------------------ adapter: a live_client.js forecast as this engine's data
  // The live client (web/v2/live_client.js) fetches and caches the run; this wraps its 1 km grid so MapView, readout
  // and the tables read the same bytes, downloaded once. Sprites decode to float frames on first use. Nothing is
  // awaited here: D.need(k) loads a field, D.demReady the terrain, D.loadRest() the remaining fields in order.
  // extra.first: the field the map opens on; it starts downloading at once, and the terrain waits for it, so the map's
  // colours are not sharing the line with the shading.
  function fromLive(live, extra = {}) {
    const m = live.d01, g = m.grid, n = g.nx * g.ny, nf = (m.frame_hours || []).length;
    const fields = {}, u8 = {}, dems = {}, pending = new Map(), framePending = new Map(), fullLoaded = new Set();
    const decodeBytes = (b, o, sp) => {
      const a = new Float32Array(n);
      for (let i = 0; i < n; i++) { const v = b[o + i]; a[i] = v === sp.missing ? NaN : sp.offset + sp.scale * v; }
      return a;
    };
    const frames = (k, sp) => {
      u8[k] = new Array(sp.frames);
      for (let f = 0; f < sp.frames; f++) u8[k][f] = sp.bytes.subarray(f * n, (f + 1) * n);
      return new Proxy(new Array(sp.frames), {
        get(t, prop) {
          if (typeof prop !== 'string' || !/^\d+$/.test(prop)) return Reflect.get(t, prop);
          const f = +prop;
          if (f >= sp.frames) return undefined;
          if (!t[f]) t[f] = decodeBytes(sp.bytes, f * n, sp);
          return t[f];
        },
      });
    };
    const need = (k, priority) => {
      if (fullLoaded.has(k) || !m.fields[k]) return Promise.resolve();
      if (!pending.has(k)) pending.set(k, live.loadField(k, 'd01', priority).then(sp => {
        if (sp) { fields[k] = frames(k, sp); fullLoaded.add(k); }
      }).catch(e => { pending.delete(k); console.warn(e); }));
      return pending.get(k);
    };
    const needFrame = (k, f, priority = 'high') => {
      if (!m.fields[k]) return Promise.resolve();
      if (fields[k] && fields[k][f]) return Promise.resolve();
      if (fullLoaded.has(k)) return Promise.resolve();
      if (typeof live.loadFieldFrame !== 'function') return need(k, priority);
      const fk = `${k}:${f}`;
      if (!framePending.has(fk)) {
        framePending.set(fk, live.loadFieldFrame(k, 'd01', f, priority).then(fr => {
          if (fr && !fullLoaded.has(k)) {
            if (!fields[k]) fields[k] = new Array(nf);
            if (!u8[k]) u8[k] = new Array(nf);
            u8[k][f] = fr.bytes;
            fields[k][f] = decodeBytes(fr.bytes, 0, fr);
          }
        }).catch(e => { framePending.delete(fk); console.warn(e); }));
      }
      return framePending.get(fk);
    };
    const D = { m, g, pts: live.points, byId: { ...live.pointsById }, places: live.places, ver: extra.ver || { rows: [] },
      rivers: extra.rivers || [], towns: extra.towns || [], fields, u8, elev: null, dems, need, needFrame, live };
    const firstFrame = Number.isInteger(extra.firstFrame) ? extra.firstFrame : (m.default_frame || 0);
    const loadElev = (pri) => live.loadField('elev', 'd01', pri).then(sp => { if (sp) D.elev = frames('elev', sp)[0]; }).catch(() => {});
    const syncFr = extra.first && m.fields[extra.first] && typeof live.trySyncFrame === 'function' ? live.trySyncFrame(extra.first, 'd01', firstFrame) : null;
    if (syncFr) {
      fields[extra.first] = new Array(nf);
      u8[extra.first] = new Array(nf);
      u8[extra.first][firstFrame] = syncFr.bytes;
      fields[extra.first][firstFrame] = decodeBytes(syncFr.bytes, 0, syncFr);
      D.firstReady = Promise.resolve();
    } else {
      D.firstReady = extra.first && m.fields[extra.first] ? needFrame(extra.first, firstFrame, 'high') : Promise.resolve();
    }
    const afterPaint = () => D.firstReady.then(() => new Promise(r => requestAnimationFrame(() => setTimeout(r, 0))));
    // Only snowlvl needs d01 elev.png for first map paint; defer it for t2/other fields so it never blocks first frame
    D.elevReady = extra.first === 'snowlvl' ? loadElev('high') : afterPaint().then(() => loadElev('low'));
    // Hillshade only needs dem_region.png; realGroundFt uses range-readable dem_crest.bin / dem_region.bin on demand
    D.demReady = afterPaint().then(() => live.loadDem('region', 'low').then(L => {
      if (L) dems.region = { bbox: L.bbox, w: L.w, h: L.h, arr: L.feet };
    }).catch(() => {}));
    D.loadRest = async (order = []) => { for (const k of [...order, ...Object.keys(m.fields)]) await need(k, 'low'); };
    return D;
  }

  // ------------------------------------------------------------------ time scrubber (range input + play), from now to the end of the run
  function scrubber(host, D, onFrame, o = {}) {
    const n = D.m.frame_hours.length;
    host.innerHTML = `<input class="scrub" type="range" min="${D.m.default_frame || 0}" max="${n - 1}" step="1" value="${D.m.default_frame}" aria-label="Forecast time">`;
    const inp = host.querySelector('input');
    inp.addEventListener('input', () => onFrame(+inp.value));
    let timer = null;
    return {
      set(i) { inp.value = i; },
      from(i) { if (+inp.min === i) return false; inp.min = i; return true; }, // the hour moved on: the bar starts later
      play() {
        if (timer) { clearInterval(timer); timer = null; return false; }
        timer = setInterval(() => { const i = +inp.value + 1 < n ? +inp.value + 1 : +inp.min; inp.value = i; onFrame(i); }, o.ms || 700);
        return true;
      },
      playing: () => !!timer,
    };
  }

  return {
    sample, readout, series, fieldName, hasField, keyStrip, palette: PAL, inGrid, realGround, windChill, classes, classOf, colorOf, colorLut,
    fmt, FIELD_ORDER, dir16, dir8w, clock, tShort, tProse, parseTimeParam, parseViewParam, formatViewParam, MapView, riverLines, along, chaikin, lineLength, store, selKey, bySlug, nwsLink,
    resetColors: () => { CLASS_CACHE.clear(); LUT_CACHE.clear(); },
    app, scrubber, esc, TS, MINUS, neg, clamp, fromLive, setUnit, unit: () => UNIT, tconv, dconv, tu, tdeg,
  };
})();
