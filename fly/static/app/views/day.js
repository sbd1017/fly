// One date in detail: the 180-day window, every counted and ignored day, contributing trips, days leaving.
import { addDays, api, BASE, d, dShort, h, icon, link, notice, plural, sectionHead } from '../util.js';
import { explainTable } from './schengen.js';
import { ribbon } from '../schengenui.js';

export async function mount(el, params) {
  const f = await api(`/schengen/day/${params.date}`);
  const date = params.date;
  document.title = `${date} · Schengen · Fly`;
  const used = f.used_low === f.used_high ? `${f.used_low}` : `${f.used_low}–${f.used_high}`;
  const rem = f.remaining_low === f.remaining_high ? `${f.remaining_low}` : `${f.remaining_low}–${f.remaining_high}`;
  el.append(h('div.page-head', h('div', h('p.kicker', `Day detail · ${date === f.today ? 'today' : date > f.today ? 'future' : 'history'}`),
    h('h1', d(date, { weekday: true })),
    h('p.lede', date > f.today ? 'Includes your planned trips.' : 'Exactly what the engine counted for the 180-day window ending on this day.')),
  h('div.row', link(`/schengen/day/${addDays(date, -1)}`, h('span.btn.small', '← Previous day')), link(`/schengen/day/${addDays(date, 1)}`, h('span.btn.small', 'Next day →')),
    h('input.i', { type: 'date', value: date, 'aria-label': 'Go to date', onchange: (e) => e.target.value && window.__flyGo(`/schengen/day/${e.target.value}`) }))));

  const where = f.locations.length ? f.locations.join(', ') : 'unknown';
  el.append(h('div.strip',
    h('div', h('p.l', 'Window'), h('p.v.small-v', `${dShort(f.window_start)} ${f.window_start.slice(0, 4)} → ${dShort(f.window_end)}`)),
    h('div', h('p.l', 'Days used'), h('p.v', used, h('small', ' / 90'))),
    h('div', h('p.l', 'Remaining'), h('p.v', rem)),
    h('div', h('p.l', 'This day'), h('p.v', f.day_counted === 'yes' ? 'Counted' : f.day_counted === 'uncertain' ? 'Uncertain' : f.day_excluded_by ? 'Not counted' : 'Not in Schengen')),
    h('div', h('p.l', 'Where (records)'), h('p.v.small-v', where))));
  if (f.pre_rule_in_window) el.append(h('div.section', notice('warn', 'Before 18 October 2013', h('p.small', 'Part of this window is before the current "any 180-day period" rule (Regulation 610/2013). Those days are calculated with today\'s rule for consistency, not as the rule that applied then.'))));
  if (f.used_high > 90) el.append(h('div.section', notice('crit', 'Over the limit', h('p.small', `The window ending this day has ${f.used_high} counted days.`))));

  const why = h('section.section', sectionHead('This day', 'Why it counts or not'));
  if (f.day_refs.length) for (const r of f.day_refs) why.append(h('p', r.label ? (r.ref.startsWith('trip:') ? link(`/trips/${r.ref.slice(5)}`, r.label) : r.label) : '', h('span.ink2', ' · ' + r.reason), r.certain ? null : h('span.chip.warn', 'uncertain'), r.planned ? h('span.chip.planned.sch', 'planned') : null));
  else why.append(h('p.muted', 'No stay in the Schengen area covers this day in your records.'));
  if (f.day_excluded_by) why.append(h('p.small.ink2', `Present but not counted: ${f.day_excluded_by.replace(/_/g, ' ')} (Art. 6(2) SBC).`));
  if (f.segments.length) why.append(h('p.kicker', 'Journeys on this day'), ...f.segments.map((s) => h('p.small', link(`/flights/${s.id}`, `${s.flight_number || s.kind} ${s.from || '?'} → ${s.to || '?'}`), s.time ? ` · ${s.time}` : '')));
  el.append(why);

  const rib = await api(`/schengen/ribbon?start=${addDays(date, -200)}&end=${addDays(date, 40)}`);
  el.append(h('section.section', sectionHead('Window', 'The 180 days ending on this day'), ribbon(rib, { selected: date, onPick: (x) => window.__flyGo(`/schengen/day/${x}`) })));

  const trips = {};
  for (const r of f.days) for (const x of r.refs) if (x.ref.startsWith('trip:') && (r.counted !== 'no')) trips[x.ref] = trips[x.ref] || { label: x.label, n: 0, id: x.ref.slice(5) }, trips[x.ref].n++;
  el.append(h('div.grid2.section',
    h('div', h('p.kicker', 'Contributing trips'), Object.values(trips).length ? h('div.bars', Object.values(trips).map((t) => {
      const b = h('a.b.sch', { href: BASE + `/trips/${t.id}` }, h('span.lab', t.label), h('span.track', h('span.fill')), h('span.n', t.n));
      b.querySelector('.fill').style.width = `${(t.n / 90) * 100}%`; return b;
    })) : h('p.muted', 'None.')),
    h('div', h('p.kicker', 'Leaving the window next'), f.leaving_next.length ? h('div.returning', f.leaving_next.map(([day, k]) => link(`/schengen/day/${day}`, h('span.d', dShort(day)), h('span.n', `+${k}`)))) : h('p.muted', 'Nothing leaves: the window is empty.'))));

  el.append(h('section.section', sectionHead('Every day in the window', `${plural(f.days.length, 'day')} with a stay`), explainTable(f)));
  if (f.reviews.length) el.append(h('section.section', sectionHead('Uncertainty', 'Open questions affecting this window'), ...f.reviews.map((r) => notice('warn', null, h('p.small', r.message, ' '), r.trip_id ? link(`/trips/${r.trip_id}`, 'Answer →') : null))));
  el.append(h('p.tiny.muted', `Engine ${f.engine_version} · window ${f.window_days} days · limit ${f.limit}`));
}
