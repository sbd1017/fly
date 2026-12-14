// Form building blocks: airport autocomplete, tri-state (yes / no / unknown), and the journey editor.
import { api, ApiError, BASE, clear, d, fieldErrors, h, icon, notice, post, toast } from './util.js';

export function field(label, input, { cls = '', hint } = {}) {
  return h('label.f' + (cls ? '.' + cls : ''), h('span', label), input, hint ? h('span.tiny.muted', hint) : null);
}
export function input(name, value, attrs = {}) {
  return h('input.i', { name, value: value ?? '', autocomplete: 'off', ...attrs });
}
export function select(name, value, options, attrs = {}) {
  const el = h('select.i', { name, ...attrs });
  for (const [v, label] of options) {
    const o = h('option', { value: v }, label);
    if (String(v) === String(value ?? '')) o.selected = true;
    el.append(o);
  }
  return el;
}

export function tri(name, value, labels = { yes: 'Yes', no: 'No', unknown: 'Unknown' }, onChange) {
  const box = h('div.tri', { role: 'group' });
  const hidden = h('input', { type: 'hidden', name, value: value || 'unknown' });
  for (const v of ['yes', 'no', 'unknown']) {
    const b = h('button', { type: 'button', 'data-v': v, 'aria-pressed': (value || 'unknown') === v ? 'true' : 'false' }, labels[v]);
    b.addEventListener('click', () => {
      hidden.value = v;
      box.querySelectorAll('button').forEach((x) => x.setAttribute('aria-pressed', x.dataset.v === v ? 'true' : 'false'));
      onChange?.(v);
    });
    box.append(b);
  }
  box.append(hidden);
  return box;
}

// Airport autocomplete: type HEL or Rovaniemi. The hidden-value input carries the IATA code under `name`.
export function airportInput(name, value, { label = 'Airport', onPick, placeholder = 'HEL or Helsinki' } = {}) {
  const inp = h('input.i.code', { name, value: value || '', placeholder, autocomplete: 'off', spellcheck: 'false', 'aria-autocomplete': 'list', maxlength: 60 });
  const list = h('div.ac-list', { hidden: true, role: 'listbox' });
  const picked = h('p.ac-picked');
  let items = [], sel = 0, timer;
  const wrap = h('div.ac', inp, list);
  const show = () => {
    clear(list);
    if (!items.length) { list.hidden = true; return; }
    items.forEach((a, i) => {
      const b = h('button', { type: 'button', role: 'option', 'aria-selected': i === sel ? 'true' : 'false' },
        h('span.c', a.iata), h('span.n', a.name, h('small', [a.city, a.country].filter(Boolean).join(' · '))), a.used ? h('span.u', `${a.used}×`) : h('span'));
      b.addEventListener('mousedown', (e) => { e.preventDefault(); pick(a); });
      list.append(b);
    });
    list.hidden = false;
  };
  const pick = (a) => {
    inp.value = a.iata; picked.textContent = `${a.name}${a.city ? ' · ' + a.city : ''} · ${a.tz}`;
    items = []; show(); onPick?.(a);
    inp.dispatchEvent(new Event('change', { bubbles: true }));
  };
  inp.addEventListener('input', () => {
    clearTimeout(timer);
    const q = inp.value.trim();
    if (q.length < 2) { items = []; show(); return; }
    timer = setTimeout(async () => {
      try { items = (await api('/airports/search?q=' + encodeURIComponent(q) + '&limit=8')).airports; } catch { items = []; }
      sel = 0; show();
    }, 110);
  });
  inp.addEventListener('keydown', (e) => {
    if (list.hidden) return;
    if (e.key === 'ArrowDown') { sel = Math.min(sel + 1, items.length - 1); show(); e.preventDefault(); }
    else if (e.key === 'ArrowUp') { sel = Math.max(sel - 1, 0); show(); e.preventDefault(); }
    else if (e.key === 'Enter' || e.key === 'Tab') { if (items[sel]) { if (e.key === 'Enter') e.preventDefault(); pick(items[sel]); } }
    else if (e.key === 'Escape') { items = []; show(); }
  });
  inp.addEventListener('blur', () => setTimeout(() => {
    if (/^[a-z]{3}$/i.test(inp.value.trim())) inp.value = inp.value.trim().toUpperCase();
    items = []; show();
  }, 120));
  if (value) api('/airports/search?q=' + value + '&limit=1').then((r) => { const a = r.airports[0]; if (a && a.iata === value) picked.textContent = `${a.name} · ${a.tz}`; }).catch(() => {});
  return h('label.f', h('span', label), wrap, picked);
}

export function formData(form) {
  const out = {};
  for (const el of form.querySelectorAll('[name]')) {
    if (el.disabled) continue;
    if (el.type === 'checkbox') out[el.name] = el.checked;
    else out[el.name] = el.value === '' ? null : el.value;
  }
  return out;
}

const KINDS = [['flight', 'Flight'], ['train', 'Train'], ['ferry', 'Ferry'], ['bus', 'Bus'], ['car', 'Car'], ['walk', 'Walking crossing'], ['other', 'Other']];
const CONF = [['verified', 'Verified'], ['probable', 'Probable'], ['partial', 'Partial'], ['needs_review', 'Needs review']];
const CABIN = [['', '—'], ['economy', 'Economy'], ['premium_economy', 'Premium economy'], ['business', 'Business'], ['first', 'First'], ['other', 'Other']];

// The journey editor. seg: existing segment (edit) or defaults (new). Calls onSaved({id, effect}).
export function segmentEditor(seg = {}, { trips = [], onSaved, onCancel, compact = false } = {}) {
  const isEdit = !!seg.id;
  const form = h('form.editor', { novalidate: true });
  const kind = select('kind', seg.kind || 'flight', KINDS);
  const fn = input('flight_number', seg.flight_number, { placeholder: 'AY1332', class: 'i code', maxlength: 9 });
  const suggestBox = h('div');
  const placesBox = h('div.form-grid');
  const airportsBox = h('div.form-grid',
    airportInput('origin_airport', seg.origin_airport, { label: 'From' }),
    airportInput('dest_airport', seg.dest_airport, { label: 'To' }));
  const placeSel = (name, value) => {
    const sel = select(name, value || '', [['', 'Choose a place…']]);
    api('/places').then((r) => { for (const p of r.places) { const o = h('option', { value: p.id }, `${p.name} (${p.country})`); if (String(p.id) === String(value)) o.selected = true; sel.append(o); } });
    return sel;
  };
  placesBox.append(field('From place', placeSel('origin_place_id', seg.origin_place_id)), field('To place', placeSel('dest_place_id', seg.dest_place_id)),
    h('p.small.muted.wide', 'Stations, ports and crossings. ', h('a', { href: BASE + '/settings#places' }, 'Add a place'), ' in Settings. For airports choose “Flight”.'));
  const tripSel = select('trip_id', seg.trip_id ?? '', [['', 'No trip yet (group later)'], ...trips.map((t) => [t.id, t.name])]);
  const status = select('status', seg.status || 'actual', [['actual', 'Happened'], ['planned', 'Planned'], ['cancelled', 'Cancelled']]);
  const flightBits = h('div.form-grid',
    field('Aircraft', input('aircraft_type', seg.aircraft_type, { placeholder: 'A321' })),
    field('Seat', input('seat', seg.seat, { placeholder: '12F' })),
    field('Cabin', select('cabin', seg.cabin || '', CABIN)),
    field('Registration', input('registration', seg.registration, { placeholder: 'OH-LZA' })),
    field('Operated as', input('operating_flight_number', seg.operating_flight_number, { placeholder: 'if codeshare' })),
    field('Booking ref', input('booking_reference', seg.booking_reference, { placeholder: 'PNR' })),
    field('Terminal (dep)', input('dep_terminal', seg.dep_terminal)), field('Gate (dep)', input('dep_gate', seg.dep_gate)),
    field('Terminal (arr)', input('arr_terminal', seg.arr_terminal)), field('Gate (arr)', input('arr_gate', seg.arr_gate)),
    field('Ticket number', input('ticket_number', seg.ticket_number)));
  const more = h('details', h('summary.small.ink2', 'More flight details (all optional)'), h('div.stack', flightBits));
  const actuals = h('details', h('summary.small.ink2', 'Actual times, if they differed'), h('div.form-grid',
    field('Actual departure date', input('actual_dep_date', seg.actual_dep_date, { type: 'date' })),
    field('Actual departure', input('actual_dep_time', seg.actual_dep_time, { type: 'time' })),
    field('Actual arrival date', input('actual_arr_date', seg.actual_arr_date, { type: 'date' })),
    field('Actual arrival', input('actual_arr_time', seg.actual_arr_time, { type: 'time' }))));
  const times = h('div.form-grid',
    field('Departure date', input('dep_date', seg.dep_date || new Date().toISOString().slice(0, 10), { type: 'date', required: true })),
    field('Departs (local)', input('dep_time', seg.dep_time, { type: 'time' }), { hint: 'Local time at the departure point' }),
    field('Arrival date', input('arr_date', seg.arr_date, { type: 'date' }), { hint: 'Leave empty if the same day' }),
    field('Arrives (local)', input('arr_time', seg.arr_time, { type: 'time' }), { hint: 'Local time at the arrival point' }));
  const meta = h('div.form-grid',
    field('Trip', tripSel, { cls: 'two' }), field('Status', status), field('Confidence', select('confidence', seg.confidence || 'verified', CONF)),
    field('Notes', h('textarea.i', { name: 'notes', rows: 2 }, seg.notes || ''), { cls: 'wide' }));
  const check = h('div.stack');
  const bar = h('div.bar', h('button.btn.primary', { type: 'submit' }, isEdit ? 'Save changes' : 'Save journey'),
    onCancel ? h('button.btn.ghost', { type: 'button', onclick: onCancel }, 'Cancel') : null, h('span.effect'));
  form.append(
    h('div.form-grid', field('Kind', kind), field('Flight number', fn, { cls: 'flightonly' })),
    suggestBox, airportsBox, placesBox, times, more, actuals, meta, check, bar);

  const sync = () => {
    const f = kind.value === 'flight';
    placesBox.hidden = f;
    more.hidden = !f;
    form.querySelectorAll('.flightonly').forEach((x) => { x.hidden = !f; });
    placesBox.querySelectorAll('select').forEach((x) => { x.disabled = f; });
    if (!f) {
      // Non-flights can still use airports (rare) but usually places; leave airports enabled only when filled.
      airportsBox.querySelectorAll('input').forEach((x) => { x.disabled = !x.value; });
    } else airportsBox.querySelectorAll('input').forEach((x) => { x.disabled = false; });
  };
  kind.addEventListener('change', sync);
  sync();

  // Suggestions from your own history for a flight number.
  let sugTimer;
  fn.addEventListener('input', () => {
    clearTimeout(sugTimer);
    sugTimer = setTimeout(async () => {
      clear(suggestBox);
      if (fn.value.trim().length < 3) return;
      const r = await api('/flight-suggest?flight_number=' + encodeURIComponent(fn.value)).catch(() => null);
      if (!r || !r.flight_number) return;
      const s0 = r.suggestions[0];
      if (s0) {
        suggestBox.append(h('div.suggest', icon('info'), h('span', `${r.flight_number}${r.airline ? ' · ' + r.airline : ''}: you have flown it ${s0.times}× as ${s0.origin_airport} → ${s0.dest_airport}${s0.dep_time ? ` at ${s0.dep_time}` : ''}.`),
          h('button.btn.small', { type: 'button', onclick: () => {
            setVal('origin_airport', s0.origin_airport); setVal('dest_airport', s0.dest_airport);
            if (!val('dep_time') && s0.dep_time) setVal('dep_time', s0.dep_time);
            if (!val('arr_time') && s0.arr_time) setVal('arr_time', s0.arr_time);
            clear(suggestBox); runCheck();
          } }, 'Use this route'), h('span.tiny.muted', 'Times can change between seasons: check them.')));
      } else if (r.airline) suggestBox.append(h('p.small.muted', `${r.flight_number}: ${r.airline}. Not flown before, so nothing is filled in for you.`));
    }, 250);
  });
  const val = (k) => form.querySelector(`[name="${k}"]`)?.value;
  const setVal = (k, v) => { const e = form.querySelector(`[name="${k}"]`); if (e) e.value = v; };

  // Live check: errors, warnings, duplicates and the Schengen effect, before anything is saved.
  let ckTimer, overrides = [];
  const runCheck = async () => {
    const data = formData(form);
    if (isEdit) data.id = seg.id;
    data.overrides = overrides;
    let r;
    try { r = await post('/segments/check', data); } catch { return; }
    fieldErrors(form, r.errors);
    clear(check);
    for (const w of r.warnings || []) check.append(notice('warn', null, h('p.small', w.message)));
    if (r.duplicates?.length) check.append(notice('warn', 'Possible duplicate', ...r.duplicates.map((x) => h('p.small', h('a', { href: BASE + `/flights/${x.id}` }, x.label), ` (${x.why.join(', ')})`))));
    if (r.errors?.arr_time && /before it departs/.test(r.errors.arr_time)) {
      check.append(notice('warn', 'Arrival is before departure with these time zones', h('p.small', 'If that really happened (a date-line crossing, say), you can save it anyway.'),
        h('button.btn.small', { type: 'button', onclick: () => { overrides = ['arrival_before_departure']; runCheck(); } }, 'It is correct')));
    }
    bar.querySelector('.effect').textContent = r.effect ? `Schengen: ${r.effect}` : '';
  };
  form.addEventListener('change', () => { clearTimeout(ckTimer); ckTimer = setTimeout(runCheck, 200); });
  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    const data = formData(form);
    data.overrides = overrides;
    try {
      const r = isEdit ? await post(`/segments/${seg.id}`, data) : await post('/segments', data);
      toast(isEdit ? 'Saved' : 'Journey added', r.effect ? `Schengen: ${r.effect}` : null);
      onSaved?.(r);
    } catch (err) {
      if (err instanceof ApiError) { fieldErrors(form, err.fields); toast(err.message); } else throw err;
    }
  });
  if (isEdit) runCheck();
  return form;
}
