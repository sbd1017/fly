// Settings: travel/rules profile (only what the calculation needs), home, places, sessions.
import { ApiError, api, BASE, d, fieldErrors, h, link, notice, plural, post, sectionHead, toast } from '../util.js';
import { field, formData, input, select } from '../forms.js';

const KINDS = [['short_stay_rule_applies', 'The 90/180 rule applies to me'], ['residence_permit', 'Residence permit (days not counted)'],
  ['long_stay_visa', 'Long-stay (D) visa (days not counted)'], ['free_movement', 'EU free movement (no count)'], ['other_exempt', 'Other exemption']];

export async function mount(el) {
  const s = await api('/settings');
  const reload = () => { el.replaceChildren(); mount(el); };
  el.append(h('div.page-head', h('div', h('p.kicker', 'Data · Settings'), h('h1', 'Settings'),
    h('p.lede', 'Your travel profile decides whether and how the 90/180 rule applies. Nothing is assumed from anywhere else, and no passport number is ever needed.'))));
  if (s.data_origin === 'synthetic') el.append(notice('warn', 'Development data', h('p.small', 'This database holds invented journeys for development. Production refuses to start on it.')));

  const basics = h('form.form-grid', { novalidate: true },
    field('Nationality', input('nationality', s.nationality, { class: 'i code', maxlength: 2, placeholder: 'GB' }), { hint: 'Two-letter country code' }),
    field('Home country', input('home_country', s.home_country, { class: 'i code', maxlength: 2, placeholder: 'GB' }), { hint: 'For home and abroad days' }),
    field('Home time zone', input('home_tz', s.home_tz, { placeholder: 'Europe/London' }), { hint: '"Today" uses where you last arrived, else this' }),
    h('div.wide', h('button.btn.small', { type: 'submit' }, 'Save')));
  basics.addEventListener('submit', async (e) => {
    e.preventDefault();
    try { await post('/settings', formData(basics)); toast('Saved'); reload(); } catch (err) { if (err instanceof ApiError) { fieldErrors(basics, err.fields); toast(err.message); } }
  });
  el.append(h('section.section', sectionHead('Profile', 'You'), basics, h('p.small', h('b', 'Rule status: '), s.rule.state === 'applies' ? 'the short-stay rule applies.' : s.rule.message)));

  const pf = h('form.form-grid', { novalidate: true },
    field('Status', select('kind', 'short_stay_rule_applies', KINDS), { cls: 'two' }),
    field('Issued by (country)', input('country', '', { class: 'i code', maxlength: 2 })),
    field('From', input('valid_from', '', { type: 'date' })), field('Until', input('valid_to', '', { type: 'date' }), { hint: 'Empty = still valid' }),
    field('Note', input('note', ''), { cls: 'two' }), h('div.wide', h('button.btn.small', { type: 'submit' }, 'Add period')));
  pf.addEventListener('submit', async (e) => {
    e.preventDefault();
    try { const r = await post('/profile', formData(pf)); toast('Added', r.effect ? `Schengen: ${r.effect}` : null); reload(); }
    catch (err) { if (err instanceof ApiError) { fieldErrors(pf, err.fields); toast(err.message); } }
  });
  el.append(h('section.section', sectionHead('Status periods', 'With dates'),
    h('p.small.ink2', 'Periods under a residence permit or long-stay visa are not counted (Art. 6(2) SBC). A British citizen, for example, had free movement until 31 Dec 2020 and the 90/180 rule from 1 Jan 2021.'),
    s.profile.length ? h('div.tbl-wrap', h('table.tbl', h('tbody', s.profile.map((p) => h('tr', h('td', (KINDS.find((k) => k[0] === p.kind) || [0, p.kind])[1]),
      h('td.mono.small', `${p.valid_from} → ${p.valid_to || 'now'}`), h('td.small.muted', [p.country, p.note].filter(Boolean).join(' · ')),
      h('td.right', h('button.btn.small.ghost', { onclick: async () => { if (!window.confirm('Remove this period?')) return; const r = await post(`/profile/${p.id}/delete`); toast('Removed', r.effect ? `Schengen: ${r.effect}` : null); reload(); } }, 'Remove'))))))) : h('p.muted.small', 'No periods yet.'),
    h('details', h('summary.small.ink2', 'Add a period'), pf)));

  const pl = h('form.form-grid', { novalidate: true, id: 'places' },
    field('Name', input('name', '', { placeholder: 'Paris Gare du Nord' }), { cls: 'two' }),
    field('Kind', select('kind', 'station', [['station', 'Station'], ['port', 'Port'], ['crossing', 'Land crossing'], ['city', 'City'], ['other', 'Other']])),
    field('Country', input('country', '', { class: 'i code', maxlength: 2 })), field('Time zone', input('tz', '', { placeholder: 'Europe/Paris' })),
    field('Latitude', input('lat', '', { inputmode: 'decimal' })), field('Longitude', input('lon', '', { inputmode: 'decimal' })),
    h('div.wide', h('button.btn.small', { type: 'submit' }, 'Add place')));
  pl.addEventListener('submit', async (e) => {
    e.preventDefault();
    try { await post('/places', formData(pl)); toast('Place added'); pl.reset(); } catch (err) { if (err instanceof ApiError) { fieldErrors(pl, err.fields); toast(err.message); } }
  });
  el.append(h('section.section', sectionHead('Places', 'Stations, ports, crossings'), h('p.small.ink2', 'Airports come from OurAirports (about 9,000 with IATA codes). Add anything else here for trains, ferries and land crossings.'), pl));

  el.append(h('section.section', sectionHead('Sessions', null), h('p.small', `${plural(s.sessions, 'active session')}.`),
    h('div.row', h('button.btn.small', { onclick: async () => { await fetch(BASE + '/leave', { method: 'POST', headers: { 'X-CSRF-Token': document.querySelector('meta[name="fly-csrf"]').content } }); location.href = BASE + '/enter'; } }, 'Sign out'),
      h('button.btn.small.danger', { onclick: async () => { if (!window.confirm('End every session on every device?')) return; await post('/sessions/end-all'); location.href = BASE + '/enter'; } }, 'Sign out everywhere'))));
  el.append(h('p.tiny.muted', `Fly ${s.version} · engine ${s.engine_version} · ${s.env} · ${Object.entries(s.counts).map(([k, v]) => `${v} ${k.replace('_', ' ')}`).join(' · ')}`));
}
