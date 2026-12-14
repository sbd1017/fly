// A trip: itinerary with layovers and border crossings, Schengen days, recorded events, evidence, editing.
import { api, ApiError, BASE, clear, confChip, countryHref, countryName, d, dur, fieldErrors, h, icon, km, link, notice,
  plural, post, range, toast } from '../util.js';
import { field, formData, input, select, tri } from '../forms.js';

export async function mount(el, params) {
  const t = await api(`/trips/${params.id}`);
  const all = await api('/trips');
  render(el, t, all);
}

function render(el, t, all) {
  clear(el);
  document.title = `${t.name} · Fly`;
  const C = all.countries;
  const reload = () => mount(el, { id: t.id });
  el.append(h('div.page-head', h('div', h('p.kicker', `Trip · ${range(t.start, t.end)}`), h('h1', t.name),
    h('div.row', t.status === 'planned' ? h('span.chip.planned.sch', 'Planned') : null, confChip(t.confidence),
      ...t.countries.map((c) => link(countryHref(c, C), h('span.chip' + (t.zone_flags[c]?.schengen ? '.sch' : ''), countryName(c, C)))))),
  h('div.row', h('button.btn', { onclick: () => editTrip(el, t, reload) }, icon('edit'), 'Edit trip'),
    link(`/add?trip=${t.id}${t.status === 'planned' ? '&status=planned' : ''}`, h('span.btn.primary', icon('plus'), 'Add journey')))));

  el.append(h('div.strip',
    h('div', h('p.l', 'Dates'), h('p.v.small-v', range(t.start, t.end))),
    h('div', h('p.l', 'Nights'), h('p.v', t.nights ?? '—')),
    h('div', h('p.l', 'Flights'), h('p.v', t.flights)),
    h('div', h('p.l', 'Distance'), h('p.v', t.distance_km ? h('span', t.distance_km.toLocaleString('en-GB'), h('small', ' km')) : '—')),
    h('div', h('p.l', 'Schengen days'), h('p.v', t.schengen_days === t.schengen_days_high ? t.schengen_days : `${t.schengen_days}–${t.schengen_days_high}`))));
  if (t.purpose || t.notes) el.append(h('section.section', t.purpose ? h('p.kicker', t.purpose) : null, t.notes ? h('p.ink2', t.notes) : null));
  for (const r of t.reviews) el.append(h('div.section', notice('warn', 'Needs an answer', h('p.small', r.message))));

  // Itinerary
  const it = h('section.section', h('header', h('div', h('p.kicker', 'Itinerary'), h('h2', 'What happened')),
    t.segments.length > 1 ? h('button.btn.small.ghost', { onclick: () => splitMode(it, t) }, 'Split / move journeys') : null));
  if (!t.segments.length) it.append(h('p.muted', t.events.length ? 'This trip is recorded as border dates only (no journeys yet). ' : 'No journeys yet. ', link(`/add?trip=${t.id}`, 'Add one'), '.'));
  const legs = h('div.legs');
  const layByIn = Object.fromEntries(t.layovers.map((l) => [l.in.id, l]));
  t.segments.forEach((s, i) => {
    const crossings = t.crossings.filter((c) => c.segment_id === s.id);
    legs.append(legRow(s, crossings));
    const lay = layByIn[s.id];
    if (lay) legs.append(layoverCard(lay, reload));
  });
  it.append(legs);
  el.append(it);

  // Schengen
  const sch = h('section.section', h('header', h('div', h('p.kicker', 'Schengen'), h('h2', 'Days this trip counts')),
    t.schengen_dates.length ? link(`/schengen/day/${t.schengen_dates[t.schengen_dates.length - 1]}`, h('span.btn.small.ghost', 'Window at the end of the trip →')) : null));
  if (!t.schengen_dates.length) sch.append(h('p.muted', 'No Schengen days.'));
  else sch.append(h('div.row', t.schengen_dates.map((x) => link(`/schengen/day/${x}`, h('span.chip.sch', d(x, { year: false }))))),
    t.schengen_days !== t.schengen_days_high ? h('p.small.muted', `${t.schengen_days_high - t.schengen_days} of these depend on an unanswered layover question.`) : '');
  for (const c of t.crossings) sch.append(h('p.cross' + (c.certain ? '' : '.u'), icon(c.kind === 'entry' ? 'in' : 'out'), `${c.kind} ${c.where} ${d(c.day)}`, h('span.muted', c.recorded ? ' · recorded' : ' · derived from journeys')));
  sch.append(eventsBlock(t, reload));
  el.append(sch);

  el.append(evidenceBlock('trip', t.id, t.evidence, reload));

  // Merge / delete
  const others = all.trips.filter((x) => x.id !== t.id);
  const mergeSel = select('other_id', '', [['', 'Merge another trip into this one…'], ...others.map((x) => [x.id, `${x.name} (${range(x.start, x.end)})`])]);
  el.append(h('section.section', h('div.spread',
    h('div.row', mergeSel, h('button.btn.small', { onclick: async () => {
      if (!mergeSel.value) return;
      const r = await post(`/trips/${t.id}/merge`, { other_id: mergeSel.value }); toast('Trips merged', r.effect ? `Schengen: ${r.effect}` : null); reload();
    } }, 'Merge')),
    h('button.btn.danger.small', { onclick: async () => {
      const withSegs = t.segments.length ? window.confirm(`Also delete its ${plural(t.segments.length, 'journey')}? (Cancel keeps them, unassigned.)`) : false;
      if (!window.confirm('Delete this trip? Everything removed is kept in the audit log.')) return;
      const r = await post(`/trips/${t.id}/delete`, { with_segments: withSegs }); toast('Trip deleted', r.effect ? `Schengen: ${r.effect}` : null); window.__flyGo('/trips');
    } }, 'Delete trip'))));
}

function legRow(s, crossings) {
  const isCode = (x) => /^[A-Z]{3}$/.test(x || '');
  const stop = (code, name, time, date, off) => h('div.stop', h('span.c', isCode(code) ? link(`/airports/${code}`, code) : code || '?'),
    h('span.n', name || ''), h('span.t', [time, date ? d(date, { year: false }) : null, off].filter(Boolean).join(' · ')));
  return h('div.leg' + (s.kind === 'flight' ? '.flight' : ''),
    stop(s.origin_label, s.origin_airport_name || s.origin_place_name, s.dep_time, s.dep_date, s.dep_offset),
    h('div.via', h('span.fn', s.flight_number || s.kind.toUpperCase()), link(`/flights/${s.id}`, 'details'),
      s.minutes != null ? h('span', dur(s.minutes)) : null, s.distance_km ? h('span', km(s.distance_km)) : null,
      s.status !== 'actual' ? h('span.chip.planned.sch', s.status) : null, confChip(s.confidence)),
    ...crossings.filter((c) => c.kind === 'exit').map(crossLine),
    stop(s.dest_label, s.dest_airport_name || s.dest_place_name, s.arr_time, s.arr_date && s.arr_date !== s.dep_date ? s.arr_date : null, s.arr_offset),
    ...crossings.filter((c) => c.kind === 'entry').map(crossLine));
}
function crossLine(c) {
  return h('p.cross' + (c.certain ? '' : '.u'), icon(c.kind === 'entry' ? 'in' : 'out'),
    `${c.kind === 'entry' ? 'Entered' : 'Left'} Schengen at ${c.where}${c.certain ? '' : ' (uncertain)'}`);
}

function layoverCard(l, reload) {
  const c = l.connection || {};
  const box = h('div.layover' + ((c.passed_immigration || 'unknown') === 'unknown' ? '.unknown' : ''));
  const effect = h('span.effect');
  const save = async () => {
    const data = { in_segment_id: l.in.id, out_segment_id: l.out.id, ...formData(box) };
    try {
      const r = await post('/connections', data);
      toast('Layover saved', r.effect ? `Schengen: ${r.effect}` : null); reload();
    } catch (e) { if (e instanceof ApiError) { fieldErrors(box, e.fields); toast(e.message); } }
  };
  const preview = async () => {
    const r = await post('/connections/check', { in_segment_id: l.in.id, out_segment_id: l.out.id, ...formData(box) });
    effect.textContent = r.errors ? Object.values(r.errors).join('; ') : r.effect ? `Would change: ${r.effect}` : 'No change to the Schengen count';
  };
  box.append(h('span', h('b', `Connection at ${l.where}`), l.minutes != null ? ` · ${dur(l.minutes)}` : '', l.overnight ? ' · overnight' : ''),
    h('span.row', h('span.small', 'Passed immigration?'), tri('passed_immigration', c.passed_immigration, undefined, preview)),
    h('span.row', h('span.small', 'Left the airport?'), tri('left_airport', c.left_airport, undefined, preview)),
    // Only the two questions are edited here: a stored overnight answer is sent back as it is.
    h('input', { type: 'hidden', name: 'overnight', value: c.overnight && c.overnight !== 'unknown' ? c.overnight : (l.overnight ? 'yes' : 'unknown') }),
    h('button.btn.small', { type: 'button', onclick: save }, l.connection ? 'Update' : 'Save'), effect,
    c.notes ? h('span.small.muted', c.notes) : '');
  return box;
}

function eventsBlock(t, reload) {
  const wrap = h('div.stack');
  const recorded = t.events.filter((e) => e.kind !== 'none');
  if (recorded.length) wrap.append(h('p.kicker', 'Recorded border events'), h('div.tbl-wrap', h('table.tbl',
    h('thead', h('tr', h('th', 'Event'), h('th', 'Date'), h('th', 'Where'), h('th', 'Confidence'), h('th', ''))),
    h('tbody', recorded.map((e) => h('tr', h('td', e.kind), h('td.mono', d(e.local_date)), h('td', e.airport || e.place_name || e.country || '—'),
      h('td', e.confidence), h('td.right', h('button.btn.small.ghost', { onclick: async () => {
        if (!window.confirm('Remove this recorded event?')) return;
        const r = await post(`/events/${e.id}/delete`, {}); toast('Removed', r.effect ? `Schengen: ${r.effect}` : null); reload();
      } }, 'Remove'))))))));
  const form = h('form.form-grid', { novalidate: true },
    field('Event', select('kind', 'entry', [['entry', 'Entered Schengen'], ['exit', 'Left Schengen']])),
    field('Local date', input('local_date', '', { type: 'date', required: true })),
    field('Local time', input('local_time', '', { type: 'time' })),
    field('Airport', input('airport', '', { class: 'i code', placeholder: 'HEL', maxlength: 3 })),
    field('or country', input('country', '', { class: 'i code', placeholder: 'FR', maxlength: 2 })),
    field('Confidence', select('confidence', 'verified', [['verified', 'Verified'], ['probable', 'Probable'], ['partial', 'Partial'], ['needs_review', 'Needs review']])),
    h('div.wide.row', h('button.btn.small', { type: 'submit' }, 'Record border event'), h('span.small.muted', 'For land crossings, stays recorded only as dates, or to state exactly where immigration happened.')));
  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    try {
      const r = await post('/events', { ...formData(form), trip_id: t.id, status: t.status });
      toast('Border event recorded', r.effect ? `Schengen: ${r.effect}` : null); reload();
    } catch (err) { if (err instanceof ApiError) { fieldErrors(form, err.fields); toast(err.message); } }
  });
  wrap.append(h('details', h('summary.small.ink2', 'Record a border event'), form));
  return wrap;
}

function editTrip(el, t, reload) {
  const form = h('form.editor', { novalidate: true },
    h('div.form-grid',
      field('Name', input('name', t.name_is_auto ? '' : t.name, { placeholder: t.name }), { cls: 'two', hint: 'Leave empty to keep the automatic name' }),
      field('Status', select('status', t.status, [['actual', 'Happened'], ['planned', 'Planned']])),
      field('Confidence', select('confidence', t.confidence, [['verified', 'Verified'], ['probable', 'Probable'], ['partial', 'Partial'], ['needs_review', 'Needs review']])),
      field('Start date', input('start_date', t.start_date, { type: 'date' }), { hint: 'Only for trips without journeys' }),
      field('End date', input('end_date', t.end_date, { type: 'date' })),
      field('Destination country', input('destination_country', t.destination_country, { class: 'i code', maxlength: 2, placeholder: 'FR' })),
      field('Purpose', input('purpose', t.purpose), { cls: 'two' }),
      field('Notes', h('textarea.i', { name: 'notes', rows: 3 }, t.notes || ''), { cls: 'wide' })),
    h('div.bar', h('button.btn.primary', { type: 'submit' }, 'Save trip'), h('button.btn.ghost', { type: 'button', onclick: reload }, 'Cancel')));
  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    try { const r = await post(`/trips/${t.id}`, formData(form)); toast('Trip saved', r.effect ? `Schengen: ${r.effect}` : null); reload(); }
    catch (err) { if (err instanceof ApiError) { fieldErrors(form, err.fields); toast(err.message); } }
  });
  clear(el).append(h('div.page-head', h('div', h('p.kicker', 'Edit trip'), h('h1', t.name))), form);
}

function splitMode(section, t) {
  const box = h('form.stack', h('p.small.ink2', 'Tick the journeys that belong to a different trip. They move to a new trip (with their recorded crossings).'),
    ...t.segments.map((s) => h('label.row', h('input', { type: 'checkbox', value: s.id }), `${d(s.dep_date)} ${s.flight_number || s.kind} ${s.origin_label || '?'} → ${s.dest_label || '?'}`)),
    h('button.btn.small', { type: 'submit' }, 'Move to a new trip'));
  box.addEventListener('submit', async (e) => {
    e.preventDefault();
    const ids = [...box.querySelectorAll('input:checked')].map((x) => Number(x.value));
    if (!ids.length) return;
    const r = await post(`/trips/${t.id}/split`, { segment_ids: ids });
    toast('New trip created', r.effect ? `Schengen: ${r.effect}` : null); window.__flyGo(`/trips/${r.id}`);
  });
  section.append(box);
}

// Evidence: references (no file) or uploaded files, stored once by hash and never public.
export function evidenceBlock(entity, id, items, reload) {
  const sec = h('section.section', h('header', h('div', h('p.kicker', 'Evidence'), h('h2', 'Where this comes from'))));
  if (!items.length) sec.append(h('p.muted.small', 'No evidence linked. A short reference (an email subject to search for) is often enough.'));
  else sec.append(h('div.tbl-wrap', h('table.tbl', h('tbody', items.map((e) => h('tr',
    h('td', h('span.chip', e.kind.replace('_', ' '))), h('td', e.title, e.reference ? h('div.small.muted', e.reference) : null),
    h('td.right', e.file_sha256 ? h('a.btn.small', { href: BASE + `/api/evidence/${e.id}/file`, target: '_blank', rel: 'noopener' }, 'Open file') : null)))))));
  const KIND = [['booking_email', 'Booking email'], ['boarding_pass', 'Boarding pass'], ['screenshot', 'Screenshot'], ['pdf', 'PDF'], ['passport_stamp', 'Passport stamp'],
    ['ees_check', 'EES check'], ['calendar', 'Calendar'], ['spreadsheet', 'Spreadsheet'], ['memory', 'Memory'], ['note', 'Note'], ['other', 'Other']];
  const form = h('form.form-grid', { novalidate: true },
    field('Kind', select('kind', 'booking_email', KIND)), field('Title', input('title', '', { placeholder: 'Finnair booking confirmation' }), { cls: 'two' }),
    field('Reference', input('reference', '', { placeholder: 'search mail for: AY1332 September' }), { cls: 'two' }),
    field('File (optional)', h('input.i', { type: 'file', name: 'file', accept: '.pdf,.png,.jpg,.jpeg,.heic,.webp,.eml,.txt' }), { cls: 'two', hint: 'PDF, image or .eml; 15 MB at most. Stored privately once.' }),
    h('div.wide', h('button.btn.small', { type: 'submit' }, 'Add evidence')));
  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    const file = form.querySelector('[name=file]').files[0];
    try {
      if (file) {
        const fd = new FormData(form); fd.append('entity', entity); fd.append('entity_id', id);
        await api('/evidence/upload', { method: 'POST', form: fd });
      } else {
        const data = formData(form); delete data.file;
        await post('/evidence', { ...data, links: [{ entity, id }] });
      }
      toast('Evidence added'); reload();
    } catch (err) { if (err instanceof ApiError) { fieldErrors(form, err.fields); toast(err.message); } }
  });
  sec.append(h('details', h('summary.small.ink2', 'Add evidence'), form));
  return sec;
}
