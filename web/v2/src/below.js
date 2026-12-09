/* Below-the-fold sections, search/streets finder, hillshade, 48 h chart, zoom LOD, refresh/run checks, share/agent/report.
   Lazily loaded after firstReady / map_field so initial load stays ultra-lean. */
export async function initBelow(ctx) {
  const {
    D, A, SF, $, hrs, HAS, NAME, SHOW_HRRR, style, WIDE, EDGE_DATA_ROOT,
    spot, openSaved, shortName, renderStatus, ST, INIT, nowFrame,
    refreshAlerts, onBelowReady,
  } = ctx;
  const { fmt, TS, MINUS } = SF;
  const opt = v => Number.isFinite(v);

  // Inject below-the-fold / dialog CSS once before rendering sections
  if (!document.getElementById('sf-below-css')) {
    const st = document.createElement('style');
    st.id = 'sf-below-css';
    st.textContent =
      '.trails{margin-top:24px;font-size:12px;line-height:1.9;color:var(--mid)}.trails>span{display:block;color:var(--ink);font-weight:500}.trails small{color:var(--soft);font-size:inherit}' +
      '.relief+.relief{margin-top:8px}.cmpw{max-width:760px}#trl small{display:block;color:var(--mid);font-size:12px;font-weight:400;line-height:1.55;margin-top:4px}' +
      '.more .lk{display:inline-block;padding:10px 0}.sub-h{font-size:14px;font-weight:600;color:var(--mid);margin:32px 0 6px}.ski{max-width:760px}' +
      '.ski-when{color:var(--mid);font-size:12px;margin:0 0 8px}.part{border-top:1px solid var(--rule);padding:12px 0}.part-h b{font-weight:600}.part-h span{color:var(--mid);font-size:12px;margin-left:8px}.part-v{margin-top:4px}' +
      '.ski-key{font-size:12px;color:var(--mid);margin-top:8px;line-height:1.9}.about{max-width:760px;color:var(--mid);font-size:13px;line-height:1.7}.about p{margin:0 0 12px}' +
      '.db{display:block;width:100%;height:auto;margin:4px 0 22px;overflow:visible}.db-t{font:600 12px "IBM Plex Mono",monospace;fill:var(--ink)}.db-l,.db-k{font:11px "IBM Plex Mono",monospace;fill:var(--mid)}.db-n{font:12px "IBM Plex Mono",monospace;fill:var(--ink)}' +
      '.db-g{stroke:var(--rule);stroke-width:1}.db-s{stroke-width:4;stroke-linecap:round}.db-s.lo{stroke:#5f97c9}.db-s.hi{stroke:#e08a5a}.db-s.eq{stroke:var(--rule2)}.db-a{fill:var(--ink);stroke:#fff;stroke-width:1.5}.db-b{fill:#fff;stroke:var(--soft);stroke-width:2}' +
      '.db-d{font:600 11px "IBM Plex Mono",monospace}.db-d.lo{fill:#1d4e89}.db-d.hi{fill:#b34a20}.db-d.eq{fill:var(--mid)}.cmp-none{color:var(--mid);font-size:13px;margin:0 0 8px}.cmp-more .lk{display:inline-block;padding:10px 0;text-align:left}' +
      '.csel{font:inherit;font-size:12px;color:var(--ink);background:#fff;border:1px solid var(--ink);border-radius:0;padding:4px 8px;min-height:32px}' +
      '.relief{margin-top:16px;display:flex;flex-wrap:wrap;align-items:center;gap:8px 12px;font-size:12px;color:var(--mid)}.rtabs{display:inline-flex;flex-wrap:wrap;border:1px solid var(--ink)}.rtabs button{font:inherit;font-size:12px;background:none;border:0;padding:0 10px;min-height:32px;color:var(--ink);cursor:pointer}.rtabs button+button{border-left:1px solid var(--ink)}.rtabs button[aria-pressed=true]{background:var(--ink);color:#fff}' +
      '.tbl{overflow-x:auto}table{border-collapse:collapse;width:100%;font-size:13px}th{font-weight:500;color:var(--mid);text-align:right;padding:8px 0 8px 16px;border-bottom:1px solid var(--ink);white-space:nowrap;font-size:12px}td{padding:9px 0 9px 16px;border-bottom:1px solid var(--rule);text-align:right;white-space:nowrap}th:first-child,td:first-child{text-align:left;padding-left:0;white-space:normal}td .lk{font-weight:500}tr.sel td{background:#f6f6f6}' +
      'tr.grp th{font-size:11px;font-weight:600;letter-spacing:.08em;text-transform:uppercase;color:var(--mid);text-align:left;padding-top:18px}tbody:first-of-type tr.grp th{padding-top:8px}td.yhint{color:var(--mid);font-size:13px;white-space:normal}' +
      '.yed{float:right;font:400 13px/1.4 "IBM Plex Mono",monospace;letter-spacing:0;text-transform:none}td.yrm{text-align:right}td.yrm .lk{color:#b03a2e}.col{max-width:760px}.chart{max-width:760px}.chart svg{display:block;overflow:visible}' +
      '.ch-grid{stroke:var(--rule);stroke-width:1}.ch-base{stroke:var(--rule2)}.ch-day{stroke:var(--rule2);stroke-dasharray:2 3}.ch-32{stroke:var(--ink);stroke-width:1;stroke-dasharray:1 3}.ch-t{fill:none;stroke:var(--ink);stroke-width:1.75}.ch-hrrr{fill:none;stroke:var(--soft);stroke-width:1}.ch-gust{fill:none;stroke:var(--ink);stroke-width:1.5}.ch-wind{fill:none;stroke:var(--soft);stroke-width:1}.ch-snow{fill:var(--snow)}.ch-now{stroke:var(--ink);stroke-width:1}.ch-tick,.ch-dayl,.ch-tot,.ch-dl{font:11px "IBM Plex Mono",monospace;fill:var(--mid)}.ch-dlh{fill:var(--soft)}.ch-row{font:500 12px "IBM Plex Mono",monospace;fill:var(--ink)}' +
      '#scst small{display:block;color:var(--mid);font-size:12px;font-weight:400;margin-top:2px}.scard{border-collapse:separate;border-spacing:2px;width:calc(100% + 4px);max-width:764px;margin:0 -2px;table-layout:fixed;font-size:13px}.scard col.sc-lc{width:34%}.scard col.sc-gap{width:8px}.scard thead th{font-weight:400;font-size:12px;color:var(--mid);text-align:center;padding:0 0 2px;border:0;white-space:nowrap}.scard tr.sc-g th{font-size:11px;font-weight:600;letter-spacing:.08em;text-transform:uppercase;color:var(--mid);text-align:left;padding:14px 0 3px;border:0;border-bottom:1px solid var(--rule2)}.scard th.sc-l{font-weight:400;color:var(--ink);text-align:left;padding:0 8px 0 0;border:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;vertical-align:middle}.scard td{padding:0;border:0;height:34px}.scard td.sc-gap,.scard th.sc-gap{padding:0;border:0}.sc-c{display:block;width:100%;height:34px;border:0;border-radius:0;margin:0;padding:0;font:500 12.5px/1 "IBM Plex Mono",monospace;cursor:pointer;background:var(--sc-bg);color:var(--sc-t);font-variant-numeric:tabular-nums}.sc-c:hover{box-shadow:inset 0 0 0 1px rgba(17,17,17,.45)}.sc-c[aria-pressed=true]{box-shadow:inset 0 0 0 2px var(--ink),inset 0 0 0 3px #fff}.t-n{--sc-bg:#f2f2f2;--sc-t:#666}.t-b{--sc-bg:#2f6fc4;--sc-t:#fff}.t-r{--sc-bg:#c43c31;--sc-t:#fff}.t-lb{--sc-bg:#d4e6fc;--sc-t:#111}.t-lr{--sc-bg:#f9d8d3;--sc-t:#111}.sc-k{display:grid;row-gap:5px;margin:12px 0 0;font-size:12px;line-height:16px;color:var(--mid)}.sc-k span{display:grid;grid-template-columns:26px auto;column-gap:8px;align-items:center}.sc-k i{display:flex;gap:2px}.sc-k i b{width:12px;height:12px;background:var(--sc-bg)}.sc-det{max-width:760px;margin:28px 0 0}.sc-ctl{display:flex;flex-direction:column;align-items:flex-start;gap:6px;margin:0 0 12px}.sc-mt{display:flex;flex-wrap:wrap;gap:0 20px}.sc-mt button{font:inherit;font-size:14px;background:none;border:0;border-bottom:2px solid transparent;padding:6px 0;color:var(--soft);cursor:pointer}.sc-mt button[aria-pressed=true]{color:var(--ink);border-bottom-color:var(--ink)}.sc-st{display:flex;flex-wrap:wrap;align-items:center;gap:0 6px;font-size:13px;color:var(--rule2)}.sc-st button{font:inherit;background:none;border:0;padding:6px 0;color:var(--soft);cursor:pointer}.sc-st button[aria-pressed=true]{color:var(--ink);font-weight:500}.sc-st i{font-style:normal}.sc-read{margin:0;font-size:13px;line-height:1.55;color:var(--ink)}.sc-read b{display:block;font-weight:500}.sc-read span{display:block;color:var(--mid)}.sc-read small{display:block;color:var(--soft);font-size:12px}.sc-ts{margin-top:18px}.ts-hd{font-size:12px;color:var(--mid);margin:0}.ts-k{margin:6px 0 10px}.ts-k span{grid-template-columns:26px 11ch auto}.ts-k span>b{font-weight:400}.ts-k em{font-style:normal;color:var(--ink);font-variant-numeric:tabular-nums}.ts-k i{width:20px;height:2px;background:var(--ink)}.ts-k i.kh{background:#999}.ts-k i.kd{width:8px;height:8px;border-radius:50%}.sc-ts svg{display:block;width:100%;height:auto;overflow:visible;touch-action:pan-y}.sc-ts text{font:11px "IBM Plex Mono",monospace;fill:var(--soft)}.sc-ts .ts-g{stroke:var(--rule);stroke-width:1}.sc-ts .ts-w{fill:none;stroke:var(--ink);stroke-width:2;stroke-linejoin:round;stroke-linecap:round}.sc-ts .ts-h{fill:none;stroke:#999;stroke-width:2;stroke-linejoin:round;stroke-linecap:round}.sc-ts .ts-b{fill:#d4e6fc;stroke:#d4e6fc;stroke-width:.8;stroke-linejoin:round}.sc-ts .ts-r{fill:#f9d8d3;stroke:#f9d8d3;stroke-width:.8;stroke-linejoin:round}.sc-ts .ts-x{stroke:var(--rule2);stroke-width:1}.sc-ts .ts-dw{fill:var(--ink);stroke:#fff;stroke-width:1.5}.sc-ts .ts-dh{fill:#999;stroke:#fff;stroke-width:1.5}.sc-ts text.ts-v{fill:var(--ink)}.sc-more{max-width:760px;margin:28px 0 0}.sc-more>summary{display:inline-block;font-size:13px;color:var(--link);padding:6px 0;list-style:none}.sc-more>summary::-webkit-details-marker{display:none}.sc-more>summary::after{content:" ↓"}.sc-more[open]>summary::after{content:" ↑"}@media (max-width:599px){.scard th.sc-l{font-size:12px}.sc-read{font-size:12px}.sc-mt button{min-height:40px}.sc-st button{min-height:36px}}.sc-tabs{display:flex;gap:8px;flex-wrap:wrap;margin:-4px 0 16px}.sc-tabs button{font:inherit;font-size:12px;padding:6px 10px;border:1px solid var(--rule2);background:#fff;color:var(--ink);border-radius:0;cursor:pointer}.sc-tabs button[aria-pressed=true]{border-color:var(--ink);font-weight:500}' +
      '.dots{position:relative;height:14px;min-width:140px}.dots i{position:absolute;top:6px;height:1px}.dots b{position:absolute;top:3px;width:7px;height:7px;margin-left:-3.5px;border-radius:50%}.dots .w i,.dots .w b{background:var(--ink)}.dots .h i{background:var(--soft);top:6px}.dots .h b{background:#fff;border:1px solid var(--soft);width:5px;height:5px;margin-left:-3.5px}' +
      'dialog#rep{border:1px solid var(--ink);border-radius:0;padding:20px;width:min(520px,calc(100vw - 32px));max-height:calc(100dvh - 32px);overflow:auto;box-sizing:border-box;color:var(--ink);background:var(--bg);font:inherit;font-size:14px}' +
      'dialog#rep::backdrop,dialog#agent::backdrop{background:rgba(17,17,17,.35)}dialog#agent{border:1px solid var(--ink);border-radius:0;padding:20px;width:min(620px,calc(100vw - 32px));box-sizing:border-box;color:var(--ink);background:var(--bg);font:inherit;font-size:14px}' +
      '#agent h2{font-size:16px;font-weight:600;margin:0 0 10px}.agent-l{margin:0 0 8px;color:var(--mid);font-size:13px}#agent textarea{display:block;width:100%;box-sizing:border-box;font:inherit;font-size:12px;line-height:1.5;border:1px solid var(--rule2);border-radius:0;padding:8px;color:var(--ink);background:var(--bg);resize:vertical}' +
      '#rep h2{font-size:16px;font-weight:600;margin:0 0 14px}#rep label{display:block;margin:14px 0 6px;color:var(--mid);font-size:13px}#rep label span{color:var(--soft)}' +
      '#rep textarea,#rep input{display:block;width:100%;box-sizing:border-box;font:inherit;font-size:16px;line-height:1.4;border:1px solid var(--rule2);border-radius:0;padding:8px;color:var(--ink);background:var(--bg);resize:vertical}#rep textarea:focus,#rep input:focus{outline:2px solid var(--link);outline-offset:-1px}' +
      '#rep details{margin:14px 0 0;font-size:12px;color:var(--mid)}#rep summary{cursor:pointer}#rep pre{white-space:pre-wrap;word-break:break-word;font:inherit;font-size:11px;line-height:1.5;margin:8px 0 0;max-height:180px;overflow:auto;border-left:2px solid var(--rule);padding-left:10px}' +
      '#rep-ts{margin:14px 0 0}.rep-m{min-height:1.4em;margin:10px 0 0;font-size:13px}.rep-m.bad{color:#b3261e}.rep-b{display:flex;gap:20px;align-items:center;margin-top:4px}.rep-send{font:inherit;font-weight:600;background:var(--ink);color:#fff;border:0;border-radius:0;padding:10px 20px;min-height:44px;cursor:pointer}.rep-send:disabled{opacity:.45;cursor:default}' +
      '@media (max-width:900px){#places th .hb{display:block}#places thead th{vertical-align:bottom}.yed{padding:8px 0;margin:-8px 0}td.yrm .lk{display:inline-block;text-align:right}.trails{font-size:14px;line-height:1.5}.trails .lk{display:inline-block;padding:10px 0}.rtabs button{min-height:44px;font-size:13px;padding:0 9px}.csel{min-height:44px;font-size:14px;min-width:11em}table{font-size:14px}th{font-size:12px}td{padding:12px 0 12px 10px}td .lk{text-align:left;display:block;position:relative}td .lk::after{content:"";position:absolute;left:0;right:0;top:-10px;bottom:-6px}.chart .ch-tick,.chart .ch-dayl,.chart .ch-tot,.chart .ch-dl{font-size:12px}}';
    document.head.appendChild(st);
  }

  // ---------------------------------------------------------------- hillshade (deferred until dem_region arrives)
  // soft hillshade of the 250 m terrain: the standard (ESRI) formula, sun from 315° at 45°, heights x2.4, used as a
  // multiply layer: flat ground and sunlit slopes keep their colour, slopes facing away darken to 66 % at most
  let SHADE = null;
  function hillshade() {
    if (SHADE) return SHADE;
    const d = D.dems.region;
    if (!d) return null;
    const [x0, y0, x1, y1] = d.bbox, w = d.w, h = d.h, a = d.arr, rad = Math.PI / 180;
    const cx = (x1 - x0) / w * 111195 * Math.cos(35.85 * rad) * 3.28084, cy = (y1 - y0) / h * 111195 * 3.28084, zf = 2.4;
    const zen = 45 * rad, az = (360 - 315 + 90) * rad, flat = Math.cos(zen);
    const at = (x, y) => a[Math.min(h - 1, Math.max(0, y)) * w + Math.min(w - 1, Math.max(0, x))];
    const c = document.createElement('canvas'); c.width = w; c.height = h;
    const cc = c.getContext('2d'), img = cc.createImageData(w, h), px = img.data;
    for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
      const dzdx = ((at(x + 1, y - 1) + 2 * at(x + 1, y) + at(x + 1, y + 1)) - (at(x - 1, y - 1) + 2 * at(x - 1, y) + at(x - 1, y + 1))) / (8 * cx);
      const dzdy = ((at(x - 1, y + 1) + 2 * at(x, y + 1) + at(x + 1, y + 1)) - (at(x - 1, y - 1) + 2 * at(x, y - 1) + at(x + 1, y - 1))) / (8 * cy);
      const slope = Math.atan(zf * Math.hypot(dzdx, dzdy)), aspect = Math.atan2(dzdy, -dzdx);
      const hs = Math.cos(zen) * Math.cos(slope) + Math.sin(zen) * Math.sin(slope) * Math.cos(az - aspect);
      const v = Math.max(0.66, Math.min(1, 1 - 0.75 * (flat - hs))), i = (y * w + x) * 4;
      px[i] = px[i + 1] = px[i + 2] = Math.round(255 * v); px[i + 3] = 255;
    }
    cc.putImageData(img, 0, 0);
    return (SHADE = { c, sx: (D.g.lon0 - x0) / (x1 - x0) * w, sy: (y1 - D.g.lat1) / (y1 - y0) * h, sw: (D.g.lon1 - D.g.lon0) / (x1 - x0) * w, sh: (D.g.lat1 - D.g.lat0) / (y1 - y0) * h });
  }
  style.drawTerrain = (ctx0, M) => {
    const sh = hillshade();
    if (sh) { ctx0.imageSmoothingEnabled = true; ctx0.imageSmoothingQuality = 'high'; ctx0.drawImage(sh.c, sh.sx, sh.sy, sh.sw, sh.sh, 0, 0, M.W, M.H); }
  };
  if (D.dems.region) A.M.draw();

  if (!HAS('sky') && D.live.latest && D.live.latest.cycle) {
    fetch(`data/sky_hrrr/${D.live.latest.cycle}.json`).then(r => (r.ok ? r.json() : null)).then(j => {
      if (!j || !j.data) return;
      const raw = atob(j.data), b = new Uint8Array(raw.length);
      for (let k = 0; k < raw.length; k++) b[k] = raw.charCodeAt(k);
      if (ctx.setSkyX) ctx.setSkyX(Object.assign({}, j, { b }));
      if (A) A.render();
    }).catch(() => {});
  }

  // ---------------------------------------------------------------- summary & 48 h chart
  // a missing value (null in points.json) stays missing (NaN), never 0
  function summary(p, h0 = 0, h1 = 48) {
    const s = p.series, sl = (a) => (a || []).slice(h0, h1 + 1).map(v => v == null ? NaN : v);
    const fin = a => a.filter(Number.isFinite), mx = a => fin(a).length ? Math.max(...fin(a)) : NaN, mn = a => fin(a).length ? Math.min(...fin(a)) : NaN;
    const at = (a, i) => (a && a[i] != null) ? a[i] : NaN;
    const g = sl(s.gust), gmax = mx(g), gi = g.indexOf(gmax);
    return {
      tmin: mn(sl(s.t)), tmax: mx(sl(s.t)), gust: gmax, gustH: gi < 0 ? NaN : h0 + gi, gustDir: gi < 0 ? NaN : s.wdir[h0 + gi],
      snow: at(s.snow_acc, h1) - at(s.snow_acc, h0), hrrrSnow: at(s.hrrr_snow_acc, h1) - at(s.hrrr_snow_acc, h0),
      snowlvl: mn(sl(s.snowlvl)), chill: mn(sl(s.wchill)), hrrrTmin: mn(sl(s.hrrr_t)), hrrrGust: mx(sl(s.hrrr_gust)),
    };
  }
  function chart(host, D0, ser, hNow, o = {}) {
    const W = Math.max(280, host.clientWidth), small = W < 520;
    if (small) o = { padL: 34, ...o };
    const padL = o.padL ?? 40, padR = o.padR ?? 12, top = 26, rowT = o.rowT ?? 132, rowS = o.rowS ?? 64, rowW = o.rowW ?? 76, gap = 30;
    const H = top + rowT + gap + rowS + gap + rowW + 26;
    const chHrs = ser.hours, x = h => padL + (h - chHrs[0]) / (chHrs[chHrs.length - 1] - chHrs[0]) * (W - padL - padR);
    ser = { ...ser, t: ser.t.map(v => (v == null ? NaN : SF.tconv(v))), hrrr_t: (ser.hrrr_t || []).map(v => (v == null ? NaN : SF.tconv(v))) };
    const fz = SF.tconv(32), tstep = SF.unit() === 'C' ? 5 : 10;
    const tv = ser.t.concat(ser.hrrr_t).filter(Number.isFinite);
    let tmin = Math.floor((Math.min(...tv, fz) - 2) / tstep) * tstep, tmax = Math.ceil((Math.max(...tv, fz) + 2) / tstep) * tstep;
    const yT = v => top + (tmax - v) / (tmax - tmin) * rowT;
    const y0S = top + rowT + gap, sMax = Math.max(1, Math.ceil(Math.max(...ser.snow_hr.filter(Number.isFinite)) * 2) / 2);
    const y0W = y0S + rowS + gap, wMax = Math.max(20, Math.ceil(Math.max(...ser.gust.filter(Number.isFinite), ...ser.wspd.filter(Number.isFinite)) / 10) * 10), yW = v => y0W + rowW - v / wMax * rowW;
    const path = (arr, y) => { let d = '', pen = false; arr.forEach((v, i) => { if (Number.isFinite(v)) { d += `${pen ? 'L' : 'M'}${x(chHrs[i]).toFixed(1)},${y(v).toFixed(1)}`; pen = true; } else pen = false; }); return d; };
    let s = `<svg viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" role="img" aria-label="${SF.esc(o.label || 'Forecast chart')}">`;
    for (const h of chHrs) {
      const c = SF.clock(D0, h);
      if (c.hr === 0) s += `<line class="ch-day" x1="${x(h)}" x2="${x(h)}" y1="${top}" y2="${y0W + rowW}"/>`;
      if (c.hr === 12) s += `<text class="ch-dayl" x="${x(h)}" y="${H - 6}" text-anchor="middle">${SF.esc(o.dayName ? o.dayName(c) : c.dShort)}</text>`;
    }
    // temperature
    for (let v = tmin; v <= tmax; v += tstep) {
      s += `<line class="ch-grid" x1="${padL}" x2="${W - padR}" y1="${yT(v)}" y2="${yT(v)}"/><text class="ch-tick" x="${padL - 6}" y="${yT(v) + 4}" text-anchor="end">${v < 0 ? MINUS + Math.abs(v) : v}°</text>`;
    }
    s += `<line class="ch-32" x1="${padL}" x2="${W - padR}" y1="${yT(fz)}" y2="${yT(fz)}"/>`;
    s += `<path class="ch-hrrr" d="${path(ser.hrrr_t, yT)}"/><path class="ch-t" d="${path(ser.t, yT)}"/>`;
    s += `<text class="ch-row" x="${padL}" y="${top - 12}">${SF.esc(o.tLabel || 'Temperature, ' + SF.tu())}</text>`;
    const bw = Math.max(1.5, (x(chHrs[1]) - x(chHrs[0])) * 0.72);
    s += `<line class="ch-base" x1="${padL}" x2="${W - padR}" y1="${y0S + rowS}" y2="${y0S + rowS}"/>`;
    ser.snow_hr.forEach((v, i) => { if (v > 0.02) { const hh = v / sMax * rowS; s += `<rect class="ch-snow" fill="${(SF.palette().chart && SF.palette().chart.snowBars) || '#4f8fc6'}" x="${(x(chHrs[i]) - bw / 2).toFixed(1)}" y="${(y0S + rowS - hh).toFixed(1)}" width="${bw.toFixed(1)}" height="${hh.toFixed(1)}"/>`; } });
    const tot = ser.snow_acc[ser.snow_acc.length - 1], htot = ser.hrrr_snow[ser.hrrr_snow.length - 1];
    s += `<text class="ch-row" x="${padL}" y="${y0S - 8}">${SF.esc(o.sLabel || 'New snow per ' + (ser.step === 1 ? 'hour' : ser.step + ' hours'))}</text>`;
    s += `<text class="ch-tot" x="${W - padR}" y="${y0S - 8}" text-anchor="end">${SF.esc((o.totLabel || ((a, b) => `48 h: ${a}, HRRR ${b}`))(fmt.inch(tot), fmt.inch(htot)))}</text>`;
    s += `<text class="ch-tick" x="${padL - 6}" y="${y0S + 4}" text-anchor="end">${sMax}</text><text class="ch-tick" x="${padL - 6}" y="${y0S + rowS + 4}" text-anchor="end">0</text>`;
    // wind and gust
    for (let v = 0; v <= wMax; v += (wMax > 40 ? 20 : 10)) s += `<line class="ch-grid" x1="${padL}" x2="${W - padR}" y1="${yW(v)}" y2="${yW(v)}"/><text class="ch-tick" x="${padL - 6}" y="${yW(v) + 4}" text-anchor="end">${v}</text>`;
    s += `<path class="ch-gust" d="${path(ser.gust, yW)}"/><path class="ch-wind" d="${path(ser.wspd, yW)}"/>`;
    s += `<text class="ch-row" x="${padL}" y="${y0W - 8}">${SF.esc(o.wLabel || 'Wind and gusts, mph')}</text>`;
    // now
    if (Number.isFinite(hNow)) s += `<line class="ch-now" x1="${x(hNow)}" x2="${x(hNow)}" y1="${top}" y2="${y0W + rowW}"/>`;
    // direct labels for the temperature lines at the right end (if room)
    if (!small && o.direct !== false) {
      const li = ser.t.length - 1;
      s += `<text class="ch-dl" x="${x(chHrs[li]) - 4}" y="${yT(ser.t[li]) - 7}" text-anchor="end">${SF.esc(o.modelName || 'this model')}</text>`;
      s += `<text class="ch-dl ch-dlh" x="${x(chHrs[li]) - 4}" y="${yT(ser.hrrr_t[li]) + 15}" text-anchor="end">HRRR</text>`;
    }
    s += '</svg>';
    host.innerHTML = s;
  }
  SF.summary = summary;
  SF.chart = chart;

  // ---------------------------------------------------------------- finder (#q + streets.js + #loc)
  // Ski Santa Fe: the 333 m forecast for each part of the mountain (the summit and the lower mountain differ; single
  // runs hardly do at 333 m), with the runs in each part; and the finder (a shorter hint where the box is narrow, so it
  // is not cut off; ski runs are found all the same)
  let SKI = null, hits = [], hi = -1, qSeq = 0, qCtl = null;
  const PARTN = { summit: 'summit', upper: 'upper mountain', lower: 'lower mountain' }, DSY = { easiest: '●', 'more difficult': '■', 'most difficult': '◆', 'experts only': '◆◆' };
  const fold = t => t.normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/[’'.]/g, '').toLowerCase();
  // runs whose name, or a word in it, starts with what was typed (or contains it, from 3 letters); whole-name starts first
  const runHits = v => {
    const q = fold(v.trim()); if (!q || !SKI || !SKI.runs) return [];
    const sc = r => { const n = fold(r.name); return n.startsWith(q) ? 0 : n.split(/[\s-]+/).some(w => w.startsWith(q)) ? 1 : q.length >= 3 && n.includes(q) ? 2 : 9; };
    return SKI.runs.map(r => [sc(r), r]).filter(x => x[0] < 9).sort((a, b) => a[0] - b[0] || a[1].name.localeCompare(b[1].name)).slice(0, 6)
      .map(([, r]) => ({ name: r.name, lat: r.lat, lon: r.lon, kind: 'run', point: null, near: `Ski Santa Fe run from the ${PARTN[r.part] || 'ski area'}, ${fmt.num(r.top_ft)} down to ${fmt.ft(r.bottom_ft)}; forecast for halfway down:`,
        sub: `${r.difficulty ? DSY[r.difficulty] + ' ' : ''}ski run · ${PARTN[r.part] || 'Ski Santa Fe'}` }));
  };
  // streets and house numbers (streets.js + data/streets.json): lazy-loaded on first search focus/input so initial load stays lean
  let STREETS = null, streetsP = null, streetsMod = null;
  const canon = t => (streetsMod ? streetsMod.canonName(t) : fold(t));
  const loadStreets = () => streetsP || (streetsP = Promise.all([
    import('./streets.js').catch(() => null),
    fetch('data/streets.json').then(r => (r.ok ? r.json() : null)).catch(() => null),
    D.live.loadPlaces ? D.live.loadPlaces().then(arr => { if (arr && arr.length) D.places = arr; }).catch(() => null) : null,
  ]).then(([mod, j]) => { streetsMod = mod; STREETS = mod && j ? mod.streetIndex(j) : false; })
    .then(() => { if ($('q').value.trim()) $('q').dispatchEvent(new Event('input')); }));
  if (ctx.markFinderBound) ctx.markFinderBound();
  $('q').addEventListener('focus', loadStreets);
  const ADDR = /^\d+[a-z]?\s+\S/i;
  // words that do not say which place was meant (street types, directions, the state, Santa Fe itself)
  const PLAIN = new Set('rd road st street ave avenue dr drive ln lane ct court cir circle pl place trl trail hwy highway blvd way n s e w north south east west nm new mexico santa fe the of de del la las los el'.split(' '));
  const qWords = v => fold(v).split(/[\s,#/()-]+/).filter(w => w && !/^\d+[a-z]?$/.test(w) && !PLAIN.has(w));
  // a geocoder result only if it is in the forecast area and has each word typed (the last one may be unfinished)
  const relevant = (h, v) => {
    if (h.in_d01 === false) return false;
    const hw = fold(`${h.name} ${h.sub || ''}`).split(/[\s,#/()-]+/);
    return qWords(v).every(w => hw.some(x => x.startsWith(w)));
  };
  // the order: house addresses when the query starts with a number; else places whose name starts with what was
  // typed, ski runs, streets, the other places; then the geocoder's finds (shops, buildings). One entry per name.
  const mix = (v, runs, local, streets, remote) => {
    const q = canon(v), keys = new Set(), names = new Set(), out = [];
    // an address is the same as another only in the same place; anything else, by its name alone
    const add = h => {
      const n = canon(h.name), k = h.kind === 'address' ? n + '|' + h.sub : n;
      if (keys.has(k) || (h.kind !== 'address' && names.has(n))) return;
      keys.add(k); names.add(n); out.push(h);
    };
    const lead = local.filter(h => canon(h.name || '').startsWith(q)), rem = remote.filter(h => relevant(h, v));
    if (ADDR.test(v.trim())) [...streets, ...rem.filter(h => h.kind === 'address')].forEach(add);
    lead.forEach(add); runs.forEach(add);
    if (!ADDR.test(v.trim())) streets.slice(0, 2).forEach(add);
    local.forEach(add); rem.forEach(add);
    return out.slice(0, 8);
  };
  const adapt = h => ({ name: h.name, lat: h.lat, lon: h.lon, slug: h.slug, point: h.point && D.byId[h.point] ? h.point : null, kind: h.kind, source: h.source, in_d01: h.in_d01, sub: h.subtitle || h.kind });
  let hint = '';
  const showHits = () => {
    $('hits').hidden = !hits.length && !hint;
    $('hits').innerHTML = hits.length
      ? hits.map((h, i) => `<li><button type="button" data-i="${i}" class="${i === hi ? 'on' : ''}"><span>${SF.esc(h.name)}</span><small>${SF.esc(h.sub || '')}</small></button></li>`).join('')
      : `<li class="hint">${hint}</li>`;
  };
  $('q').addEventListener('input', e => {
    const v = e.target.value, t = v.trim(), seq = ++qSeq, addr = ADDR.test(t);
    if (STREETS == null && t) loadStreets();
    const rh = runHits(v), local = D.live.search(v, { limit: 8 }).map(adapt), st = STREETS && streetsMod ? streetsMod.searchStreets(STREETS, v, { limit: 6 }).map(adapt) : [];
    hits = mix(v, rh, local, st, []); hi = hits.length ? 0 : -1;
    if (qCtl) qCtl.abort();
    // ask the geocoder (/api/geocode: Census addresses, OpenStreetMap shops and buildings) only when the local lists
    // come up short: an address the street list does not have, or fewer than three places
    const num = /^\d{1,4}[a-z]?$/i.test(t); // a house number so far, with no street yet
    const ask = t.length >= 3 && !num && (addr ? STREETS !== null && !st.length : hits.length < 3);
    const waiting = t.length >= 3 && addr && STREETS === null;
    hint = !t || hits.length ? '' : num ? 'house number, then the street: 1200 Canyon Rd' : ask || waiting ? 'searching…' : t.length >= 3 ? 'No match in the forecast area' : '';
    showHits();
    if (!ask) return;
    const ctl = qCtl = new AbortController();
    setTimeout(() => {
      if (seq !== qSeq) return;
      D.live.searchAsync(v, { limit: 8, signal: ctl.signal, remoteMinLocal: Infinity }).then(r => {
        if (seq !== qSeq) return;
        hits = mix(v, rh, local, st, r.results.filter(x => x.source !== 'local').map(adapt)); hi = hits.length ? 0 : -1;
        hint = hits.length ? '' : 'No match in the forecast area'; showHits();
      }).catch(() => { if (seq === qSeq && !hits.length) { hint = 'No match in the forecast area'; showHits(); } });
    }, 250);
  });
  $('q').addEventListener('keydown', e => {
    if (e.key === 'ArrowDown' && hits.length) { hi = (hi + 1) % hits.length; showHits(); e.preventDefault(); }
    else if (e.key === 'ArrowUp' && hits.length) { hi = (hi - 1 + hits.length) % hits.length; showHits(); e.preventDefault(); }
    else if (e.key === 'Enter' && hits.length) { pick(hits[Math.max(0, hi)]); e.preventDefault(); }
    else if (e.key === 'Escape') { hits = []; showHits(); }
  });
  $('hits').addEventListener('click', e => { const b = e.target.closest('button[data-i]'); if (b) pick(hits[+b.dataset.i]); });
  document.addEventListener('click', e => { if (!e.target.closest('.find')) { hits = []; showHits(); } });
  function pick(h) {
    hits = []; showHits(); $('q').value = ''; $('q').blur();
    if (h.point) A.select({ name: h.name, lat: h.lat, lon: h.lon, slug: h.slug, point: h.point, kind: h.kind });
    else spot(h.lat, h.lon, h.name, h.near);
    if (h.kind === 'run') $('ro').scrollIntoView({ behavior: 'smooth', block: 'start' });
  }
  async function locateClick() {
    A.st.msg = 'Finding you…'; A.render();
    if (D.live.loadPlaces) await D.live.loadPlaces().catch(() => null);
    const r = await D.live.locate();
    if (!r.ok) { A.st.msg = r.message; A.render(); return; }
    spot(r.lat, r.lon, 'Your location', r.label);
    // the fix can take a few seconds and the reader may have scrolled on to the map: bring the card back into view
    // (on desktop it sits beside the map, so only if it is off the screen)
    const calm = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    $('ro').scrollIntoView({ behavior: calm ? 'auto' : 'smooth', block: WIDE.matches ? 'nearest' : 'start' });
  }
  $('loc').onclick = locateClick;
  if (document.activeElement === $('q') || $('q').value.trim()) loadStreets();

  // ---------------------------------------------------------------- inject dialog markup lazily
  const wrap = document.querySelector('.wrap');
  if (wrap && !$('agent')) {
    wrap.insertAdjacentHTML('beforeend',
      '<dialog id="agent" aria-labelledby="agent-h"><h2 id="agent-h">Instructions for an AI agent</h2><p class="agent-l">Copy this and paste it into your AI assistant:</p><textarea id="agent-t" rows="12" readonly></textarea><div class="rep-b"><button type="button" class="lk" id="agent-x">close</button></div></dialog>' +
      '<dialog id="rep" aria-labelledby="rep-h"><form id="rep-form" novalidate><h2 id="rep-h">Report a problem</h2><label for="rep-t">What went wrong?</label><textarea id="rep-t" rows="5" maxlength="3000" placeholder="e.g. the ski base looks far too warm this morning"></textarea><label for="rep-c">Your email, if you would like a reply <span>(optional)</span></label><input id="rep-c" type="email" maxlength="200" autocomplete="email" inputmode="email"><details><summary>Also sent: what the page was showing</summary><pre id="rep-ctx"></pre></details><div id="rep-ts"></div><p class="rep-m" id="rep-m" role="status" aria-live="polite"></p><div class="rep-b"><button type="submit" class="rep-send" id="rep-send">send</button><button type="button" class="lk" id="rep-x">cancel</button></div></form></dialog>'
    );
  }

  // ---------------------------------------------------------------- load deferred boot-extra + places + roads
  const jOpt = u => fetch(u).then(r => (r.ok ? r.json() : null)).catch(() => null);
  const applyExtra = () => {
    const x = D.live.extra || {};
    let changed = false;
    if (D.live.points && D.live.points.length) {
      for (const p of D.live.points) {
        if (!D.byId[p.id]) { D.byId[p.id] = p; D.pts.push(p); changed = true; }
      }
    }
    if (x['towns.json']?.towns?.length && !D.towns.length) { D.towns = x['towns.json'].towns; changed = true; }
    if (x['rivers.json']?.rivers?.length && !D.rivers.length) { D.rivers = x['rivers.json'].rivers; changed = true; }
    if (x['verify.json']) D.ver = x['verify.json'];
    return changed;
  };
  const extraP = (D.live.bootSchema === 'sfwx.boot-min/v1'
    ? D.live.loadBootExtra().then(() => {
        if (applyExtra()) {
          if (A.st.sel?.point && D.byId[A.st.sel.point]) A.render();
          A.M.draw(); A.M.placeLabels();
        }
      })
    : Promise.resolve()).catch(() => {});

  const placesP = D.live.loadPlaces().then(arr => {
    if (arr && arr.length) {
      D.places = arr;
      if (A.st.sel?.slug && !A.st.sel.point) {
        const match = SF.bySlug(D, A.st.sel.slug);
        if (match) A.select(match);
      }
      A.M.placeLabels();
    }
  }).catch(() => {});

  extraP.then(() => placesP).then(() => {
    // the run's points.json can come empty (the 7 Dec 12Z live run's did): rebuild the named places' hourly series from
    // the live client, the same height-adjusted 333 m / 1 km forecast a tapped spot gets, so the card and Places still work
    const want = [...new Map(D.places.filter(p => p.point && !D.byId[p.point]).map(p => [p.point, p])).values()];
    const flds = ['t2', 'wspd', 'gust', 'wdir', 'snow', 'precip', 'rh'].concat(['snowd', 'sky', 'snowlvl'].filter(HAS));
    if (want.length) Promise.all(want.map(p => D.live.forecastAt(p.lat, p.lon, { fields: flds }).then(fc => {
      if (!fc || !fc.inside) return;
      const f = fc.series;
      const pt = { id: p.point, name: p.name, lat: p.lat, lon: p.lon, elev_ft: p.elev_ft || fc.real_ground_ft, model_ground_ft: fc.model_ground_ft, grid: fc.grid,
        series: { t: f.t, wspd: f.wspd, gust: f.gust, wdir: f.wdir, snow_acc: f.snow_acc, snow_hr: f.snow_hr, precip_acc: f.precip_acc, rh: f.rh, wchill: f.wchill,
          hrrr_t: [], hrrr_snow_acc: [], hrrr_gust: [], snow_depth: f.snow_depth || [], snowlvl: f.snowlvl || [], sky: f.sky || [], wx: [] } };
      D.byId[pt.id] = pt; D.pts.push(pt);
    }).catch(() => {}))).then(() => { lastSel = null; renderBelow(A.st, A.st.sel ? SF.readout(D, A.st.frame, A.st.sel) : null); A.render(); });
  });

  extraP.then(() => {
    if (!D.towns.length || !D.rivers.length) {
      Promise.all([
        D.towns.length ? null : jOpt('data/towns.json'),
        D.rivers.length ? null : jOpt('data/rivers.json'),
      ]).then(([t, r]) => {
        if (t?.towns) D.towns = t.towns;
        if (r?.rivers) D.rivers = r.rivers;
        A.M.draw(); A.M.placeLabels();
      });
    }
  });

  // ---------------------------------------------------------------- roads + zoom LOD
  // map zoom, level of detail: the further in, the more of the map. Zoom is relative to the whole map (1 = all
  // of it). Lines are drawn in model-cell coordinates under one canvas transform, skipping any outside the view.
  // reference layer: main roads (US Census TIGER/Line, data/roads.json) and rivers; labels below
  let ROADS = [];
  const MINOR = new Set(['NM 599', 'NM 14', 'NM 502', 'NM 475', 'NM 4', 'NM 76', 'NM 50']);
  const RANGES = [{ text: 'SANGRE DE CRISTO MTS', lat: 36.24, lon: -105.62, pri: 8 }, { text: 'JEMEZ MTS', lat: 36.14, lon: -106.50, pri: 8.5 }];
  function drawRef(ctx0, M) {
    ctx0.save(); ctx0.lineJoin = 'round'; ctx0.lineCap = 'round';
    ctx0.strokeStyle = '#2a6fb0'; ctx0.lineWidth = 1.2;
    for (const r of SF.riverLines(D, M)) { ctx0.beginPath(); r.line.forEach(([x, y], i) => (i ? ctx0.lineTo(x, y) : ctx0.moveTo(x, y))); ctx0.stroke(); }
    const big = r => r.class === 'motorway' || r.ref.startsWith('I-') || r.ref.startsWith('US ');
    const path = r => { ctx0.beginPath(); r.coords.forEach(([lo, la], i) => { const [x, y] = M.project(la, lo); i ? ctx0.lineTo(x, y) : ctx0.moveTo(x, y); }); };
    for (const r of ROADS) if (!big(r) && MINOR.has(r.ref)) { path(r); ctx0.strokeStyle = 'rgba(30,30,30,.4)'; ctx0.lineWidth = 0.8; ctx0.stroke(); }
    for (const r of ROADS) if (big(r)) { path(r); ctx0.strokeStyle = '#fff'; ctx0.lineWidth = r.ref.startsWith('I-') ? 3.6 : 3; ctx0.stroke(); }
    for (const r of ROADS) if (big(r)) { path(r); ctx0.strokeStyle = '#2b2b2b'; ctx0.lineWidth = r.ref.startsWith('I-') ? 1.7 : 1.3; ctx0.stroke(); }
    ctx0.restore();
  }
  function refLabels(M, out) {
    for (const r of SF.riverLines(D, M)) for (const [k, f] of [0.3, 0.5, 0.7, 0.2, 0.85].entries()) {
      const a = SF.along(r.line, f);
      if (a.x > 8 && a.x < M.W - 8 && a.y > 8 && a.y < M.H - 8) out.push({ text: /^R[ií]o /.test(r.name) ? r.name : r.name + ' River', x: a.x, y: a.y - 8, rot: a.a, cls: 'river', pri: 9 + k * 0.1, center: true, group: 'river:' + r.name });
    }
    for (const g of RANGES) { const [x, y] = M.project(g.lat, g.lon); out.push({ text: g.text, x, y, cls: 'range', pri: g.pri, center: true }); }
  }
  {
    const M = A.M, Z = () => M.zoom || 1;
    const LOD = { routes: 1.8, places: 1.8, trailheads: 3, trails: 3, pois: 3.5, hoods: 4.5, streets: 4, elev: 4.5, ski: 5 };
    const g = D.g, toX = lon => (lon - g.lon0) / (g.lon1 - g.lon0) * M.GW, toY = lat => (g.lat1 - lat) / (g.lat1 - g.lat0) * M.GH;
    const line = (pts, extra) => {
      const P = new Float32Array(pts.length * 2); let a = Infinity, b = Infinity, c = -Infinity, d = -Infinity;
      pts.forEach(([lon, lat], i) => { const X = toX(lon), Y = toY(lat); P[2 * i] = X; P[2 * i + 1] = Y; a = Math.min(a, X); b = Math.min(b, Y); c = Math.max(c, X); d = Math.max(d, Y); });
      return { P, bb: [a, b, c, d], ...extra };
    };
    // [class, x0, y0, dx, dy, ...] in 1e-4 degree steps from the origin (prototypes/map_zoom/build_detail.py)
    const decode = (doc, a, off = 0) => {
      const [lo0, la0] = doc.origin, st = doc.step, pts = [];
      let x = 0, y = 0;
      for (let i = off + 1; i < a.length; i += 2) { x += a[i]; y += a[i + 1]; pts.push([lo0 + x * st, la0 + y * st]); }
      return line(pts, { cls: a[off], name: off ? a[0] : null });
    };
    const L = { roads: null, trails: null, ski: null }, asked = {};
    const need = (k, url, make) => {
      if (asked[k]) return;
      asked[k] = true;
      fetch(url).then(r => (r.ok ? r.json() : null)).then(j => { if (j) { L[k] = make(j); M.draw(); M.labelsSoon(10); } }).catch(() => {});
    };
    function stroke(ctx0, lines, keep, w, color, dash) {
      if (!lines) return;
      const s = M.s, X0 = M.X0, Y0 = M.Y0, X1 = X0 + M.W / s, Y1 = Y0 + M.H / s;
      ctx0.save(); ctx0.setTransform(M.dpr * s, 0, 0, M.dpr * s, -X0 * s * M.dpr, -Y0 * s * M.dpr);
      ctx0.lineWidth = w / s; ctx0.strokeStyle = color; ctx0.lineJoin = 'round'; ctx0.lineCap = 'round';
      if (dash) ctx0.setLineDash(dash.map(v => v / s));
      ctx0.beginPath();
      for (const l of lines) {
        if (keep && !keep(l)) continue;
        const b = l.bb; if (b[2] < X0 || b[0] > X1 || b[3] < Y0 || b[1] > Y1) continue;
        const P = l.P; ctx0.moveTo(P[0], P[1]); for (let i = 2; i < P.length; i += 2) ctx0.lineTo(P[i], P[i + 1]);
      }
      ctx0.stroke(); ctx0.restore();
    }
    const bigRoad = r => r.class === 'motorway' || r.ref.startsWith('I-') || r.ref.startsWith('US ');
    const COARSE = { roads: null };
    const coarse = () => (COARSE.n === ROADS.length && COARSE.roads) || (COARSE.n = ROADS.length, COARSE.roads = ROADS.filter(r => !bigRoad(r) && !MINOR.has(r.ref)).map(r => line(r.coords, { ref: r.ref })));
    style.after = (ctx0, m) => {
      const z = Z(), fine = z >= LOD.streets && L.roads;
      if (z >= LOD.streets) need('roads', 'data/detail_roads.json', j => j.lines.map(a => decode(j, a)));
      if (z >= LOD.trails) need('trails', `${D.live.runBase}/trails.geojson`, j => j.features.flatMap(f => (f.geometry.type === 'MultiLineString' ? f.geometry.coordinates : [f.geometry.coordinates]).map(c => line(c, { name: f.properties.name }))));
      if (z >= LOD.ski) need('ski', 'data/ski_lines.json', j => ({ runs: j.runs.map(a => decode(j, a)), lifts: j.lifts.map(a => decode(j, a, 1)) }));
      // streets first, so rivers and highways sit on top; the coarse highway lines give way to the detailed ones
      if (fine) {
        const a = Math.min(0.5, 0.22 + (z - LOD.streets) * 0.06);
        stroke(ctx0, L.roads, l => l.cls === 1, z >= 6 ? 1.1 : 0.8, `rgba(35,35,35,${a})`);
        stroke(ctx0, L.roads, l => l.cls === 2, 0.9, `rgba(35,35,35,${a})`, [3, 3]);
      } else if (z >= LOD.routes) stroke(ctx0, coarse(), null, 0.8, 'rgba(30,30,30,.4)');
      if (fine) { const keep = ROADS; ROADS = []; drawRef(ctx0, m); ROADS = keep; } else drawRef(ctx0, m);
      if (fine) {
        stroke(ctx0, L.roads, l => l.cls === 0, 1.2, 'rgba(25,25,25,.7)');
        stroke(ctx0, L.roads, l => l.cls === 3, 3.6, '#fff'); stroke(ctx0, L.roads, l => l.cls === 3, 1.7, '#2b2b2b');
      }
      if (z >= LOD.trails && L.trails) { stroke(ctx0, L.trails, null, 2.6, 'rgba(255,255,255,.75)'); stroke(ctx0, L.trails, null, 1.4, '#8a3b12', [4, 3]); }
      if (z >= LOD.ski && L.ski) {
        stroke(ctx0, L.ski.runs, null, 3, 'rgba(255,255,255,.85)');
        ['#2e8b3a', '#1f5fbf', '#111', '#111'].forEach((c, k) => stroke(ctx0, L.ski.runs, l => l.cls === k, 1.6, c, k === 3 ? [3, 2] : null));
        stroke(ctx0, L.ski.lifts, null, 1, '#111', [1, 3]);
      }
    };
    style.labels = m => {
      const out = [], z = Z(), have = new Set();
      const tw = Object.fromEntries(D.towns.map(t => [t.name, t]));
      const town = (n, pri, minW) => tw[n] && !have.has(n) && (have.add(n), out.push({ text: n, lat: tw[n].label[1], lon: tw[n].label[0], cls: 'town', pri, minW, mark: 'town' }));
      town('Santa Fe', 1); town('Española', 3); town('Los Alamos', 4); town('Las Vegas', 6, 600); town('Pecos', 7, 360);
      town('Eldorado', 10, 360); town('White Rock', 11, 420); town('Pojoaque', 13, 480); town('Chimayó', 14, 480); town('Tesuque', 15, 560); town('Agua Fria', 16, 700);
      // peaks, with their heights: the high ones on every screen, the others where there is room
      const PEAKS_SHOWN = { 'Santa Fe Baldy': [2, 0], 'Truchas Peak': [2.5, 0], 'Redondo Peak': [3, 0], 'Lake Peak': [18, 700], 'Chicoma Mountain': [19, 700], 'Atalaya Mountain': [20, 700] };
      for (const p of D.places.filter(q => q.kind === 'peak' && q.name in PEAKS_SHOWN && SF.inGrid(D, q.lat, q.lon))) {
        if (!have.has(p.name)) {
          have.add(p.name);
          const [pri, minW] = PEAKS_SHOWN[p.name];
          out.push({ text: p.name, lat: p.lat, lon: p.lon, cls: 'peak', pri, minW, mark: 'peak', gap: 9 });
        }
      }
      refLabels(m, out);
      const vg = D.byId.vallegrande; if (vg && !have.has('Valle Grande')) { have.add('Valle Grande'); out.push({ text: 'Valle Grande', lat: vg.lat, lon: vg.lon, cls: 'peak', pri: 9, minW: 600, center: true }); }
      const add = o => { if (!have.has(o.text)) { have.add(o.text); out.push(o); } };
      if (z >= LOD.places) {
        for (const t of D.towns) add({ text: t.name, lat: t.label[1], lon: t.label[0], cls: 'town', pri: 21, mark: 'town' });
        for (const p of D.places) if (p.kind === 'village' || p.kind === 'town' || p.kind === 'city') add({ text: p.name, lat: p.lat, lon: p.lon, cls: 'town vil', pri: 23, mark: 'town', pad: 8 });
        for (const p of D.places) if (p.kind === 'peak') add({ text: p.name, sub: z >= LOD.elev && p.elev_ft ? ` ${p.elev_ft.toLocaleString()} ft` : '', lat: p.lat, lon: p.lon, cls: 'peak', pri: 22, mark: 'peak', gap: 9 });
      }
      if (z >= LOD.routes) for (const r of ROADS) if (!bigRoad(r) && r.ref) {
        const c = r.coords[Math.floor(r.coords.length / 2)];
        out.push({ text: r.ref.replace(/^NM /, ''), lat: c[1], lon: c[0], cls: 'shield', pri: 26, center: true, group: 'sh:' + r.ref, pad: 14 });
      }
      if (z >= LOD.trailheads) for (const p of D.places) if (p.kind === 'trail' || p.kind === 'trailhead')
        add({ text: p.name.replace(/\s*\(#\d+\)/, '').replace(/ trailhead.*$/i, '') + ' TH', lat: p.lat, lon: p.lon, cls: 'trail', pri: 27, mark: 'th', pad: 10 });
      if (z >= LOD.pois) for (const p of D.places) if (['landmark', 'campground', 'lake', 'park', 'base', 'pass', 'snotel', 'station'].includes(p.kind))
        add({ text: p.name, lat: p.lat, lon: p.lon, cls: 'poi', pri: 30, mark: 'poi', pad: 10 });
      if (z >= LOD.hoods) for (const p of D.places) if (p.kind === 'neighbourhood') add({ text: p.name, lat: p.lat, lon: p.lon, cls: 'hood', pri: 34, center: true, pad: 12 });
      return out;
    };
  }
  // roads after the first map frame paints (static site data, ~16 kB gz)
  fetch('data/roads.json', { priority: 'low' }).then(r => (r.ok ? r.json() : null)).then(j => { if (j && j.roads) { ROADS = j.roads; A.M.draw(); A.M.placeLabels(); } }).catch(() => {});

  // ---------------------------------------------------------------- below-the-fold sections
  // ---------------------------------------------------------------- Trails: each trail's high point over the run, nearest first
  const COND = { dry: 'dry weather', 'freeze-thaw-mud': 'freeze-thaw mud', 'snow-packed': 'snow-packed', 'windy-ridge': 'windy on the ridge' };
  let TRL_ALL = false;
  // trails near the selected spot, under the map; a tap opens the trailhead's forecast in the card
  function renderTrailsSection(st) {
    const s = st.sel, all = s ? D.live.nearestTrails(s.lat, s.lon, (D.live.trails || []).length) : (D.live.trails || []);
    if (!all.length) { $('trails-lede').textContent = 'No trail forecasts in this run.'; $('trl').innerHTML = ''; $('trl-more').innerHTML = ''; return; }
    const win = w => { if (!w || w.length < 2) return ''; const a = SF.clock(D, w[0]), b = SF.clock(D, w[1]); return `best ${a.dShort} ${a.h12}${a.am === b.am ? '' : (a.am ? ' am' : ' pm')}–${b.h12}${TS}${b.am ? 'am' : 'pm'}`; };
    $('trails-lede').textContent = `Each trail’s high point over the ${hrs[hrs.length - 1]} hours of this run, nearest to ${s && s.name ? s.name : 'your spot'} first. Tap a trail for its trailhead forecast.`;
    const rows = (TRL_ALL ? all : all.slice(0, 8));
    $('trl').innerHTML = `<thead><tr><th>Trail</th><th>Top, low to high</th><th class="hide-s">Away</th></tr></thead><tbody>` + rows.map((t, i) => {
      const m = t.summary || {}, r = m.hi_temp_range_f || [], sub = [COND[m.condition] || m.condition || '', m.snow_depth_hi_in >= 0.5 ? `${fmt.inch(m.snow_depth_hi_in)} of snow up top` : '', win(m.best_window_hours)].filter(Boolean).join(' · ');
      return `<tr><td><button class="lk" type="button" data-tr="${i}">${SF.esc(t.name)}</button><small>${SF.esc(sub)}</small></td><td>${SF.tdeg(r[0])} to ${SF.tdeg(r[1])}</td><td class="hide-s">${Number.isFinite(t.dist_mi) ? t.dist_mi.toFixed(1) + TS + 'mi' : ''}</td></tr>`;
    }).join('') + '</tbody>';
    $('trl').querySelectorAll('[data-tr]').forEach(b => b.onclick = () => { const t = rows[+b.dataset.tr], th = t.trailhead || t; spot(th.lat, th.lon, t.name); $('ro').scrollIntoView({ behavior: 'smooth', block: 'start' }); });
    $('trl-more').innerHTML = all.length > 8 ? `<button class="lk" type="button" id="trlall">${TRL_ALL ? 'show the nearest 8' : `show all ${all.length} trails`}</button>` : '';
    if (all.length > 8) $('trlall').onclick = () => { TRL_ALL = !TRL_ALL; renderTrailsSection(A.st); };
  }

  let skiReady = false, skiAsked = false, skiObserved = false, skiNear = !('IntersectionObserver' in window);
  const loadSkiRuns = () => {
    if (skiAsked) return; skiAsked = true;
    fetch('data/ski_runs.json', { priority: 'low' }).then(r => (r.ok ? r.json() : null)).then(j => {
      SKI = j;
      if (A) renderSki(A.st);
      if ($('q').value.trim()) $('q').dispatchEvent(new Event('input'));
    }).catch(() => {});
  };
  const watchSki = () => {
    if (skiNear || skiObserved) return;
    skiObserved = true;
    const io = new IntersectionObserver(es => { if (es.some(e => e.isIntersecting)) { io.disconnect(); skiNear = true; loadSkiRuns(); if (A && SKI) renderSki(A.st); } }, { rootMargin: '600px 0px' });
    io.observe($('trails-s'));
  };
  loadSkiRuns();
  function renderSki(st) {
    const el = $('ski');
    if (!SKI || !SKI.parts || !SKI.parts.length) { $('ski-h').hidden = true; el.innerHTML = ''; return; }
    $('ski-h').hidden = false;
    if (!skiReady && skiNear) {
      skiReady = 'loading';
      Promise.all([...['t2', 'wspd', 'wdir', 'snowd', 'snow', 'elev'].map(k => D.live.loadField(k, 'd02').catch(() => null)), D.live.loadDem('crest')])
        .then(() => { skiReady = true; renderSki(A.st); });
    }
    const f = st.frame, last = hrs.length - 1, S = (q, k, fr) => (skiReady === true ? D.live.sampleAtSync(q.lat, q.lon, k, fr) : null), num = v => (v == null ? NaN : v);
    el.innerHTML = `<p class="ski-when">${SF.esc(SF.tShort(D, hrs[f]))} ${SF.esc(D.m.tz.name)} · 333${TS}m grid, moved to each part’s height</p>` + SKI.parts.map(p => {
      const q = p.point, t = num(S(q, 't2', f)), w = num(S(q, 'wspd', f)), d = num(S(q, 'wdir', f)), sd = num(S(q, 'snowd', f)), ahead = num(S(q, 'snow', last)) - num(S(q, 'snow', f));
      const vals = skiReady === true ? [fmt.temp(t), `${SF.dir16(d)} ${fmt.mph(w)}`, `feels like ${fmt.temp(SF.windChill(t, w))}`, Number.isFinite(sd) ? `${fmt.inch(sd)} on the ground` : '', ahead >= 0.1 ? `${fmt.inch(ahead)} more by ${SF.tShort(D, hrs[last])}` : ''].filter(Boolean).join(' · ') : 'loading…';
      return `<div class="part"><div class="part-h"><b>${SF.esc(p.label)}</b><span>run tops ${fmt.num(p.top_ft[0])}–${fmt.ft(p.top_ft[1])}</span></div><div class="part-v">${SF.esc(vals)}</div></div>`;
    }).join('') + `<p class="ski-key">Looking for one run? <button class="lk" type="button" id="skiq">Search it by name</button> for its own forecast, halfway down the run.</p>`;
    $('skiq').onclick = () => { const q = $('q'); q.value = ''; q.placeholder = 'ski run, e.g. Gayway'; q.scrollIntoView({ block: 'center' }); q.focus({ preventScroll: true }); };
  }

  // places table
  const PL = ['plaza', 'espanola', 'losalamos', 'pecos', 'vallegrande', 'skibase', 'snotel922', 'tesuque', 'deception', 'lake', 'baldy', 'truchas'];
  // your places: the spots saved on this device (the engine's store: localStorage, at most 8), at the top of Places with
  // the same columns. A named place reads its own series; any other spot gets the live client's forecast once, cached
  // here (the same height-adjusted forecast its card shows), and its row fills in when that arrives
  const YOURS = new Map();
  let YEDIT = false;
  function yoursPoint(sv) {
    const pl = sv.slug ? D.places.find(q => q.slug === sv.slug) : null, id = sv.point || (pl && pl.point);
    if (id && D.byId[id] && !String(id).startsWith('_')) return D.byId[id];
    const k = SF.selKey(sv);
    if (!YOURS.has(k)) {
      YOURS.set(k, null);
      D.live.forecastAt(sv.lat, sv.lon, { fields: ['t2', 'wspd', 'gust', 'wdir', 'snow'] }).then(fc => {
        if (!fc || !fc.inside) return;
        const f = fc.series;
        YOURS.set(k, { name: sv.name, lat: sv.lat, lon: sv.lon, elev_ft: fc.real_ground_ft, series: { t: f.t, wspd: f.wspd, gust: f.gust, wdir: f.wdir, snow_acc: f.snow_acc } });
        lastSel = undefined; A.render();
      }).catch(() => {});
    }
    return YOURS.get(k);
  }
  function renderPlaces(st) {
    const h = hrs[st.frame], h24 = Math.min(48, h + 24), gust = HAS('gust'), ncol = 4 + (gust ? 2 : 1);
    // on phones each column heading takes two short lines, so the place names get the width
    const hs = SF.tShort(D, h), sp = hs.indexOf(' '), hT = sp > 0 ? `${SF.esc(hs.slice(0, sp))}<span class="hb"> ${SF.esc(hs.slice(sp + 1))}</span>` : SF.esc(hs);
    const head = `<thead><tr><th>Place</th><th class="hide-s">Elev</th><th>${hT}</th><th>Next<span class="hb"> 24${TS}h</span></th><th>Snow<span class="hb"> 48${TS}h</span></th>${gust ? `<th class="hide-s">${D.m.sample ? 'Gust' : 'Max wind'}</th>` : ''}</tr></thead>`;
    const cells = p => {
      if (!p) return `<td class="hide-s"></td><td colspan="${ncol - 2}" class="na">…</td>`;
      const s = p.series, smm = summary(p, h, h24), sall = summary(p, 0, 48);
      return `<td class="hide-s">${fmt.num(p.elev_ft)}</td><td>${SF.tdeg(s.t[h])}</td><td>${SF.tdeg(smm.tmin)} to ${SF.tdeg(smm.tmax)}</td><td>${fmt.inch(sall.snow)}</td>${gust ? `<td class="hide-s">${opt(sall.gust) ? Math.round(sall.gust) : '<span class="na">–</span>'}</td>` : ''}`;
    };
    const nameOf = sv => shortName(sv.name || `${fmt.lat(sv.lat)}, ${fmt.lon(sv.lon)}`), here = sv => st.sel && SF.selKey(st.sel) === SF.selKey(sv);
    // rows look like the others; "edit" swaps each row's numbers for a remove link, "done" swaps them back
    if (!st.saved.length) YEDIT = false;
    const yours = st.saved.length
      ? st.saved.map((sv, i) => `<tr class="${here(sv) ? 'sel' : ''}"><td><button class="lk" type="button" data-y="${i}">${SF.esc(nameOf(sv))}</button></td>` +
        (YEDIT ? `<td colspan="${ncol - 1}" class="yrm"><button class="lk" type="button" data-rm="${i}" aria-label="Remove ${SF.esc(nameOf(sv))} from your places">remove</button></td>` : cells(yoursPoint(sv))) + '</tr>').join('')
      : `<tr><td colspan="${ncol}" class="yhint">Tap “save” on any spot to keep it here, on this device.</td></tr>`;
    const edit = st.saved.length ? `<button class="lk yed" type="button" id="yedit">${YEDIT ? 'done' : 'edit'}</button>` : '';
    const body = PL.filter(id => D.byId[id]).map(id => {
      const p = D.byId[id], on = st.sel && st.sel.point === id;
      return `<tr class="${on ? 'sel' : ''}"><td><button class="lk" type="button" data-p="${id}">${SF.esc(p.name.replace(' (Valles Caldera)', '').replace(' (Aspen Vista)', ''))}</button></td>${cells(p)}</tr>`;
    }).join('');
    $('places').innerHTML = head + `<tbody><tr class="grp"><th colspan="${ncol}">Your places${edit}</th></tr>${yours}</tbody><tbody><tr class="grp"><th colspan="${ncol}">Around Santa Fe</th></tr>${body}</tbody>`;
    const top = () => window.scrollTo({ top: 0, behavior: 'smooth' });
    $('places').querySelectorAll('[data-p]').forEach(b => b.onclick = () => { const p = D.byId[b.dataset.p], pl = D.places.find(q => q.point === p.id); A.select(pl ? SF.bySlug(D, pl.slug) : { name: p.name, lat: p.lat, lon: p.lon, point: p.id }); top(); });
    $('places').querySelectorAll('[data-y]').forEach(b => b.onclick = () => { openSaved(st.saved[+b.dataset.y]); top(); });
    $('places').querySelectorAll('[data-rm]').forEach(b => b.onclick = () => { st.saved.splice(+b.dataset.rm, 1); SF.store.put(st.saved); A.render(); });
    if ($('yedit')) $('yedit').onclick = () => { YEDIT = !YEDIT; renderPlaces(st); };
  }
  function renderChart(st) {
    if ($('chart-s').hidden) return; // hidden: the card's graph shows the same hours
    if (!st.sel || !SF.inGrid(D, st.sel.lat, st.sel.lon)) { $('chart-h').textContent = '48 hours'; $('chart').innerHTML = '<p class="lede">Pick a place inside the grid.</p>'; return; }
    const nm = st.sel.name || `${fmt.lat(st.sel.lat)}, ${fmt.lon(st.sel.lon)}`;
    $('chart-h').textContent = `48 hours at ${nm}`;
    chart($('chart'), D, SF.series(D, st.sel), hrs[st.frame], { label: `48 hour forecast at ${nm}`, modelName: 'this model', wLabel: D.m.sample ? undefined : HAS('gust') ? 'Wind and max wind in the past hour, mph' : 'Wind, mph' });
  }
  // About, at the bottom: what this is, the two grids, how temperatures meet the real ground (for the spot shown), credits
  function renderAbout(st, ro) {
    const c0 = SF.clock(D, 0), lapse = SF.unit() === 'C' ? '6.5 °C per km' : '3.6 °F per 1,000 ft';
    let spotTxt = '';
    if (ro && ro.inside) {
      const nm = SF.esc(ro.sel.name || 'this spot');
      spotTxt = Math.abs(ro.real - ro.model) >= 50
        ? ` At ${nm} the model’s ground is ${fmt.ft(ro.model)} and the real ground ${fmt.ft(ro.real)}, so its temperatures are adjusted by ${fmt.signed(SF.dconv(ro.adjust), 1, SF.tu())}.`
        : ` At ${nm} the model’s ground, ${fmt.ft(ro.model)}, is close to the real ground.`;
    }
    $('about').innerHTML = `<p>A research forecast, not an official one: for watches and warnings, see <a href="https://www.weather.gov/abq/">weather.gov/abq</a>.
      It is run with WOOF-ArWen, the GPU version of the WRF weather model in <a href="https://github.com/recastsystems/woof">WOOF</a> by <a href="https://www.recastsystems.com">Recast Systems</a>, started from NOAA’s HRRR. This run started ${c0.h12}${TS}${c0.am ? 'am' : 'pm'} ${SF.esc(c0.tz)} ${SF.esc(c0.dShort)} ${c0.date} ${SF.esc(c0.month.slice(0, 3))} and goes ${hrs[hrs.length - 1]} hours ahead, hour by hour.</p>
      <p>Two grids: 1${TS}km over the whole map, and 333${TS}m in the dashed box around Santa Fe and the southern Sangre de Cristo. Spots inside the box are read from the 333${TS}m grid. On the map each square is one model cell, over the terrain lit from the north-west.</p>
      <p>The model’s ground is smoother than the real ground, so temperatures are moved to each spot’s real height at ${lapse}.${spotTxt}</p>
      <p>Not scored yet: a running score against airport, SNOTEL and citizen weather stations is planned.</p>
      <p>With thanks to Recast Systems, who make <a href="https://github.com/recastsystems/woof">WOOF</a>.</p>
      <p>Roads and street addresses: US Census TIGER/Line. Shops and buildings in search: OpenStreetMap contributors (ODbL), via Photon. Ski runs: OpenStreetMap contributors (ODbL). Weather icons: Meteocons (MIT licence). Chile: Noto Emoji (Apache 2.0), coloured green. ${(D.m.fields.sky && D.m.fields.sky.source === 'hrrr') || ctx.hasSkyX() ? 'Cloud cover for the icons: HRRR, until this model’s own is in the run. ' : ''}Forecast data served from Source Cooperative.</p>`;
  }
  // ---------------------------------------------------------------- dot chart: this model (filled) and HRRR (open) per place,
  // joined by a line coloured by the sign of the difference (blue: this model lower, orange: higher), difference at the right
  function dumbbell(rows, o) {
    const W = Math.max(300, Math.min(760, o.w)), nameW = W < 480 ? 128 : 176, padR = W < 480 ? 84 : 110, rowH = 36, top = 70, H = top + rows.length * rowH;
    const vals = rows.flatMap(r => [r.a, r.b]).filter(Number.isFinite);
    if (!vals.length) return '';
    let lo = Math.min(...vals), hi = Math.max(...vals);
    const step = o.snow ? (hi - lo > 10 ? 5 : hi - lo > 4 ? 2 : hi - lo > 1 ? 0.5 : 0.25) : (hi - lo > 30 ? 10 : 5);
    lo = Math.floor(lo / step) * step; hi = Math.ceil(hi / step) * step; if (hi - lo < step) hi = lo + step;
    const x = v => nameW + (v - lo) / (hi - lo) * (W - nameW - padR), f1 = v => v.toFixed(1);
    const tick = v => o.snow ? String(+v.toFixed(2)) : SF.neg(Math.round(v)) + '°';
    let g = `<svg class="db" viewBox="0 0 ${W} ${H}" role="img" aria-label="${SF.esc(o.title)}">`;
    g += `<text class="db-t" x="0" y="14">${SF.esc(o.title)}</text>`;
    g += `<g transform="translate(0,34)"><circle class="db-a" cx="5" cy="0" r="5"/><text class="db-l" x="15" y="4">this model</text><circle class="db-b" cx="112" cy="0" r="5"/><text class="db-l" x="122" y="4">HRRR</text></g>`;
    for (let v = lo; v <= hi + 1e-9; v += step) g += `<line class="db-g" x1="${f1(x(v))}" x2="${f1(x(v))}" y1="${top - 10}" y2="${H}"/><text class="db-k" x="${f1(x(v))}" y="${top - 16}" text-anchor="middle">${tick(v)}</text>`;
    rows.forEach((r, i) => {
      const y = top + i * rowH + rowH / 2;
      g += `<text class="db-n" x="0" y="${y + 4}">${SF.esc(r.name)}</text>`;
      if (Number.isFinite(r.a) && Number.isFinite(r.b)) {
        const d = r.a - r.b, same = Math.abs(d) < (o.snow ? 0.05 : 0.5), cls = same ? 'eq' : d < 0 ? 'lo' : 'hi';
        const txt = same ? 'same' : o.snow ? `${Math.abs(d).toFixed(1)} in ${d < 0 ? 'less' : 'more'}` : `${Math.round(Math.abs(d))}° ${d < 0 ? 'colder' : 'warmer'}`;
        g += `<line class="db-s ${cls}" x1="${f1(x(r.a))}" x2="${f1(x(r.b))}" y1="${y}" y2="${y}"/><text class="db-d ${cls}" x="${W}" y="${y + 4}" text-anchor="end">${txt}</text>`;
      }
      if (Number.isFinite(r.b)) g += `<circle class="db-b" cx="${f1(x(r.b))}" cy="${y}" r="6"/>`;
      if (Number.isFinite(r.a)) g += `<circle class="db-a" cx="${f1(x(r.a))}" cy="${y}" r="6"/>`;
    });
    return g + '</svg>';
  }
  // ---------------------------------------------------------------- static sections (again when the unit changes)
  function renderStatic() {
    const HL = hrs[hrs.length - 1];
    const cmp = ['plaza', 'skibase', 'deception', 'baldy', 'truchas', 'vallegrande'];
    if (!HAS('dt2') && !HAS('dsnow')) {
      $('hrrr-lede').textContent = `No HRRR comparison in this run. ${(D.m.not_available && D.m.not_available.dt2) || ''}`;
      $('hrrr-plot').innerHTML = ''; $('hrrr-more').innerHTML = '';
      $('fields2').closest('.fl2').hidden = true;
    } else {
      const rows = cmp.filter(id => D.byId[id]).map(id => { const p = D.byId[id], s = summary(p); return { name: p.name.replace(' (Valles Caldera)', ''), lo: s.tmin, hlo: s.hrrrTmin, sn: s.snow, hsn: s.hrrrSnow }; });
      const c0 = SF.clock(D, 0), W = $('hrrr-plot').clientWidth || 360;
      $('hrrr-lede').textContent = `The ${c0.h12} ${c0.am ? 'am' : 'pm'} run of each model, at the same places, both moved to each place’s real ground. Model against model, not against observations: which one is right will show in the scores.`;
      const snowy = rows.some(r => r.sn >= 0.05 || r.hsn >= 0.05);
      $('hrrr-plot').innerHTML = dumbbell(rows.map(r => ({ name: r.name, a: SF.tconv(r.lo), b: SF.tconv(r.hlo) })), { title: `Coldest in the ${HL} hours, ${SF.tu()}`, w: W }) +
        (snowy ? dumbbell(rows.map(r => ({ name: r.name, a: r.sn, b: r.hsn })), { title: `New snow in the ${HL} hours, inches`, w: W, snow: true })
          : `<p class="cmp-none">No new snow in either model in the ${HL} hours.</p>`);
      $('hrrr-more').innerHTML = HAS('dt2') ? '<button class="lk" type="button" id="dt2go">See the temperature difference on the map</button>' : '';
      if (HAS('dt2')) $('dt2go').onclick = () => { A.setField('dt2'); $('map').scrollIntoView({ behavior: 'smooth', block: 'center' }); };
    }
    renderScores();
  }

  // Scores: how close each morning's run came to what weather stations measured (data/scores.json, built by
  // scripts/build_scores.py from AGY's season scores), with HRRR, the 3 km model this one starts from, as the yardstick
  // (chosen 9 Dec; the rest of the HRRR comparison stays hidden behind SHOW_HRRR). Read once, after the first paint.
  let SCORES = null, scoresAsked = false, scoreSeason = 0, scoreSel = null, scoreRedraw = null, scoreResize = false, scoresJumped = false;
  function renderScores() {
    if (!SCORES) {
      if (!scoresAsked) {
        scoresAsked = true;
        fetch('data/scores.json').then(r => (r.ok ? r.json() : null)).then(j => { if (j && Array.isArray(j.seasons) && j.seasons.length) { SCORES = j; renderScores(); } }).catch(() => {});
      }
      return;
    }
    const S = SCORES.seasons[Math.min(scoreSeason, SCORES.seasons.length - 1)];
    const at = iso => new Date(String(iso).replace(/T(\d\d)Z$/, 'T$1:00:00Z'));
    const day = iso => at(iso).toLocaleDateString('en-US', { timeZone: 'America/Denver', month: 'short', day: 'numeric' });
    $('accuracy').hidden = false;
    if (location.hash === '#accuracy' && !scoresJumped) { scoresJumped = true; requestAnimationFrame(() => $('accuracy').scrollIntoView()); } // arrived by the top link before this was drawn
    const tabs = $('sc-tabs');
    tabs.hidden = SCORES.seasons.length < 2;
    tabs.innerHTML = tabs.hidden ? '' : SCORES.seasons.map((x, k) => `<button type="button" data-k="${k}" aria-pressed="${k === scoreSeason}">${SF.esc(day(x.first_run))} – ${SF.esc(day(x.last_run))}</button>`).join('');
    tabs.querySelectorAll('[data-k]').forEach(b => b.onclick = () => { scoreSeason = +b.dataset.k; renderScores(); });
    $('scores-lede').textContent = `Mean absolute error (MAE) against weather stations around Santa Fe, ${day(S.first_run)} – ${day(S.last_run)}. Each square: this model’s MAE relative to HRRR, the 3${TS}km model it starts from.`;
    // the scorecard (after WeatherBench's): a row per measure and network, a column per lead time and one for all of
    // them; each square is this model's MAE against HRRR's, in per cent. Confidence (p_ahead, build_scores.py): the
    // share of 1,000 block-bootstrap resamples in which this model's MAE comes out lower. Solid: the 95% interval of
    // the difference leaves out zero and the gap is big enough to notice (the verdict); pale: the 80% interval does
    // (p_ahead 0.9 or more either way), big enough to notice; grey: no significant difference. As ECMWF's scorecards
    // split significant from same-sign-only. The size is in the number, so the colour carries only which and how sure.
    const shown = S.measures.filter(m => m.verdict !== 'too few days'), groups = [];
    for (const m of shown) { const g = m.kind === 'temp' ? 'Temperature' : m.kind === 'wind' ? 'Wind' : 'Snow and rain'; if (!groups.length || groups[groups.length - 1][0] !== g) groups.push([g, []]); groups[groups.length - 1][1].push(m); }
    const cols = S.leads_h.map(h => ({ k: String(h), h: `${h}${TS}h` })).concat([{ k: 'all', h: 'Overall' }]);
    const pct = c => Math.round(c.delta / c.hrrr * 100), sgn = v => (v > 0 ? '+' : v < 0 ? MINUS : '') + Math.abs(v);
    const big = (m, c) => Math.abs(c.delta) >= ((SCORES.min_diff || {})[m.kind] || 0), pa = c => (c.p_ahead == null ? 0.5 : c.p_ahead);
    const probably = (m, c) => c.verdict === 'same' && big(m, c) && Math.max(pa(c), 1 - pa(c)) >= 0.9;
    const tone = (m, c) => (c.verdict === 'this model' ? 'b' : c.verdict === 'HRRR' ? 'r' : probably(m, c) ? (pa(c) >= 0.5 ? 'lb' : 'lr') : 'n');
    const CELLS = [];
    const sq = (m, c, col) => {
      if (!c) return '<td aria-hidden="true"></td>';
      const k = CELLS.push({ m, c, col }) - 1;
      return `<td><button type="button" class="sc-c t-${tone(m, c)}" data-c="${k}" aria-pressed="false" aria-label="${SF.esc(`${m.what}, ${m.row}, ${col.k === 'all' ? 'overall' : `${col.h} ahead`}: MAE ${sgn(pct(c))}% against HRRR`)}">${sgn(pct(c))}%</button></td>`;
    };
    $('scores').innerHTML = '<colgroup><col class="sc-lc"><col><col><col><col class="sc-gap"><col></colgroup>' +
      `<thead><tr><th></th>${cols.map((c, n) => (n === cols.length - 1 ? '<th class="sc-gap"></th>' : '') + `<th>${c.h}</th>`).join('')}</tr></thead>` +
      groups.map(([g, ms]) => `<tbody><tr class="sc-g"><th colspan="${cols.length + 2}">${g}</th></tr>` + ms.map(m => `<tr><th class="sc-l" scope="row" title="${SF.esc(m.where)}">${SF.esc(m.row || m.label)}</th>` +
        S.leads_h.map(h => sq(m, (m.leads || {})[String(h)], cols.find(x => x.k === String(h)))).join('') + '<td class="sc-gap"></td>' + sq(m, m, cols[cols.length - 1]) + '</tr>').join('') + '</tbody>').join('');
    const read = $('sc-read'), unit = m => (m.kind === 'temp' ? SF.tu() : m.units), num = (m, v) => (m.kind === 'temp' ? SF.dconv(v) : v).toFixed(m.units === 'in' ? 2 : 1);
    const cellAt = (key, ck) => { const k = CELLS.findIndex(x => x.m.key === key && x.col.k === ck); return k >= 0 ? k : CELLS.findIndex(x => x.m.key === key && x.col.k === 'all'); };

    // the chart's choices: the measure (tabs) and, for temperature and wind, the stations; a tapped square sets them
    // too, and its hours ahead (the tabs go back to all hours)
    const KINDS = [['temp', 'Temperature'], ['wind', 'Wind'], ['depth', 'Snow'], ['precip', 'Rain']].filter(([k]) => shown.some(m => m.kind === k));
    const syncCtl = m => {
      const nets = shown.filter(x => x.kind === m.kind);
      $('sc-ctl').innerHTML = `<div class="sc-mt" role="group" aria-label="Measure">${KINDS.map(([k, t]) => `<button type="button" data-k="${k}" aria-pressed="${k === m.kind}">${t}</button>`).join('')}</div>` +
        (nets.length > 1 ? `<div class="sc-st" role="group" aria-label="Stations">${nets.map((x, j) => `${j ? '<i aria-hidden="true">·</i>' : ''}<button type="button" data-n="${x.key}" aria-pressed="${x === m}">${SF.esc(x.row)}</button>`).join('')}</div>` : '');
      $('sc-ctl').querySelectorAll('[data-k]').forEach(b => { b.onclick = () => {
        if (b.dataset.k === m.kind) return;
        const to = shown.filter(x => x.kind === b.dataset.k), t = to.find(x => x.row === m.row) || to[0];
        say(cellAt(t.key, 'all'));
      }; });
      $('sc-ctl').querySelectorAll('[data-n]').forEach(b => { b.onclick = () => say(cellAt(b.dataset.n, 'all')); });
    };

    // what the chosen square says: the two MAEs, then the difference and its confidence with the daily tally, then
    // the stations (the lead is the chosen square's column)
    const say = k => {
      $('scores').querySelectorAll('.sc-c').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.c === String(k))));
      const { m, c, col } = CELLS[k], u = unit(m), lower = pa(c) >= 0.5;
      scoreSel = { key: m.key, col: col.k };
      syncCtl(m);
      const dd = m.daily && (m.daily[col.k] || m.daily.all), wins = dd ? dd.n.reduce((a, n, i) => (n >= (m.kind === 'precip' ? MIN_N : 1) ? [a[0] + (dd.w[i] < dd.h[i]), a[1] + (dd.w[i] > dd.h[i]), a[2] + 1] : a), [0, 0, 0]) : null; // rain: the chart's days (10 or more gauges)
      const ci = c.verdict === 'this model' || c.verdict === 'HRRR' ? '95% CI' : probably(m, c) ? '80% CI' : '';
      const tally = !wins ? '' : ` ${ci && !lower ? 'Higher' : 'Lower'} on ${wins[ci && !lower ? 1 : 0]} of ${wins[2]} days.`;
      const verdict = ci ? `${Math.abs(pct(c))}% ${lower ? 'lower' : 'higher'} (${ci}).${tally}` : `Not significant.${tally}`;
      read.innerHTML = `<b>MAE: this model ${num(m, c.woof)}${TS}${u}, HRRR ${num(m, c.hrrr)}${TS}${u}</b>` +
        `<span>${verdict}</span>` +
        `<small>${SF.esc(m.where)}</small>`;
      scoreChart(m, col);
    };
    $('scores').querySelectorAll('.sc-c').forEach(b => { b.onclick = () => say(+b.dataset.c); });

    // the chosen measure, day by day: each model's MAE over the 7 runs up to each day (pooled, as the 30-day numbers
    // are; scores.json "daily"), the gap shaded by which is lower; rain, which fell on a few days only, a wet day at a
    // time. A week is too few checks for a verdict: this shows how the gap moved; the square gives it. The y-axis fits
    // the data (a zero baseline squashed the two lines together), and the values show in the legend only while the
    // chart is touched or pointed at.
    const K = 7, MIN_N = 10, STEPS = [0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10, 20];
    function scoreChart(m, col) {
      const box = $('sc-ts'), d = m.daily && (m.daily[col.k] || m.daily.all);
      if (!d) { box.innerHTML = ''; return; }
      const u = unit(m), cv = v => (m.kind === 'temp' ? SF.dconv(v) : v), dp = m.units === 'in' ? 2 : 1, storm = m.kind === 'precip';
      const P = [];
      S.days.forEach((iso, i) => {
        if (storm) { if (d.n[i] >= MIN_N) P.push({ i, n: d.n[i], w: d.w[i], h: d.h[i] }); return; }
        if (i < K - 1) return;
        let n = 0, w = 0, h = 0;
        for (let j = i - K + 1; j <= i; j++) if (d.n[j]) { n += d.n[j]; w += d.w[j] * d.n[j]; h += d.h[j] * d.n[j]; }
        P.push(n >= MIN_N ? { i, n, w: w / n, h: h / n } : { i, n, gap: true });
      });
      const ok = P.filter(q => !q.gap);
      if (ok.length < 2) { box.innerHTML = ''; return; }
      // y: the data's range plus 15% each side; ticks at the finest round step that gives at most four inside it
      const vs = ok.flatMap(q => [cv(q.w), cv(q.h)]), lo = Math.min(...vs), hi = Math.max(...vs), pad = Math.max((hi - lo) * 0.15, hi * 0.05);
      const y0 = Math.max(0, lo - pad), y1 = hi + pad;
      let ticks = [lo, hi], step = 1;
      for (const s of STEPS) { const t = []; for (let v = Math.ceil(y0 / s - 1e-9) * s; v <= y1 + 1e-9; v += s) t.push(v); if (t.length < 2) break; ticks = t; step = s; if (t.length <= 4) break; }
      const sd = step < 0.1 ? 2 : step < 1 ? 1 : 0;
      const W = Math.round(Math.max(280, Math.min(760, box.clientWidth || 340))), H = W > 520 ? 170 : 146, L = 8 + 6.7 * Math.max(...ticks.map(v => v.toFixed(sd).length)), R = 6, T = 6, B = 22, pw = W - L - R, ph = H - T - B;
      const X = k => L + (storm ? (k + 0.5) / P.length : k / (P.length - 1)) * pw, Yv = v => T + ph - (v - y0) / (y1 - y0) * ph, Y = v => Yv(cv(v)), f1 = v => v.toFixed(1);
      let g = '';
      ticks.forEach(v => { const y = Yv(v); g += `<line class="ts-g" x1="${f1(L)}" x2="${f1(L + pw)}" y1="${f1(y)}" y2="${f1(y)}"/><text x="${f1(L - 8)}" y="${f1(y + 4)}" text-anchor="end">${v.toFixed(sd)}</text>`; });
      const dl = k => day(S.days[P[k].i]);
      if (storm) {
        P.forEach((q, k) => { const x = f1(X(k)); g += `<circle class="ts-dh" cx="${x}" cy="${f1(Y(q.h))}" r="4"/><circle class="ts-dw" cx="${x}" cy="${f1(Y(q.w))}" r="4"/>`; });
      } else {
        // the gap between the lines, a quadrilateral per day, split where the lines cross
        for (let k = 0; k + 1 < P.length; k++) {
          const a = P[k], b = P[k + 1];
          if (a.gap || b.gap) continue;
          const da = a.h - a.w, db = b.h - b.w, xa = X(k), xb = X(k + 1);
          const poly = (pts, cls) => { g += `<polygon class="${cls}" points="${pts.map(([x, y]) => `${f1(x)},${f1(y)}`).join(' ')}"/>`; };
          if (da * db >= 0) { if (da || db) poly([[xa, Y(a.w)], [xb, Y(b.w)], [xb, Y(b.h)], [xa, Y(a.h)]], da + db > 0 ? 'ts-b' : 'ts-r'); }
          else {
            const t = da / (da - db), xc = xa + t * (xb - xa), yc = Y(a.w + t * (b.w - a.w));
            poly([[xa, Y(a.w)], [xc, yc], [xa, Y(a.h)]], da > 0 ? 'ts-b' : 'ts-r');
            poly([[xc, yc], [xb, Y(b.w)], [xb, Y(b.h)]], db > 0 ? 'ts-b' : 'ts-r');
          }
        }
        const line = key => { let path = '', pen = false; P.forEach((q, k) => { if (q.gap) { pen = false; return; } path += `${pen ? 'L' : 'M'}${f1(X(k))},${f1(Y(q[key]))}`; pen = true; }); return path; };
        g += `<path class="ts-h" d="${line('h')}"/><path class="ts-w" d="${line('w')}"/>`;
      }
      g += `<text class="ts-xe" x="${f1(storm ? X(0) : L)}" y="${H - 5}" text-anchor="${storm ? 'middle' : 'start'}">${dl(0)}</text><text class="ts-xe" x="${f1(storm ? X(P.length - 1) : L + pw)}" y="${H - 5}" text-anchor="${storm ? 'middle' : 'end'}">${dl(P.length - 1)}</text>`;
      g += `<g id="ts-sel" style="pointer-events:none;display:none"><line class="ts-x" y1="${T}" y2="${T + ph}"/><circle class="ts-dh" r="4.5"/><circle class="ts-dw" r="4.5"/><text class="ts-v" y="${H - 5}" text-anchor="middle"></text></g>`;
      g += `<rect x="${f1(L - 4)}" y="0" width="${f1(pw + 8)}" height="${H}" fill="transparent"/>`;
      const sw = c => `<i class="${storm ? 'kd ' : ''}${c}"></i>`;
      box.innerHTML = `<p class="ts-hd">${storm ? 'MAE on each wet day' : `${K}-day rolling MAE`}, ${SF.esc(u)}</p>` +
        `<div class="sc-k ts-k" aria-hidden="true"><span>${sw('kw')}<b>this model</b><em></em></span><span>${sw('kh')}<b>HRRR</b><em></em></span></div>` +
        `<svg viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" role="img" aria-label="${SF.esc(`${m.what}, ${m.row}: MAE of this model and HRRR, ${storm ? 'each wet day' : `${K}-day rolling`}, ${dl(0)} to ${dl(P.length - 1)}`)}">${g}</svg>`;
      const svg = box.querySelector('svg'), sel = box.querySelector('#ts-sel'), [ln, dh, dw, tv] = sel.children, em = box.querySelectorAll('.ts-k em'), xe = box.querySelectorAll('.ts-xe');
      const show = k => {
        const q = P[k], x = X(k);
        if (q.gap) return;
        sel.style.display = '';
        ln.setAttribute('x1', f1(x)); ln.setAttribute('x2', f1(x));
        dh.setAttribute('cx', f1(x)); dh.setAttribute('cy', f1(Y(q.h))); dw.setAttribute('cx', f1(x)); dw.setAttribute('cy', f1(Y(q.w)));
        em[0].textContent = `${cv(q.w).toFixed(dp)}${TS}${u}`; em[1].textContent = `${cv(q.h).toFixed(dp)}${TS}${u}`;
        tv.textContent = dl(k); xe.forEach(e => { e.style.display = 'none'; });
        const tw = tv.getComputedTextLength ? tv.getComputedTextLength() : 40;
        tv.setAttribute('x', f1(Math.max(L + tw / 2, Math.min(L + pw - tw / 2, x))));
      };
      const hide = () => { sel.style.display = 'none'; em.forEach(e => { e.textContent = ''; }); xe.forEach(e => { e.style.display = ''; }); };
      const pick = e => {
        const r = svg.getBoundingClientRect(), x = (e.clientX - r.left) * W / r.width;
        let best = -1, bd = 1e9;
        P.forEach((q, k) => { const dd = Math.abs(X(k) - x); if (!q.gap && dd < bd) { bd = dd; best = k; } });
        if (best >= 0) show(best);
      };
      svg.onpointermove = pick; svg.onpointerdown = pick;
      svg.onpointerleave = e => { if (e.pointerType === 'mouse') hide(); };
    }
    scoreRedraw = () => { const k = CELLS.findIndex(x => x.m.key === scoreSel?.key && x.col.k === scoreSel?.col); if (k >= 0) scoreChart(CELLS[k].m, CELLS[k].col); };
    if (!scoreResize) { scoreResize = true; let tm = 0; addEventListener('resize', () => { clearTimeout(tm); tm = setTimeout(() => scoreRedraw && scoreRedraw(), 150); }); }
    const k0 = scoreSel ? cellAt(scoreSel.key, scoreSel.col) : -1;
    say(k0 >= 0 ? k0 : CELLS.findIndex(x => x.col.k === 'all'));
    // station by station: temperature, with 95% intervals (black: this model; white: HRRR)
    const mx = 6, pos = v => `${(Math.min(v, mx) / mx * 100).toFixed(1)}%`, dot = (k, v, ci) => `<span class="${k}"><i style="left:${pos(ci[0])};width:calc(${pos(ci[1])} - ${pos(ci[0])})"></i><b style="left:${pos(v)}"></b></span>`;
    $('scst-lede').innerHTML = `Temperature MAE at each station.<span class="hide-s"> Black: this model; white: HRRR; lines: 95% CI.</span>`;
    $('scst').innerHTML = `<thead><tr><th>Station</th><th>This model</th><th>HRRR</th><th class="hide-s" style="text-align:left;padding-left:24px">0 – ${SF.unit() === 'C' ? '3.3' : '6'}${TS}${SF.tu()}</th></tr></thead><tbody>` +
      S.stations.map(r => `<tr><td>${SF.esc(r.name)}<small>${fmt.num(r.elev_ft)}${TS}ft · ${SF.esc(r.grid)} grid</small></td><td>${SF.dconv(r.woof).toFixed(1)}</td><td style="color:var(--mid)">${SF.dconv(r.hrrr).toFixed(1)}</td>` +
        `<td class="hide-s" style="padding-left:24px;width:40%"><div class="dots">${dot('h', r.hrrr, r.hrrr_ci)}${dot('w', r.woof, r.woof_ci)}</div></td></tr>`).join('') + '</tbody>';
    const few = S.measures.filter(m => m.verdict === 'too few days'), home = S.measures.find(m => m.key === 'w_home');
    $('sc-notes').innerHTML = [
      `Confidence: block bootstrap over the ${S.runs} run days, 1,000 resamples. 95% CI: one model’s MAE is lower in at least 975 of them; 80% CI: at least 900. Differences under ${SF.unit() === 'C' ? '0.1' : '0.2'}${TS}${SF.tu()}, 0.3${TS}mph, 0.2${TS}in of snow depth or 0.02${TS}in of rain count as no difference.`,
      'This model is scored where this page reads it: the 333 m grid near Santa Fe, the 1 km grid elsewhere.',
      home ? `Home stations often sit low and sheltered, so both models are biased windy there: HRRR by ${home.hrrr_bias.toFixed(1)}${TS}mph, this model by ${home.woof_bias.toFixed(1)}.` : '',
      ...few.map(m => `${SF.esc(m.what)} is not scored yet: only ${m.days} of the ${S.runs} days had any.`),
      `Setup scored: ${SF.esc(S.physics)}, as live.`,
    ].filter(Boolean).map(t => `<span>${t}</span>`).join(' ');
  }

  let lastSel = null, lastFrame = null, lastSaved = null;
  function renderBelow(st, ro) {
    renderTrailsSection(st);
    const sk = st.saved.map(SF.selKey).join('|');
    if (lastFrame !== st.frame || lastSel !== st.sel || lastSaved !== sk) { renderPlaces(st); renderChart(st); lastFrame = st.frame; lastSel = st.sel; lastSaved = sk; }
    watchSki();
    renderSki(st);
    renderAbout(st, ro);
  }

  // ---------------------------------------------------------------- share, agent brief & report a problem
  // ---------------------------------------------------------------- share: a link to the spot shown, with its hour and map
  // when they are not the defaults. ?p=<place> or ?at=<lat>,<lon>&n=<name>, then &t=<hour, UTC>&f=<map>; your own location
  // goes to about 100 m and without its name. The phone's share sheet where there is one, else the link is copied.
  const MINE = 'Your location';
  const cleanName = n => (n || '').replace(/[\u0000-\u001f<>]/g, '').trim().slice(0, 60) || null;
  function shareLink(s) {
    const q = new URLSearchParams();
    if (s.slug) q.set('p', s.slug);
    else {
      const own = s.name === MINE, dp = own ? 3 : 4;
      q.set('at', `${s.lat.toFixed(dp)},${s.lon.toFixed(dp)}`);
      if (s.name && !own && !/^(Near |[\d.]+ mi )/.test(s.name)) q.set('n', cleanName(s.name)); // the page makes these labels itself
    }
    if (A.st.frame !== D.m.default_frame) q.set('t', new Date(INIT + hrs[A.st.frame] * 3600e3).toISOString().slice(0, 13) + 'Z');
    if (A.st.field !== 't2') q.set('f', A.st.field);
    return location.origin + location.pathname.replace(/(index|plain)\.html$/, '') + '?' + q.toString().replace(/%2C/g, ',');
  }
  async function shareSpot(s, text) {
    const url = shareLink(s), title = `${s.name && s.name !== MINE ? s.name + ' · ' : ''}Santa Fe 333 m forecast`, b = $('share');
    if (navigator.share) {
      try { await navigator.share({ title, text, url }); return; } catch (e) { if (e && e.name === 'AbortError') return; }
    }
    let ok = false;
    try { await navigator.clipboard.writeText(url); ok = true; } catch (e) {}
    if (!ok) { window.prompt('Copy this link', url); return; }
    if (b) { b.textContent = 'link copied'; setTimeout(() => { if (b.isConnected) b.textContent = 'share'; }, 2000); }
  }
  // ---------------------------------------------------------------- instructions for an AI agent: a short brief to paste into
  // an assistant (ChatGPT, Claude, ...): how to ask /api/forecast, the guide, and a ready query for the spot on screen
  const SITE_URL = 'https://santa-fe-woof.pages.dev';
  function agentBrief() {
    const s = A.st.sel, q = s ? new URLSearchParams(shareLink(s).split('?')[1] || '') : null;
    if (q) { q.delete('f'); if (q.has('p')) { q.set('place', q.get('p')); q.delete('p'); } }
    const here = s && q ? `${s.name === MINE ? 'my location' : s.name}: ${SITE_URL}/api/forecast?${q.toString().replace(/%2C/g, ',')}` : null;
    return [
      'For weather in and around Santa Fe, New Mexico (Sangre de Cristo, Jemez, Rio Grande valley), use the Santa Fe 333 m forecast.',
      '',
      'Get forecasts as JSON from its API (no key needed):',
      `- a place by name: ${SITE_URL}/api/forecast?q=ski%20santa%20fe`,
      `- any spot: ${SITE_URL}/api/forecast?lat=35.687&lon=-105.938 (decimal degrees, west negative)`,
      `- a trail (trailhead and high point, conditions up top, best hours each day): ${SITE_URL}/api/forecast?trail=winsor-254`,
      '- add &hours=24 to limit the hours, &units=metric for °C, km/h and mm',
      ...(here ? [`- the spot I'm looking at, ${here}`] : []),
      '',
      'Each answer has hourly rows in local Mountain Time starting with the hour nearest to now, a summary, and links.page to show me the spot on the site. If ok is false, read its error sentence; if the answer has "substituted", say it is a nearby place\'s forecast. If "alerts" lists any National Weather Service watches, warnings or advisories, tell me about them first.',
      `Full guide for agents: ${SITE_URL}/llms.txt (names of places and trails: ${SITE_URL}/data/places.json)`,
      '',
      "It is a research forecast (the WOOF-ArWen weather model at 1 km, and 333 m around Santa Fe, from NOAA's HRRR), new about 8:30 am and 8:30 pm MST, not an official one: for watches and warnings use https://www.weather.gov/abq/. Credit it as \"Santa Fe 333 m forecast\" (CC BY 4.0).",
    ].join('\n');
  }
  let toastT = 0;
  function toast(msg) { const t = $('toast'); t.textContent = msg; t.hidden = false; clearTimeout(toastT); toastT = setTimeout(() => { t.hidden = true; }, 2600); }
  async function copyAgent() {
    const text = agentBrief();
    let ok = false;
    try { await navigator.clipboard.writeText(text); ok = true; } catch (e) {}
    if (!ok) { $('agent-t').value = text; $('agent').showModal(); $('agent-t').focus(); $('agent-t').select(); return; }
    toast('Copied: paste it into ChatGPT, Claude or another AI assistant');
  }
  $('agent-x').onclick = () => $('agent').close();
  $('agent').addEventListener('click', e => { if (e.target === $('agent')) $('agent').close(); });

  const REP = ctx.REP;
  if (REP.demo) { REP.on = true; $('rep-f').hidden = false; }
  else fetch('/api/report', { priority: 'low' }).then(r => (r.ok ? r.json() : null)).then(j => { if (j && j.enabled && j.sitekey) { REP.on = true; REP.key = j.sitekey; $('rep-f').hidden = false; if (A) A.render(); } }).catch(() => {});
  function reportContext() {
    const s = A.st.sel;
    return { spot: s ? { name: s.name === MINE ? 'your location (rounded)' : (s.name || null), lat: +s.lat.toFixed(3), lon: +s.lon.toFixed(3), place: s.slug || null } : null,
      hour: `${SF.tShort(D, hrs[A.st.frame])} ${D.m.tz.name}`, map: NAME(A.st.field), zoom: +(A.M.zoom || 1).toFixed(1), forecast_from: D.m.init,
      screen: `${innerWidth}×${innerHeight} at ${devicePixelRatio || 1}x`, browser: navigator.userAgent.slice(0, 200), page: location.href.split('?')[0].slice(0, 200) };
  }
  const repMsg = (t, bad) => { const m = $('rep-m'); m.textContent = t; m.classList.toggle('bad', !!bad); };
  function turnstileWidget() {
    if (REP.demo || !REP.key || REP.wid !== null) { if (REP.wid !== null && window.turnstile) window.turnstile.reset(REP.wid); REP.ts = null; return; }
    const go = () => { REP.wid = window.turnstile.render('#rep-ts', { sitekey: REP.key, size: 'flexible', callback: t => { REP.ts = t; }, 'expired-callback': () => { REP.ts = null; }, 'error-callback': () => { REP.ts = null; } }); };
    if (window.turnstile) return go();
    const sc = document.createElement('script'); sc.src = 'https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit'; sc.async = true; sc.onload = go;
    sc.onerror = () => repMsg('The check that you are a person could not load. Please try again later.', true);
    document.head.appendChild(sc);
  }
  function openReport() {
    REP.ctx = reportContext(); $('rep-ctx').textContent = JSON.stringify(REP.ctx, null, 1); repMsg('');
    $('rep-send').disabled = false; $('rep').showModal(); $('rep-t').focus(); turnstileWidget();
  }
  document.addEventListener('click', e => { if (e.target.closest('[data-rep]')) openReport(); });
  $('rep-x').onclick = () => $('rep').close();
  $('rep').addEventListener('click', e => { if (e.target === $('rep')) $('rep').close(); }); // a click on the backdrop
  $('rep-form').addEventListener('submit', async e => {
    e.preventDefault();
    const text = $('rep-t').value.trim(), contact = $('rep-c').value.trim();
    if (text.length < 5) { repMsg('Please say a little more about what went wrong.', true); $('rep-t').focus(); return; }
    if (REP.demo) { repMsg('Preview only: nothing was sent.'); return; }
    if (!REP.ts) { repMsg('One moment: the check below has not finished.', true); return; }
    $('rep-send').disabled = true; repMsg('Sending…');
    const res = await fetch('/api/report', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text, contact, context: REP.ctx, turnstile: REP.ts }) })
      .then(r => r.json()).catch(() => null);
    if (res && res.ok) {
      repMsg('Thank you, sent.'); $('rep-t').value = '';
      setTimeout(() => { if ($('rep').open) $('rep').close(); }, 1600);
    } else {
      repMsg((res && res.error) || 'Could not send just now. Please try again.', true); $('rep-send').disabled = false;
      REP.ts = null; if (window.turnstile && REP.wid !== null) window.turnstile.reset(REP.wid);
    }
  });

  // ---------------------------------------------------------------- status refresh & /api/run
  // only on the deployed site, where the Pages Function exists; a run that started before this forecast's own start
  // time cannot be a newer one
  const RUN_API = D.live._root === EDGE_DATA_ROOT.replace(/\/$/, '') ? '/api/run' : null;
  async function checkRun() {
    if (!RUN_API) return;
    try {
      const j = await fetch(RUN_API, { cache: 'no-cache' }).then(r => (r.ok ? r.json() : null));
      const r = j && j.ok && j.running, t0 = r ? Date.parse(r.started_utc) : NaN;
      ST.run = t0 > INIT ? { started: t0, eta: t0 + (j.typical_min || 130) * 6e4 } : null;
    } catch (e) {}
  }
  async function check() {
    if (ST.busy) return;
    ST.busy = true; ST.tried = Date.now(); renderStatus();
    checkRun();
    try {
      const r = await fetch(`${D.live._root}/live/latest.json`, { cache: 'no-cache' }), j = r.ok ? await r.json() : null;
      if (!j) throw new Error('no latest.json');
      ST.err = false; ST.checked = Date.now();
      ST.newer = j.init_utc && Date.parse(j.init_utc) > INIT ? j : null;
    } catch (e) { ST.err = true; }
    if (ST.newer) ST.run = null;
    ST.busy = false;
    // the clock moves on: keep the page's "now" on the current hour, and the reader's chosen hour if they picked one
    const nf = nowFrame();
    if (nf !== D.m.default_frame) { const follow = A.st.frame === D.m.default_frame; D.m.default_frame = nf; if (follow) A.setFrame(nf); else A.render(); }
    renderStatus();
  }
  checkRun().then(renderStatus);
  // look again every 10 minutes while the page is in front, every 2 once a run in progress is nearly done
  setInterval(() => {
    const soon = ST.run && Date.now() > ST.run.eta - 15 * 6e4;
    if (document.visibilityState === 'visible' && Date.now() - (ST.tried || ST.checked) >= (soon ? 2 : 10) * 60e3 - 5e3) check(); else renderStatus();
  }, 60e3);
  document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'visible' && Date.now() - ST.checked > 5 * 60e3) check(); });
  setInterval(refreshAlerts, 10 * 60e3);
  document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'visible' && Date.now() - ctx.AL.t > 5 * 60e3) refreshAlerts(); });

  let cw = 0;
  new ResizeObserver(() => { const w = $('chart').clientWidth; if (w !== cw && A.st.sel) { cw = w; renderChart(A.st); } }).observe($('chart'));

  // After terrain hillshade finishes, quietly warm the active field's full 49-hour sprite for instant scrubbing, then other fields
  D.demReady.then(() => {
    const warm = () => {
      if (D.live.pruneLocalCache) D.live.pruneLocalCache();
      extraP.then(() => D.loadRest([A.st.field === 'freeze' ? 't2' : A.st.field, 'sky', ...ctx.ORDER]).then(() => D.live.startPrefetch(['t2', 'wspd', 'wdir'])));
    };
    if (typeof requestIdleCallback === 'function') requestIdleCallback(warm, { timeout: 2500 });
    else setTimeout(warm, 800);
  });

  const api = {
    renderBelow: (st, ro) => extraP.then(() => renderBelow(st, ro)),
    renderStatic,
    copyAgent,
    shareSpot,
    check,
    loadSkiRuns,
    locateClick,
    resetSel: () => { lastSel = null; },
  };
  if (onBelowReady) onBelowReady(api);
  extraP.then(() => {
    renderBelow(A.st, A.st.sel ? SF.readout(D, A.st.frame, A.st.sel) : null);
    renderStatic();
  });
  return api;
}
