// Statistics and patterns, all from stored records. Each figure says what it rests on when data may be missing.
import { api, BASE, bars, countryHref, countryName, d, dur, h, km, link, monthName, n, plural, sectionHead } from '../util.js';

export async function mount(el, params) {
  const q = params.year ? `?year=${params.year}` : '';
  const s = await api('/stats' + q);
  const C = s.countries, AL = s.airline_names;
  el.append(h('div.page-head', h('div', h('p.kicker', 'Insights · Statistics'), h('h1', params.year ? `Travel in ${params.year}` : 'All-time statistics')),
    h('div.seg', link('/stats', h('span', params.year ? {} : { 'aria-current': 'page' }, 'All time')), ...s.years.slice(0, 8).map((y) => link(`/stats?year=${y}`, h('span', String(y) === params.year ? { 'aria-current': 'page' } : {}, String(y)))))));
  if (!s.flights && !s.segments) { el.append(h('div.empty', h('h3', 'No journeys yet'), h('p', 'Statistics appear as you add history.'))); return; }
  const hours = s.hours.known_minutes + s.hours.estimated_minutes;
  el.append(h('div.strip',
    tile('Flights', n(s.flights)), tile('Countries', n(s.country_codes.length)), tile('Airports', n(s.airports)), tile('Unique routes', n(s.routes)),
    tile('Airlines', n(s.airlines)), tile('Distance', h('span', n(s.distance_km), h('small', ' km'))),
    tile('Time in the air', hours ? h('span', `~${Math.round(hours / 60)}`, h('small', ' h')) : '—')),
    h('p.tiny.muted', [
      s.distance_based_on < s.flights ? `Distance from ${s.distance_based_on} of ${s.flights} flights (others lack airports).` : null,
      s.hours.estimated_flights ? `Hours: ${s.hours.known_flights} timed, ${s.hours.estimated_flights} estimated from distance (${'800 km/h + 30 min'}), ${s.hours.no_data} without data.` : null,
      `About ${(s.distance_km / 40075).toFixed(2)}× round the Earth.`].filter(Boolean).join(' ')));

  el.append(h('div.grid2.section',
    h('div', h('p.kicker', 'Most used airports'), bars(s.top_airports, { href: (k) => `/airports/${k}` })),
    h('div', h('p.kicker', 'Most flown routes (both directions)'), bars(s.top_routes.map(([[a, b], k]) => [`${a} ↔ ${b}`, k]), { href: (k) => `/routes/${k.replace(' ↔ ', '-')}` }))));
  el.append(h('div.grid2.section',
    h('div', h('p.kicker', 'Airlines'), bars(s.top_airlines, { href: (k) => `/flights?airline=${k}`, label: (k) => `${k} ${AL[k] ? '· ' + AL[k] : ''}` })),
    h('div', h('p.kicker', 'Recorded days by country'), bars(s.country_days.filter(([c]) => c !== s.home).slice(0, 12), { href: (k) => countryHref(k, C), label: (k) => countryName(k, C) }))));

  const months = h('div.months', Array.from({ length: 12 }, (_, i) => {
    const v = (s.by_month.find((x) => x[0] === i + 1) || [0, 0])[1];
    const max = Math.max(1, ...s.by_month.map((x) => x[1]));
    const bar = h('i'); bar.style.height = `${(v / max) * 100}%`;
    return h('div.m', { title: `${monthName(i + 1)}: ${plural(v, 'flight')}` }, bar, h('span', monthName(i + 1).slice(0, 1)));
  }));
  el.append(h('div.grid2.section',
    h('div', h('p.kicker', 'Flights by month'), months),
    h('div', h('p.kicker', 'Flights by year'), bars(s.by_year.map(([y, k]) => [String(y), k]), { href: (k) => `/year/${k}` }))));

  const facts = [];
  if (s.longest_flight) facts.push(['Longest flight', `${s.longest_flight.from} → ${s.longest_flight.to}`, `${km(s.longest_flight.km)} · ${d(s.longest_flight.date)}`, `/flights/${s.longest_flight.id}`]);
  if (s.shortest_flight) facts.push(['Shortest flight', `${s.shortest_flight.from} → ${s.shortest_flight.to}`, `${km(s.shortest_flight.km)} · ${d(s.shortest_flight.date)}`, `/flights/${s.shortest_flight.id}`]);
  if (s.longest_trips[0]) facts.push(['Longest trip', s.longest_trips[0].name, plural(s.longest_trips[0].nights, 'night'), `/trips/${s.longest_trips[0].id}`]);
  if (s.by_year.length) { const [y, k] = [...s.by_year].sort((a, b) => b[1] - a[1])[0]; facts.push(['Most travelled year', String(y), plural(k, 'flight'), `/year/${y}`]); }
  if (s.countries_by_trips[0]) facts.push(['Most visited country', countryName(s.countries_by_trips[0][0], C), plural(s.countries_by_trips[0][1], 'trip'), countryHref(s.countries_by_trips[0][0], C)]);
  el.append(h('section.section', sectionHead('Records', null), h('div.dna', facts.map(([l, v, dd, href]) => h('a', { href: BASE + href }, h('p.l', l), h('p.v', v), h('p.d', dd))))));

  el.append(h('div.grid2.section',
    h('div', h('p.kicker', 'Days abroad by year'), s.home ? bars(s.abroad_by_year.map(([y, k]) => [String(y), k])) : h('p.small.muted', 'Set your home country in Settings.')),
    h('div', h('p.kicker', 'Schengen days by year (certain)'), s.schengen_days_by_year.length ? bars(s.schengen_days_by_year.map(([y, k]) => [String(y), k]), { cls: 'sch' }) : h('p.small.muted', 'None.'))));
  if (s.dna.length) el.append(h('section.section', sectionHead('Patterns', null), h('div.dna', s.dna.map((x) => h('div', h('p.l', x.label), h('p.v', x.kind === 'country' ? countryName(x.value, C) : x.value), x.detail ? h('p.d', x.detail) : null)))));
}
const tile = (l, v) => h('div', h('p.l', l), h('p.v', v));
