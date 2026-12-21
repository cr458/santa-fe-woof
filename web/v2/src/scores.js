/* The Accuracy section: how close each morning's run came to weather stations, as MAE against HRRR's (the 30-day
   scorecard and each measure day by day). Its own module, loaded by below.js only when the section comes near the
   screen or the header's "Accuracy" link is followed. Data: data/scores.json, built by scripts/build_scores.py. */
export function initScores({ SF, $, scoresUrls = ['data/scores.json'] }) {
  const { fmt, TS, MINUS } = SF;
  if (!document.getElementById('sf-scores-css')) {
    const st = document.createElement('style');
    st.id = 'sf-scores-css';
    st.textContent =
      '#scst small{display:block;color:var(--mid);font-size:12px;font-weight:400;margin-top:2px}.scard{border-collapse:separate;border-spacing:2px;width:calc(100% + 4px);max-width:764px;margin:0 -2px;table-layout:fixed;font-size:13px}.scard col.sc-lc{width:34%}.scard col.sc-gap{width:8px}.scard thead th{font-weight:400;font-size:12px;color:var(--mid);text-align:center;padding:0 0 2px;border:0;white-space:nowrap}.scard tr.sc-g th{font-size:11px;font-weight:600;letter-spacing:.08em;text-transform:uppercase;color:var(--mid);text-align:left;padding:14px 0 3px;border:0;border-bottom:1px solid var(--rule2)}.scard th.sc-l{font-weight:400;color:var(--ink);text-align:left;padding:0 8px 0 0;border:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;vertical-align:middle}.scard td{padding:0;border:0;height:34px}.scard td.sc-gap,.scard th.sc-gap{padding:0;border:0}.sc-c{display:block;width:100%;height:34px;border:0;border-radius:0;margin:0;padding:0;font:500 12.5px/1 "IBM Plex Mono",monospace;cursor:pointer;background:var(--sc-bg);color:var(--sc-t);font-variant-numeric:tabular-nums}.sc-c:hover{box-shadow:inset 0 0 0 1px rgba(17,17,17,.45)}.sc-c[aria-pressed=true]{box-shadow:inset 0 0 0 2px var(--ink),inset 0 0 0 3px #fff}.t-n{--sc-bg:#f2f2f2;--sc-t:#666}.t-b{--sc-bg:#2f6fc4;--sc-t:#fff}.t-r{--sc-bg:#c43c31;--sc-t:#fff}.t-lb{--sc-bg:#d4e6fc;--sc-t:#111}.t-lr{--sc-bg:#f9d8d3;--sc-t:#111}.sc-k{display:grid;row-gap:5px;margin:12px 0 0;font-size:12px;line-height:16px;color:var(--mid)}.sc-k span{display:grid;grid-template-columns:26px auto;column-gap:8px;align-items:center}.sc-k i{display:flex;gap:2px}.sc-k i b{width:12px;height:12px;background:var(--sc-bg)}.sc-det{max-width:760px;margin:28px 0 0}.sc-ctl{display:flex;flex-direction:column;align-items:flex-start;gap:6px;margin:0 0 12px}.sc-mt{display:flex;flex-wrap:wrap;gap:0 20px}.sc-mt button{font:inherit;font-size:14px;background:none;border:0;border-bottom:2px solid transparent;padding:6px 0;color:var(--soft);cursor:pointer}.sc-mt button[aria-pressed=true]{color:var(--ink);border-bottom-color:var(--ink)}.sc-st{display:flex;flex-wrap:wrap;align-items:center;gap:0 6px;font-size:13px;color:var(--rule2)}.sc-st button{font:inherit;background:none;border:0;padding:6px 0;color:var(--soft);cursor:pointer}.sc-st button[aria-pressed=true]{color:var(--ink);font-weight:500}.sc-st i{font-style:normal}.sc-read{margin:0;font-size:13px;line-height:1.55;color:var(--ink)}.sc-read b{display:block;font-weight:500}.sc-read span{display:block;color:var(--mid)}.sc-read small{display:block;color:var(--soft);font-size:12px}.sc-ts{margin-top:18px}.ts-hd{font-size:12px;color:var(--mid);margin:0}.ts-k{margin:6px 0 10px}.ts-k span{grid-template-columns:26px 11ch auto}.ts-k span>b{font-weight:400}.ts-k em{font-style:normal;color:var(--ink);font-variant-numeric:tabular-nums}.ts-k i{width:20px;height:2px;background:var(--ink)}.ts-k i.kh{background:#999}.ts-k i.kd{width:8px;height:8px;border-radius:50%}.sc-ts svg{display:block;width:100%;height:auto;overflow:visible;touch-action:pan-y}.sc-ts text{font:11px "IBM Plex Mono",monospace;fill:var(--soft)}.sc-ts .ts-g{stroke:var(--rule);stroke-width:1}.sc-ts .ts-w{fill:none;stroke:var(--ink);stroke-width:2;stroke-linejoin:round;stroke-linecap:round}.sc-ts .ts-h{fill:none;stroke:#999;stroke-width:2;stroke-linejoin:round;stroke-linecap:round}.sc-ts .ts-b{fill:#d4e6fc;stroke:#d4e6fc;stroke-width:.8;stroke-linejoin:round}.sc-ts .ts-r{fill:#f9d8d3;stroke:#f9d8d3;stroke-width:.8;stroke-linejoin:round}.sc-ts .ts-x{stroke:var(--rule2);stroke-width:1}.sc-ts .ts-dw{fill:var(--ink);stroke:#fff;stroke-width:1.5}.sc-ts .ts-dh{fill:#999;stroke:#fff;stroke-width:1.5}.sc-ts text.ts-v{fill:var(--ink)}.sc-more{max-width:760px;margin:28px 0 0}.sc-more>summary{display:inline-block;font-size:13px;color:var(--link);padding:6px 0;list-style:none}.sc-more>summary::-webkit-details-marker{display:none}.sc-more>summary::after{content:" ↓"}.sc-more[open]>summary::after{content:" ↑"}@media (max-width:599px){.scard th.sc-l{font-size:12px}.sc-read{font-size:12px}.sc-mt button{min-height:40px}.sc-st button{min-height:36px}}.sc-tabs{display:flex;gap:8px;flex-wrap:wrap;margin:-4px 0 16px}.sc-tabs button{font:inherit;font-size:12px;padding:6px 10px;border:1px solid var(--rule2);background:#fff;color:var(--ink);border-radius:0;cursor:pointer}.sc-tabs button[aria-pressed=true]{border-color:var(--ink);font-weight:500}';
    document.head.appendChild(st);
  }

  // Scores: how close each morning's run came to what weather stations measured (data/scores.json, built by
  // scripts/build_scores.py from AGY's season scores), with HRRR, the 3 km model this one starts from, as the yardstick
  // (chosen 9 Dec; the rest of the HRRR comparison stays hidden behind SHOW_HRRR). Read once, after the first paint.
  let SCORES = null, scoresAsked = false, scoreSeason = 0, scoreSel = null, scoreRedraw = null, scoreResize = false, scoresJumped = false;
  function renderScores() {
    if (!SCORES) {
      if (!scoresAsked) {
        scoresAsked = true;
        (async () => {
          for (const url of scoresUrls) {
            try {
              const r = await fetch(url);
              const j = r.ok ? await r.json() : null;
              if (j && Array.isArray(j.seasons) && j.seasons.length) { SCORES = j; renderScores(); return; }
            } catch (e) {}
          }
        })();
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
    const tabLabel = x => x.rolling
      ? `${x.label || 'Last 30 days'} (${day(x.first_run)} – ${day(x.last_run)})`
      : (x.label || `${day(x.first_run)} – ${day(x.last_run)}`);
    tabs.innerHTML = tabs.hidden ? '' : SCORES.seasons.map((x, k) => `<button type="button" data-k="${k}" aria-pressed="${k === scoreSeason}">${SF.esc(tabLabel(x))}</button>`).join('');
    tabs.querySelectorAll('[data-k]').forEach(b => b.onclick = () => { scoreSeason = +b.dataset.k; renderScores(); });
    const span = S.rolling
      ? `rolling ${S.window_days || 30}-day window, ${day(S.first_run)} – ${day(S.last_run)} (${S.runs} runs, updated daily)`
      : `${day(S.first_run)} – ${day(S.last_run)} (${S.runs} runs)`;
    $('scores-lede').textContent = `Mean absolute error (MAE) against weather stations around Santa Fe, ${span}. Each square: this model’s MAE relative to HRRR, the 3${TS}km model it starts from.`;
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
      home && Number.isFinite(home.hrrr_bias) && Number.isFinite(home.woof_bias) ? `Home stations often sit low and sheltered, so both models are biased windy there: HRRR by ${home.hrrr_bias.toFixed(1)}${TS}mph, this model by ${home.woof_bias.toFixed(1)}.` : '',
      ...few.map(m => `${SF.esc(m.what)} is not scored yet: only ${m.days} of the ${S.runs} days had any.`),
      S.rolling && S.scored_utc ? `Last updated ${day(S.scored_utc)}.` : '',
      `Setup scored: ${SF.esc(S.physics)}, as live.`,
    ].filter(Boolean).map(t => `<span>${t}</span>`).join(' ');
  }
  return renderScores;
}
