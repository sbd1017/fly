// Printable Schengen report: stays, crossings, the current window, evidence references, rule version.
import { api, BASE, d, h, link, sectionHead } from '../util.js';

export async function mount(el) {
  const r = await api('/export/schengen-report.json');
  const s = r.summary;
  el.append(h('div.page-head', h('div', h('p.kicker', `Schengen report · ${d(s.today)}`), h('h1', 'Schengen record'),
    h('p.lede', r.disclaimer)),
    h('div.row.no-print', h('button.btn.primary', { onclick: () => window.print() }, 'Print / save as PDF'),
      h('a.btn', { href: BASE + '/api/export/schengen.csv' }, 'Day-by-day CSV'))));
  el.append(h('div.strip',
    h('div', h('p.l', 'Rule'), h('p.v.small-v', '90 / 180')), h('div', h('p.l', 'Used today'), h('p.v', s.used_low === s.used_high ? s.used_low : `${s.used_low}–${s.used_high}`)),
    h('div', h('p.l', 'Status'), h('p.v.small-v', s.inside ? 'Inside' : 'Outside')), h('div', h('p.l', 'Engine'), h('p.v.small-v', r.engine_version)),
    h('div', h('p.l', 'Calculation'), h('p.v.small-v', s.confidence === 'verified' ? 'Complete' : 'Has open questions'))));
  el.append(h('section.section', sectionHead('Stays', 'Presence in the Schengen area'), h('div.tbl-wrap', h('table.tbl',
    h('thead', h('tr', h('th', 'Entry'), h('th', 'Exit'), h('th.num', 'Days'), h('th', 'Trip'), h('th', 'Status'), h('th', 'Basis'))),
    h('tbody', r.stays.filter((x) => !x.planned).map((x) => h('tr', h('td.mono', d(x.entry)), h('td.mono', x.exit ? d(x.exit) : 'inside'), h('td.num', x.days),
      h('td', x.label), h('td', x.certain ? 'certain' : 'uncertain'), h('td.small', x.reason))))))));
  el.append(h('section.section', sectionHead('Crossings', 'Entries and exits'), h('div.tbl-wrap', h('table.tbl',
    h('thead', h('tr', h('th', 'Date'), h('th', 'Event'), h('th', 'Where'), h('th', 'Kind'), h('th', 'Reason'))),
    h('tbody', r.crossings.filter((c) => !c.planned).sort((a, b) => a.day.localeCompare(b.day)).map((c) => h('tr', h('td.mono', d(c.day)), h('td', c.kind), h('td', c.where),
      h('td', c.recorded ? 'recorded' : 'derived'), h('td.small', c.reason))))))));
  const w = r.window;
  el.append(h('section.section', sectionHead('Current window', `${d(w.window_start)} to ${d(w.window_end)}`),
    h('p', `${w.used_low === w.used_high ? w.used_low : w.used_low + '–' + w.used_high} counted days; ${w.remaining_low === w.remaining_high ? w.remaining_low : w.remaining_low + '–' + w.remaining_high} remaining.`),
    h('p.small.ink2', w.days.filter((x) => x.counted !== 'no').map((x) => d(x.date, { year: false })).join(', '))));
  if (r.evidence.length) el.append(h('section.section', sectionHead('Evidence references', null), h('ul.small', r.evidence.map((e) => h('li', `${e.kind.replace('_', ' ')}: ${e.title}${e.reference ? ' (' + e.reference + ')' : ''}`)))));
  if (r.reconciliations.length) el.append(h('section.section', sectionHead('Official checks', null), h('ul.small', r.reconciliations.map((x) => h('li', `${d(x.checked_on)}: official ${x.official_days ?? x.official_answer ?? '—'}, Fly ${x.fly_days_low}${x.fly_days_high !== x.fly_days_low ? '–' + x.fly_days_high : ''} → ${x.match === null ? 'n/a' : x.match ? 'match' : 'mismatch'}`)))));
  el.append(h('p.tiny.muted', `${r.rule}. Generated ${new Date().toISOString().slice(0, 16).replace('T', ' ')} UTC by Fly (engine ${r.engine_version}). ${r.disclaimer}`));
}
