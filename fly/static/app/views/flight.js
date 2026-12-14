// One journey: what happened, its border effect, evidence, history on the same route, and editing.
import { api, BASE, clear, confChip, d, dur, h, icon, km, link, notice, plural, post, toast } from '../util.js';
import { segmentEditor } from '../forms.js';
import { evidenceBlock } from './trip.js';

export async function mount(el, params) {
  const s = await api(`/segments/${params.id}`);
  const { trips } = await api('/trips');
  render(el, s, trips);
}

function render(el, s, trips) {
  clear(el);
  document.title = `${s.flight_number || s.kind} ${s.origin_label || '?'}→${s.dest_label || '?'} · Fly`;
  const from = s.origin_airport || s.origin_place_name || '???', to = s.dest_airport || s.dest_place_name || '???';
  const isCode = (x) => /^[A-Z]{3}$/.test(x);
  const title = h('div.code', isCode(from) ? link(`/airports/${from}`, from) : h('span', from), h('span.to', '→'), isCode(to) ? link(`/airports/${to}`, to) : h('span', to));
  if (!isCode(from) || !isCode(to)) title.classList.add('small-code');
  el.append(h('div.detail-head',
    h('div', h('p.kicker', `${s.kind === 'flight' ? 'Flight' : s.kind} · ${d(s.dep_date, { weekday: true })}`), title,
      h('p.name', [s.origin_airport_name || s.origin_place_name, s.dest_airport_name || s.dest_place_name].filter(Boolean).join(' to '))),
    h('div.row', s.status === 'planned' ? h('span.chip.planned.sch', 'Planned') : null, confChip(s.confidence),
      s.kind === 'flight' ? link(`/compensation/${s.id}`, h('span.btn.small.ghost', 'Compensation')) : null,
      h('button.btn', { onclick: () => edit(el, s, trips) }, icon('edit'), 'Edit'))));

  const facts = [
    ['Flight', s.flight_number ? h('span.mono', s.flight_number) : '—'],
    s.operating_flight_number ? ['Operated as', h('span.mono', s.operating_flight_number)] : null,
    ['Departs', `${s.dep_time || '—'} ${s.dep_offset ? '(' + s.dep_offset + ')' : ''}`, d(s.dep_date)],
    ['Arrives', `${s.arr_time || '—'} ${s.arr_offset ? '(' + s.arr_offset + ')' : ''}`, s.arr_date ? d(s.arr_date) : ''],
    s.actual_dep_time || s.actual_arr_time ? ['Actual', `${s.actual_dep_time || '—'} → ${s.actual_arr_time || '—'}`] : null,
    ['Duration', s.minutes != null ? dur(s.minutes) + (s.minutes_estimated ? ' (estimated)' : '') : '—'],
    ['Distance', s.distance_km ? km(s.distance_km) : '—'],
    ['Aircraft', s.aircraft_type || '—'], s.registration ? ['Registration', h('span.mono', s.registration)] : null,
    ['Seat', s.seat || '—'], s.cabin ? ['Cabin', s.cabin.replace('_', ' ')] : null,
    s.booking_reference ? ['Booking ref', h('span.mono', s.booking_reference)] : null,
    s.dep_terminal || s.dep_gate ? ['Departure', `Terminal ${s.dep_terminal || '—'} · Gate ${s.dep_gate || '—'}`] : null,
    ['Trip', s.trip_id ? link(`/trips/${s.trip_id}`, s.trip_name) : h('span.muted', 'Not in a trip')],
  ].filter(Boolean);
  el.append(h('section.section', h('div.facts', facts.map(([l, v, sub]) => h('div', h('p.l', l), h('p.v', v), sub ? h('p.small.muted', sub) : null)))));
  if (s.notes) el.append(h('section.section', h('p.kicker', 'Notes'), h('p.ink2', s.notes)));

  // Border / Schengen
  const sch = h('section.section', h('header', h('div', h('p.kicker', 'Schengen'), h('h2', 'Border crossings on this journey'))));
  if (s.reviews.length) sch.append(...s.reviews.map((r) => notice('warn', 'Needs an answer', h('p.small', r.message))));
  if (!s.crossings.length && !s.events.length) sch.append(h('p.muted', s.origin_country && s.dest_country ? 'No Schengen border is crossed on this journey (internal, or outside the area).' : 'Add the airports or places so the border effect can be worked out.'));
  for (const c of s.crossings) {
    const side = c.segment_id === s.id && c.kind === 'exit' ? 'departure' : 'arrival';
    sch.append(h('div.spread', h('div', h('p.cross' + (c.certain ? '' : '.u'), icon(c.kind === 'entry' ? 'in' : 'out'), `${c.kind} · ${c.where} · ${d(c.day)}`, c.recorded ? ' · recorded' : ' · derived'),
      h('p.small.ink2', c.reason)),
      c.recorded ? null : h('div.row',
        h('button.btn.small', { onclick: () => confirm(s.id, side, c.kind) }, 'Confirm'),
        h('button.btn.small.ghost', { onclick: () => confirm(s.id, side, 'none') }, 'No crossing here'))));
  }
  for (const e of s.events.filter((e) => e.kind === 'none')) sch.append(h('p.small.ink2', `Recorded: no crossing at the ${e.segment_side} (${d(e.local_date)}).`));
  el.append(sch);

  el.append(evidenceBlock('segment', s.id, s.evidence, () => mount(el, { id: s.id })));

  if (s.duplicates.length) {
    el.append(h('section.section', h('p.kicker', 'Possible duplicates'), ...s.duplicates.map((x) => h('div.spread',
      h('p', link(`/flights/${x.id}`, x.label), h('span.small.muted', ` · ${x.why.join(', ')}`)),
      h('button.btn.small', { onclick: async () => {
        if (!window.confirm('Keep this record and remove the other? Its details fill any empty fields here, and the removed row stays in the audit log.')) return;
        const r = await post('/segments/merge', { keep_id: s.id, drop_id: x.id }); toast('Merged', r.effect ? `Schengen: ${r.effect}` : null); mount(el, { id: s.id });
      } }, 'Merge into this one')))));
  }
  if (s.same_route.length) {
    el.append(h('section.section', h('header', h('div', h('p.kicker', 'Same route'), h('h2', `${s.origin_airport} → ${s.dest_airport} before and after`)),
      link(`/routes/${s.origin_airport}-${s.dest_airport}`, h('span.btn.small.ghost', 'Route page →'))),
      h('div.board', s.same_route.reverse().map((x) => h('a', { href: BASE + `/flights/${x.id}` }, h('div.date', h('b', d(x.date, { year: false })), x.date.slice(0, 4)),
        h('div.codes', h('span', x.from), h('span.ar', icon('arrow')), h('span', x.to)), h('div.meta', h('span.fn', x.flight_number || ''), x.trip_name || ''), h('div.tail'))))));
  }
  const danger = h('section.section', h('div.spread', h('div', h('p.kicker', 'History'),
    h('p.small.muted', `${s.source} · created ${d(s.created_at.slice(0, 10))} · updated ${d(s.updated_at.slice(0, 10))}`)),
    h('button.btn.danger.small', { onclick: async () => {
      if (!window.confirm('Delete this journey? The full record is kept in the audit log.')) return;
      const r = await post(`/segments/${s.id}/delete`, {}); toast('Deleted', r.effect ? `Schengen: ${r.effect}` : null);
      window.__flyGo(s.trip_id ? `/trips/${s.trip_id}` : '/flights');
    } }, 'Delete journey')));
  if (s.audit.length) danger.append(h('details', h('summary.small.ink2', `${plural(s.audit.length, 'change')} recorded`), auditList(s.audit)));
  el.append(danger);

  async function confirm(id, side, kind) {
    const r = await post('/crossings/confirm', { segment_id: id, side, kind });
    toast(kind === 'none' ? 'Recorded: no crossing' : 'Crossing confirmed', r.effect ? `Schengen: ${r.effect}` : null);
    mount(el, { id });
  }
}

function edit(el, s, trips) {
  clear(el);
  el.append(h('div.page-head', h('div', h('p.kicker', 'Edit journey'), h('h1', `${s.origin_label || '?'} → ${s.dest_label || '?'}`))));
  el.append(segmentEditor(s, { trips: trips.map((t) => ({ id: t.id, name: t.name })), onSaved: () => mount(el, { id: s.id }), onCancel: () => mount(el, { id: s.id }) }));
}

export function auditList(rows) {
  return h('div.tbl-wrap', h('table.tbl', h('thead', h('tr', h('th', 'When'), h('th', 'What'), h('th', 'Change'), h('th', 'Source'))),
    h('tbody', rows.map((r) => h('tr', h('td.mono.small', r.at.replace('T', ' ').slice(0, 16)), h('td', `${r.entity} ${r.action}`),
      h('td.small', Object.entries(r.changes || {}).slice(0, 6).map(([k, v]) => h('div', h('span.muted', k + ': '), Array.isArray(v) ? `${fmt(v[0])} → ${fmt(v[1])}` : fmt(v))),
        r.schengen_effect ? h('div.effect', r.schengen_effect) : null),
      h('td.small', r.source))))));
}
const fmt = (v) => v === null || v === undefined ? '∅' : typeof v === 'object' ? JSON.stringify(v).slice(0, 80) : String(v).slice(0, 80);
