// The map page: globe or flat map, year/airline filters, and a side panel for whatever you select.
import { api, BASE, bars, clear, countryHref, countryName, d, h, km, link, n, plural } from '../util.js';
import { createGlobe } from '../globe.js';
import { airportSummary } from './airport.js';
import { routeSummary } from './route.js';
import { countrySummary } from './country.js';

export async function mount(el, params) {
  el.classList.add('full');
  const state = { year: params.year || '', airline: params.airline || '', planned: params.planned === '1', mode: params.mode || 'globe', sel: params.sel || '' };
  const stage = h('div.stage');
  const panel = h('aside.panel', { 'aria-live': 'polite' });
  el.append(h('div.map-page', stage, panel));
  const meta = await api('/countries');
  const C = meta.all;
  const globe = createGlobe(stage, { mode: state.mode, title: 'Travel map', onSelect: (hit) => select(hit.kind, hit.kind === 'airport' ? hit.data.code : hit.id, false) });

  const years = h('div.years', { role: 'group', 'aria-label': 'Year' });
  const airlineSel = h('select.i', { 'aria-label': 'Airline', onchange: (e) => { state.airline = e.target.value; load(); } });
  const modeBtn = h('button.btn.small', { type: 'button', onclick: () => { state.mode = state.mode === 'globe' ? 'flat' : 'globe'; globe.setMode(state.mode); modeBtn.textContent = state.mode === 'globe' ? 'Flat map' : 'Globe'; sync(); } }, state.mode === 'globe' ? 'Flat map' : 'Globe');
  const schBtn = h('button.btn.small', { type: 'button', 'aria-pressed': 'true', onclick: () => { const on = schBtn.getAttribute('aria-pressed') !== 'true'; schBtn.setAttribute('aria-pressed', on ? 'true' : 'false'); globe.setSchengen(on); } }, 'Schengen outline');
  const plBtn = h('button.btn.small', { type: 'button', 'aria-pressed': state.planned ? 'true' : 'false', onclick: () => { state.planned = !state.planned; plBtn.setAttribute('aria-pressed', state.planned ? 'true' : 'false'); load(); } }, 'Show planned');
  stage.append(h('div.globe-controls', modeBtn, schBtn, plBtn, h('button.btn.small', { type: 'button', 'aria-label': 'Zoom in', onclick: () => globe.zoom(1.4) }, '+'), h('button.btn.small', { type: 'button', 'aria-label': 'Zoom out', onclick: () => globe.zoom(1 / 1.4) }, '−')),
    h('div.map-filters', years, airlineSel),
    h('div.globe-legend', h('span', h('i.lg-route'), 'Routes'), h('span', h('i.lg-visited'), 'Visited'), h('span', h('i.lg-repeat'), 'Repeatedly'), h('span', h('i.lg-transit'), 'Transit only'), h('span', h('i.lg-home'), 'Home'), h('span', h('i.lg-sch'), 'Schengen')));

  let data;
  async function load() {
    const q = new URLSearchParams();
    if (state.year) q.set('year', state.year);
    if (state.airline) q.set('airline', state.airline);
    if (state.planned) q.set('planned', '1');
    data = await api('/map?' + q);
    globe.update(data);
    if (!years.childElementCount) {
      const mk = (y, label) => h('button', { type: 'button', 'aria-pressed': String(y) === String(state.year) ? 'true' : 'false', onclick: (e) => {
        state.year = y; years.querySelectorAll('button').forEach((b) => b.setAttribute('aria-pressed', b === e.currentTarget ? 'true' : 'false')); load(); } }, label);
      years.append(mk('', 'All'), ...data.years.map((y) => mk(y, String(y))));
      airlineSel.append(h('option', { value: '' }, 'All airlines'), ...data.airlines.map((a) => { const o = h('option', { value: a }, a); if (a === state.airline) o.selected = true; return o; }));
    }
    sync();
    if (state.sel) { const [k, id] = state.sel.split(':'); select(k, id, true); } else overview();
  }

  function sync() {
    const p = new URLSearchParams();
    if (state.year) p.set('year', state.year);
    if (state.airline) p.set('airline', state.airline);
    if (state.planned) p.set('planned', '1');
    if (state.mode !== 'globe') p.set('mode', state.mode);
    if (state.sel) p.set('sel', state.sel);
    history.replaceState({}, '', BASE + '/map' + (p.toString() ? '?' + p : ''));
  }

  function overview() {
    clear(panel);
    const nodes = [...data.nodes].sort((a, b) => b.visits - a.visits);
    const label = Object.fromEntries(data.nodes.map((x) => [x.id, x.code || x.label]));
    const routes = [...data.edges].sort((a, b) => b.count - a.count);
    const airports = nodes.filter((x) => x.code);
    const countries = Object.entries(data.countries).filter(([, s]) => s !== 'home');
    panel.append(h('p.kicker', state.year ? `${state.year}` : 'All time'), h('h2', nodes.length ? `${plural(airports.length, 'airport')}, ${plural(routes.length, 'route')}` : 'Nothing to show'),
      h('p.small.muted', `${plural(countries.length, 'country', 'countries')} outside home · ${km(routes.reduce((a, e) => a + e.km * e.count, 0))}`),
      h('hr.rule'), h('p.kicker', 'Airports'), bars(nodes.slice(0, 12).map((x) => [x.code || x.label, x.visits]), { href: (k) => /^[A-Z]{3}$/.test(k) ? `/airports/${k}` : '/timeline' }),
      h('hr.rule'), h('p.kicker', 'Routes'), bars(routes.slice(0, 10).map((e) => [`${label[e.a]} ↔ ${label[e.b]}`, e.count]), { href: (k) => { const [a, b] = k.split(' ↔ '); return /^[A-Z]{3}$/.test(a) && /^[A-Z]{3}$/.test(b) ? `/routes/${a}-${b}` : '/timeline'; } }),
      h('hr.rule'), h('p.kicker', 'Countries'), h('div.row', countries.map(([c, s]) => link(countryHref(c, C), h('span.chip' + (s === 'transit' ? '.planned' : ''), countryName(c, C), s === 'transit' ? ' · transit' : '')))),
      h('p.small.muted', 'Click an airport, a route or a country on the map.'));
  }

  async function select(kind, id, fly = true) {
    if (!id) return;
    state.sel = `${kind}:${id}`;
    sync();
    globe.select(kind, kind === 'route' ? id : kind === 'airport' ? id : id, { fly });
    clear(panel).append(h('p.loading', 'Loading…'));
    const back = h('button.btn.small.ghost', { onclick: () => { state.sel = ''; globe.select(null); sync(); overview(); } }, '← All');
    try {
      if (kind === 'airport') { const r = await api(`/airports/${id}`); clear(panel).append(back, airportSummary(r, C, true)); }
      else if (kind === 'route') { const [a, b] = id.split('|'); const r = await api(`/routes/${a}/${b}`); clear(panel).append(back, routeSummary(r, true)); }
      else if (kind === 'country') { const r = await api(`/countries/${id}`); clear(panel).append(back, countrySummary(r, C, true)); }
    } catch (e) { clear(panel).append(back, h('p.muted', e.message)); }
  }

  await load();
  return { destroy: () => { globe.destroy(); el.classList.remove('full'); } };
}
