// Needs review: everything with an open question, in one list.
import { api, BASE, d, h, icon, link, notice, plural, sectionHead } from '../util.js';

const KIND = { unknown_transit: 'Layover: immigration unknown', unpaired_entry: 'Entry without exit', unpaired_exit: 'Exit without entry',
  missing_place: 'Missing destination', missing_date: 'Missing date', future_actual: 'Future date not marked planned',
  needs_review: 'Marked needs review', partial: 'Partial record', missing_airports: 'Airports missing',
  stay_conflict: 'Stay contradicted by journeys' };

export async function mount(el) {
  const r = await api('/review');
  el.append(h('div.page-head', h('div', h('p.kicker', 'Data · Needs review'), h('h1', r.items.length ? `${plural(r.items.length, 'item')} to look at` : 'Nothing to review'),
    h('p.lede', 'Unknowns stay unknown until you answer them; the Schengen figures show a range meanwhile.'))));
  if (r.candidates_pending) el.append(h('div.section', link('/inbox', notice('info', `${plural(r.candidates_pending, 'candidate')} waiting in the inbox`))));
  const groups = {};
  for (const i of r.items) (groups[i.kind] ||= []).push(i);
  for (const [k, items] of Object.entries(groups)) {
    el.append(h('section.section', sectionHead(KIND[k] || k, null), h('div.stack', items.map((i) => h('div.spread',
      h('p', i.day ? h('span.mono.small', d(i.day) + ' · ') : null, i.message),
      h('div.row', i.trip_id ? link(`/trips/${i.trip_id}`, h('span.btn.small', 'Open trip')) : null, i.segment_id ? link(`/flights/${i.segment_id}`, h('span.btn.small.ghost', 'Journey')) : null))))));
  }
  if (r.layovers.length) el.append(h('section.section', sectionHead('Layovers without a full answer', null), h('div.stack', r.layovers.map((l) =>
    h('div.spread', h('p', `${d(l.in.date)} · ${l.where} · ${l.in.from} → ${l.where} → ${l.out.to}`), link(`/trips/${l.trip_id}`, h('span.btn.small', 'Answer')))))));
}
