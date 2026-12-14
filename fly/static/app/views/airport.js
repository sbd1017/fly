// An airport: your personal history with it.
import { api, bars, countryHref, countryName, d, dur, h, link, plural, sectionHead } from '../util.js';
import { row } from './flights.js';

export async function mount(el, params) {
  const [r, meta] = await Promise.all([api(`/airports/${params.code}`), api('/countries')]);
  document.title = `${r.airport.iata} · Fly`;
  el.append(airportSummary(r, meta.all, false));
  if (r.segments.length) el.append(h('section.section', sectionHead('Journeys', `Every time through ${r.iata}`), h('div.board', r.segments.map((s) => row({ ...s, dep_date: s.date, dep_time: s.time, origin_label: s.from, dest_label: s.to, distance_km: s.km, flight_number: s.flight_number })))));
}

export function airportSummary(r, C, compact) {
  const a = r.airport;
  const wrap = h('div');
  wrap.append(h(compact ? 'div' : 'div.detail-head', h('div', h('p.kicker', `${a.icao || ''} · ${countryName(a.country, C)} · ${a.tz} ${r.offset}`),
    h(compact ? 'h2' : 'div.code', a.iata), h('p.name', a.name), h('p.small.muted', `${a.lat.toFixed(4)}°, ${a.lon.toFixed(4)}° · ${a.city || ''}`)),
    compact ? link(`/airports/${a.iata}`, h('span.btn.small', 'Airport page →')) : h('div.row', r.zone.schengen ? h('span.chip.sch', 'Schengen') : h('span.chip', 'Outside Schengen'), r.zone.eu ? h('span.chip', 'EU') : null)));
  if (!r.flights && !r.planned.length) { wrap.append(h('p.muted', 'Not in your history yet.')); return wrap; }
  wrap.append(h('div.facts', fact('First recorded visit', d(r.first)), fact('Latest visit', d(r.latest)), fact('Flights', r.flights),
    fact('Arrivals', r.arrivals), fact('Departures', r.departures), r.avg_connection_minutes != null ? fact('Average connection', dur(r.avg_connection_minutes)) : null,
    r.connections ? fact('Connections here', r.connections) : null));
  if (r.routes.length) wrap.append(h('hr.rule'), h('p.kicker', 'Routes used'), bars(r.routes.slice(0, compact ? 8 : 20), { href: (k) => `/routes/${[a.iata, k].join('-')}`, label: (k) => `${a.iata} ↔ ${k}` }));
  if (r.airlines.length) wrap.append(h('hr.rule'), h('p.kicker', 'Airlines'), bars(r.airlines, { href: (k) => `/flights?airline=${k}&airport=${a.iata}` }));
  if (r.countries.length) wrap.append(h('hr.rule'), h('p.kicker', 'Countries connected'), h('div.row', r.countries.map(([c, k]) => link(countryHref(c, C), h('span.chip', `${countryName(c, C)} ${k}`)))));
  if (r.trips.length) wrap.append(h('hr.rule'), h('p.kicker', 'Trips'), h('div.stack', r.trips.slice(0, compact ? 8 : 50).map((t) => h('p', link(`/trips/${t.id}`, t.name)))));
  if (r.planned.length) wrap.append(h('hr.rule'), h('p.kicker', 'Planned'), ...r.planned.map((s) => h('p.small', link(`/flights/${s.id}`, `${d(s.date)} ${s.flight_number || ''} ${s.from} → ${s.to}`))));
  return wrap;
}
const fact = (l, v) => h('div', h('p.l', l), h('p.v', String(v ?? '—')));
