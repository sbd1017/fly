// Flights (all journeys): a departure-board list with filters that stay in the URL.
import { api, BASE, clear, codes, confChip, d, h, km, link, n, plural } from '../util.js';

export async function mount(el, params) {
  const q = new URLSearchParams(params);
  if (!q.has('kind') && !params.all) q.set('kind', 'flight');
  const data = await api('/segments?' + q.toString());
  const rows = data.segments;
  const setParam = (k, v) => { const p = new URLSearchParams(location.search); if (v) p.set(k, v); else p.delete(k); window.__flyGo('/flights' + (p.toString() ? '?' + p : ''), { replace: true }); };
  const yearSel = h('select.i', { 'aria-label': 'Year', onchange: (e) => setParam('year', e.target.value) }, h('option', { value: '' }, 'All years'),
    data.years.map((y) => { const o = h('option', { value: y }, y); if (String(y) === params.year) o.selected = true; return o; }));
  const kindSeg = h('div.seg', [['flight', 'Flights'], ['', 'All journeys']].map(([v, l]) => {
    const on = (params.kind || (params.all ? '' : 'flight')) === v;
    return h('button', { type: 'button', 'aria-pressed': on ? 'true' : 'false', onclick: () => { const p = new URLSearchParams(location.search); p.delete('kind'); if (v) p.delete('all'); else p.set('all', '1'); window.__flyGo('/flights?' + p, { replace: true }); } }, l);
  }));
  const extra = h('div.seg', [['schengen', 'Schengen-impacting'], ['planned', 'Planned']].map(([k, l]) => {
    const on = k === 'schengen' ? params.schengen === '1' : params.status === 'planned';
    return h('button', { type: 'button', 'aria-pressed': on ? 'true' : 'false', onclick: () => k === 'schengen' ? setParam('schengen', on ? '' : '1') : setParam('status', on ? '' : 'planned') }, l);
  }));
  const chips = [];
  if (params.airline) chips.push(h('button.chip', { onclick: () => setParam('airline', '') }, `Airline ${params.airline} ✕`));
  if (params.airport) chips.push(h('button.chip', { onclick: () => setParam('airport', '') }, `Airport ${params.airport} ✕`));
  if (params.country) chips.push(h('button.chip', { onclick: () => setParam('country', '') }, `Country ${params.country} ✕`));
  const total = rows.filter((s) => s.status === 'actual').reduce((a, s) => a + (s.distance_km || 0), 0);
  el.append(h('div.page-head', h('div', h('p.kicker', 'Travel · Flights'), h('h1', 'Flight log'),
    h('p.lede', `${plural(rows.length, params.all ? 'journey' : 'flight')}${total ? ' · ' + km(total) : ''}`)),
    link('/add', h('span.btn.primary', 'Add'))),
    h('div.row', kindSeg, yearSel, extra, ...chips));
  if (!rows.length) { el.append(h('div.empty', h('h3', 'Nothing here yet'), h('p', 'No journeys match these filters.'))); return; }
  let year = null;
  const board = h('div.board');
  for (const s of rows) {
    const y = s.dep_date.slice(0, 4);
    if (y !== year) { year = y; board.append(h('div.tl-year', y)); }
    board.append(row(s, data.airlines));
  }
  el.append(h('section.section', board));
}

export function row(s, airlines = {}) {
  const from = s.origin_airport || s.origin_place_name || s.origin_label;
  const to = s.dest_airport || s.dest_place_name || s.dest_label;
  return h('a', { href: BASE + `/flights/${s.id}` },
    h('div.date', h('b', d(s.dep_date, { year: false })), s.dep_time || ''),
    codes(from, to),
    h('div.meta', s.flight_number ? h('span.fn', s.flight_number) : h('span.fn', s.kind !== 'flight' ? s.kind.toUpperCase() : ''),
      [airlines[s.airline_iata], s.trip_name].filter(Boolean).join(' · ')),
    h('div.tail', s.status === 'planned' ? h('span.chip.planned.sch', 'Planned') : s.status === 'cancelled' ? h('span.chip', 'Cancelled') : null,
      confChip(s.confidence), s.distance_km ? h('span.small.muted.num', km(s.distance_km)) : null));
}
