/* sfwx common: loads the data contract (web/DATA_CONTRACT.md), samples it, colours it.
   Inlined into every template by scripts/build_templates.py. */
const SFWX = (() => {
  const hex = h => [parseInt(h.slice(1, 3), 16), parseInt(h.slice(3, 5), 16), parseInt(h.slice(5, 7), 16)];
  const RAMPS = {
    temp: ['#1d4e89', '#5f97c9', '#c4dcf0', '#f6f3ee', '#f2c29e', '#e08a5a', '#b34a20'].map(hex),
    blues: ['#deebf7', '#c6dbef', '#9ecae1', '#6baed6', '#4292c6', '#2171b5', '#08519c', '#08306b'].map(hex),
    viridis: ['#440154', '#482878', '#3e4989', '#31688e', '#26828e', '#1f9e89', '#35b779', '#6ece58', '#b5de2b', '#fde725'].map(hex),
  };
  const lerp = (stops, x) => {
    x = Math.max(0, Math.min(1, x));
    const n = stops.length - 1, i = Math.min(n - 1, Math.floor(x * n)), f = x * n - i, a = stops[i], b = stops[i + 1];
    return [a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f, a[2] + (b[2] - a[2]) * f];
  };
  // how each field is coloured: diverging fields are centred exactly on `center` with symmetric limits
  const SCALE = {
    t2: { kind: 'div', center: 32, half: 36, ticks: [-4, 14, 32, 50, 68] },
    wchill: { kind: 'div', center: 32, half: 48, ticks: [-16, 8, 32, 56, 80] },
    dt2: { kind: 'div', center: 0, half: 8, ticks: [-8, -4, 0, 4, 8] },
    dsnow: { kind: 'div', center: 0, half: 6, ticks: [-6, -3, 0, 3, 6] },
    snow: { kind: 'step', ramp: 'blues', breaks: [0.1, 1, 2, 4, 6, 8, 12, 18] },
    precip: { kind: 'step', ramp: 'blues', breaks: [0.01, 0.05, 0.1, 0.25, 0.5, 0.75, 1, 1.5] },
    wspd: { kind: 'seq', ramp: 'viridis', lo: 0, hi: 60, ticks: [0, 20, 40, 60] },
    gust: { kind: 'seq', ramp: 'viridis', lo: 0, hi: 60, ticks: [0, 20, 40, 60] },
    snowlvl: { kind: 'seq', ramp: 'viridis', lo: 6000, hi: 10000, ticks: [6000, 8000, 10000] },
    rh: { kind: 'seq', ramp: 'viridis', lo: 20, hi: 100, ticks: [20, 60, 100] },
  };
  function color(field, v) {
    const s = SCALE[field];
    if (!s || !Number.isFinite(v)) return null;
    if (s.kind === 'div') return lerp(RAMPS.temp, (v - s.center + s.half) / (2 * s.half));
    if (s.kind === 'seq') return lerp(RAMPS[s.ramp], (v - s.lo) / (s.hi - s.lo));
    let i = -1;
    for (let k = 0; k < s.breaks.length; k++) if (v >= s.breaks[k]) i = k;
    return i < 0 ? null : RAMPS[s.ramp][i];
  }
  const css = c => c ? `rgb(${c.map(Math.round).join(',')})` : 'transparent';

  async function decode(url, meta, nx) {
    const blob = await (await fetch(url)).blob();
    const bmp = await createImageBitmap(blob, { colorSpaceConversion: 'none', premultiplyAlpha: 'none' });
    const c = document.createElement('canvas');
    c.width = bmp.width; c.height = bmp.height;
    const ctx = c.getContext('2d', { willReadFrequently: true });
    ctx.drawImage(bmp, 0, 0);
    const d = ctx.getImageData(0, 0, bmp.width, bmp.height).data, nf = bmp.height / nx, frames = [];
    let sum = 0;
    for (let f = 0; f < nf; f++) {
      const a = new Float32Array(nx * nx);
      for (let i = 0; i < nx * nx; i++) {
        const b = d[(f * nx * nx + i) * 4];
        if (f === 0) sum += b;
        a[i] = b === meta.missing ? NaN : meta.offset + meta.scale * b;
      }
      frames.push(a);
    }
    if (meta.frame0_sum !== undefined && sum !== meta.frame0_sum) console.warn('decode checksum mismatch', url, sum, meta.frame0_sum);
    return frames;
  }
  async function decodeRGB16(url) {   // real-ground DEM: feet = R*256 + G
    const blob = await (await fetch(url)).blob();
    const bmp = await createImageBitmap(blob, { colorSpaceConversion: 'none', premultiplyAlpha: 'none' });
    const c = document.createElement('canvas');
    c.width = bmp.width; c.height = bmp.height;
    const ctx = c.getContext('2d', { willReadFrequently: true });
    ctx.drawImage(bmp, 0, 0);
    const d = ctx.getImageData(0, 0, bmp.width, bmp.height).data, a = new Float32Array(bmp.width * bmp.height);
    for (let i = 0; i < a.length; i++) a[i] = d[i * 4] * 256 + d[i * 4 + 1];
    return { w: bmp.width, h: bmp.height, arr: a };
  }
  async function image(url) {
    const blob = await (await fetch(url)).blob();
    return createImageBitmap(blob);
  }
  async function load(base = 'data/') {
    const m = await (await fetch(base + 'manifest.json')).json();
    const [pj, ver] = await Promise.all([fetch(base + m.points).then(r => r.json()), fetch(base + m.verify).then(r => r.json())]);
    const nx = m.grid.nx, fields = {};
    await Promise.all(Object.entries(m.fields).map(async ([k, f]) => { fields[k] = await decode(base + f.file, f, nx); }));
    const elev = (await decode(base + m.elev.file, m.elev, nx))[0];
    const maps = {};
    await Promise.all(Object.entries(m.basemaps).map(async ([k, b]) => {
      const [hill, cont] = await Promise.all([image(base + b.hillshade), image(base + b.contours)]);
      maps[k] = { ...b, hill, cont };
    }));
    let places = [];
    const dems = {};
    try {
      if (m.places) places = (await fetch(base + m.places).then(r => r.json())).places || [];
      if (m.dem) await Promise.all(['region', 'crest'].map(async k => { if (m.dem[k]) dems[k] = { ...m.dem[k], ...(await decodeRGB16(base + m.dem[k].file)) }; }));
    } catch (e) { console.warn('optional data missing', e); }
    return { m, pts: pj.points, ver, fields, elev, maps, places, dems };
  }

  // grid sampling (cell centres, row 0 = north)
  function toGrid(D, lat, lon) {
    const g = D.m.grid;
    return [(lon - g.lon0) / g.dlon - 0.5, (g.lat1 - lat) / g.dlat - 0.5];
  }
  function bilinear(a, nx, gx, gy) {
    if (gx < -0.5 || gy < -0.5 || gx > nx - 0.5 || gy > nx - 0.5) return NaN;
    gx = Math.max(0, Math.min(nx - 1.0001, gx)); gy = Math.max(0, Math.min(nx - 1.0001, gy));
    const x = Math.floor(gx), y = Math.floor(gy), fx = gx - x, fy = gy - y, i = y * nx + x;
    return a[i] * (1 - fx) * (1 - fy) + a[i + 1] * fx * (1 - fy) + a[i + nx] * (1 - fx) * fy + a[i + nx + 1] * fx * fy;
  }
  function nearest(a, nx, gx, gy) {
    const x = Math.round(gx), y = Math.round(gy);
    return x < 0 || y < 0 || x >= nx || y >= nx ? NaN : a[y * nx + x];
  }
  function sample(D, field, frame, lat, lon) {
    const [gx, gy] = toGrid(D, lat, lon), nx = D.m.grid.nx;
    const arr = field === 'elev' ? D.elev : D.fields[field][frame];
    return (D.m.fields[field] && D.m.fields[field].interp === 'nearest' ? nearest : bilinear)(arr, nx, gx, gy);
  }
  function inGrid(D, lat, lon) {
    const g = D.m.grid;
    return Number.isFinite(lat) && Number.isFinite(lon) && lat >= g.lat0 && lat <= g.lat1 && lon >= g.lon0 && lon <= g.lon1;
  }
  function realGround(D, lat, lon) {   // finest DEM that covers the spot, feet
    for (const k of ['crest', 'region']) {
      const d = D.dems && D.dems[k];
      if (!d) continue;
      const [x0, y0, x1, y1] = d.bbox;
      if (lon < x0 || lon > x1 || lat < y0 || lat > y1) continue;
      return bilinear(d.arr, d.w, (lon - x0) / (x1 - x0) * d.w - 0.5, (y1 - lat) / (y1 - y0) * d.h - 0.5);
    }
    return NaN;
  }
  function readout(D, frame, lat, lon) {
    const o = { lat, lon, elev: sample(D, 'elev', 0, lat, lon) };
    for (const k of Object.keys(D.m.fields)) o[k] = sample(D, k, frame, lat, lon);
    return o;
  }

  // a view is a square lat/lon box drawn on a square canvas (cells are square in km)
  function view(D, name) {
    const b = D.maps[name];
    const [lon0, lat0, lon1, lat1] = b.bbox;
    return { name, lon0, lat0, lon1, lat1, map: b, km: name === 'crest' ? 30 : 140 };
  }
  const px2ll = (v, x, y, W, H) => [v.lat1 - (y / H) * (v.lat1 - v.lat0), v.lon0 + (x / W) * (v.lon1 - v.lon0)];
  const ll2px = (v, lat, lon, W, H) => [(lon - v.lon0) / (v.lon1 - v.lon0) * W, (v.lat1 - lat) / (v.lat1 - v.lat0) * H];

  // field raster for a view, interpolated in value space then coloured
  function fieldCanvas(D, field, frame, v, res = 280, alphaFn = () => 255) {
    const c = document.createElement('canvas');
    c.width = c.height = res;
    const ctx = c.getContext('2d'), img = ctx.createImageData(res, res), nx = D.m.grid.nx, arr = D.fields[field][frame];
    const g = D.m.grid;
    for (let y = 0; y < res; y++) {
      const lat = v.lat1 - (y + 0.5) / res * (v.lat1 - v.lat0), gy = (g.lat1 - lat) / g.dlat - 0.5;
      for (let x = 0; x < res; x++) {
        const lon = v.lon0 + (x + 0.5) / res * (v.lon1 - v.lon0), gx = (lon - g.lon0) / g.dlon - 0.5;
        const val = bilinear(arr, nx, gx, gy), col = color(field, val), i = (y * res + x) * 4;
        if (!col) { img.data[i + 3] = 0; continue; }
        img.data[i] = col[0]; img.data[i + 1] = col[1]; img.data[i + 2] = col[2]; img.data[i + 3] = alphaFn(val);
      }
    }
    ctx.putImageData(img, 0, 0);
    return c;
  }
  // contour alpha image tinted to one colour (cached)
  const tintCache = new Map();
  function tinted(bmp, rgb, key) {
    const k = key + rgb.join(',');
    if (tintCache.has(k)) return tintCache.get(k);
    const c = document.createElement('canvas');
    c.width = bmp.width; c.height = bmp.height;
    const ctx = c.getContext('2d', { willReadFrequently: true });
    ctx.drawImage(bmp, 0, 0);
    const im = ctx.getImageData(0, 0, c.width, c.height), d = im.data;
    for (let i = 0; i < d.length; i += 4) { const a = d[i]; d[i] = rgb[0]; d[i + 1] = rgb[1]; d[i + 2] = rgb[2]; d[i + 3] = a; }
    ctx.putImageData(im, 0, 0);
    tintCache.set(k, c);
    return c;
  }
  function sizeCanvas(cv) {
    const r = cv.getBoundingClientRect(), dpr = Math.min(2, window.devicePixelRatio || 1);
    const W = Math.max(1, Math.round(r.width)), H = Math.max(1, Math.round(r.height));
    if (cv.width !== W * dpr || cv.height !== H * dpr) { cv.width = W * dpr; cv.height = H * dpr; }
    const ctx = cv.getContext('2d');
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    return { ctx, W, H };
  }

  // time and units
  function when(D, h, style = 'short') {
    const t = Date.parse(D.m.init) + (h + D.m.tz.offset_hours) * 3600e3, d = new Date(t);
    const day = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'][d.getUTCDay()], hr = d.getUTCHours();
    const h12 = hr % 12 === 0 ? 12 : hr % 12, ap = hr < 12 ? 'am' : 'pm';
    if (style === 'hour') return `${h12}${ap[0]}`;
    if (style === 'day') return day;
    if (style === 'long') return `${day} ${h12}:00 ${ap} ${D.m.tz.name}`;
    if (style === 'date') return `${day} ${d.getUTCDate()} ${['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'][d.getUTCMonth()]} ${h12}:00 ${ap} ${D.m.tz.name}`;
    return `${day} ${h12}${ap}`;
  }
  const r0 = v => Number.isFinite(v) ? Math.round(v) : null;
  const fmt = {
    t: v => Number.isFinite(v) ? `${Math.round(v)}°` : '–',
    mph: v => Number.isFinite(v) ? `${Math.round(v)}` : '–',
    in: v => !Number.isFinite(v) ? '–' : v < 0.05 ? '0' : v < 10 ? v.toFixed(1) : `${Math.round(v)}`,
    ft: v => Number.isFinite(v) ? Math.round(v).toLocaleString('en-US') : '–',
    dir: d => Number.isFinite(d) ? ['N', 'NNE', 'NE', 'ENE', 'E', 'ESE', 'SE', 'SSE', 'S', 'SSW', 'SW', 'WSW', 'W', 'WNW', 'NW', 'NNW'][Math.round(((d % 360) + 360) % 360 / 22.5) % 16] : '–',
    signed: (v, d = 1) => Number.isFinite(v) ? `${v > 0 ? '+' : v < 0 ? '−' : '±'}${Math.abs(v).toFixed(d)}` : '–',
  };
  // per-point summaries used by the backcountry strip and boards
  function summary(p, h0 = 0, h1 = 48) {
    const s = p.series, rng = s.t.slice(h0, h1 + 1);
    const sl = s.snowlvl.slice(h0, h1 + 1), g = s.gust.slice(h0, h1 + 1), wc = s.wchill.slice(h0, h1 + 1);
    return {
      tmin: Math.min(...rng), tmax: Math.max(...rng), gustMax: Math.max(...g), gustAt: h0 + g.indexOf(Math.max(...g)),
      snow: s.snow_acc[h1] - s.snow_acc[h0], snowlvlMin: Math.min(...sl), chillMin: Math.min(...wc),
      hrrrSnow: s.hrrr_snow_acc[h1] - s.hrrr_snow_acc[h0],
    };
  }
  const esc = s => String(s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const FIELDS = ['t2', 'snow', 'gust', 'wspd', 'precip', 'snowlvl', 'wchill', 'rh', 'dt2', 'dsnow'];
  const NAMES = { plaza: 'Santa Fe Plaza', skibase: 'Ski base', deception: 'Deception Pk', lake: 'Lake Pk', baldy: 'Santa Fe Baldy',
    tesuque: 'Tesuque Pk', snotel922: 'SNOTEL 922', truchas: 'Truchas Pk', losalamos: 'Los Alamos', vallegrande: 'Valle Grande',
    pecos: 'Pecos', espanola: 'Española' };
  const name = p => NAMES[p.id] || p.name;
  // resolve a CSS colour (custom properties, light-dark()) to [r,g,b]
  function cssColor(v) {
    const s = document.createElement('span');
    s.style.color = v; s.style.display = 'none';
    document.body.appendChild(s);
    const c = getComputedStyle(s).color; s.remove();
    const m = (c.match(/[\d.]+/g) || [0, 0, 0]).map(Number);
    return c.startsWith('color(') ? m.slice(0, 3).map(x => x * 255) : m.slice(0, 3);
  }
  const SHORT = { t2: 'Temp', snow: 'New snow', gust: 'Gust', wspd: 'Wind', precip: 'Water', snowlvl: 'Snow level', wchill: 'Wind chill', rh: 'Humidity', dt2: 'Temp vs HRRR', dsnow: 'Snow vs HRRR' };
  function fmtField(k, v) {
    if (!Number.isFinite(v)) return '–';
    if (k === 't2' || k === 'wchill') return `${Math.round(v)}°F`;
    if (k === 'wspd' || k === 'gust') return `${Math.round(v)} mph`;
    if (k === 'snow') return `${fmt.in(v)} in`;
    if (k === 'precip') return `${v.toFixed(2)} in`;
    if (k === 'snowlvl') return `${fmt.ft(Math.round(v / 50) * 50)} ft`;
    if (k === 'rh') return `${Math.round(v)}%`;
    if (k === 'dt2') return `${fmt.signed(v)}°F`;
    if (k === 'dsnow') return `${fmt.signed(v)} in`;
    return String(v);
  }
  return { inGrid, realGround, NAMES, name, cssColor, SHORT, fmtField, RAMPS, SCALE, color, css, load, sample, readout, view, px2ll, ll2px, fieldCanvas, tinted, sizeCanvas, when, fmt, summary, esc, toGrid, FIELDS, lerp, r0 };
})();
