/* Santa Fe forecast, v2 shared engine. Inlined into each page by scripts/build_v2.py.
   Reads the data contract in web/DATA_CONTRACT.md (v2). No dependencies. */
const SF = (() => {
  'use strict';
  const TS = ' ';          // thin space between number and unit
  const MINUS = '−';
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
  const esc = s => String(s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const hex = h => [parseInt(h.slice(1, 3), 16), parseInt(h.slice(3, 5), 16), parseInt(h.slice(5, 7), 16)];

  // ------------------------------------------------------------------ loading
  async function pixels(url) {
    const blob = await (await fetch(url)).blob();
    const bmp = await createImageBitmap(blob, { colorSpaceConversion: 'none', premultiplyAlpha: 'none' });
    const c = document.createElement('canvas');
    c.width = bmp.width; c.height = bmp.height;
    const ctx = c.getContext('2d', { willReadFrequently: true });
    ctx.drawImage(bmp, 0, 0);
    return { w: bmp.width, h: bmp.height, d: ctx.getImageData(0, 0, bmp.width, bmp.height).data };
  }
  async function sprite(url, meta, nx, ny) {
    const p = await pixels(url), nf = Math.round(p.h / ny), frames = [];
    let sum = 0;
    for (let f = 0; f < nf; f++) {
      const a = new Float32Array(nx * ny);
      for (let i = 0; i < nx * ny; i++) {
        const b = p.d[(f * nx * ny + i) * 4];
        if (f === 0) sum += b;
        a[i] = b === meta.missing ? NaN : meta.offset + meta.scale * b;
      }
      frames.push(a);
    }
    if (meta.frame0_sum !== undefined && sum !== meta.frame0_sum) console.warn('checksum mismatch', url);
    return frames;
  }
  async function dem(url, meta) {
    const p = await pixels(url), a = new Float32Array(p.w * p.h);
    for (let i = 0; i < a.length; i++) a[i] = p.d[i * 4] * 256 + p.d[i * 4 + 1];
    return { ...meta, w: p.w, h: p.h, arr: a };
  }
  async function load(base = 'data/') {
    const j = u => fetch(base + u).then(r => r.json());
    const m = await j('manifest.json');
    const [pj, pl, ver, riv, twn] = await Promise.all([j(m.points), j(m.places), j(m.verify), j(m.rivers), j(m.towns)]);
    const g = m.grid, fields = {};
    await Promise.all(Object.entries(m.fields).map(async ([k, f]) => { fields[k] = await sprite(base + f.file, f, g.nx, g.ny); }));
    const elev = (await sprite(base + m.elev.file, m.elev, g.nx, g.ny))[0];
    const dems = {};
    await Promise.all(['region', 'crest'].map(async k => { dems[k] = await dem(base + m.dem[k].file, m.dem[k]); }));
    const pts = pj.points, byId = Object.fromEntries(pts.map(p => [p.id, p]));
    return { m, g, pts, byId, places: pl.places, ver, rivers: riv.rivers, towns: twn.towns, fields, elev, dems };
  }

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
    if (field === 'elev') return bil(D.elev, nx, ny, gx, gy);
    if (!D.fields[field]) return NaN;   // field not in this run (manifest.not_available)
    const a = D.fields[field][frame];
    if (D.m.fields[field].interp === 'nearest') {
      const x = Math.round(gx), y = Math.round(gy);
      return x < 0 || y < 0 || x >= nx || y >= ny ? NaN : a[y * nx + x];
    }
    return bil(a, nx, ny, gx, gy);
  }
  const inGrid = (D, lat, lon) => Number.isFinite(lat) && Number.isFinite(lon) && lat >= D.g.lat0 && lat <= D.g.lat1 && lon >= D.g.lon0 && lon <= D.g.lon1;
  function realGround(D, lat, lon) {
    for (const k of ['crest', 'region']) {
      const d = D.dems[k], [x0, y0, x1, y1] = d.bbox;
      if (lon < x0 || lon > x1 || lat < y0 || lat > y1) continue;
      return bil(d.arr, d.w, d.h, (lon - x0) / (x1 - x0) * d.w - 0.5, (y1 - lat) / (y1 - y0) * d.h - 0.5);
    }
    return NaN;
  }
  const LAPSE = 3.566 / 1000;   // °F per ft, 6.5 K/km, as WOOF's scoreboard
  function windChill(t, v) {
    if (!(t <= 50 && v >= 3)) return t;
    const p = Math.pow(v, 0.16);
    return Math.min(t, 35.74 + 0.6215 * t - 35.75 * p + 0.4275 * t * p);
  }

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
  const emphasis = field => (PAL()[field] && PAL()[field].emphasis) || null;
  const chartColor = (k, dflt) => (PAL().chart && PAL().chart[k]) || dflt;
  const CLASS_CACHE = new Map();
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
    const lab = v => Math.abs(v) >= 1000 ? v.toLocaleString('en-US') : (v < 0 ? MINUS + Math.abs(v) : String(v));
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

  // ------------------------------------------------------------------ units and words
  const neg = v => (v < 0 ? MINUS : '') + Math.abs(v);
  const r = Math.round;
  const fmt = {
    temp: v => Number.isFinite(v) ? `${neg(r(v))}${TS}°F` : '–',
    deg: v => Number.isFinite(v) ? `${neg(r(v))}°` : '–',
    mph: v => Number.isFinite(v) ? `${r(v)}${TS}mph` : '–',
    inch: v => !Number.isFinite(v) ? '–' : v < 0.05 ? `0${TS}in` : `${v < 10 ? v.toFixed(1) : r(v)}${TS}in`,
    water: v => Number.isFinite(v) ? `${v.toFixed(2)}${TS}in` : '–',
    ft: v => Number.isFinite(v) ? `${r(v).toLocaleString('en-US')}${TS}ft` : '–',
    num: v => Number.isFinite(v) ? r(v).toLocaleString('en-US') : '–',
    pct: v => Number.isFinite(v) ? `${r(v)}${TS}%` : '–',
    signed: (v, d = 1, u = '') => Number.isFinite(v) ? `${v > 0.05 ? '+' : v < -0.05 ? MINUS : '±'}${Math.abs(v).toFixed(d)}${u ? TS + u : ''}` : '–',
    lat: v => `${Math.abs(v).toFixed(3)}°${TS}${v >= 0 ? 'N' : 'S'}`,
    lon: v => `${Math.abs(v).toFixed(3)}°${TS}${v >= 0 ? 'E' : 'W'}`,
  };
  const DIR16 = ['N', 'NNE', 'NE', 'ENE', 'E', 'ESE', 'SE', 'SSE', 'S', 'SSW', 'SW', 'WSW', 'W', 'WNW', 'NW', 'NNW'];
  const DIR8W = ['north', 'north-east', 'east', 'south-east', 'south', 'south-west', 'west', 'north-west'];
  const dir16 = d => Number.isFinite(d) ? DIR16[Math.round((((d % 360) + 360) % 360) / 22.5) % 16] : '–';
  const dir8w = d => Number.isFinite(d) ? DIR8W[Math.round((((d % 360) + 360) % 360) / 45) % 8] : '';
  function fieldValue(k, v) {
    if (k === 't2' || k === 'wchill') return fmt.temp(v);
    if (k === 'wspd' || k === 'gust') return fmt.mph(v);
    if (k === 'snow') return fmt.inch(v);
    if (k === 'precip') return fmt.water(v);
    if (k === 'snowlvl') return fmt.ft(r(v / 50) * 50);
    if (k === 'rh') return fmt.pct(v);
    if (k === 'dt2') return fmt.signed(v, 1, '°F');
    if (k === 'dsnow') return fmt.signed(v, 1, 'in');
    return String(v);
  }
  const FIELD_NAMES = {
    t2: 'temperature', snow: 'new snow', gust: 'gusts', wspd: 'wind', precip: 'water', wchill: 'wind chill',
    snowlvl: 'snow level', rh: 'humidity', dt2: 'temperature vs HRRR', dsnow: 'snow vs HRRR',
  };
  const FIELD_ORDER = ['t2', 'snow', 'gust', 'wspd', 'precip', 'wchill', 'snowlvl', 'rh', 'dt2', 'dsnow'];
  // a run's manifest may rename a field (e.g. gust carrying the hourly max wind); fall back to the defaults
  const fieldName = (D, k) => (D.m.fields[k] && D.m.fields[k].short) || FIELD_NAMES[k];
  const hasField = (D, k) => !!D.m.fields[k];

  // ------------------------------------------------------------------ time
  function clock(D, h) {
    const d = new Date(Date.parse(D.m.init) + (h + D.m.tz.offset_hours) * 3600e3);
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

  // ------------------------------------------------------------------ readout for a selection
  // sel: {name, lat, lon, point?: id, slug?}
  function readout(D, frame, sel) {
    const h = D.m.frame_hours[frame];
    const o = { sel, h, frame, inside: inGrid(D, sel.lat, sel.lon) };
    if (!o.inside) return o;
    const p = sel.point && D.byId[sel.point];
    o.model = sample(D, 'elev', 0, sel.lat, sel.lon);
    o.real = p ? p.elev_ft : realGround(D, sel.lat, sel.lon);
    o.adjust = Number.isFinite(o.real) && Number.isFinite(o.model) ? (o.model - o.real) * LAPSE : 0;
    if (p) {
      const s = p.series;
      Object.assign(o, { t2: s.t[h], wspd: s.wspd[h], gust: s.gust[h], wdir: s.wdir[h], snow: s.snow_acc[h], precip: s.precip_acc[h],
        snowlvl: s.snowlvl[h], rh: s.rh[h], wchill: s.wchill[h], hrrr_t: s.hrrr_t[h], hrrr_snow: s.hrrr_snow_acc[h], wx: s.wx[h] });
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
  function summary(p, h0 = 0, h1 = 48) {
    const s = p.series, sl = (a) => a.slice(h0, h1 + 1);
    const g = sl(s.gust), gmax = Math.max(...g);
    return {
      tmin: Math.min(...sl(s.t)), tmax: Math.max(...sl(s.t)), gust: gmax, gustH: h0 + g.indexOf(gmax), gustDir: s.wdir[h0 + g.indexOf(gmax)],
      snow: s.snow_acc[h1] - s.snow_acc[h0], hrrrSnow: s.hrrr_snow_acc[h1] - s.hrrr_snow_acc[h0],
      snowlvl: Math.min(...sl(s.snowlvl)), chill: Math.min(...sl(s.wchill)), hrrrTmin: Math.min(...sl(s.hrrr_t)), hrrrGust: Math.max(...sl(s.hrrr_gust)),
    };
  }

  // ------------------------------------------------------------------ isolines (marching squares, joined into polylines)
  function isolines(arr, w, h, level) {
    const pts = new Map(), adj = new Map();
    const P = (id, x, y) => { if (!pts.has(id)) pts.set(id, [x, y]); return id; };
    const link = (a, b) => { (adj.get(a) || adj.set(a, []).get(a)).push(b); (adj.get(b) || adj.set(b, []).get(b)).push(a); };
    const f = (va, vb) => (level - va) / (vb - va);
    for (let y = 0; y < h - 1; y++) {
      for (let x = 0; x < w - 1; x++) {
        const i = y * w + x, a = arr[i], b = arr[i + 1], c = arr[i + w + 1], d = arr[i + w];
        if (!(a === a && b === b && c === c && d === d)) continue;   // NaN
        const k = (a >= level ? 8 : 0) | (b >= level ? 4 : 0) | (c >= level ? 2 : 0) | (d >= level ? 1 : 0);
        if (k === 0 || k === 15) continue;
        const T = () => P(2 * i, x + f(a, b), y), B = () => P(2 * (i + w), x + f(d, c), y + 1);
        const L = () => P(2 * i + 1, x, y + f(a, d)), R = () => P(2 * (i + 1) + 1, x + 1, y + f(b, c));
        switch (k) {
          case 1: case 14: link(L(), B()); break;
          case 2: case 13: link(B(), R()); break;
          case 3: case 12: link(L(), R()); break;
          case 4: case 11: link(T(), R()); break;
          case 6: case 9: link(T(), B()); break;
          case 7: case 8: link(L(), T()); break;
          case 5: case 10: {
            const ctr = (a + b + c + d) / 4, hiC = ctr >= level;
            if ((k === 5) === hiC) { link(L(), T()); link(B(), R()); } else { link(T(), R()); link(L(), B()); }
            break;
          }
        }
      }
    }
    const seen = new Set(), lines = [];
    const walk = (start) => {
      const line = [start]; seen.add(start);
      let cur = start;
      for (;;) {
        const nb = (adj.get(cur) || []).find(n => !seen.has(n));
        if (nb === undefined) break;
        seen.add(nb); line.push(nb); cur = nb;
      }
      return line;
    };
    for (const [id, nb] of adj) if (nb.length === 1 && !seen.has(id)) lines.push(walk(id));          // open ends first
    for (const id of adj.keys()) if (!seen.has(id)) { const l = walk(id); l.push(l[0]); lines.push(l); }  // rings
    return lines.map(l => l.map(id => pts.get(id)));
  }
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
  // light Gaussian smoothing of a field for display only (sigma in cells); readouts use the raw grid
  const SMOOTH = new Map();
  function smoothed(D, field, frame, sigma = 0.8) {
    const key = field + ':' + frame;
    if (SMOOTH.has(key)) return SMOOTH.get(key);
    const { nx, ny } = D.g, a = D.fields[field][frame], R = Math.ceil(sigma * 2.5), k = [];
    for (let i = -R; i <= R; i++) k.push(Math.exp(-0.5 * (i / sigma) ** 2));
    const t = new Float32Array(nx * ny), o = new Float32Array(nx * ny);
    for (let y = 0; y < ny; y++) for (let x = 0; x < nx; x++) {
      let s = 0, w = 0;
      for (let i = -R; i <= R; i++) { const xx = x + i; if (xx < 0 || xx >= nx) continue; const v = a[y * nx + xx]; if (v === v) { s += v * k[i + R]; w += k[i + R]; } }
      t[y * nx + x] = w ? s / w : NaN;
    }
    for (let y = 0; y < ny; y++) for (let x = 0; x < nx; x++) {
      let s = 0, w = 0;
      for (let i = -R; i <= R; i++) { const yy = y + i; if (yy < 0 || yy >= ny) continue; const v = t[yy * nx + x]; if (v === v) { s += v * k[i + R]; w += k[i + R]; } }
      o[y * nx + x] = w ? s / w : NaN;
    }
    if (SMOOTH.size > 60) SMOOTH.clear();
    SMOOTH.set(key, o);
    return o;
  }
  // upsample a grid by k with bilinear interpolation (for smoother field isolines)
  function upsample(a, nx, ny, k) {
    const w = (nx - 1) * k + 1, h = (ny - 1) * k + 1, o = new Float32Array(w * h);
    for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) o[y * w + x] = bil(a, nx, ny, x / k, y / k);
    return { arr: o, w, h };
  }

  // ------------------------------------------------------------------ map
  // style: { paper, drawTerrain(ctx, M), fill: {alpha, blend}, isolines: bool, ink, labelClass(item) ... }
  class MapView {
    constructor(host, D, style) {
      this.host = host; this.D = D; this.S = style;
      host.classList.add('sfmap');
      host.innerHTML = '<canvas class="sfmap-c"></canvas><div class="sfmap-l" aria-hidden="true"></div><div class="sfmap-sel" hidden></div>';
      this.cv = host.querySelector('canvas'); this.lab = host.querySelector('.sfmap-l'); this.mk = host.querySelector('.sfmap-sel');
      this.terrain = null; this.field = 't2'; this.frame = D.m.default_frame; this.sel = null; this.onPick = null;
      this._ro = new ResizeObserver(() => this.layout()); this._ro.observe(host);
      if (document.fonts) {
        document.fonts.ready.then(() => { if (this.W) { this.terrain = null; this.draw(); this.placeLabels(); } });
        document.fonts.addEventListener && document.fonts.addEventListener('loadingdone', () => { if (this.W) this.placeLabels(); });
      }
      host.addEventListener('click', e => {
        const r = this.cv.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top;
        const [lat, lon] = this.unproject(x, y);
        if (this.onPick) this.onPick(lat, lon);
      });
    }
    project(lat, lon) { const g = this.D.g; return [(lon - g.lon0) / (g.lon1 - g.lon0) * this.W, (g.lat1 - lat) / (g.lat1 - g.lat0) * this.H]; }
    unproject(x, y) { const g = this.D.g; return [g.lat1 - y / this.H * (g.lat1 - g.lat0), g.lon0 + x / this.W * (g.lon1 - g.lon0)]; }
    layout() {
      const r = this.host.getBoundingClientRect(), W = Math.round(r.width), H = Math.round(W * this.D.g.ny / this.D.g.nx);
      if (!W || (W === this.W && H === this.H)) return;
      this.W = W; this.H = H; this.host.style.height = H + 'px';
      this.dpr = Math.min(2, window.devicePixelRatio || 1);
      this.cv.width = Math.round(W * this.dpr); this.cv.height = Math.round(H * this.dpr);
      this.cv.style.width = W + 'px'; this.cv.style.height = H + 'px';
      this.terrain = null; this.draw(); this.placeLabels(); this.showSel();
    }
    set(field, frame) { this.field = field; this.frame = frame; this.draw(); }
    terrainLayer() {
      if (this.terrain) return this.terrain;
      const c = document.createElement('canvas'); c.width = this.cv.width; c.height = this.cv.height;
      const ctx = c.getContext('2d'); ctx.scale(this.dpr, this.dpr);
      this.S.drawTerrain(ctx, this);
      this.terrain = c;
      return c;
    }
    fillLayer() {
      const D = this.D, { nx, ny } = D.g, a = this.field === 'wdir' ? D.fields.wdir[this.frame] : smoothed(D, this.field, this.frame);
      const w = this.cv.width, h = this.cv.height, c = document.createElement('canvas'); c.width = w; c.height = h;
      const ctx = c.getContext('2d'), img = ctx.createImageData(w, h), d = img.data;
      const cache = new Map();
      for (let y = 0; y < h; y++) {
        const gy = (y + 0.5) / h * ny - 0.5;
        for (let x = 0; x < w; x++) {
          const v = bil(a, nx, ny, (x + 0.5) / w * nx - 0.5, gy), ci = classOf(D, this.field, v);
          if (ci < 0) continue;
          let rgb = cache.get(ci); if (!rgb) { rgb = CLASS_CACHE.get(this.field)[ci].rgb; cache.set(ci, rgb); }
          const i = (y * w + x) * 4; d[i] = rgb[0]; d[i + 1] = rgb[1]; d[i + 2] = rgb[2]; d[i + 3] = 255;
        }
      }
      ctx.putImageData(img, 0, 0);
      return c;
    }
    // isolines of the current field at the class bounds, in map px
    fieldLines(levels) {
      const D = this.D, { nx, ny } = D.g, up = upsample(smoothed(D, this.field, this.frame), nx, ny, 3);
      const sx = this.W / nx, sy = this.H / ny;
      return levels.map(L => ({ level: L, lines: isolines(up.arr, up.w, up.h, L).map(l => chaikin(l.map(([x, y]) => [(x / 3 + 0.5) * sx, (y / 3 + 0.5) * sy]), 2)) }));
    }
    draw() {
      if (!this.W) return;
      const ctx = this.cv.getContext('2d');
      ctx.setTransform(1, 0, 0, 1, 0, 0);
      ctx.globalCompositeOperation = 'source-over'; ctx.globalAlpha = 1;
      ctx.fillStyle = this.S.paper; ctx.fillRect(0, 0, this.cv.width, this.cv.height);
      const order = this.S.order || ['fill', 'terrain'];
      for (const layer of order) {
        if (layer === 'fill') {
          ctx.save(); ctx.globalAlpha = this.S.fill.alpha; ctx.globalCompositeOperation = this.S.fill.blend || 'source-over';
          ctx.drawImage(this.fillLayer(), 0, 0); ctx.restore();
        } else if (layer === 'terrain') {
          ctx.drawImage(this.terrainLayer(), 0, 0);
        } else if (layer === 'iso' && this.S.drawIso) {
          ctx.save(); ctx.scale(this.dpr, this.dpr); this.S.drawIso(ctx, this); ctx.restore();
        }
      }
      if (this.S.after) { ctx.save(); ctx.scale(this.dpr, this.dpr); this.S.after(ctx, this); ctx.restore(); }
    }
    // labels as DOM (crisp, real fonts); greedy placement without overlaps
    placeLabels() {
      const items = this.S.labels(this);
      this.lab.innerHTML = '';
      const boxes = [], pad = 2, W = this.W, H = this.H, m = 7;   // m: inner margin so halos and italics never touch the frame
      const fits = (b) => b.x >= m && b.y >= m && b.x + b.w <= W - m && b.y + b.h <= H - m &&
        !boxes.some(o => b.x < o.x + o.w + pad && o.x < b.x + b.w + pad && b.y < o.y + o.h + pad && o.y < b.y + b.h + pad);
      for (const it of items.sort((a, b) => a.pri - b.pri)) {
        if (it.minW && W < it.minW) continue;
        const el = document.createElement('span');
        el.className = 'sfl ' + (it.cls || ''); el.textContent = it.text;
        if (it.sub) { const sm = document.createElement('small'); sm.textContent = it.sub; el.appendChild(sm); }
        if (it.rot) el.style.transform = `rotate(${it.rot}deg)`;
        this.lab.appendChild(el);
        const w = el.offsetWidth, h = el.offsetHeight, [px, py] = it.x !== undefined ? [it.x, it.y] : this.project(it.lat, it.lon), g = it.gap ?? 5;
        const cands = it.center ? [[px - w / 2, py - h / 2]] :
          [[px + g, py - h / 2], [px - g - w, py - h / 2], [px - w / 2, py - h - g + 1], [px - w / 2, py + g - 1]];
        let ok = null;
        for (const [x, y] of cands) {
          let b = { x, y, w, h };
          if (it.rot) { const r = Math.abs(it.rot) * Math.PI / 180, rw = w * Math.cos(r) + h * Math.sin(r), rh = w * Math.sin(r) + h * Math.cos(r); b = { x: x + w / 2 - rw / 2, y: y + h / 2 - rh / 2, w: rw, h: rh, ox: x, oy: y }; }
          if (fits(b)) { ok = b; break; }
        }
        if (!ok) { el.remove(); if (it.mark) it.markEl = null; continue; }
        boxes.push(ok); el.style.left = (ok.ox ?? ok.x) + 'px'; el.style.top = (ok.oy ?? ok.y) + 'px';
        if (it.mark) {
          const m = document.createElement('span'); m.className = 'sfm ' + it.mark;
          m.style.left = px + 'px'; m.style.top = py + 'px'; this.lab.appendChild(m);
          boxes.push({ x: px - 3, y: py - 3, w: 6, h: 6 });
        }
      }
    }
    select(sel) { this.sel = sel; this.showSel(); }
    showSel() {
      if (!this.sel || !this.W || !inGrid(this.D, this.sel.lat, this.sel.lon)) { this.mk.hidden = true; return; }
      const [x, y] = this.project(this.sel.lat, this.sel.lon);
      this.mk.hidden = false; this.mk.style.left = x + 'px'; this.mk.style.top = y + 'px';
    }
  }

  // terrain helpers for page styles ------------------------------------------------
  function demLines(D, M, interval, opts = {}) {
    const d = D.dems.region, lo = Math.ceil(2000 / interval) * interval, hi = 14000;
    const sx = M.W / d.w, sy = M.H / d.h, out = [];
    for (let L = lo; L <= hi; L += interval) {
      const ls = isolines(d.arr, d.w, d.h, L);
      if (!ls.length) continue;
      out.push({ level: L, lines: ls.filter(l => l.length > (opts.minPts || 6)).map(l => chaikin(l.map(([x, y]) => [(x + 0.5) * sx, (y + 0.5) * sy]), 1)) });
    }
    return out;
  }
  function strokeLines(ctx, lines) {
    ctx.beginPath();
    for (const l of lines) { ctx.moveTo(l[0][0], l[0][1]); for (let i = 1; i < l.length; i++) ctx.lineTo(l[i][0], l[i][1]); }
    ctx.stroke();
  }
  // gradient of the drawing DEM at map px (feet per map px), and the slope in degrees
  function demGrad(D, M) {
    const d = D.dems.region, kx = d.w / M.W, ky = d.h / M.H;
    const ftPerPx = (D.g.lon1 - D.g.lon0) * 111195 * Math.cos(35.85 * Math.PI / 180) / M.W * 3.28084;
    return (x, y) => {
      const gx = x * kx - 0.5, gy = y * ky - 0.5, e = 1.0;
      const zx = (bil(d.arr, d.w, d.h, gx + e, gy) - bil(d.arr, d.w, d.h, gx - e, gy)) / (2 * e / kx);
      const zy = (bil(d.arr, d.w, d.h, gx, gy + e) - bil(d.arr, d.w, d.h, gx, gy - e)) / (2 * e / ky);
      const z = bil(d.arr, d.w, d.h, gx, gy);
      return { zx, zy, z, slope: Math.atan(Math.hypot(zx, zy) / ftPerPx) * 180 / Math.PI };
    };
  }
  // hachures: rows of short downhill strokes hung from closely spaced contours (Lehmann-style weight by slope)
  function hachures(ctx, D, M, opt) {
    const grad = demGrad(D, M), interval = opt.interval || 250, step = opt.step || 3.2;
    const levels = demLines(D, M, interval, { minPts: 4 });
    const light = opt.light || [-0.6, -0.8];   // from the north-west (x right, y down)
    const ln = Math.hypot(light[0], light[1]), lx = light[0] / ln, ly = light[1] / ln;
    ctx.lineCap = 'round';
    for (const lev of levels) {
      for (const l of lev.lines) {
        let carry = Math.random() * step;
        for (let i = 1; i < l.length; i++) {
          const [x0, y0] = l[i - 1], [x1, y1] = l[i], seg = Math.hypot(x1 - x0, y1 - y0);
          let t = carry;
          while (t < seg) {
            const x = x0 + (x1 - x0) * t / seg, y = y0 + (y1 - y0) * t / seg, gr = grad(x, y);
            t += step;
            if (gr.slope < (opt.minSlope || 3)) continue;
            const m = Math.hypot(gr.zx, gr.zy) || 1, dx = -gr.zx / m, dy = -gr.zy / m;   // downhill
            const len = Math.min(opt.maxLen || 9, Math.max(1.2, interval / (m || 1)));
            const shade = clamp(0.5 - 0.5 * (dx * lx + dy * ly), 0, 1);              // facing away from the light = darker
            const w = (opt.w0 || 0.18) + (opt.w1 || 0.9) * clamp(gr.slope / 35, 0, 1) * (0.45 + 0.75 * shade);
            ctx.lineWidth = w;
            ctx.globalAlpha = clamp(0.35 + 0.6 * clamp(gr.slope / 30, 0, 1), 0, 1);
            ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(x + dx * len, y + dy * len); ctx.stroke();
          }
          carry = t - seg;
        }
      }
    }
    ctx.globalAlpha = 1;
  }
  // label isolines on canvas: one label per level on its longest line, upright, with a paper halo
  function labelLines(ctx, levels, text, o = {}) {
    ctx.save();
    ctx.font = o.font || '11px serif'; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
    ctx.lineJoin = 'round'; ctx.strokeStyle = o.halo || '#fff'; ctx.lineWidth = o.haloW || 3.5; ctx.fillStyle = o.ink || '#111';
    const placed = [];
    for (const lev of levels) {
      const t = text(lev.level);
      if (!t) continue;
      const cands = lev.lines.map(l => [lineLength(l), l]).filter(([L]) => L > (o.minLen || 80)).sort((a, b) => b[0] - a[0]).slice(0, o.perLevel || 1);
      for (const [L, l] of cands) {
        for (const frac of (o.at || [0.5, 0.35, 0.65])) {
          let acc = 0, target = L * frac, k = 1;
          for (; k < l.length; k++) { const d = Math.hypot(l[k][0] - l[k - 1][0], l[k][1] - l[k - 1][1]); if (acc + d >= target) break; acc += d; }
          if (k >= l.length) continue;
          const [x0, y0] = l[Math.max(0, k - 3)], [x1, y1] = l[Math.min(l.length - 1, k + 3)], x = (x0 + x1) / 2, y = (y0 + y1) / 2;
          if (x < 20 || y < 12 || x > (o.W || 1e9) - 20 || y > (o.H || 1e9) - 12) continue;
          if (placed.some(([px, py]) => Math.hypot(px - x, py - y) < (o.minGap || 70))) continue;
          let a = Math.atan2(y1 - y0, x1 - x0); if (a > Math.PI / 2) a -= Math.PI; if (a < -Math.PI / 2) a += Math.PI;
          ctx.save(); ctx.translate(x, y); ctx.rotate(a); ctx.strokeText(t, 0, 0); ctx.fillText(t, 0, 0); ctx.restore();
          placed.push([x, y]);
          break;
        }
      }
    }
    ctx.restore();
  }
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
  function townPolys(D, M) {
    return D.towns.map(t => ({ ...t, px: t.polys.map(p => p.map(([lo, la]) => M.project(la, lo))) }));
  }

  // ------------------------------------------------------------------ finder (search, location, saved, #links)
  function norm(s) { return String(s).normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase().trim(); }
  function search(D, q) {
    const n = norm(q);
    if (!n) return [];
    const m = n.match(/^(-?\d+(?:\.\d+)?)\s*[, ]\s*(-?\d+(?:\.\d+)?)$/);
    if (m) {
      let lat = +m[1], lon = +m[2];
      if (lat < 0 && lon > 0) [lat, lon] = [lon, lat];
      if (lon > 0) lon = -lon;
      return [{ name: `${fmt.lat(lat)}, ${fmt.lon(lon)}`, lat, lon, kind: 'coordinates' }];
    }
    const hits = [];
    for (const p of D.places) {
      const names = [p.name, ...(p.aliases || [])].map(norm);
      const score = names.some(x => x === n) ? 0 : names.some(x => x.startsWith(n)) ? 1 : names.some(x => x.split(/[\s()-]+/).some(w => w.startsWith(n))) ? 2 : names.some(x => x.includes(n)) ? 3 : 9;
      if (score < 9) hits.push([score, p]);
    }
    return hits.sort((a, b) => a[0] - b[0]).slice(0, 6).map(([, p]) => ({ name: p.name, lat: p.lat, lon: p.lon, slug: p.slug, point: p.point, kind: p.kind, elev: p.elev_ft }));
  }
  const store = {
    get() { try { return JSON.parse(localStorage.getItem('sfwx.saved') || '[]'); } catch (e) { return []; } },
    put(list) { try { localStorage.setItem('sfwx.saved', JSON.stringify(list.slice(0, 8))); return true; } catch (e) { return false; } },
  };
  const selKey = s => s.slug || `${s.lat.toFixed(3)},${s.lon.toFixed(3)}`;
  function bySlug(D, slug) { const p = D.places.find(q => q.slug === slug); return p && { name: p.name, lat: p.lat, lon: p.lon, slug: p.slug, point: p.point, kind: p.kind }; }
  function locate(cb) {
    const fail = () => cb(null, 'Location isn’t available in this preview.');
    try {
      if (!navigator.geolocation) return fail();
      let done = false;
      const timer = setTimeout(() => { if (!done) { done = true; fail(); } }, 9000);
      navigator.geolocation.getCurrentPosition(
        pos => { if (done) return; done = true; clearTimeout(timer); cb({ lat: pos.coords.latitude, lon: pos.coords.longitude }); },
        () => { if (done) return; done = true; clearTimeout(timer); fail(); },
        { enableHighAccuracy: false, timeout: 8000, maximumAge: 600000 });
    } catch (e) { fail(); }
  }
  const nwsLink = (lat, lon) => `https://forecast.weather.gov/MapClick.php?lat=${lat.toFixed(4)}&lon=${lon.toFixed(4)}`;

  // ------------------------------------------------------------------ 48 h chart (SVG; pages style it with CSS)
  function chart(host, D, ser, hNow, o = {}) {
    const W = Math.max(280, host.clientWidth), small = W < 520;
    if (small) o = { padL: 34, ...o };
    const padL = o.padL ?? 40, padR = o.padR ?? 12, top = 26, rowT = o.rowT ?? 132, rowS = o.rowS ?? 64, rowW = o.rowW ?? 76, gap = 30;
    const H = top + rowT + gap + rowS + gap + rowW + 26;
    const hrs = ser.hours, x = h => padL + (h - hrs[0]) / (hrs[hrs.length - 1] - hrs[0]) * (W - padL - padR);
    const tv = ser.t.concat(ser.hrrr_t).filter(Number.isFinite);
    let tmin = Math.floor((Math.min(...tv, 32) - 2) / 10) * 10, tmax = Math.ceil((Math.max(...tv, 32) + 2) / 10) * 10;
    const yT = v => top + (tmax - v) / (tmax - tmin) * rowT;
    const y0S = top + rowT + gap, sMax = Math.max(1, Math.ceil(Math.max(...ser.snow_hr.filter(Number.isFinite)) * 2) / 2);
    const y0W = y0S + rowS + gap, wMax = Math.max(20, Math.ceil(Math.max(...ser.gust.filter(Number.isFinite), ...ser.wspd.filter(Number.isFinite)) / 10) * 10), yW = v => y0W + rowW - v / wMax * rowW;
    // a gap (missing value) lifts the pen; the next value starts a new subpath
    const path = (arr, y) => { let d = '', pen = false; arr.forEach((v, i) => { if (Number.isFinite(v)) { d += `${pen ? 'L' : 'M'}${x(hrs[i]).toFixed(1)},${y(v).toFixed(1)}`; pen = true; } else pen = false; }); return d; };
    let s = `<svg viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" role="img" aria-label="${esc(o.label || 'Forecast chart')}">`;
    // day bands
    for (const h of hrs) {
      const c = clock(D, h);
      if (c.hr === 0) s += `<line class="ch-day" x1="${x(h)}" x2="${x(h)}" y1="${top}" y2="${y0W + rowW}"/>`;
      if (c.hr === 12) s += `<text class="ch-dayl" x="${x(h)}" y="${H - 6}" text-anchor="middle">${esc(o.dayName ? o.dayName(c) : c.dShort)}</text>`;
    }
    // temperature
    for (let v = tmin; v <= tmax; v += 10) {
      s += `<line class="ch-grid" x1="${padL}" x2="${W - padR}" y1="${yT(v)}" y2="${yT(v)}"/><text class="ch-tick" x="${padL - 6}" y="${yT(v) + 4}" text-anchor="end">${v < 0 ? MINUS + Math.abs(v) : v}°</text>`;
    }
    s += `<line class="ch-32" x1="${padL}" x2="${W - padR}" y1="${yT(32)}" y2="${yT(32)}"/>`;
    s += `<path class="ch-hrrr" d="${path(ser.hrrr_t, yT)}"/><path class="ch-t" d="${path(ser.t, yT)}"/>`;
    s += `<text class="ch-row" x="${padL}" y="${top - 12}">${esc(o.tLabel || 'Temperature, °F')}</text>`;
    // snowfall per hour (bars) and accumulation (step line, right labels)
    const bw = Math.max(1.5, (x(hrs[1]) - x(hrs[0])) * 0.72);
    s += `<line class="ch-base" x1="${padL}" x2="${W - padR}" y1="${y0S + rowS}" y2="${y0S + rowS}"/>`;
    ser.snow_hr.forEach((v, i) => { if (v > 0.02) { const hh = v / sMax * rowS; s += `<rect class="ch-snow" fill="${chartColor('snowBars', '#4f8fc6')}" x="${(x(hrs[i]) - bw / 2).toFixed(1)}" y="${(y0S + rowS - hh).toFixed(1)}" width="${bw.toFixed(1)}" height="${hh.toFixed(1)}"/>`; } });
    const tot = ser.snow_acc[ser.snow_acc.length - 1], htot = ser.hrrr_snow[ser.hrrr_snow.length - 1];
    s += `<text class="ch-row" x="${padL}" y="${y0S - 8}">${esc(o.sLabel || 'New snow per ' + (ser.step === 1 ? 'hour' : ser.step + ' hours'))}</text>`;
    s += `<text class="ch-tot" x="${W - padR}" y="${y0S - 8}" text-anchor="end">${esc((o.totLabel || ((a, b) => `48 h: ${a}, HRRR ${b}`))(fmt.inch(tot), fmt.inch(htot)))}</text>`;
    s += `<text class="ch-tick" x="${padL - 6}" y="${y0S + 4}" text-anchor="end">${sMax}</text><text class="ch-tick" x="${padL - 6}" y="${y0S + rowS + 4}" text-anchor="end">0</text>`;
    // wind and gust
    for (let v = 0; v <= wMax; v += (wMax > 40 ? 20 : 10)) s += `<line class="ch-grid" x1="${padL}" x2="${W - padR}" y1="${yW(v)}" y2="${yW(v)}"/><text class="ch-tick" x="${padL - 6}" y="${yW(v) + 4}" text-anchor="end">${v}</text>`;
    s += `<path class="ch-gust" d="${path(ser.gust, yW)}"/><path class="ch-wind" d="${path(ser.wspd, yW)}"/>`;
    s += `<text class="ch-row" x="${padL}" y="${y0W - 8}">${esc(o.wLabel || 'Wind and gusts, mph')}</text>`;
    // now
    if (Number.isFinite(hNow)) s += `<line class="ch-now" x1="${x(hNow)}" x2="${x(hNow)}" y1="${top}" y2="${y0W + rowW}"/>`;
    // direct labels for the temperature lines at the right end (if room)
    if (!small && o.direct !== false) {
      const li = ser.t.length - 1;
      s += `<text class="ch-dl" x="${x(hrs[li]) - 4}" y="${yT(ser.t[li]) - 7}" text-anchor="end">${esc(o.modelName || 'this model')}</text>`;
      s += `<text class="ch-dl ch-dlh" x="${x(hrs[li]) - 4}" y="${yT(ser.hrrr_t[li]) + 15}" text-anchor="end">HRRR</text>`;
    }
    s += '</svg>';
    host.innerHTML = s;
  }

  // ------------------------------------------------------------------ the shared app shell
  // A page supplies: map style, and render functions for readout/lists; this wires state, controls and the finder.
  function app(D, P) {
    const st = { field: 't2', frame: D.m.default_frame, sel: null, saved: store.get(), msg: '' };
    const M = new MapView(P.mapEl, D, P.mapStyle);
    M.onPick = (lat, lon) => select({ name: null, lat, lon }, true);
    function select(sel, fromMap) {
      if (!sel) return;
      if (!sel.name && !sel.slug) {
        // a tapped spot: name it after the nearest named place if very close
        let best = null, bd = 1e9;
        for (const p of D.places) { const d = Math.hypot((p.lat - sel.lat) * 111, (p.lon - sel.lon) * 90); if (d < bd) { bd = d; best = p; } }
        if (best && bd < 0.6) sel = { name: best.name, lat: best.lat, lon: best.lon, slug: best.slug, point: best.point, kind: best.kind };
      }
      st.sel = sel; st.msg = '';
      try { if (sel.slug && location.hash !== '#' + sel.slug) history.replaceState(null, '', '#' + sel.slug); else if (!sel.slug && location.hash) history.replaceState(null, '', location.pathname + location.search); } catch (e) { /* sandbox */ }
      M.select(sel); render();
      if (P.onSelect) P.onSelect(sel, fromMap);
    }
    function setField(f) { st.field = f; M.set(st.field, st.frame); render(); }
    function setFrame(i) { st.frame = clamp(i, 0, D.m.frame_hours.length - 1); M.set(st.field, st.frame); render(); }
    function toggleSave() {
      if (!st.sel) return;
      const k = selKey(st.sel), i = st.saved.findIndex(s => selKey(s) === k);
      if (i >= 0) st.saved.splice(i, 1); else st.saved.unshift({ name: st.sel.name, lat: st.sel.lat, lon: st.sel.lon, slug: st.sel.slug || null, point: st.sel.point || null });
      if (!store.put(st.saved)) st.msg = 'Saved for this visit only; this browser is not keeping data.';
      render();
    }
    function useLocation() {
      st.msg = 'Finding you…'; render();
      locate((pos, err) => {
        if (!pos) { st.msg = err; render(); return; }
        select({ name: 'Your location', lat: pos.lat, lon: pos.lon });
      });
    }
    function render() {
      const ro = st.sel ? readout(D, st.frame, st.sel) : null;
      P.render(st, ro, { select, setField, setFrame, toggleSave, useLocation, isSaved: s => st.saved.some(x => selKey(x) === selKey(s)) });
    }
    // hash links
    function fromHash() {
      const h = decodeURIComponent((location.hash || '').slice(1));
      const s = h && bySlug(D, h);
      if (s) select(s);
    }
    window.addEventListener('hashchange', fromHash);
    M.set(st.field, st.frame);
    const initial = (location.hash && bySlug(D, decodeURIComponent(location.hash.slice(1)))) || bySlug(D, P.defaultSlug || 'deception-peak');
    st.sel = initial; M.select(initial);
    render();
    return { st, M, select, setField, setFrame, render };
  }

  // ------------------------------------------------------------------ time scrubber (range input + play)
  function scrubber(host, D, onFrame, o = {}) {
    const n = D.m.frame_hours.length;
    host.innerHTML = `<input class="scrub" type="range" min="0" max="${n - 1}" step="1" value="${D.m.default_frame}" aria-label="Forecast time">`;
    const inp = host.querySelector('input');
    inp.addEventListener('input', () => onFrame(+inp.value));
    let timer = null;
    return {
      set(i) { inp.value = i; },
      play(btn) {
        if (timer) { clearInterval(timer); timer = null; return false; }
        timer = setInterval(() => { const i = (+inp.value + 1) % n; inp.value = i; onFrame(i); }, o.ms || 700);
        return true;
      },
      playing: () => !!timer,
    };
  }

  // ------------------------------------------------------------------ almanac prose from a point series
  function dayRanges(D) {
    const out = [], hrs = D.m.series_hours;
    let cur = null;
    for (const h of hrs) {
      const c = clock(D, h);
      if (!cur || cur.day !== c.day) { cur = { day: c.day, name: c.dLong, h0: h, h1: h }; out.push(cur); } else cur.h1 = h;
    }
    return out.filter(d => d.h1 - d.h0 >= 5);
  }
  function prose(D, p, d) {
    const s = p.series, H = [];
    for (let h = d.h0; h <= d.h1; h++) H.push(h);
    const sky = H.map(h => s.sky[h]), sk0 = sky.slice(0, 4).reduce((a, b) => a + b) / 4, sk1 = sky.slice(-4).reduce((a, b) => a + b) / 4;
    const snowH = H.filter(h => s.snow_hr[h] >= 0.1), total = s.snow_acc[d.h1] - s.snow_acc[Math.max(0, d.h0 - 1)];
    const t = H.map(h => s.t[h]), hi = Math.max(...t), lo = Math.min(...t), g = H.map(h => s.gust[h]), gmax = Math.max(...g), gh = H[g.indexOf(gmax)];
    const wc = Math.min(...H.map(h => s.wchill[h]));
    const parts = [];
    // sky and snow
    if (snowH.length) {
      const first = snowH[0], last = snowH[snowH.length - 1], heavy = H.filter(h => s.snow_hr[h] >= 0.8);
      let a = first <= d.h0 + 1 ? 'Snow through the morning' : `Snow from about ${tProse(D, first)}`;
      if (last < d.h1 - 2) a += `, ending near ${tProse(D, last + 1)}`;
      else if (first > d.h0 + 1) a += ', continuing overnight';
      if (heavy.length) a += `; heavy for a time ${heavy[0] - d.h0 < 6 ? 'early' : clock(D, heavy[0]).hr >= 18 ? 'in the evening' : 'around ' + tProse(D, heavy[0])}`;
      const amt = total >= 1 ? `${Math.max(1, Math.floor(total * 0.85))} to ${Math.ceil(total * 1.15)} inches` : 'under an inch';
      parts.push(`${a}. ${amt[0].toUpperCase() + amt.slice(1)} by ${d.h1 >= 48 ? 'the end of the period' : 'midnight'}.`);
    } else if (total >= 0.05) {
      parts.push('A few flurries.');
    } else {
      parts.push(sk1 - sk0 > 0.25 ? 'Fair, then clouding over from the south-west.' : sk0 - sk1 > 0.25 ? 'Clouds breaking up; clearing late.' : sk0 > 0.7 ? 'Overcast.' : sk0 < 0.3 ? 'Clear.' : 'Partly cloudy.');
    }
    // temperatures
    parts.push(`High ${neg(r(hi))}, low ${neg(r(lo))}.`);
    // wind
    if (gmax >= 25) {
      const d0 = dir8w(s.wdir[d.h0 + 1] ?? s.wdir[d.h0]), d1 = dir8w(s.wdir[d.h1]);
      let w = `Wind ${d0}`;
      if (d1 && d1 !== d0) w += `, turning ${d1}`;
      w += `; gusts to ${r(gmax / 5) * 5}${TS}mph ${clock(D, gh).hr < 12 ? 'in the morning' : clock(D, gh).hr < 18 ? 'in the afternoon' : 'in the evening'}.`;
      parts.push(w);
    } else parts.push(gmax < 12 ? 'Light winds.' : `Breezy at times, gusts near ${r(gmax / 5) * 5}${TS}mph.`);
    if (wc <= 0) parts.push(`Wind chill as low as ${neg(r(wc))}.`);
    return parts.join(' ');
  }

  return {
    load, sample, readout, series, summary, fieldName, hasField, keyStrip, emphasis, palette: PAL, inGrid, realGround, windChill, classes, keyClasses, classOf, colorOf,
    fmt, fieldValue, FIELD_NAMES, FIELD_ORDER, dir16, dir8w, clock, tShort, tProse, MapView, demLines, strokeLines, hachures,
    demGrad, riverLines, townPolys, labelLines, along, isolines, chaikin, lineLength, upsample, search, store, selKey, bySlug, locate, nwsLink,
    chart, app, scrubber, dayRanges, prose, esc, TS, MINUS, neg, clamp,
  };
})();
