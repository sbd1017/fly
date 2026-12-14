// A country: trips, days, airports, routes and timeline. Visited / EU / Schengen are shown as separate facts.
import { api, bars, countryName, d, h, link, n, plural, range, sectionHead } from '../util.js';

const STATUS = { home: 'Home', visited: 'Visited', repeat: 'Visited repeatedly', transit: 'Airport transit only', never: 'Never visited' };

export async function mount(el, params) {
  const [r, meta] = await Promise.all([api(`/countries/${params.key}`), api('/countries')]);
  document.title = `${r.country.name} · Fly`;
  el.append(countrySummary(r, meta.all, false));
  if (r.days_by_year.length) {
    const max = Math.max(...r.days_by_year.map((x) => x[1]));
    el.append(h('section.section', sectionHead('Days by year', null), bars(r.days_by_year.map(([y, k]) => [String(y), k]), { cls: r.zone.schengen ? 'sch' : '' })));
  }
  if (r.segments.length) el.append(h('section.section', sectionHead('Timeline', 'Journeys to and from'), h('div.stack', r.segments.map((s) =>
    h('p.small', h('span.mono', d(s.date) + ' '), link(`/flights/${s.id}`, `${s.flight_number || s.kind} ${s.from || '?'} → ${s.to || '?'}`), s.trip_name ? h('span.muted', ' · ' + s.trip_name) : null)))));
}

export function countrySummary(r, C, compact) {
  const c = r.country;
  const wrap = h('div');
  const membership = r.memberships.map((m) => `${m.zone === 'SCHENGEN' ? 'Schengen' : 'EU'} from ${d(m.valid_from)}${m.valid_to ? ' until ' + d(m.valid_to) : ''}`);
  wrap.append(h(compact ? 'div' : 'div.page-head', h('div', h('p.kicker', `${c.code} · ${STATUS[r.status] || r.status}`), h(compact ? 'h2' : 'h1', c.name),
    h('div.row', r.zone.schengen ? h('span.chip.sch', 'Schengen member') : h('span.chip', 'Not in Schengen'), r.zone.eu ? h('span.chip', 'EU member') : h('span.chip', 'Not in the EU'),
      r.home ? h('span.chip', 'Home') : null)),
    compact ? link(`/countries/${c.slug}`, h('span.btn.small', 'Country page →')) : null));
  if (membership.length && !compact) wrap.append(h('p.small.muted', membership.join(' · ')));
  if (r.status === 'never') { wrap.append(h('p.muted', 'Not in your records.')); return wrap; }
  wrap.append(h('div.facts', fact('Trips', r.trips.length), fact('Recorded days', r.days), fact('First visit', d(r.first)), fact('Latest visit', d(r.latest)), fact('Flights', r.flights)));
  if (r.airports.length) wrap.append(h('hr.rule'), h('p.kicker', 'Airports used'), bars(r.airports, { href: (k) => `/airports/${k}` }));
  if (r.routes.length) wrap.append(h('hr.rule'), h('p.kicker', 'Routes'), bars(r.routes.slice(0, 10).map(([[a, b], k]) => [`${a} → ${b}`, k]), { href: (k) => `/routes/${k.replace(' → ', '-')}` }));
  if (r.trips.length) wrap.append(h('hr.rule'), h('p.kicker', 'Trips'), h('div.stack', r.trips.slice(0, compact ? 8 : 100).map((t) => h('p', link(`/trips/${t.id}`, t.name), h('span.small.muted', ' · ' + range(t.start, t.end))))));
  return wrap;
}
const fact = (l, v) => h('div', h('p.l', l), h('p.v', String(v ?? '—')));
