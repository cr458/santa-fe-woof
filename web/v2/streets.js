// Street and house-number autocomplete for the search box, from data/streets.json (scripts/build_streets.py:
// US Census TIGER/Line address ranges). "1200 can" -> "1200 Canyon Rd, Santa Fe, NM 87501" with no server
// request; an address is placed at the middle of its block. "cerrillos r" -> the street itself.

// one spelling per word, so "road" finds "Rd", "camino" finds "Camino" and "west" finds "W"
const CANON = {
  road: 'rd', street: 'st', avenue: 'ave', av: 'ave', drive: 'dr', lane: 'ln', court: 'ct', circle: 'cir', place: 'pl',
  trail: 'trl', highway: 'hwy', boulevard: 'blvd', parkway: 'pkwy', terrace: 'ter', north: 'n', south: 's', east: 'e',
  west: 'w', northeast: 'ne', northwest: 'nw', southeast: 'se', southwest: 'sw', county: 'co', camino: 'cam', calle: 'cll',
  paseo: 'pso', vista: 'vis', plaza: 'plz', ridge: 'rdg', entrada: 'ent', caminito: 'cmt', placita: 'pla', view: 'vw',
  loop: 'lp', route: 'rte', service: 'svc', saint: 'st', cr: 'co',
};
// words a street name may start with that people leave out: "San Francisco St" for "W San Francisco St"
const SKIP = new Set(['n', 's', 'e', 'w', 'ne', 'nw', 'se', 'sw']);
// and back again, so an unfinished "roa" still finds "Rd"
const LONG = Object.fromEntries(Object.entries(CANON).filter(([k, v]) => k.length > v.length).reverse().map(([k, v]) => [v, k]));
const SUFFIX = new Set(['rd', 'st', 'ave', 'dr', 'ln', 'ct', 'cir', 'pl', 'trl', 'hwy', 'blvd', 'pkwy', 'ter', 'lp', 'way', 'plz', 'rdg', 'vw', 'rte']);
const LOCALITY = new Set(['nm', 'new', 'mexico', 'usa']);

export const fold = t => String(t || '').normalize('NFD').replace(/[̀-ͯ]/g, '').replace(/[’'.]/g, '').toLowerCase();
const canon = t => CANON[t] || t;
const words = t => fold(t).split(/[\s,#/()-]+/).filter(Boolean);
/** A name in one spelling, for spotting duplicates: "Canyon Road" and "Canyon Rd" give "canyon rd". */
export const canonName = t => words(t).map(canon).join(' ');

export function streetIndex(doc) {
  const [lon0, lat0] = doc.origin;
  const places = doc.places.map(p => ({ name: p, w: words(p).filter(w => w !== 'county') }));
  const streets = doc.streets.map(([name, pi, zip, x, y, blocks]) => ({
    name, place: places[pi], zip, blocks, x, y, lon: lon0 + x / 1e5, lat: lat0 + y / 1e5,
    w: words(name).map(f => ({ f, c: canon(f), l: LONG[canon(f)] || '' })),
  }));
  return { streets, lon0, lat0 };
}

// the street part of a query against one street's words: 0 = every word given, 1 = some left to type,
// +0.5 when a leading "W" or "State" was left out; -1 = no match. The last typed word may be unfinished.
function matchStreet(T, open, S) {
  let best = -1;
  for (const s0 of S.length > 1 && SKIP.has(S[0].c) && T[0].c !== S[0].c ? [0, 1] : [0]) {
    if (T.length + s0 > S.length) continue;
    let ok = true, part = 0;
    for (let i = 0; i < T.length && ok; i++) {
      const a = T[i], b = S[s0 + i];
      if (a.c === b.c || (a.c === 'hwy' && (b.c === 'nm' || b.c === 'us'))) continue;
      ok = open && i === T.length - 1 && (b.f.startsWith(a.f) || b.c.startsWith(a.f) || (b.l && b.l.startsWith(a.f)));
      if (ok) part = 0.25;
    }
    if (!ok) continue;
    const rest = S.slice(s0 + T.length), q = rest.length === 0 || (rest.length === 1 && SUFFIX.has(rest[0].c)) ? 0 : 1;
    const v = q + part + (s0 ? 0.5 : 0);
    if (best < 0 || v < best) best = v;
  }
  return best;
}

// words after the street: the place or the ZIP ("santa fe", "87501", "nm")
function matchPlace(L, open, st) {
  const P = st.place.w;
  let j = 0;
  for (let i = 0; i < L.length; i++) {
    const t = L[i].f, last = open && i === L.length - 1;
    if (LOCALITY.has(t) || (last && 'mexico'.startsWith(t) && i > 0 && L[i - 1].f === 'new')) continue;
    if (/^\d{3,5}$/.test(t) && String(st.zip).startsWith(t)) continue;
    if (j < P.length && (P[j] === t || (last && P[j].startsWith(t)))) { j++; continue; }
    return false;
  }
  return true;
}

const hav = (lat1, lon1, lat2, lon2) => Math.hypot((lat2 - lat1) * 111, (lon2 - lon1) * 111 * Math.cos(lat1 * Math.PI / 180));

/**
 * Streets (or house addresses) that match what was typed, best first.
 * `near` [lat, lon]: ties go to the nearer street (Santa Fe Plaza by default).
 */
export function searchStreets(idx, query, { limit = 6, near = [35.687, -105.9378] } = {}) {
  if (!idx) return [];
  const raw = String(query || ''), open = !/[\s,]$/.test(raw);
  let T = words(raw).map(f => ({ f, c: canon(f) }));
  const m = T.length && /^(\d{1,6})[a-z]?$/.exec(T[0].f);
  const num = m ? +m[1] : null;
  if (num != null) T = T.slice(1);
  if (T[0] && T[0].c === 'state' && T[1] && T[1].c === 'hwy') T = T.slice(1); // "state highway 14" = "NM 14"
  if (!T.length || (num == null && T.map(t => t.f).join(' ').length < 3)) return [];
  const out = [];
  for (const st of idx.streets) {
    let q = -1;
    for (let k = T.length; k >= 1 && q < 0; k--) {
      const s = matchStreet(T.slice(0, k), open && k === T.length, st.w);
      if (s >= 0 && (k === T.length || matchPlace(T.slice(k), open, st))) q = s;
    }
    if (q < 0) continue;
    let lat = st.lat, lon = st.lon;
    if (num != null) {
      const b = st.blocks;
      let hit = -1;
      // the narrowest block holding the number
      for (let i = 0; i < b.length; i += 4) if (num >= b[i] && num <= b[i] + b[i + 1] && (hit < 0 || b[i + 1] < b[hit + 1])) hit = i;
      if (hit < 0) continue;
      lon = idx.lon0 + (st.x + b[hit + 2] * 10) / 1e5; lat = idx.lat0 + (st.y + b[hit + 3] * 10) / 1e5;
    }
    out.push({ q, d: hav(near[0], near[1], lat, lon), st, lat, lon });
  }
  out.sort((a, b) => a.q - b.q || a.d - b.d || a.st.name.length - b.st.name.length);
  // the same street name in several places: keep them, the place says which
  return out.slice(0, limit).map(({ st, lat, lon }) => num != null
    ? { name: `${num} ${st.name}`, subtitle: `${st.place.name}, NM${st.zip ? ' ' + st.zip : ''}`, kind: 'address', source: 'tiger', lat, lon }
    : { name: st.name, subtitle: `street · ${st.place.name}`, kind: 'street', source: 'tiger', lat, lon });
}
