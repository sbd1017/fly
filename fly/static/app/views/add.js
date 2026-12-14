// Quick add: one journey (flight by default), optionally into a new or existing trip.
import { api, BASE, h, link } from '../util.js';
import { segmentEditor } from '../forms.js';

export async function mount(el, params) {
  const { trips } = await api('/trips');
  const preset = { status: params.status || 'actual', trip_id: params.trip ? Number(params.trip) : null, kind: params.kind || 'flight',
    dep_date: params.date || undefined, origin_airport: params.from, dest_airport: params.to };
  el.append(h('div.page-head', h('div', h('p.kicker', 'Data · Add'), h('h1', preset.status === 'planned' ? 'Add a planned journey' : 'Add a journey'),
    h('p.lede', 'Only the date is required. A flight number alone is enough for an old flight; add airports and times when you find them. The Schengen effect is shown before you save.'))),
    h('div.row', link('/import', h('span.btn.small.ghost', 'Import a spreadsheet instead')), link('/inbox', h('span.btn.small.ghost', 'Paste AI / JSON'))));
  el.append(segmentEditor(preset, {
    trips: trips.map((t) => ({ id: t.id, name: t.name })),
    onSaved: (r) => window.__flyGo(`/flights/${r.id}`),
  }));
}
