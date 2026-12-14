// Year in review.
import { api, BASE, countryHref, countryName, d, h, km, link, monthName, n, plural, sectionHead } from '../util.js';
import { createGlobe } from '../globe.js';

export async function mount(el, params) {
  const y = Number(params.year) || new Date().getFullYear();
  const [r, map] = await Promise.all([api(`/year/${y}`), api(`/map?year=${y}`)]);
  const C = r.countries_info;
  el.append(h('div.page-head', h('div', h('p.kicker', 'Insights · Year in review'), h('h1', `${y} in travel`)),
    h('div.seg', r.years.slice(0, 10).map((x) => link(`/year/${x}`, h('span', x === y ? { 'aria-current': 'page' } : {}, String(x)))))));
  if (!r.flights && !r.countries.length) { el.append(h('div.empty', h('h3', `Nothing recorded in ${y}`))); return; }
  const slot = h('div.map-slot');
  slot.style.height = '380px'; slot.style.position = 'relative'; slot.style.borderRadius = '14px'; slot.style.overflow = 'hidden'; slot.style.border = '1px solid var(--line)';
  el.append(slot);
  const g = createGlobe(slot, { compact: true, title: String(y), onSelect: (hit) => { if (hit.kind === 'airport' && hit.data.code) window.__flyGo(`/airports/${hit.data.code}`); } });
  g.update(map);
  el.append(h('div.strip.section',
    t('Flights', n(r.flights)), t('Distance', h('span', n(r.km), h('small', ' km'))), t('Airports', r.airports.length), t('Countries', r.countries.length),
    t('New airports', r.new_airports.length), t('New countries', r.new_countries.length),
    r.days_abroad != null ? t('Days abroad', r.days_abroad) : null, t('Schengen days', r.schengen_days)));
  const months = h('div.months', r.by_month.map((v, i) => { const max = Math.max(1, ...r.by_month); const b = h('i'); b.style.height = `${(v / max) * 100}%`; return h('div.m', { title: `${monthName(i + 1)}: ${v}` }, b, h('span', monthName(i + 1).slice(0, 1))); }));
  el.append(h('div.grid2.section',
    h('div', h('p.kicker', 'Flights by month'), months, r.busiest_month ? h('p.small.ink2', `Busiest: ${r.busiest_month[0]} (${plural(r.busiest_month[1], 'flight')})`) : null),
    h('div.stack', r.top_airline ? h('p', h('span.kicker', 'Most used airline'), h('br'), h('b', `${r.top_airline[0]} ${r.airline_names[r.top_airline[0]] ? '· ' + r.airline_names[r.top_airline[0]] : ''}`), ` · ${plural(r.top_airline[1], 'flight')}`) : null,
      r.longest ? h('p', h('span.kicker', 'Longest flight'), h('br'), link(`/flights/${r.longest.id}`, `${r.longest.from} → ${r.longest.to}`), ` · ${km(r.longest.km)}`) : null)));
  el.append(h('div.grid2.section',
    h('div', h('p.kicker', 'New airports'), h('div.row', r.new_airports.map((a) => link(`/airports/${a}`, h('span.chip.route', a))), r.new_airports.length ? null : h('span.muted.small', 'None new'))),
    h('div', h('p.kicker', 'Countries'), h('div.row', r.countries.map((c) => link(countryHref(c, C), h('span.chip' + (r.new_countries.includes(c) ? '.route' : ''), countryName(c, C), r.new_countries.includes(c) ? ' · new' : '')))))));
  return { destroy: () => g.destroy() };
}
const t = (l, v) => h('div', h('p.l', l), h('p.v', v));
