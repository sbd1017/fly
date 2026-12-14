// Rules & checks: the rule set, engine version, sources, membership dates, and manual EES reconciliation.
import { ApiError, api, BASE, d, fieldErrors, h, icon, link, notice, post, sectionHead, toast } from '../util.js';
import { field, formData, input, select } from '../forms.js';

export async function mount(el) {
  const r = await api('/schengen/rules');
  el.append(h('div.page-head', h('div', h('p.kicker', 'Schengen · Rules & checks'), h('h1', 'How the calculation works'),
    h('p.lede', 'The engine is deterministic and recomputes everything from your records each time. Nothing like "days remaining" is ever stored.'))));
  const rows = [['Calculation', r.rule], ['Rule set', r.rule_set], ['Window', r.window], ['Entry and exit days', r.entry_exit],
    ['One period', r.single_period], ['Not counted', r.not_counted], ['Before 2013', r.historical], ['EES', r.ees],
    ['Engine version', r.engine_version], ['Checked against official sources', d(r.verified_against_official_sources)], ['Legal text', r.consolidated_text]];
  el.append(h('section.section', h('div.tbl-wrap', h('table.tbl', h('tbody', rows.map(([k, v]) => h('tr', h('th', k), h('td', v)))))),
    h('p.kicker', 'Sources'), h('ul.small', r.sources.map((u) => h('li', h('a', { href: u, target: '_blank', rel: 'noopener noreferrer' }, u))))));

  // Reconciliation
  const sec = h('section.section', sectionHead('EES reconciliation', 'Compare with the official checker'),
    h('p.small.ink2', 'There is no public API, and Fly never contacts official services. Check your remaining days yourself with the EU\'s "Check how long you can stay" tool, then record the answer here. Fly stores what it calculated for the same question at the same time.'),
    h('p.small', h('a', { href: 'https://travel-europe.europa.eu/en/ees/check-how-long-you-can-stay', target: '_blank', rel: 'noopener noreferrer' }, 'Open the official tool ↗'),
      h('span.muted', ' · It ignores any stay that began before 10 April 2026.')));
  const form = h('form.form-grid', { novalidate: true },
    field('Checked on', input('checked_on', new Date().toISOString().slice(0, 10), { type: 'date' })),
    field('Question', select('query_kind', 'remaining_today', [['remaining_today', 'Days left today'], ['entry_on', 'Arriving on a date'], ['stay_between', 'Arrive and leave']])),
    field('Arrival date', input('entry_date', '', { type: 'date' })), field('Departure date', input('exit_date', '', { type: 'date' })),
    field('Official answer', select('official_answer', '', [['', '—'], ['ok', 'OK'], ['not_ok', 'Not OK']])),
    field('Official days left', input('official_days', '', { type: 'number', min: 0, max: 90 })),
    field('Notes', input('notes', ''), { cls: 'two' }), h('div.wide', h('button.btn.small', { type: 'submit' }, 'Record check')));
  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    try { await post('/reconciliations', formData(form)); toast('Check recorded'); el.replaceChildren(); mount(el); }
    catch (err) { if (err instanceof ApiError) { fieldErrors(form, err.fields); toast(err.message); } }
  });
  sec.append(h('details', h('summary.small.ink2', 'Record an official check'), form));
  if (r.reconciliations.length) {
    sec.append(h('div.tbl-wrap', h('table.tbl', h('thead', h('tr', h('th', 'Checked'), h('th', 'Question'), h('th.num', 'Official'), h('th.num', '/fly'), h('th', 'Result'))),
      h('tbody', r.reconciliations.map((x) => h('tr', h('td.mono', d(x.checked_on)), h('td', x.query_kind.replace(/_/g, ' '), x.entry_date ? h('span.muted', ` ${x.entry_date}${x.exit_date ? '→' + x.exit_date : ''}`) : null),
        h('td.num', x.official_days ?? (x.official_answer || '—')), h('td.num', x.fly_days_low === x.fly_days_high ? x.fly_days_low : `${x.fly_days_low}–${x.fly_days_high}`),
        h('td', x.match === null ? h('span.chip', 'No number') : x.match ? h('span.chip.good', icon('ok'), 'Match') : h('span.chip.crit', icon('warn'), 'Mismatch, review'),
          x.pre_ees_note && x.match === false ? h('div.tiny.muted', 'May be explained by stays before 10 Apr 2026') : null)))))));
  }
  el.append(sec);

  // Memberships
  const byZone = { SCHENGEN: [], EU: [] };
  for (const m of r.memberships) byZone[m.zone]?.push(m);
  el.append(h('section.section', sectionHead('Membership with dates', 'Who counted as Schengen, and when'),
    h('p.small.ink2', 'A journey is judged by the membership on its own date: a 2022 trip to Croatia did not count; a 2023 one did. Cyprus and Ireland are EU members outside Schengen.'),
    h('div.grid2', ...['SCHENGEN', 'EU'].map((z) => h('div', h('p.kicker', z === 'SCHENGEN' ? 'Schengen (one 90/180 period)' : 'European Union'),
      h('div.tbl-wrap', h('table.tbl', h('tbody', byZone[z].map((m) => h('tr', h('td', m.name), h('td.mono.small', m.valid_from + (m.valid_to ? ` → ${m.valid_to}` : '')),
        h('td.small.muted', m.note || m.basis)))))))))));
}
