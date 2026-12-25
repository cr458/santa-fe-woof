/* The Accuracy section, for two ranges (24 Dec): the first 48 hours, this model's MAE against HRRR's (the 30-day
   scorecard and each measure day by day), or, over 2026, against NOAA's blend (data/scores_nbm.json, one season in the
   same shape with the blend in HRRR's place; scripts/build_scores_nbm.py, 25 Dec); and the days after it, the 7-day view's MAE against NOAA's blend, which it
   starts from (scores.json "extended", sfwx.scores.extended/v1: the 33-month test, then the last 90 days of live runs). Its own module, loaded by below.js only when the section comes near the
   screen or the header's "Accuracy" link is followed. Data: data/scores.json, built by scripts/build_scores.py. */
export function initScores({ SF, $, scoresUrls = ['data/scores.json'] }) {
  const { fmt, TS, MINUS } = SF;
  if (!document.getElementById('sf-scores-css')) {
    const st = document.createElement('style');
    st.id = 'sf-scores-css';
    st.textContent =
      '.sc-std{font-size:12px;line-height:1.5;color:var(--mid);border:1px dashed var(--soft);padding:8px 12px;margin:10px 0 0;max-width:760px}#sc-hz{font-size:16px;margin:0 0 12px}#sc-tabs{margin:0 0 12px}.sc-wk{max-width:760px}.sc-wk h4{font-size:14px;font-weight:600;margin:40px 0 4px}.sc-wk p{font-size:13px;line-height:1.55;color:var(--mid);max-width:70ch;margin:0 0 14px}.sc-wk svg,.sc-ld svg{display:block;max-width:100%;overflow:visible}.sc-ts .sc-ld svg{width:auto}.sc-wk svg text,.sc-ld svg text{font:12px "IBM Plex Mono",monospace;fill:var(--mid)}.sc-wk svg .b,.sc-ld svg .b{fill:var(--ink)}.sc-ev-t{paint-order:stroke;stroke:var(--bg);stroke-width:3px}.sc-kk{display:flex;flex-wrap:wrap;gap:4px 20px;font-size:12px;color:var(--mid);margin:0 0 8px}.sc-kk span{display:inline-flex;align-items:center;gap:8px}.sc-kk svg,.sc-ts .sc-kk svg{width:22px;height:12px;flex:none}#accuracy [hidden]{display:none!important}@media (max-width:640px){.scard th.sc-l{white-space:normal;line-height:1.25}}#scst small{display:block;color:var(--mid);font-size:12px;font-weight:400;margin-top:2px}.scard{border-collapse:separate;border-spacing:2px;width:calc(100% + 4px);max-width:764px;margin:0 -2px;table-layout:fixed;font-size:13px}.scard col.sc-lc{width:34%}.scard col.sc-gap{width:8px}.scard thead th{font-weight:400;font-size:12px;color:var(--mid);text-align:center;padding:0 0 2px;border:0;white-space:nowrap}.scard tr.sc-g th{font-size:11px;font-weight:600;letter-spacing:.08em;text-transform:uppercase;color:var(--mid);text-align:left;padding:14px 0 3px;border:0;border-bottom:1px solid var(--rule2)}.scard th.sc-l{font-weight:400;color:var(--ink);text-align:left;padding:0 8px 0 0;border:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;vertical-align:middle}.scard td{padding:0;border:0;height:34px}.scard td.sc-gap,.scard th.sc-gap{padding:0;border:0}.sc-c{display:block;width:100%;height:34px;border:0;border-radius:0;margin:0;padding:0;font:500 12.5px/1 "IBM Plex Mono",monospace;cursor:pointer;background:var(--sc-bg);color:var(--sc-t);font-variant-numeric:tabular-nums}.sc-c:hover{box-shadow:inset 0 0 0 1px rgba(17,17,17,.45)}.sc-c[aria-pressed=true]{box-shadow:inset 0 0 0 2px var(--ink),inset 0 0 0 3px #fff}.t-n{--sc-bg:#f2f2f2;--sc-t:#666}.t-b{--sc-bg:#2f6fc4;--sc-t:#fff}.t-r{--sc-bg:#c43c31;--sc-t:#fff}.t-lb{--sc-bg:#d4e6fc;--sc-t:#111}.t-lr{--sc-bg:#f9d8d3;--sc-t:#111}.sc-k{display:grid;row-gap:5px;margin:12px 0 0;font-size:12px;line-height:16px;color:var(--mid)}.sc-k span{display:grid;grid-template-columns:26px auto;column-gap:8px;align-items:center}.sc-k i{display:flex;gap:2px}.sc-k i b{width:12px;height:12px;background:var(--sc-bg)}.sc-det{max-width:760px;margin:28px 0 0}.sc-ctl{display:flex;flex-direction:column;align-items:flex-start;gap:6px;margin:0 0 12px}.sc-mt{display:flex;flex-wrap:wrap;gap:0 20px}.sc-mt button{font:inherit;font-size:14px;background:none;border:0;border-bottom:2px solid transparent;padding:6px 0;color:var(--soft);cursor:pointer}.sc-mt button[aria-pressed=true]{color:var(--ink);border-bottom-color:var(--ink)}.sc-st{display:flex;flex-wrap:wrap;align-items:center;gap:0 6px;font-size:13px;color:var(--rule2)}.sc-st button{font:inherit;background:none;border:0;padding:6px 0;color:var(--soft);cursor:pointer}.sc-st button[aria-pressed=true]{color:var(--ink);font-weight:500}.sc-st i{font-style:normal}.sc-read{margin:0;font-size:13px;line-height:1.55;color:var(--ink)}.sc-read b{display:block;font-weight:500}.sc-read span{display:block;color:var(--mid)}.sc-read small{display:block;color:var(--soft);font-size:12px}.sc-ts{margin-top:18px}.ts-hd{font-size:12px;color:var(--mid);margin:0}.ts-k{margin:6px 0 10px}.ts-k span{grid-template-columns:26px 13ch auto}.ts-k span>b{font-weight:400}.ts-k em{font-style:normal;color:var(--ink);font-variant-numeric:tabular-nums}.ts-k i{width:20px;height:2px;background:var(--ink)}.ts-k i.kh{background:#999}.ts-k i.kd{width:8px;height:8px;border-radius:50%}.sc-ts svg{display:block;width:100%;height:auto;overflow:visible;touch-action:pan-y}.sc-ts text{font:11px "IBM Plex Mono",monospace;fill:var(--soft)}.sc-ts .ts-g{stroke:var(--rule);stroke-width:1}.sc-ts .ts-w{fill:none;stroke:var(--ink);stroke-width:2;stroke-linejoin:round;stroke-linecap:round}.sc-ts .ts-h{fill:none;stroke:#999;stroke-width:2;stroke-linejoin:round;stroke-linecap:round}.sc-ts .ts-b{fill:#d4e6fc;stroke:#d4e6fc;stroke-width:.8;stroke-linejoin:round}.sc-ts .ts-r{fill:#f9d8d3;stroke:#f9d8d3;stroke-width:.8;stroke-linejoin:round}.sc-ts .ts-x{stroke:var(--rule2);stroke-width:1}.sc-ts .ts-dw{fill:var(--ink);stroke:#fff;stroke-width:1.5}.sc-ts .ts-dh{fill:#999;stroke:#fff;stroke-width:1.5}.sc-ts text.ts-v{fill:var(--ink)}.sc-more{max-width:760px;margin:28px 0 0}.sc-more>summary{display:inline-block;font-size:13px;color:var(--link);padding:6px 0;list-style:none}.sc-more>summary::-webkit-details-marker{display:none}.sc-more>summary::after{content:" ↓"}.sc-more[open]>summary::after{content:" ↑"}@media (max-width:599px){.scard th.sc-l{font-size:12px}.sc-read{font-size:12px}.sc-mt button{min-height:40px}.sc-st button{min-height:36px}}.sc-tabs{display:flex;gap:8px;flex-wrap:wrap;margin:-4px 0 16px}.sc-tabs button{font:inherit;font-size:12px;padding:6px 10px;border:1px solid var(--rule2);background:#fff;color:var(--ink);border-radius:0;cursor:pointer}.sc-tabs button[aria-pressed=true]{border-color:var(--ink);font-weight:500}';
    document.head.appendChild(st);
  }

  // Scores: how close each morning's run came to what weather stations measured (data/scores.json, built by
  // scripts/build_scores.py from AGY's season scores), with HRRR, the 3 km model this one starts from, as the yardstick
  // (chosen 9 Dec; the rest of the HRRR comparison stays hidden behind SHOW_HRRR). Read once, after the first paint.
  let VS = null, SCORES = null, scoresAsked = false, scoreSeason = 0, scoreSel = null, scoreRedraw = null, scoreResize = false, scoresJumped = false, HZ = 'near', TH = [];
  function renderScores() {
    if (!SCORES) {
      if (!scoresAsked) {
        scoresAsked = true;
        const vs = fetch('data/scores_nbm.json').then(r => (r.ok ? r.json() : null)).catch(() => null);
        (async () => {
          for (const url of scoresUrls) {
            try {
              const r = await fetch(url);
              const j = r.ok ? await r.json() : null;
              if (j && Array.isArray(j.seasons) && j.seasons.length) { SCORES = j; renderScores(); vs.then(v => { if (v && Array.isArray(v.measures)) { VS = v; renderScores(); } }); return; }
            } catch (e) {}
          }
        })();
      }
      return;
    }
    // the long range in the short range's terms: woof is our forecast, hrrr is what it is measured against (NOAA's blend)
    const X = SCORES.extended && Array.isArray(SCORES.extended.windows) && SCORES.extended.windows.length ? SCORES.extended : null, far = Boolean(X) && HZ === 'far';
    const cell = c => ({ woof: c.ours, hrrr: c.nbm, ai: c.aifs, delta: c.delta, delta_ci: c.delta_ci, p_ahead: c.p_ahead, n: c.n, days: c.runs, verdict: c.verdict === 'ours' ? 'this model' : c.verdict === 'nbm' ? 'HRRR' : c.verdict === 'too few runs' ? 'too few days' : 'same', woof_bias: c.ours_bias, hrrr_bias: c.nbm_bias });
    const from = w => ({ ...w, leads_h: X.leads.map(q => q.key), events: (w.measures || []).filter(m => m.type === 'event'), stations: (w.stations || []).map(q => ({ ...q, woof: q.ours, hrrr: q.nbm })),
      measures: (w.measures || []).filter(m => m.type === 'mae').map(m => ({ ...m, ...cell(m), leads: Object.fromEntries(Object.entries(m.leads || {}).map(([k, c]) => [k, cell(c)])), daily: m.daily && Object.fromEntries(Object.entries(m.daily).map(([k, d]) => [k, { n: d.n, w: d.ours, h: d.nbm }])) })) });
    const LIST = far ? X.windows : VS ? [...SCORES.seasons, VS] : SCORES.seasons, S0 = LIST[Math.min(scoreSeason, LIST.length - 1)], S = far ? from(S0) : S0;
    const nbm = !far && S.ref === 'nbm', US = far ? 'our forecast' : 'this model', REF = far || nbm ? 'NOAA’s blend' : 'HRRR', MIN = (far ? X : nbm ? S : SCORES).min_diff || {};
    const at = iso => new Date(String(iso).replace(/T(\d\d)Z$/, 'T$1:00:00Z'));
    const day = iso => at(iso).toLocaleDateString('en-US', { timeZone: 'America/Denver', month: 'short', day: 'numeric' });
    const dayY = iso => at(iso).toLocaleDateString('en-US', { timeZone: 'America/Denver', month: 'short', day: 'numeric', year: 'numeric' });
    $('accuracy').hidden = false;
    if (location.hash === '#accuracy' && !scoresJumped) { scoresJumped = true; requestAnimationFrame(() => $('accuracy').scrollIntoView()); } // arrived by the top link before this was drawn
    const tabs = $('sc-tabs'), hz = $('sc-hz'), row = (box, list, on, pick) => {
      box.innerHTML = list.map(([k, t]) => `<button type="button" data-k="${k}" aria-pressed="${k === on}">${SF.esc(t)}</button>`).join('<i aria-hidden="true">·</i>');
      box.querySelectorAll('[data-k]').forEach(b => { b.onclick = () => { if (b.dataset.k === on) return; pick(b.dataset.k); renderScores(); const n = box.querySelector(`[data-k="${b.dataset.k}"]`); if (n) n.focus({ preventScroll: true }); }; });
    };
    hz.hidden = !X; if (X) row(hz, [['near', 'first 48 hours'], ['far', `${X.leads[0].key} to ${X.leads[X.leads.length - 1].key} days ahead`]], far ? 'far' : 'near', k => { HZ = k; scoreSeason = 0; scoreSel = null; });
    tabs.hidden = LIST.length < 2; row(tabs, LIST.map((x, k) => [String(k), (x.label || (x.rolling ? 'Last 30 days' : `${day(x.first_run)} – ${day(x.last_run)}`)).replace(/ \(.*/, '')]), String(LIST.indexOf(S0)), k => { scoreSeason = +k; });
    // a live window too young to score: say when it starts, and show only how much AI is in the mix
    const none = far && !S.measures.length;
    ['scores-lede', 'scores', 'sc-key', 'sc-more', 'sc-evh', 'sc-evp', 'sc-ev'].forEach(k => { $(k).hidden = none; }); document.querySelector('#accuracy .sc-det').hidden = none;
    $('sc-std').hidden = !none; if (none) $('sc-std').textContent = `Collecting live runs.${S.first_results_utc ? ` The first results are due ${day(S.first_results_utc)}.` : ''}`;
    $('sc-wk').hidden = !far; if (far) { if (!none) events(S.events || []); weight(); }
    scoreRedraw = null; if (none) { scoreRedraw = weight; onResize(); return; }
    const span = S.rolling
      ? `rolling ${S.window_days || 30}-day window, ${day(S.first_run)} – ${day(S.last_run)} (${S.runs} runs, updated daily)`
      : `${day(S.first_run)} – ${day(S.last_run)} (${S.runs} runs)`;
    $('scores-lede').textContent = far
      ? `Mean absolute error (MAE) of the 7-day view against weather stations, ${dayY(S.first_run)} – ${dayY(S.last_run)} (${S.runs} ${S.kind === 'backtest' ? 'past forecasts, made with only what was known at the time' : 'runs, updated daily'}). Each square: our MAE relative to NOAA’s blend of many models, which it starts from.`
      : nbm ? `Mean absolute error (MAE) against weather stations around Santa Fe, ${day(S.first_run)} – ${dayY(S.last_run)} (${S.runs} runs). Each square: this model’s MAE relative to NOAA’s blend of many models. ${S.finding || ''}`
      : `Mean absolute error (MAE) against weather stations around Santa Fe, ${span}. Each square: this model’s MAE relative to HRRR, the 3${TS}km model it starts from.`;
    $('sc-key').innerHTML = [['b', 'r', `lower / higher MAE than ${REF}, 95% CI`], ['lb', 'lr', 'lower / higher, 80% CI'], ['n', '', 'no significant difference']].map(([a, b, t]) => `<span><i><b class="t-${a}"></b>${b ? `<b class="t-${b}"></b>` : ''}</i>${t}</span>`).join('');
    // the scorecard (after WeatherBench's): a row per measure and network, a column per lead time and one for all of
    // them; each square is this model's MAE against HRRR's, in per cent. Confidence (p_ahead, build_scores.py): the
    // share of 1,000 block-bootstrap resamples in which this model's MAE comes out lower. Solid: the 95% interval of
    // the difference leaves out zero and the gap is big enough to notice (the verdict); pale: the 80% interval does
    // (p_ahead 0.9 or more either way), big enough to notice; grey: no significant difference. As ECMWF's scorecards
    // split significant from same-sign-only. The size is in the number, so the colour carries only which and how sure.
    const shown = S.measures.filter(m => m.verdict !== 'too few days'), groups = [];
    for (const m of shown) { const g = m.kind === 'temp' ? 'Temperature' : m.kind === 'wind' ? 'Wind' : 'Snow and rain'; if (!groups.length || groups[groups.length - 1][0] !== g) groups.push([g, []]); groups[groups.length - 1][1].push(m); }
    const cols = S.leads_h.map(h => ({ k: String(h), h: far ? X.leads.find(q => q.key === h).label : `${h}${TS}h` })).concat([{ k: 'all', h: 'Overall' }]);
    const pct = c => Math.round(c.delta / c.hrrr * 100), sgn = v => (v > 0 ? '+' : v < 0 ? MINUS : '') + Math.abs(v);
    const big = (m, c) => Math.abs(c.delta) >= (MIN[m.kind] || 0), pa = c => (c.p_ahead == null ? 0.5 : c.p_ahead);
    const probably = (m, c) => c.verdict === 'same' && big(m, c) && Math.max(pa(c), 1 - pa(c)) >= 0.9;
    const tone = (m, c) => (c.verdict === 'this model' ? 'b' : c.verdict === 'HRRR' ? 'r' : probably(m, c) ? (pa(c) >= 0.5 ? 'lb' : 'lr') : 'n');
    const CELLS = [];
    const sq = (m, c, col) => {
      if (!c) return '<td aria-hidden="true"></td>';
      const k = CELLS.push({ m, c, col }) - 1;
      return `<td><button type="button" class="sc-c t-${tone(m, c)}" data-c="${k}" aria-pressed="false" aria-label="${SF.esc(`${m.what}, ${m.row}, ${col.k === 'all' ? 'overall' : `${col.h} ahead`}: MAE ${sgn(pct(c))}% against ${REF}`)}">${sgn(pct(c))}%</button></td>`;
    };
    $('scores').innerHTML = `<colgroup><col class="sc-lc">${S.leads_h.map(() => '<col>').join('')}<col class="sc-gap"><col></colgroup>` +
      `<thead><tr><th></th>${cols.map((c, n) => (n === cols.length - 1 ? '<th class="sc-gap"></th>' : '') + `<th>${cols.length > 4 && innerWidth < 641 ? (c.k === 'all' ? 'All' : c.h.replace(' days', `${TS}d`)) : c.h}</th>`).join('')}</tr></thead>` +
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
      const tally = !wins || far || S.every_h ? '' : ` ${ci && !lower ? 'Higher' : 'Lower'} on ${wins[ci && !lower ? 1 : 0]} of ${wins[2]} days.`;
      const verdict = ci ? `${Math.abs(pct(c))}% ${lower ? 'lower' : 'higher'} (${ci}).${tally}` : `Not significant.${tally}`;
      read.innerHTML = `<b>MAE: ${US} ${num(m, c.woof)}${TS}${u}, ${REF} ${num(m, c.hrrr)}${TS}${u}${c.ai != null ? `, AI model alone ${num(m, c.ai)}${TS}${u}` : ''}</b>` +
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
    const K = far || S.every_h ? Math.max(1, Math.round(15 * 24 / (S.every_h || 24))) : 7, KD = far || S.every_h ? 15 : K, MIN_N = 10, STEPS = [0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10, 20];
    function scoreChart(m, col) {
      const box = $('sc-ts'), d = m.daily && (m.daily[col.k] || m.daily.all);
      if (!d) { box.innerHTML = ''; if (far) byLead(box, m); return; }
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
      box.innerHTML = `<p class="ts-hd">${storm ? 'MAE on each wet day' : `${KD}-day rolling MAE`}, ${SF.esc(u)}</p>` +
        `<div class="sc-k ts-k" aria-hidden="true"><span>${sw('kw')}<b>${US}</b><em></em></span><span>${sw('kh')}<b>${REF}</b><em></em></span></div>` +
        `<svg viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" role="img" aria-label="${SF.esc(`${m.what}, ${m.row}: MAE of ${US} and ${REF}, ${storm ? 'each wet day' : `${KD}-day rolling`}, ${dl(0)} to ${dl(P.length - 1)}`)}">${g}</svg>`;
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
    // no days to draw (the test): the error by days ahead, with the AI model alone for comparison
    function byLead(box, m) {
      const cv = v => (m.kind === 'temp' ? SF.dconv(v) : v), Q = X.leads.map(q => [q.label, m.leads[q.key]]).filter(q => q[1]); if (Q.length < 2) return;
      const all = Q.flatMap(([, c]) => [c.woof, c.hrrr, c.ai].filter(v => v != null).map(cv)), lo = Math.max(0, Math.floor(Math.min(...all) - .4)), hi = Math.ceil(Math.max(...all) + .2), CW = Math.min(520, box.clientWidth || 340), H = 180, l = 24, rr = 10, x = i => l + 40 + (CW - l - rr - 80) * i / (Q.length - 1), y = v => 8 + (H - 34) * (hi - v) / (hi - lo); let g = '';
      for (let v = lo; v <= hi; v++) g += ln(l, y(v), CW - rr, y(v)) + tx(l - 7, y(v) + 4, v, '', 'end');
      [['ai', '#b45f06', 'a'], ['hrrr', '#8c8c8c', 'n'], ['woof', '#111', 'o']].forEach(([f, c, k]) => { if (Q[0][1][f] == null) return; g += `<path d="${Q.map(([, q], i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(cv(q[f])).toFixed(1)}`).join('')}" fill="none" stroke="${c}" stroke-width="2"/>` + Q.map(([, q], i) => dt(x(i), y(cv(q[f])), k)).join(''); });
      Q.forEach(([t], i) => { g += tx(x(i), H - 6, t, '', 'middle'); });
      box.innerHTML = `<p class="ts-hd" style="margin-bottom:8px">MAE by days ahead, ${SF.esc(unit(m))}</p>${kk([['o', US], ['n', REF], ...(Q[0][1].ai != null ? [['a', 'AI model alone']] : [])])}<div class="sc-ld"><svg viewBox="0 0 ${CW} ${H}" width="${CW}" height="${H}" role="img" aria-label="${SF.esc(`${m.what}, ${m.row}: MAE by days ahead`)}">${g}</svg></div>`;
    }
    scoreRedraw = () => { if (far) { events(S.events || []); weight(); } const k = CELLS.findIndex(x => x.m.key === scoreSel?.key && x.col.k === scoreSel?.col); if (k >= 0) scoreChart(CELLS[k].m, CELLS[k].col); };
    onResize();
    const k0 = scoreSel ? cellAt(scoreSel.key, scoreSel.col) : -1;
    say(k0 >= 0 ? k0 : CELLS.findIndex(x => x.col.k === 'all'));
    // station by station: temperature, with 95% intervals (black: this model; white: HRRR)
    const mx = 6, pos = v => `${(Math.min(v, mx) / mx * 100).toFixed(1)}%`, dot = (k, v, ci) => `<span class="${k}"><i style="left:${pos(ci[0])};width:calc(${pos(ci[1])} - ${pos(ci[0])})"></i><b style="left:${pos(v)}"></b></span>`;
    $('scst-lede').innerHTML = `Temperature MAE at each station${far ? ': 5 am and 5 pm at airports, daily high at SNOTEL stations' : ''}.<span class="hide-s"> Black: ${US}; white: ${REF}${far ? '' : '; lines: 95% CI'}.</span>`;
    $('scst').innerHTML = `<thead><tr><th>Station</th><th>${far ? 'Ours' : 'This model'}</th><th>${far || nbm ? 'NOAA' : 'HRRR'}</th><th class="hide-s" style="text-align:left;padding-left:24px">0 – ${SF.unit() === 'C' ? '3.3' : '6'}${TS}${SF.tu()}</th></tr></thead><tbody>` +
      S.stations.map(r => `<tr><td>${SF.esc(r.name)}<small>${fmt.num(r.elev_ft)}${TS}ft${r.grid ? ` · ${SF.esc(r.grid)} grid` : ''}</small></td><td>${SF.dconv(r.woof).toFixed(1)}</td><td style="color:var(--mid)">${SF.dconv(r.hrrr).toFixed(1)}</td>` +
        `<td class="hide-s" style="padding-left:24px;width:40%"><div class="dots">${dot('h', r.hrrr, r.hrrr_ci || [r.hrrr, r.hrrr])}${dot('w', r.woof, r.woof_ci || [r.woof, r.woof])}</div></td></tr>`).join('') + '</tbody>';
    const few = S.measures.filter(m => m.verdict === 'too few days'), home = S.measures.find(m => m.key === 'w_home');
    if (far) {
      const L = X.lag_test, d1 = v => (SF.unit() === 'C' ? v * 5 / 9 : v).toFixed(SF.unit() === 'C' ? 2 : 1);
      $('sc-notes').innerHTML = [
        `Checked ${X.leads.map(q => q.hours.join(' and ')).join(', ')}${TS}h after a run starts: 5 am and 5 pm at airports, the day’s high and low at SNOTEL stations. Rain and snow: 24-hour totals.`,
        `Confidence: bootstrap over 15-day blocks. A difference must also be at least ${d1(MIN.temp || 0)}${TS}${SF.tu()} or ${MIN.wind}${TS}mph to be coloured.`,
        S.kind === 'backtest' ? `Each forecast used only what was known then, and each station was scored with a weight learned from the other stations.${L ? ` In the test the AI model was as fresh as NOAA’s blend. Six hours older, as it can be in live use, it still lowered the ${L.year} airport error by ${Math.abs(L.pct).toFixed(1)}%.` : ''}` : '',
        'Gusts are NOAA’s own, so they are not listed.', 'AI model: ECMWF AIFS, the better of raw and height-adjusted.',
      ].filter(Boolean).map(t => `<span>${SF.esc(t)}</span>`).join(' ');
      return;
    }
    $('sc-notes').innerHTML = [
      `Confidence: block bootstrap over the ${S.runs} run days, 1,000 resamples. 95% CI: one model’s MAE is lower in at least 975 of them; 80% CI: at least 900. Differences under ${SF.unit() === 'C' ? '0.1' : '0.2'}${TS}${SF.tu()}, 0.3${TS}mph, 0.2${TS}in of snow depth or 0.02${TS}in of rain count as no difference.`,
      nbm ? 'Both forecasts start at 5 am and are checked at the same stations and hours, with temperatures moved to each station’s height. Not updated daily.' : '',
      'This model is scored where this page reads it: the 333 m grid near Santa Fe, the 1 km grid elsewhere.',
      home && Number.isFinite(home.hrrr_bias) && Number.isFinite(home.woof_bias) ? `Home stations often sit low and sheltered, so both forecasts are biased windy there: ${REF} by ${home.hrrr_bias.toFixed(1)}${TS}mph, this model by ${home.woof_bias.toFixed(1)}.` : '',
      ...few.map(m => `${SF.esc(m.what)} is not scored yet: only ${m.days} of the ${S.runs} days had any.`),
      S.rolling && S.scored_utc ? `Last updated ${day(S.scored_utc)}.` : '',
      `Setup scored: ${SF.esc(S.physics)}, as live.`,
    ].filter(Boolean).map(t => `<span>${t}</span>`).join(' ');
  }
  // small drawing helpers, and the long range's two extra pictures
  const ln = (a, b, c, d, st = '#e4e4e4', x = '') => `<line x1="${a.toFixed(1)}" y1="${b.toFixed(1)}" x2="${c.toFixed(1)}" y2="${d.toFixed(1)}" stroke="${st}" ${x}/>`, tx = (x, y, t, c = '', a = 'start') => `<text class="${c}" x="${x.toFixed(1)}" y="${y.toFixed(1)}" text-anchor="${a}">${t}</text>`;
  const dt = (x, y, k, r = 4.6) => (k === 'o' ? `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="${r}" fill="#111"/>` : k === 'n' ? `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="${r}" fill="#fff" stroke="#8c8c8c" stroke-width="2"/>` : `<rect x="${(x - 3.6).toFixed(1)}" y="${(y - 3.6).toFixed(1)}" width="7.2" height="7.2" transform="rotate(45 ${x.toFixed(1)} ${y.toFixed(1)})" fill="#b45f06"/>`);
  const kk = q => `<div class="sc-kk">${q.map(([k, t]) => `<span><svg viewBox="0 0 22 12" aria-hidden="true">${dt(11, 6, k)}</svg>${t}</span>`).join('')}</div>`;
  function onResize() { if (scoreResize) return; scoreResize = true; let tm = 0; addEventListener('resize', () => { clearTimeout(tm); tm = setTimeout(() => scoreRedraw && scoreRedraw(), 150); }); }
  // did it happen when it was forecast: the share of events caught and of false alarms, ours and NOAA's
  function events(E) {
    const box = $('sc-ev'), CW = Math.min(760, box.clientWidth || 340), ph = CW < 560, l = ph ? 0 : 210, rh = ph ? 50 : 32, g = ph ? 22 : 40, pw = (CW - l - g - 10) / 2, x = (c, v) => l + 5 + c * (pw + g) + (pw - 5) * v / 100, H = E.length * rh + 46;
    let s = tx(x(0, 0), 12, 'events caught') + tx(x(1, 0), 12, 'false alarms'); [0, 1].forEach(c => [0, 50, 100].forEach(v => { s += ln(x(c, v), 22, x(c, v), H - 22) + tx(x(c, v), H - 6, v + '%', '', v === 100 ? 'end' : v ? 'middle' : 'start'); }));
    const share = q => [100 * q.hits / Math.max(1, q.hits + q.miss), 100 * q.false / Math.max(1, q.hits + q.false)];
    E.forEach((m, i) => { const y = (ph ? 50 : 36) + i * rh, few = m.events < 20; s += tx(0, ph ? y - 13 : y + 4, SF.esc(m.row) + (few ? `: only ${m.events}, too few` : ''), 'b sc-ev-t'); if (few) return; const o = share(m.ours), n = share(m.nbm); [0, 1].forEach(c => { s += ln(x(c, n[c]), y, x(c, o[c]), y, '#111') + (Math.abs(o[c] - n[c]) < 1 ? dt(x(c, n[c]), y, 'n', 6) + dt(x(c, o[c]), y, 'o', 3.4) : dt(x(c, n[c]), y, 'n') + dt(x(c, o[c]), y, 'o')); }); });
    box.innerHTML = kk([['o', 'our forecast'], ['n', 'NOAA’s blend']]) + `<svg viewBox="0 0 ${CW} ${H}" width="${CW}" height="${H}" role="img" aria-label="Share of events caught and share of false alarms, our forecast and NOAA’s blend">${s}</svg>`;
  }
  function weight() {
    const Q = SCORES.extended.weights && SCORES.extended.weights.temp; if (!Q || !Array.isArray(Q.series) || Q.series.length < 2) { $('sc-wt').innerHTML = $('sc-wtn').textContent = ''; return; }
    const box = $('sc-wt'), CW = Math.min(760, box.clientWidth || 340), H = 190, l = 38, rr = 8, t = q => Date.parse(q), a = t(Q.series[0][0]), z = t(Q.series[Q.series.length - 1][0]), x = d => l + (CW - l - rr) * (t(d) - a) / (z - a), y = v => 10 + (H - 36) * (.7 - v) / .7, e = Q.series[Q.series.length - 1]; let s = '';
    [0, .2, .4, .6].forEach(v => { s += ln(l, y(v), CW - rr, y(v)) + tx(l - 7, y(v) + 4, Math.round(v * 100) + '%', '', 'end'); }); s += ln(l, y(Q.cap), CW - rr, y(Q.cap), '#bbb', 'stroke-dasharray="2 4"');
    s += `<path d="${Q.series.map(([d, v], i) => `${i ? 'L' : 'M'}${x(d).toFixed(1)},${y(v).toFixed(1)}`).join('')}" fill="none" stroke="#111" stroke-width="2.2" stroke-linejoin="round"/>` + dt(x(e[0]), y(e[1]), 'o');
    const Y = []; for (let k = new Date(a).getUTCFullYear(); k <= new Date(z).getUTCFullYear(); k++) for (const m of ['01', '07']) { const d = `${k}-${m}-01`; if (t(d) > a + (z - a) * .06 && t(d) < z - (z - a) * .06) Y.push(d); }
    Y.forEach((d, i) => { if (CW < 560 && i % 2) return; s += tx(x(d), H - 5, new Date(d + 'T12:00Z').toLocaleDateString('en-US', { month: 'short', year: 'numeric' }), '', 'middle'); });
    box.innerHTML = `<svg viewBox="0 0 ${CW} ${H}" width="${CW}" height="${H}" role="img" aria-label="Weight of the AI model in the temperature forecast over time">${s}</svg>`;
    $('sc-wtn').textContent = `Now ${Math.round(Q.now * 100)}%: the part of the temperature difference between the AI model and NOAA’s blend that is added to the blend. It is relearned from recent errors and cannot pass ${Math.round(Q.cap * 100)}%.`;
  }
  return renderScores;
}
