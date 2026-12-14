// Trips: every broader journey, newest first, with filters.
import { api, BASE, h, link, plural } from '../util.js';
import { tripRow } from './overview.js';

export async function mount(el, params) {
  const q = new URLSearchParams(params);
  const data = await api('/trips?' + q);
  const setParam = (k, v) => { const p = new URLSearchParams(location.search); if (v) p.set(k, v); else p.delete(k); window.__flyGo('/trips' + (p.toString() ? '?' + p : ''), { replace: true }); };
  const years = [...new Set(data.trips.map((t) => (t.start || '').slice(0, 4)).filter(Boolean))].sort().reverse();
  el.append(h('div.page-head', h('div', h('p.kicker', 'Travel · Trips'), h('h1', 'Trips'), h('p.lede', plural(data.trips.length, 'trip'))),
    h('div.row', link('/add', h('span.btn.primary', 'Add journey')))),
    h('div.row',
      h('div.seg', [['', 'All'], ['actual', 'Past'], ['planned', 'Planned']].map(([v, l]) => h('button', { type: 'button', 'aria-pressed': (params.status || '') === v ? 'true' : 'false', onclick: () => setParam('status', v) }, l))),
      h('select.i', { 'aria-label': 'Year', onchange: (e) => setParam('year', e.target.value) }, h('option', { value: '' }, 'All years'),
        years.map((y) => { const o = h('option', { value: y }, y); if (y === params.year) o.selected = true; return o; })),
      h('div.seg', h('button', { type: 'button', 'aria-pressed': params.schengen === '1' ? 'true' : 'false', onclick: () => setParam('schengen', params.schengen === '1' ? '' : '1') }, 'Schengen-impacting')),
      params.country ? h('button.chip', { onclick: () => setParam('country', '') }, `${params.country} ✕`) : null));
  if (!data.trips.length) { el.append(h('div.empty', h('h3', 'No trips'), h('p', 'Trips are created when you add journeys or import.'))); return; }
  let year = null;
  const list = h('div');
  for (const t of data.trips) {
    const y = (t.start || '').slice(0, 4) || 'Undated';
    if (y !== year) { year = y; list.append(h('div.tl-year', y)); }
    list.append(tripRow(t));
  }
  el.append(h('section.section', list));
}
