/* The 7-day view, loaded by app.js the first time it is opened. renderDaily(data, opts) draws one spot's sfwx-extended-v1 object into opts.host and wires it.
     data   the contract object, as it comes from the backend. Optional extra per day: snow_lo_in / snow_hi_in (a range instead of one number)
     opts   host      element to draw into
            unit      'F' | 'C'
            layout    'list' (phone, or beside the map; a day opens in place) | 'split' (full width, the day beside; 'list' when there is no room)
            open      date of the opened day, or null
            icon      w => src   ({kind, night} to an icon file; app.js iconSrc)
            onOpen    date | null => void
            onJump    day => void   ("show on hourly map"; only days with in_woof and a woof_jump_utc)
   One cue a day: how much, when it is likely; else the chance, from 30%; else nothing. */
export function renderDaily(data, opts) {
  const { host, unit = 'F', icon, onOpen = () => {}, onJump = () => {} } = opts, days = data.days, TS = ' ', ok = Number.isFinite;
  const split = opts.layout === 'split' && host.clientWidth >= 860;
  const esc = s => String(s == null ? '' : s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const deg = f => { if (!ok(f)) return '–'; const v = Math.round(unit === 'C' ? (f - 32) * 5 / 9 : f); return `${v < 0 ? '−' : ''}${Math.abs(v)}°`; };
  const D16 = ['N', 'NNE', 'NE', 'ENE', 'E', 'ESE', 'SE', 'SSE', 'S', 'SSW', 'SW', 'WSW', 'W', 'WNW', 'NW', 'NNW'], dir = d => D16[Math.round((((d % 360) + 360) % 360) / 22.5) % 16];
  const pic = w => { const src = icon(w); return src ? `<img src="${src}" alt=""${w.kind === 'snow' ? ' class="flake"' : ''}>` : '<span></span>'; };
  const inch = v => (v < 1 ? '<1' : String(Math.round(v)));
  const cue = (o, floor = 50) => {
    const likely = o.pop_pct >= floor;
    if (likely && o.snow_hi_in >= 1 && ok(o.snow_lo_in)) return [`${Math.round(o.snow_lo_in)}–${Math.round(o.snow_hi_in)}″`, 'wet'];
    if (likely && o.snow_in >= .1) return [`${esc(inch(o.snow_in))}″`, 'wet'];
    if (likely && o.precip_in >= .05) return [`${o.precip_in < 1 ? o.precip_in.toFixed(1).replace(/^0\.0$/, '0.1') : o.precip_in.toFixed(1)}″`, 'wet'];
    return o.pop_pct >= 30 ? [`${o.pop_pct}%`, ''] : ['', ''];
  };
  // one temperature scale for the week; in the evening today's high is over (tmax_f null), so the bar runs from the coming low to now
  const top = d => (ok(d.tmax_f) ? d.tmax_f : d.now_t_f), ts = days.flatMap(d => [d.tmin_f, top(d)]).filter(ok), lo = Math.min(...ts), hi = Math.max(...ts), at = f => 100 * (f - lo) / Math.max(1, hi - lo);
  const bar = d => `<span class="d7-r" aria-hidden="true">${ok(top(d)) && ok(d.tmin_f) ? `<i style="left:${at(d.tmin_f).toFixed(1)}%;width:${Math.max(3, at(top(d)) - at(d.tmin_f)).toFixed(1)}%"></i>` : ''}</span>`;
  const amountWords = d => (d.snow_in >= .1 ? `, snow ${inch(d.snow_in).replace('<', 'under ')} in` : d.precip_in >= .05 ? `, rain ${d.precip_in.toFixed(2)} in` : '');
  const say = d => `${d.label}: ${d.summary || ''}.${ok(d.tmax_f) ? ` High ${deg(d.tmax_f)},` : ''} low ${deg(d.tmin_f)}${d.pop_pct >= 30 ? `, ${d.pop_pct}% chance` : ''}${amountWords(d)}.`;
  const row = (d, open) => { const [c, k] = cue(d); return `<button type="button" class="d7-b" data-date="${esc(d.date)}" aria-expanded="${open}" aria-controls="d7-${esc(d.date)}" aria-label="${esc(say(d))}">
      <span>${esc(d.label)}</span>${pic({ kind: d.wx, night: false })}<span class="d7-c ${k}">${c}</span><span class="d7-lo">${deg(d.tmin_f)}</span>${bar(d)}<span class="d7-hi">${deg(d.tmax_f)}</span></button>`; };
  const part = p => { const [c, k] = cue(p); return `<li><span>${esc(p.label)}</span>${pic({ kind: p.wx, night: p.night })}<strong>${deg(p.t_f)}</strong><span class="${k}">${c || '&nbsp;'}</span></li>`; };
  const detail = d => `<p>${d.summary ? esc(d.summary) + '. ' : ''}${ok(d.wspd_mph) ? `Wind ${dir(d.wdir_deg)} ${Math.round(d.wspd_mph)}${d.gust_mph >= d.wspd_mph + 5 ? `, gusts ${Math.round(d.gust_mph)}` : ''}${TS}mph.` : ''}</p>
      <ul class="d7-p">${(d.parts || []).map(part).join('')}</ul>${d.in_woof && d.woof_jump_utc ? `<button type="button" class="lk" data-jump="${esc(d.date)}">show on hourly map →</button>` : ''}`;
  let open = opts.open || (split ? days[0].date : null);
  const list = `<ol class="d7">${days.map(d => `<li class="d7-i">${row(d, open === d.date)}${split ? '' : `<div class="d7-x" id="d7-${esc(d.date)}"${open === d.date ? '' : ' hidden'}>${detail(d)}</div>`}</li>`).join('')}</ol>`;
  const first = days.findIndex(d => !d.in_woof), gap = data.spot.elev_ft - data.spot.grid_elev_ft;
  const note = first > 0 ? `<p class="d7-n">After ${esc(days[first - 1].label)}: NOAA forecast${/AIFS/.test(data.source_label || '') ? ', adjusted with an AI model' : ''}${Math.abs(gap) >= 300 ? `, for ground ${(Math.round(Math.abs(gap) / 100) * 100).toLocaleString('en-US')}${TS}ft ${gap > 0 ? 'lower' : 'higher'}` : ''}.</p>` : '';
  const side = d => `<h5>${esc(d.label)}</h5><div class="d7-x" id="d7-${esc(d.date)}">${detail(d)}</div>`;
  host.innerHTML = (split ? `<div class="d7-split">${list}<div class="d7-side" aria-live="polite">${side(days.find(d => d.date === open) || days[0])}</div></div>` : list) + note;
  // open and close in place, so the focus stays on the row
  const pick = date => {
    if (split) { open = date; host.querySelector('.d7-side').innerHTML = side(days.find(d => d.date === date)); } else open = open === date ? null : date;
    host.querySelectorAll('.d7-b').forEach(b => { const on = b.dataset.date === open; b.setAttribute('aria-expanded', String(on)); if (!split) document.getElementById(b.getAttribute('aria-controls')).hidden = !on; });
    onOpen(open);
  };
  host.onclick = e => {
    const j = e.target.closest('[data-jump]'), b = e.target.closest('.d7-b');
    if (j) onJump(days.find(d => d.date === j.dataset.jump)); else if (b) pick(b.dataset.date);
  };
}

/* Days the hourly strip covers show the strip's own numbers, so the two views never disagree by a rounded degree.
     hours  hour of the run for each value; t  its temperatures (F); now  the first hour still shown; init  start of the run (ms); off  the zone's offset (h) */
export function matchStrip(data, { hours, t, now, init, off }) {
  const end = hours[hours.length - 1], at = h => { const k = hours.indexOf(h); return k >= 0 && Number.isFinite(t[k]) ? Math.round(t[k]) : null; };
  const days = data.days.map((d, i) => {
    const z = Math.round((Date.parse(d.date + 'T00:00:00Z') - off * 36e5 - init) / 36e5), first = i ? -Infinity : now;      // z: the run's hour at local midnight
    const over = (a, b, pick) => { if (b > end || b < first) return null; const v = hours.filter(h => h >= Math.max(a, first) && h <= b).map(at).filter(x => x != null); return v.length ? pick(...v) : null; };
    const hi = d.tmax_f == null ? null : over(z + 7, z + 19, Math.max), lo = over(z + 19, z + 32, Math.min);
    const parts = (d.parts || []).map(p => { const h = z + p.hour_local + (p.hour_local < 7 ? 24 : 0), v = h >= first && h <= end ? at(h) : null; return v == null ? p : { ...p, t_f: v }; });
    return { ...d, parts, tmax_f: hi == null ? d.tmax_f : hi, tmin_f: lo == null ? d.tmin_f : lo };
  });
  return { ...data, days };
}
