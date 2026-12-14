// Audit log: every consequential change, with its Schengen effect.
import { api, h, sectionHead } from '../util.js';
import { auditList } from './flight.js';

export async function mount(el, params) {
  const q = new URLSearchParams(params);
  const r = await api('/audit?' + q);
  const setParam = (k, v) => { const p = new URLSearchParams(location.search); if (v) p.set(k, v); else p.delete(k); window.__flyGo('/audit' + (p.toString() ? '?' + p : ''), { replace: true }); };
  el.append(h('div.page-head', h('div', h('p.kicker', 'Data · Audit log'), h('h1', 'Changes'), h('p.lede', 'Append-only. The latest 300 entries.'))),
    h('div.row', h('div.seg', [['', 'All'], ['segment', 'Journeys'], ['trip', 'Trips'], ['border_event', 'Border events'], ['connection', 'Layovers'], ['candidate', 'Imports']].map(([v, l]) =>
      h('button', { type: 'button', 'aria-pressed': (params.entity || '') === v ? 'true' : 'false', onclick: () => setParam('entity', v) }, l))),
      h('div.seg', h('button', { type: 'button', 'aria-pressed': params.schengen === '1' ? 'true' : 'false', onclick: () => setParam('schengen', params.schengen === '1' ? '' : '1') }, 'Schengen-affecting'))),
    h('section.section', r.rows.length ? auditList(r.rows) : h('p.muted', 'No changes yet.')));
}
