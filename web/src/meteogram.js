/* 48 h point chart: temperature, wind/gust, snow. Drawn at real pixel size into an <svg>. */
function meteogram(svg, D, p, hSel, o) {
  const W = svg.clientWidth, H = svg.clientHeight;
  if (!W || !H) return;
  const s = p.series, n = s.t.length - 1, F = o.font || 'inherit', fs = o.fs || 13;
  const L = o.left ?? 44, R = o.right ?? 12, gap = 18;
  const head = fs + 10, avail = H - 3 * head - 2 * gap - 26;
  const hT = avail * 0.42, hW = avail * 0.28, hS = avail * 0.30;
  const y0T = head, y0W = y0T + hT + gap + head, y0S = y0W + hW + gap + head, yAx = y0S + hS + 4;
  const X = h => L + (h / n) * (W - L - R);
  const out = [];
  const txt = (x, y, t, a = 'start', c = o.ink, w = 400, size = fs) =>
    out.push(`<text x="${x}" y="${y}" text-anchor="${a}" fill="${c}" font-family="${F}" font-size="${size}" font-weight="${w}">${SFWX.esc(t)}</text>`);
  const line = (pts, c, w, dash = '') => out.push(`<polyline fill="none" stroke="${c}" stroke-width="${w}" ${dash ? `stroke-dasharray="${dash}"` : ''} stroke-linejoin="round" points="${pts.map(q => q.map(v => v.toFixed(1)).join(',')).join(' ')}"/>`);
  const nice = (lo, hi, step) => [Math.floor(lo / step) * step, Math.ceil(hi / step) * step];
  // day bands and x axis
  for (let h = 0; h <= n; h++) {
    const lab = SFWX.when(D, h, 'hour');
    if (lab === '12a') { out.push(`<line x1="${X(h)}" x2="${X(h)}" y1="${y0T}" y2="${yAx}" stroke="${o.grid}" stroke-width="1"/>`); }
    const every = W < 520 ? 12 : 6;
    if ((h % every) === 0) txt(X(h), yAx + 15, h === 0 || lab === '12a' || lab === '5a' && h === 0 ? `${SFWX.when(D, h, 'day')} ${lab}` : lab, h === 0 ? 'start' : h === n ? 'end' : 'middle', o.muted, 400, fs - 1);
  }
  // temperature panel
  const tv = s.t.concat(s.td, s.hrrr_t);
  let [tlo, thi] = nice(Math.min(...tv), Math.max(...tv), 10);
  const YT = v => y0T + hT - (v - tlo) / (thi - tlo) * hT;
  for (let v = tlo; v <= thi; v += 10) { out.push(`<line x1="${L}" x2="${W - R}" y1="${YT(v)}" y2="${YT(v)}" stroke="${o.grid}" stroke-width="${v === 32 ? 0 : 1}"/>`); txt(L - 6, YT(v) + 4, `${v}°`, 'end', o.muted, 400, fs - 1); }
  if (tlo < 32 && thi > 32) { out.push(`<line x1="${L}" x2="${W - R}" y1="${YT(32)}" y2="${YT(32)}" stroke="${o.freeze || o.muted}" stroke-width="1.2" stroke-dasharray="5 3"/>`); }
  line(s.hrrr_t.map((v, h) => [X(h), YT(v)]), o.ref || o.muted, 1.4, '4 3');
  line(s.td.map((v, h) => [X(h), YT(v)]), o.dew || o.muted, 1.2);
  line(s.t.map((v, h) => [X(h), YT(v)]), o.temp || o.ink, 2.6);
  const iT = s.t.indexOf(Math.min(...s.t));
  txt(0, y0T - 8, `Temperature °F`, 'start', o.ink, 600);
  txt(W - R, y0T - 8, o.legendT || 'dew point thin · HRRR dashed', 'end', o.muted, 400, fs - 1);
  out.push(`<circle cx="${X(iT)}" cy="${YT(s.t[iT])}" r="3" fill="${o.temp || o.ink}"/>`); txt(X(iT), YT(s.t[iT]) + 16, `${Math.round(s.t[iT])}°`, 'middle', o.ink, 600);
  // wind panel
  const wv = s.gust.concat(s.hrrr_gust);
  const [wlo, whi] = nice(0, Math.max(20, ...wv), 20);
  const YW = v => y0W + hW - (v - wlo) / (whi - wlo) * hW;
  for (let v = wlo; v <= whi; v += 20) { out.push(`<line x1="${L}" x2="${W - R}" y1="${YW(v)}" y2="${YW(v)}" stroke="${o.grid}"/>`); txt(L - 6, YW(v) + 4, `${v}`, 'end', o.muted, 400, fs - 1); }
  out.push(`<polygon fill="${o.gustFill || 'none'}" stroke="none" points="${s.gust.map((v, h) => `${X(h)},${YW(v)}`).join(' ')} ${X(n)},${YW(0)} ${X(0)},${YW(0)}"/>`);
  line(s.gust.map((v, h) => [X(h), YW(v)]), o.gust || o.muted, 1.2);
  line(s.wspd.map((v, h) => [X(h), YW(v)]), o.wind || o.ink, 2.2);
  const iG = s.gust.indexOf(Math.max(...s.gust));
  txt(0, y0W - 8, 'Wind and gust, mph', 'start', o.ink, 600);
  txt(Math.min(W - R - 30, X(iG)), YW(s.gust[iG]) - 5, `g${Math.round(s.gust[iG])}`, 'middle', o.ink, 600);
  if (o.barbs) for (let h = 3; h < n; h += W < 520 ? 6 : 3) out.push(barb(X(h), y0W + hW - 10, s.wspd[h] * 0.869, s.wdir[h], o.ink, 13));
  else for (let h = 3; h < n; h += W < 520 ? 6 : 3) { const a = s.wdir[h] + 180; out.push(`<g transform="translate(${X(h)},${y0W + hW - 9}) rotate(${a})"><path d="M0,-6 L0,6 M-3,2 L0,6 L3,2" stroke="${o.muted}" stroke-width="1.3" fill="none"/></g>`); }
  // snow panel: accumulated new snow, WOOF filled, HRRR dashed
  const sv = s.snow_acc.concat(s.hrrr_snow_acc);
  const smax = Math.max(1, ...sv), sstep = smax > 12 ? 6 : smax > 4 ? 2 : 0.5;
  const [slo, shi] = nice(0, smax, sstep);
  const YS = v => y0S + hS - (v - slo) / (shi - slo) * hS;
  for (let v = slo; v <= shi + 1e-6; v += sstep) { out.push(`<line x1="${L}" x2="${W - R}" y1="${YS(v)}" y2="${YS(v)}" stroke="${o.grid}"/>`); txt(L - 6, YS(v) + 4, `${+v.toFixed(1)}`, 'end', o.muted, 400, fs - 1); }
  out.push(`<polygon fill="${o.snow}" ${o.snowPattern ? `style="fill:url(#${o.snowPattern})"` : ''} points="${s.snow_acc.map((v, h) => `${X(h)},${YS(v)}`).join(' ')} ${X(n)},${YS(0)} ${X(0)},${YS(0)}"/>`);
  line(s.snow_acc.map((v, h) => [X(h), YS(v)]), o.snowLine || o.ink, 1.8);
  line(s.hrrr_snow_acc.map((v, h) => [X(h), YS(v)]), o.ref || o.muted, 1.4, '4 3');
  txt(0, y0S - 8, 'New snow since run start, in', 'start', o.ink, 600);
  txt(X(n) - 2, YS(s.snow_acc[n]) - 6, `${SFWX.fmt.in(s.snow_acc[n])}″`, 'end', o.ink, 700);
  // selected time
  if (hSel !== null && hSel !== undefined) out.push(`<line x1="${X(hSel)}" x2="${X(hSel)}" y1="${y0T}" y2="${yAx}" stroke="${o.cursor || o.ink}" stroke-width="1.5"/>`);
  svg.setAttribute('viewBox', `0 0 ${W} ${H}`);
  svg.innerHTML = (o.defs || '') + out.join('');
}
/* standard station-model wind barb: speed in knots, staff points into the wind */
function barb(x, y, kt, dirFrom, ink, len = 26) {
  let k = Math.round(kt / 5) * 5;
  if (k < 3) return `<circle cx="${x}" cy="${y}" r="${len * 0.18}" fill="none" stroke="${ink}" stroke-width="1.2"/>`;
  const parts = [`M0,0 L0,${-len}`];
  let pos = -len, step = len * 0.16, fl = len * 0.42;
  while (k >= 50) { parts.push(`M0,${pos} L${fl},${pos + step * 0.6} L0,${pos + step * 1.2} Z`); pos += step * 1.5; k -= 50; }
  while (k >= 10) { parts.push(`M0,${pos} L${fl},${pos - step * 0.8}`); pos += step; k -= 10; }
  if (k >= 5) { if (pos === -len) pos += step; parts.push(`M0,${pos} L${fl * 0.55},${pos - step * 0.45}`); }
  return `<g transform="translate(${x.toFixed(1)},${y.toFixed(1)}) rotate(${dirFrom})"><path d="${parts.join(' ')}" stroke="${ink}" stroke-width="1.3" fill="${ink}" stroke-linejoin="round"/></g>`;
}
