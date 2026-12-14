// Schengen status: allowance, the rolling 180-day ribbon (navigable), days returning, and the explanation of every
// counted day in the current window.
import { addDays, api, BASE, d, dShort, h, icon, link, notice, plural, sectionHead } from '../util.js';
import { returningList, ribbon, statusBlock } from '../schengenui.js';

export async function mount(el, params) {
  const sm = await api('/schengen/status');
  el.append(h('div.page-head', h('div', h('p.kicker', 'Schengen · short-stay rule'), h('h1', 'Schengen allowance'),
    h('p.lede', 'A rolling count: on any day, the days you were in the Schengen area during that day and the 179 days before it must not exceed 90. Nothing resets on a fixed date; days return one by one, 180 days after they were used.')),
    h('div.row', link('/planner', h('span.btn', 'Plan a trip')), link('/schengen/rules', h('span.btn.ghost', 'Rules & checks')))));

  el.append(h('div.split', h('div', statusBlock(sm, { full: true })),
    h('div.stack', h('p.kicker', 'Days returning'), h('p.small.muted', 'Old days stop counting on these dates (if you add no new travel).'), returningList(sm.returning, 15))));

  for (const r of sm.reviews) el.append(h('div.section', notice('warn', 'Open question in your history', h('p.small', r.message, ' '), r.trip_id ? link(`/trips/${r.trip_id}`, 'Answer it on the trip →') : null)));

  // Ribbon with navigation
  const ribBox = h('div');
  let end = params.end || addDays(sm.today, 150);
  const nav = h('div.row',
    h('button.btn.small', { onclick: () => { end = addDays(end, -180); draw(); } }, '← 6 months'),
    h('button.btn.small', { onclick: () => { end = addDays(sm.today, 150); draw(); } }, 'Today'),
    h('button.btn.small', { onclick: () => { end = addDays(end, 180); draw(); } }, '6 months →'));
  el.append(h('section.section', sectionHead('Rolling window', 'Days used, day by day', nav), ribBox));
  async function draw() {
    const rib = await api(`/schengen/ribbon?end=${end}&start=${addDays(end, -540)}`);
    ribBox.replaceChildren(ribbon(rib, { onPick: (day) => window.__flyGo(`/schengen/day/${day}`), height: 170 }));
  }
  draw();

  // Explain the current window
  const f = await api(`/schengen/day/${sm.today}`);
  el.append(h('section.section', sectionHead('Explain', `Why ${f.used_low === f.used_high ? f.used_low : f.used_low + '–' + f.used_high} days are used today`,
    link(`/schengen/day/${sm.today}`, h('span.btn.small.ghost', 'Day detail →'))),
    h('p.small.muted', `Window: ${d(f.window_start)} to ${d(f.window_end)} (180 days).`),
    explainTable(f)));
}

export function explainTable(f) {
  if (!f.days.length) return h('p.muted', 'No Schengen days in this window.');
  return h('div.tbl-wrap', h('table.tbl',
    h('thead', h('tr', h('th', 'Date'), h('th', 'Counted'), h('th', 'Trip'), h('th', 'Reason'), h('th', 'Stops counting'))),
    h('tbody', f.days.map((r) => h('tr',
      h('td.mono', link(`/schengen/day/${r.date}`, d(r.date, { weekday: true }))),
      h('td', r.counted === 'yes' ? h('span.chip.sch', 'Yes') : r.counted === 'uncertain' ? h('span.chip.warn', 'Uncertain') : h('span.chip', r.excluded_by ? r.excluded_by.replace(/_/g, ' ') : r.planned ? 'Planned' : 'No')),
      h('td', r.refs.map((x) => x.ref.startsWith('trip:') ? link(`/trips/${x.ref.slice(5)}`, x.label || 'Trip') : x.label).filter(Boolean).slice(0, 1)),
      h('td.small.ink2', r.refs.map((x) => x.reason).filter((v, i, a) => v && a.indexOf(v) === i).join(' · ')),
      h('td.mono.small', dShort(r.leaves_window_on) + ' ' + r.leaves_window_on.slice(0, 4)))))));
}
