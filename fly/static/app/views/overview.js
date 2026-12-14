// Overview: travel snapshot + globe, Schengen status, recent and upcoming trips, days returning, highlights, patterns.
import { addDays, api, BASE, countryName, d, h, km, link, n, plural, range, sectionHead } from '../util.js';
import { createGlobe } from '../globe.js';
import { returningList, ribbon, statusBlock } from '../schengenui.js';

export async function mount(el) {
  const [ov, map] = await Promise.all([api('/overview'), api('/map')]);
  const C = ov.countries;
  if (!ov.has_data) return empty(el, ov);
  const st = ov.stats;

  const mapSlot = h('div.map-slot');
  const side = h('div.side',
    h('div', h('p.kicker', `Today · ${d(ov.today, { weekday: true })}`), h('h1.sr', 'Overview')),
    statusBlock(ov.schengen),
  );
  el.append(h('section.ov-hero', mapSlot, side));
  const globe = createGlobe(mapSlot, { compact: true, spin: true, title: 'Your world',
    onSelect: (hit) => {
      if (hit.kind === 'airport' && hit.data.code) window.__flyGo(`/airports/${hit.data.code}`);
      else if (hit.kind === 'route') {
        const [a, b] = hit.id.split('|');
        window.__flyGo(`/routes/${a}-${b}`);
      } else if (hit.kind === 'country') window.__flyGo(`/countries/${(C[hit.id] && C[hit.id].slug) || hit.id.toLowerCase()}`);
    } });
  globe.update(map);
  mapSlot.append(h('div.globe-legend',
    h('span', h('i.lg-route'), 'Routes flown'), h('span', h('i.lg-visited'), 'Visited'), h('span', h('i.lg-transit'), 'Transit only'),
    h('span', h('i.lg-sch'), 'Schengen area')),
    h('div.globe-controls', link('/map', h('span.btn.small', 'Open map'))));

  // Snapshot
  const latest = ov.latest_trip, next = ov.next_trip;
  const strip = h('div.strip',
    tile('Flights recorded', n(st.flights), '/flights'),
    tile('Airports', n(st.airports), '/map'),
    tile('Countries', n(st.countries), '/map'),
    tile('Distance flown', st.distance_km ? h('span', n(st.distance_km), h('small', ' km')) : '—', '/stats'),
    latest ? tile('Latest trip', h('span', shortName(latest.name)), `/trips/${latest.id}`) : null,
    next ? tile('Next planned', h('span', shortName(next.name)), `/trips/${next.id}`) : null,
  );
  el.append(h('section.section', sectionHead('Snapshot', null), strip,
    st.distance_based_on < st.flights ? h('p.tiny.muted', `Distance from ${st.distance_based_on} of ${st.flights} flights (the rest have no airports yet).`) : null));

  // Trips: recent and upcoming
  const trips = h('div.grid2',
    h('div', h('p.kicker', 'Recent'), h('div.board-trips', ov.recent_trips.map(tripRow))),
    h('div', h('p.kicker', 'Upcoming'),
      ov.upcoming.length ? h('div', ov.upcoming.map(tripRow)) : h('p.muted.small', 'Nothing planned yet. ', link('/planner', 'Try the planner'), ' or ', link('/add?status=planned', 'add a planned flight'), '.'),
    ));
  el.append(h('section.section', sectionHead('Trips', null, link('/timeline', h('span.btn.small.ghost', 'Timeline →'))), trips));

  // Rolling window + days returning
  const rib = await api(`/schengen/ribbon?start=${addDays(ov.today, -240)}&end=${addDays(ov.today, 100)}`);
  el.append(h('section.section', sectionHead('Schengen: the rolling 180 days', null, link('/schengen', h('span.btn.small.ghost', 'Explain every day →'))),
    h('div.split',
      h('div', ribbon(rib, { onPick: (day) => window.__flyGo(`/schengen/day/${day}`), height: 140 })),
      h('div', h('p.kicker', 'Days returning'), h('p.small.muted', 'When old days stop counting, if you add no new travel.'), h('div', { class: 'stack' }, returningList(ov.schengen.returning, 9))))));

  // Highlights
  const hl = [];
  if (st.longest_flight) hl.push(['Longest flight', `${st.longest_flight.from} → ${st.longest_flight.to}`, km(st.longest_flight.km), `/flights/${st.longest_flight.id}`]);
  if (st.top_routes[0]) hl.push(['Most flown route', `${st.top_routes[0][0][0]} ↔ ${st.top_routes[0][0][1]}`, plural(st.top_routes[0][1], 'time'), `/routes/${st.top_routes[0][0][0]}-${st.top_routes[0][0][1]}`]);
  if (st.top_airports[0]) hl.push(['Most used airport', st.top_airports[0][0], plural(st.top_airports[0][1], 'flight'), `/airports/${st.top_airports[0][0]}`]);
  if (st.top_airlines[0]) hl.push(['Most flown airline', st.top_airlines[0][0], plural(st.top_airlines[0][1], 'flight'), `/flights?airline=${st.top_airlines[0][0]}`]);
  if (st.hours.known_flights) hl.push(['Time in the air', `${Math.round((st.hours.known_minutes + st.hours.estimated_minutes) / 60)} h`, st.hours.estimated_flights ? `${st.hours.estimated_flights} estimated from distance` : `from ${plural(st.hours.known_flights, 'timed flight')}`, '/stats']);
  if (hl.length) {
    el.append(h('section.section', sectionHead('Flight history', null, link('/stats', h('span.btn.small.ghost', 'All statistics →'))),
      h('div.dna', hl.map(([l, v, dd, href]) => h('a', { href: BASE + href }, h('p.l', l), h('p.v.mono', v), h('p.d', dd))))));
  }

  // Patterns
  if (ov.dna.length) {
    el.append(h('section.section', sectionHead('Patterns', null),
      h('div.dna', ov.dna.map((x) => {
        const v = x.kind === 'country' ? countryName(x.value, C) : x.value;
        const href = x.kind === 'country' ? `/countries/${C[x.value]?.slug || x.value.toLowerCase()}` : x.kind === 'airport' ? `/airports/${x.ref}` : x.kind === 'route' ? `/routes/${x.ref}` : null;
        return h(href ? 'a' : 'div', href ? { href: BASE + href } : null, h('p.l', x.label), h('p.v', v), x.detail ? h('p.d', x.detail) : null);
      }))));
  }
  if (ov.candidates_pending) {
    el.append(h('section.section', link('/inbox', h('div.notice.info', h('p', `${plural(ov.candidates_pending, 'import or AI candidate')} waiting for your approval.`)))));
  }
  return { destroy: () => globe.destroy() };
}

function tile(label, value, href) {
  return h('div', h('a', { href: BASE + href }, h('p.l', label), h('p.v', value)));
}
function shortName(name) { return name.split(' — ')[0]; }

export function tripRow(t) {
  const sd = t.schengen_days, sh = t.schengen_days_high;
  return h('a.trip-row', { href: BASE + `/trips/${t.id}` },
    h('div.when', h('b', t.start ? d(t.start, { year: false }) : '—'), t.start ? t.start.slice(0, 4) : ''),
    h('div', h('h3', t.name), h('p.route', (t.route || []).join(' · ') || (t.countries || []).join(' · '))),
    h('div.row', t.status === 'planned' ? h('span.chip.planned.sch', 'Planned') : null,
      sh ? h('span.chip.sch', sd === sh ? `${sd} Schengen` : `${sd}–${sh} Schengen`) : null,
      t.reviews ? h('span.chip.warn', 'Review') : null));
}

function empty(el, ov) {
  el.append(h('div.page-head', h('div', h('p.kicker', 'Fly'), h('h1', 'Your travel record starts here'),
    h('p.lede', 'Nothing is recorded yet. Add a flight, import your spreadsheet, or paste a JSON candidate from ChatGPT. Every number on this page will come from what you add.'))),
    h('div.row', link('/add', h('span.btn.primary', 'Add a flight')), link('/import', h('span.btn', 'Import a spreadsheet')),
      link('/inbox', h('span.btn', 'Paste AI / JSON')), link('/settings', h('span.btn.ghost', 'Set your travel profile'))),
    h('section.section', statusBlock(ov.schengen)));
}
