// Year calendar: home, Schengen, abroad outside Schengen, planned; travel days dotted. Click a day for the detail.
import { api, BASE, clear, countryName, d, h, link, monthName, notice, sectionHead } from '../util.js';

export async function mount(el, params) {
  const year = Number(params.year) || new Date().getFullYear();
  const data = await api(`/calendar/${year}`);
  const C = data.countries;
  const detail = h('div.stack');
  el.append(h('div.page-head', h('div', h('p.kicker', 'Travel · Calendar'), h('h1', String(year))),
    h('div.row', link(`/calendar/${year - 1}`, h('span.btn.small', `← ${year - 1}`)),
      h('div.seg', data.years.slice(-6).map((y) => link(`/calendar/${y}`, y === year ? h('span', { 'aria-current': 'page' }, y) : String(y)))),
      link(`/calendar/${year + 1}`, h('span.btn.small', `${year + 1} →`)))),
    h('div.legend-row', h('span', h('i.sw.home'), 'Home'), h('span', h('i.sw.counted'), 'Schengen (counted)'), h('span', h('i.sw.uncertain'), 'Schengen (uncertain)'),
      h('span', h('i.sw.abroad'), 'Abroad, outside Schengen'), h('span', h('i.sw.planned'), 'Planned'), h('span', '• travel day')));
  if (!data.home) el.append(notice('info', 'Set your home country in Settings', h('p.small', 'so home days and days abroad can be told apart.')));

  const counts = { schengen: 0, abroad: 0, home: 0, planned: 0 };
  for (const x of data.days) if (counts[x.s] !== undefined) counts[x.s]++;
  el.append(h('div.strip', h('div', h('p.l', 'Schengen days'), h('p.v', counts.schengen)), h('div', h('p.l', 'Abroad, outside Schengen'), h('p.v', counts.abroad)),
    h('div', h('p.l', 'Home'), h('p.v', counts.home)), h('div', h('p.l', 'Planned'), h('p.v', counts.planned))));

  const grid = h('div.cal-year');
  const byMonth = {};
  for (const x of data.days) (byMonth[+x.d.slice(5, 7)] ||= []).push(x);
  let pressed = null;
  for (let m = 1; m <= 12; m++) {
    const days = byMonth[m];
    const g = h('div.cal-grid', ['M', 'T', 'W', 'T', 'F', 'S', 'S'].map((w) => h('span.wd', w)));
    const first = (new Date(Date.UTC(year, m - 1, 1)).getUTCDay() + 6) % 7;
    for (let i = 0; i < first; i++) g.append(h('span'));
    for (const x of days) {
      const label = { home: 'home', schengen: x.u ? 'Schengen, uncertain' : 'Schengen', abroad: 'abroad, outside Schengen', planned: 'planned', future: '', unknown: 'no record' }[x.s];
      const b = h('button', { type: 'button', class: [x.s, x.u ? 'u' : '', x.t ? 't' : '', x.d === data.today ? 'today' : ''].join(' '),
        'aria-label': `${d(x.d)}: ${label}${x.c.length ? ' · ' + x.c.map((c) => countryName(c, C)).join(', ') : ''}${x.t ? ' · travel' : ''}`, title: `${d(x.d)} · ${label}` }, +x.d.slice(8));
      b.addEventListener('click', () => { pressed?.removeAttribute('aria-pressed'); b.setAttribute('aria-pressed', 'true'); pressed = b; show(x); });
      g.append(b);
    }
    grid.append(h('div.cal-month', h('h3', monthName(m)), g));
  }
  el.append(h('div.split.section', grid, h('aside', detail)));
  detail.append(h('p.muted.small', 'Choose a day.'));

  async function show(x) {
    clear(detail).append(h('p.loading', 'Loading…'));
    const f = await api(`/schengen/day/${x.d}`);
    clear(detail).append(h('p.kicker', d(x.d, { weekday: true })),
      h('h2', x.c.length ? x.c.map((c) => countryName(c, C)).join(' → ') : 'No record'),
      h('p.ink2', f.day_counted === 'yes' ? 'Counts as a Schengen day.' : f.day_counted === 'uncertain' ? 'Might count as a Schengen day: an open question decides it.' : f.day_excluded_by ? `Present but not counted (${f.day_excluded_by.replace(/_/g, ' ')}).` : 'Not a Schengen day.'),
      ...f.day_refs.map((r) => h('p.small', r.ref.startsWith('trip:') ? link(`/trips/${r.ref.slice(5)}`, r.label) : r.label, h('span.muted', ' · ' + r.reason))),
      ...f.segments.map((s) => h('p.small', link(`/flights/${s.id}`, `${s.flight_number || s.kind} ${s.from || '?'} → ${s.to || '?'}`), s.time ? ` · ${s.time}` : '')),
      h('p.small', `Window ending that day: ${f.used_low === f.used_high ? f.used_low : f.used_low + '–' + f.used_high} / 90 used.`),
      link(`/schengen/day/${x.d}`, h('span.btn.small', 'Day detail →')));
  }
}
