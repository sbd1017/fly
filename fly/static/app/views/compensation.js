// Compensation (EU261 / UK261): which flights may qualify, what's missing, your facts and claims, a letter.
// Everything shown here is recomputed by the server on each request; only your answers and claims are stored.
import { ApiError, api, BASE, clear, d, fieldErrors, h, icon, link, notice, post, sectionHead, toast } from '../util.js';
import { field, formData, input, select, tri } from '../forms.js';

const STATUS = {
  possible: ['Possible claim', 'good'], not_eligible: ['Not eligible', ''], needs_info: ['Needs information', 'warn'],
  upcoming: ['Upcoming', 'planned'], claimed: ['Claimed', 'sch'], paid: ['Paid', 'good'], rejected: ['Rejected', 'crit'],
  withdrawn: ['Not pursuing', ''],
};
const KIND = { delay: 'Delay', cancellation: 'Cancellation', denied_boarding: 'Denied boarding', none: 'No disruption',
  unknown: 'Not known yet', upcoming: 'Upcoming' };

export function chip(status) {
  const [label, cls] = STATUS[status] || [status, ''];
  return h('span.chip' + (cls ? '.' + cls : ''), label);
}
const hm = (m) => m == null ? '—' : `${m < 0 ? '−' : ''}${Math.floor(Math.abs(m) / 60)} h ${String(Math.abs(m) % 60).padStart(2, '0')} min`;
const route = (j) => [j.legs[0].origin || '?', ...j.legs.map((l) => l.dest || '?')].join(' → ');

export async function mount(el, params) {
  if (params.id === 'rules' || location.pathname.endsWith('/compensation/rules')) return rules(el);
  if (params.id) return detail(el, params.id);
  return list(el);
}

// ------------------------------------------------------------ list

async function list(el) {
  const r = await api('/compensation');
  el.append(h('div.page-head', h('div', h('p.kicker', 'Travel · Compensation'), h('h1', 'Delays and cancellations'),
    h('p.lede', 'Flights that may qualify for compensation under EU261 or UK261, and what Fly still needs to know to tell.')),
  link('/compensation/rules', h('span.btn.small.ghost', 'Rules and sources →'))));
  el.append(notice('info', 'Guidance, not legal advice', h('p.small', r.disclaimer + ' Nothing is sent anywhere: you send any claim yourself.')));

  const order = ['possible', 'needs_info', 'upcoming', 'claimed', 'paid', 'rejected', 'not_eligible', 'withdrawn'];
  el.append(h('div.row', order.filter((k) => r.counts[k]).map((k) => h('span', chip(k), ` ${r.counts[k]}`))));

  const sec = h('section.section', sectionHead('Flights', r.journeys.length ? `${r.journeys.length} journeys` : 'No flights yet'));
  if (!r.journeys.length) sec.append(h('p.muted', 'Add flights (with times) to check them.'));
  else {
    sec.append(h('div.tbl-wrap', h('table.tbl', h('thead', h('tr', h('th', 'Date'), h('th', 'Journey'), h('th', 'Flights'),
      h('th', 'What happened'), h('th', 'Status'), h('th', 'Could be'), h('th', 'Missing'))),
    h('tbody', r.journeys.map((j) => h('tr',
      h('td.mono', d(j.date)),
      h('td', link(`/compensation/${j.id}`, h('span.mono', route(j)))),
      h('td.mono.small', j.legs.map((l) => l.flight_number || '—').join(' · ')),
      h('td.small', KIND[j.kind] || j.kind, j.delay_minutes != null && j.kind === 'delay' ? h('span.muted', ` ${hm(j.delay_minutes)}`) : null),
      h('td', chip(j.status)),
      h('td.small', j.best.map((b) => `${b.text} (${b.regime})`).join(' or ') || '—'),
      h('td.small', j.missing.length ? h('span.chip.warn', String(j.missing.length)) : '—')))))));
  }
  el.append(sec);

  if (r.unrecorded_trips.length) {
    el.append(h('section.section', sectionHead('Not checkable yet', 'Trips with no flights recorded'),
      h('p.small.ink2', 'These trips have dates but no flights. Add each flight from the booking email (flight number, scheduled departure and arrival, and when you actually arrived) to check it.'),
      h('div.tbl-wrap', h('table.tbl', h('thead', h('tr', h('th', 'Trip'), h('th', 'Dates'), h('th', 'Booking references'))),
        h('tbody', r.unrecorded_trips.map((t) => h('tr', h('td', link(`/trips/${t.id}`, t.name)),
          h('td.mono.small', `${t.start || '?'} → ${t.end || '?'}`), h('td.mono.small', t.references.join(', ') || '—'))))))));
  }
}

// ------------------------------------------------------------ one journey

async function detail(el, id) {
  const j = await api(`/compensation/${id}`);
  clear(el);
  document.title = `Compensation ${route(j)} · Fly`;
  el.append(h('div.detail-head',
    h('div', h('p.kicker', `Compensation · ${d(j.date, { weekday: true })}`), h('div.code.small-code', h('span', route(j))),
      h('p.name', j.legs.map((l) => [l.flight_number || '?', l.carrier_name || l.carrier].filter(Boolean).join(' ')).join(' · '))),
    h('div.row', chip(j.status), j.status !== j.derived_status ? h('span.small.muted', `derived: ${STATUS[j.derived_status]?.[0] || j.derived_status}`) : null,
      link('/compensation', h('span.btn.small.ghost', '← All flights')))));
  el.append(notice('info', 'Guidance, not legal advice', h('p.small', j.disclaimer)));

  el.append(h('section.section', h('div.facts',
    fact('What happened', KIND[j.kind] || j.kind),
    fact('Scheduled arrival', j.sched_arr_local || '—', j.destination),
    fact('Actual arrival', j.actual_arr_local || '—', 'doors open'),
    fact('Delay at final destination', j.kind === 'delay' ? hm(j.delay_minutes) : '—'),
    fact('Distance', j.distance_km ? `${Math.round(j.distance_km).toLocaleString('en-GB')} km` : '—', 'first departure to final destination'),
    fact('Rules version', j.rules_version))));

  if (j.missing.length) {
    el.append(h('section.section', sectionHead('Missing', 'What Fly needs to decide'),
      h('ul', j.missing.map((m) => h('li', m.message, m.segment_id && ['flight_number', 'scheduled_arrival', 'actual_arrival', 'actual_arrival_date', 'airports', 'carrier'].includes(m.field)
        ? h('span.small', ' · ', link(`/flights/${m.segment_id}`, 'edit the flight')) : null))),
      h('p.small.muted', 'Flight numbers and times are on the booking confirmation; the actual arrival is when the doors opened (a boarding pass photo, a message or the airline\'s own record can show it).')));
  }

  const regs = h('section.section', sectionHead('Rules', 'Which regulation covers it'));
  for (const r of j.regimes) {
    regs.append(h('div.status-card',
      h('div.spread', h('div', h('p.kicker', r.regime), h('h3', r.title)), chip(r.outcome)),
      h('p.small', h('b', r.applies === 'yes' ? 'Covered. ' : r.applies === 'no' ? 'Not covered. ' : 'Not sure yet. '), r.scope),
      r.reasons.map((x) => h('p.small', x)),
      r.amount_text ? h('p', h('span.hero-num', r.amount_text), h('span.small.muted', ` · ${r.band_name}`),
        r.reduced_text ? h('span.small', ` · may be ${r.reduced_text}: ${r.reduced_why}`) : null) : null,
      r.claim_against ? h('p.small.muted', `Claim from the operating airline: ${r.claim_against}`) : null,
      r.notes.map((n) => h('p.small.ink2', icon('info'), ' ', n))));
  }
  if (!j.regimes.length) regs.append(h('p.muted', 'No rule set covers this date.'));
  for (const n of j.notes) regs.append(h('p.small.ink2', icon('info'), ' ', n));
  el.append(regs);

  // Booking links between connected flights.
  if (j.legs.length > 1 || j.connections.length) {
    const sec = h('section.section', sectionHead('Booking', 'Were these flights one booking?'),
      h('p.small.ink2', 'Connections count as one journey (delay measured at the final destination) only when they were bought together.'));
    for (let i = 0; i < j.legs.length - 1; i++) {
      const a = j.legs[i], b = j.legs[i + 1];
      const c = j.connections.find((x) => x.in_segment_id === a.segment_id);
      sec.append(h('div.spread', h('p', `${a.origin}→${a.dest} then ${b.origin}→${b.dest}`, h('span.small.muted', ` · ${j.links[i] === 'inferred' ? 'same booking reference' : j.links[i]}`)),
        tri('single_booking', c ? c.single_booking : 'unknown', undefined, async (v) => {
          const r = await post('/connections/booking', { in_segment_id: a.segment_id, out_segment_id: b.segment_id, single_booking: v });
          toast('Saved', r.effect ? `Schengen: ${r.effect}` : null); detail(el, id);
        })));
    }
    el.append(sec);
  }

  // What happened, per flight.
  const facts = h('section.section', sectionHead('What happened', 'Your answers'),
    h('p.small.ink2', 'Leave anything you don\'t know as Unknown. A cancelled flight is marked on the flight itself (status Cancelled).'));
  for (const l of j.legs) facts.append(disruptionForm(l, j.disruption_rows[l.segment_id] || {}, () => detail(el, id)));
  el.append(facts);

  // Deadlines.
  el.append(h('section.section', sectionHead('Time limits', 'How long you have'),
    h('p.small.ink2', 'Court time limits depend on where you claim. Claim from the airline first and well before these dates.'),
    h('div.tbl-wrap', h('table.tbl', h('tbody', j.deadlines.map((x) => h('tr', h('td', x.label), h('td.mono', x.until ? d(x.until) : '—'), h('td.small.muted', x.basis))))))));

  // Letters.
  if (j.letters.length) {
    const sec = h('section.section', sectionHead('Claim letter', 'Copy, fill the [gaps], send it yourself'));
    for (const L of j.letters) {
      const ta = h('textarea.i', { readonly: true, rows: 22, 'aria-label': `Claim letter, ${L.regime}` });
      ta.value = L.text;
      sec.append(h('div.stack', h('div.spread', h('p.kicker', L.regime),
        h('button.btn.small', { type: 'button', onclick: async () => {
          try { await navigator.clipboard.writeText(ta.value); toast('Letter copied'); } catch { ta.select(); toast('Select all and copy'); }
        } }, 'Copy')), ta));
    }
    sec.append(h('p.small.muted', 'Send it to the operating airline\'s claims form or customer relations. If they refuse or don\'t answer in 8 weeks: UK261, the airline\'s ADR body or the CAA; EU261, the national enforcement body of the departure country (of arrival, for flights into the EU).'));
    el.append(sec);
  }

  el.append(claims(j, () => detail(el, id)));
}

function fact(l, v, sub) { return h('div', h('p.l', l), h('p.v', v), sub ? h('p.small.muted', sub) : null); }

function disruptionForm(l, z, done) {
  const form = h('form.form-grid', { novalidate: true },
    h('p.wide.kicker', `${l.flight_number || '?'} ${l.origin}→${l.dest} · ${d(l.dep_date)}${l.status === 'cancelled' ? ' · cancelled' : ''}`),
    field('Delayed or cancelled?', tri('disrupted', z.disrupted)),
    field('Denied boarding?', tri('denied_boarding', z.denied_boarding)),
    field('Volunteered?', tri('volunteered', z.volunteered), { hint: 'Only if boarding was denied' }),
    l.status === 'cancelled' ? field('Told about the cancellation on', input('notified_on', z.notified_on, { type: 'date' })) : null,
    field('Offered another flight?', tri('rerouted', z.rerouted)),
    field('Replacement departs (date)', input('reroute_dep_date', z.reroute_dep_date, { type: 'date' })),
    field('at (local)', input('reroute_dep_time', z.reroute_dep_time, { placeholder: 'HH:MM' })),
    field('Reached final destination (date)', input('reroute_arr_date', z.reroute_arr_date, { type: 'date' })),
    field('at (local)', input('reroute_arr_time', z.reroute_arr_time, { placeholder: 'HH:MM' })),
    field('Airline cites extraordinary circumstances?', tri('extraordinary_claimed', z.extraordinary_claimed)),
    field('Reason the airline gave', input('airline_reason', z.airline_reason), { cls: 'two' }),
    field('Airline licensed in (country code)', input('carrier_licence_country', z.carrier_licence_country, { maxlength: 2, placeholder: 'DE' }),
      { hint: l.carrier ? `Only if Fly doesn't know ${l.carrier}` : 'Only if Fly doesn\'t know the airline' }),
    field('Notes', input('notes', z.notes), { cls: 'two' }),
    h('div.wide', h('button.btn.small', { type: 'submit' }, 'Save')));
  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    try { await post(`/disruptions/${l.segment_id}`, formData(form)); toast('Saved'); done(); }
    catch (err) { if (err instanceof ApiError) { fieldErrors(form, err.fields); toast(err.message); } else throw err; }
  });
  const has = Object.keys(z).length > 0;
  return h('details', { open: !has && l.status === 'cancelled' ? true : null }, h('summary.small.ink2', `${l.flight_number || l.origin + '→' + l.dest}: ${has ? 'edit answers' : 'add answers'}`), form);
}

function claims(j, done) {
  const sec = h('section.section', sectionHead('Your claim', j.claims.length ? 'What you did' : 'Not claimed yet'),
    h('p.small.ink2', 'Only you set these. Possible, not eligible and needs information are worked out; claimed, paid, rejected and not pursuing are yours.'));
  for (const c of j.claims) {
    const st = select('status', c.status, [['claimed', 'Claimed'], ['paid', 'Paid'], ['rejected', 'Rejected'], ['withdrawn', 'Not pursuing']]);
    const paid = input('amount_paid', c.amount_paid, { type: 'number', min: 0, step: '0.01' });
    const on = input('outcome_on', c.outcome_on, { type: 'date' });
    const f = h('form.form-grid', { novalidate: true }, field('Status', st), field('Outcome date', on), field('Amount paid', paid),
      h('div.wide.row', h('button.btn.small', { type: 'submit' }, 'Update'),
        h('button.btn.small.danger', { type: 'button', onclick: async () => {
          if (!window.confirm('Delete this claim record? It stays in the audit log.')) return;
          await post(`/claims/${c.id}/delete`, {}); toast('Deleted'); done();
        } }, 'Delete')));
    f.addEventListener('submit', async (e) => {
      e.preventDefault();
      try { await post(`/claims/${c.id}`, formData(f)); toast('Claim updated'); done(); }
      catch (err) { if (err instanceof ApiError) { fieldErrors(f, err.fields); toast(err.message); } else throw err; }
    });
    sec.append(h('div.status-card', h('div.spread', h('p', h('b', c.regime), ` · ${c.against || 'airline'}`, c.reference ? h('span.mono.small', ` · ${c.reference}`) : null,
      c.claimed_on ? h('span.small.muted', ` · claimed ${d(c.claimed_on)}`) : null,
      c.amount_claimed != null ? h('span.small', ` · ${c.currency === 'GBP' ? '£' : '€'}${c.amount_claimed}`) : null), chip(c.status)),
    c.notes ? h('p.small.ink2', c.notes) : null, f));
  }
  const best = j.best[0];
  const form = h('form.form-grid', { novalidate: true },
    field('Regulation', select('regime', best?.regime || 'EU261', [['EU261', 'EU261'], ['UK261', 'UK261'], ['other', 'Other']])),
    field('Status', select('status', 'claimed', [['claimed', 'Claimed'], ['paid', 'Paid'], ['rejected', 'Rejected'], ['withdrawn', 'Not pursuing']])),
    field('Claimed on', input('claimed_on', new Date().toISOString().slice(0, 10), { type: 'date' })),
    field('Sent to', input('against', j.regimes.find((r) => r.claim_against)?.claim_against || '')),
    field('Claim reference', input('reference', '')),
    field('Currency', select('currency', best?.currency || 'EUR', [['EUR', 'EUR'], ['GBP', 'GBP']])),
    field('Amount claimed', input('amount_claimed', best?.amount ?? '', { type: 'number', min: 0, step: '0.01' })),
    field('Notes', input('notes', ''), { cls: 'two' }),
    h('div.wide', h('button.btn.small', { type: 'submit' }, 'Record claim')));
  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    try { await post('/claims', { ...formData(form), segment_id: j.legs[j.legs.length - 1].segment_id }); toast('Claim recorded'); done(); }
    catch (err) { if (err instanceof ApiError) { fieldErrors(form, err.fields); toast(err.message); } else throw err; }
  });
  sec.append(h('details', h('summary.small.ink2', 'Record a claim'), form));
  return sec;
}

// ------------------------------------------------------------ rules

async function rules(el) {
  const r = await api('/compensation/rules');
  el.append(h('div.page-head', h('div', h('p.kicker', 'Compensation · Rules'), h('h1', 'How Fly checks a flight'),
    h('p.lede', 'Rule sets have dates, like Schengen membership: each journey is judged by the rules in force on its scheduled departure date.')),
  link('/compensation', h('span.btn.small.ghost', '← Flights'))));
  el.append(notice('info', 'Guidance, not legal advice', h('p.small', r.disclaimer)));
  el.append(h('section.section', sectionHead('Rule sets', `Version ${r.rules_version}`),
    h('div.tbl-wrap', h('table.tbl', h('thead', h('tr', h('th', 'Rules'), h('th', 'In force'), h('th', 'Amounts'), h('th', 'Delay'), h('th', 'Arrival time'))),
      h('tbody', r.rulesets.map((x) => h('tr', h('td', h('b', x.regime), h('div.small', x.title), h('ul.tiny.muted', x.sources.map((s) => h('li', s)))),
        h('td.mono.small', `${x.valid_from} → ${x.valid_to || 'now'}`),
        h('td.mono', x.amounts.map((a) => (x.currency === 'EUR' ? '€' : '£') + a).join(' / ')),
        h('td.small', x.threshold), h('td.small', x.arrival))))))));
  el.append(h('section.section', sectionHead('Where they apply', 'Territories with dates (EU members come from the membership table)'),
    h('div.tbl-wrap', h('table.tbl', h('tbody', r.territories.map((t) => h('tr', h('td', t.regime), h('td', t.name),
      h('td.mono.small', `${t.valid_from}${t.valid_to ? ' → ' + t.valid_to : ''}`), h('td.small.muted', t.note || t.basis))))))));
  el.append(h('section.section', sectionHead('Airlines', 'Licensing state'),
    h('p.small.ink2', 'Decides whether an airline counts as an EU or UK carrier. This list is not yet checked against the official registers: on any flight you can say where the airline is licensed instead.'),
    h('div.tbl-wrap', h('table.tbl', h('tbody', r.carriers.map((c) => h('tr', h('td.mono', c.iata), h('td', c.name), h('td', c.country_name),
      h('td.small.muted', c.note || ''))))))));
}
