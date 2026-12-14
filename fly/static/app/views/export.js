// Export and backup: nothing is trapped in the app.
import { BASE, h, link, sectionHead } from '../util.js';

export async function mount(el) {
  const item = (href, title, sub) => h('a.trip-row', { href: BASE + href, download: '' }, h('div.when', h('b', title.split(' ')[0])), h('div', h('h3', title), h('p.route', sub)), h('span.btn.small', 'Download'));
  el.append(h('div.page-head', h('div', h('p.kicker', 'Data · Export'), h('h1', 'Export and backup'),
    h('p.lede', 'Everything you record can leave. The full backup restores the whole database (python -m fly.cli restore-json).'))),
    h('section.section', sectionHead('Files', null),
      item('/api/export/backup.json', 'Full backup (JSON)', 'Trips, journeys, flights, layovers, border events, evidence records, profile, checks, inbox, audit log'),
      item('/api/export/flights.csv', 'Flights CSV', 'One row per flight'),
      item('/api/export/journeys.csv', 'All journeys CSV', 'Flights, trains, ferries and the rest'),
      item('/api/export/trips.csv', 'Trips CSV', 'Dates, countries, flights, distance, Schengen days'),
      item('/api/export/schengen.csv', 'Schengen day by day (CSV)', 'Every counted, uncertain or excluded day with the window total and the reason')),
    h('section.section', sectionHead('Reports', null), h('div.row', link('/schengen/report', h('span.btn', 'Schengen report (print)')), link('/year', h('span.btn', 'Year in review')))),
    h('p.small.muted', 'Uploaded evidence files are not inside the JSON; they are kept on the server under var/evidence and included in the server backup.'));
}
