// A route (directional): every flight on it.
import { api, bars, d, dur, h, km, link, plural, sectionHead } from '../util.js';
import { row } from './flights.js';

export async function mount(el, params) {
  const r = await api(`/routes/${params.a}/${params.b}`);
  document.title = `${r.from}→${r.to} · Fly`;
  el.append(routeSummary(r, false));
  if (r.flights.length) el.append(h('section.section', sectionHead('Flights', `${r.from} → ${r.to}`), h('div.board', r.flights.map((s) => row({ ...s, dep_date: s.date, dep_time: s.time, origin_label: s.from, dest_label: s.to, distance_km: s.km })))));
}

export function routeSummary(r, compact) {
  const wrap = h('div');
  wrap.append(h(compact ? 'div' : 'div.detail-head', h('div', h('p.kicker', `Route · ${km(r.km_each)} great-circle`),
    h(compact ? 'h2' : 'div.code', r.from, h('span.to', '→'), r.to), h('p.name', `${r.a.city || r.a.name} to ${r.b.city || r.b.name}`)),
    h('div.row', link(`/routes/${r.to}-${r.from}`, h('span.btn.small', `Reverse: ${r.reverse_times}×`)), compact ? link(`/routes/${r.from}-${r.to}`, h('span.btn.small', 'Route page →')) : null)));
  if (!r.times) { wrap.append(h('p.muted', 'Never flown in this direction.')); return wrap; }
  wrap.append(h('div.facts', fact('Times flown', r.times), fact('First', d(r.first)), fact('Latest', d(r.latest)), fact('Total distance', km(r.km_total)),
    r.avg_minutes ? fact('Typical time', dur(r.avg_minutes)) : null));
  if (r.airlines.length) wrap.append(h('hr.rule'), h('p.kicker', 'Airlines'), bars(r.airlines, { href: (k) => `/flights?airline=${k}` }));
  if (r.trips.length) wrap.append(h('hr.rule'), h('p.kicker', 'Trips'), h('div.stack', r.trips.map((t) => h('p', link(`/trips/${t.id}`, t.name)))));
  if (compact && r.flights.length) wrap.append(h('hr.rule'), h('p.kicker', 'Flights'), ...r.flights.slice(0, 12).map((s) => h('p.small', link(`/flights/${s.id}`, `${d(s.date)} · ${s.flight_number || 'flight'}`))));
  return wrap;
}
const fact = (l, v) => h('div', h('p.l', l), h('p.v', String(v ?? '—')));
